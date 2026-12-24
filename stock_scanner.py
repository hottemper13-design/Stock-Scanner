#!/usr/bin/env python3
# =============================================================================
#  stock_scanner.py  -  Real-time US day-trading setup scanner
# -----------------------------------------------------------------------------
#  INSTALL (Windows cmd / PowerShell):
#      pip install yfinance pandas numpy rich requests tzdata
#
#  RUN:
#      python stock_scanner.py
#      python stock_scanner.py --watchlist my_tickers.txt --interval 30
#      python stock_scanner.py --watchlist extra.txt --merge
#      python stock_scanner.py --provider alpaca      (needs API keys, see below)
#      python stock_scanner.py --once                 (single scan, then exit)
#      python stock_scanner.py --market               (scan the ENTIRE US market)
#
#  Optional faster data (set environment variables, then use --provider):
#      Alpaca : ALPACA_API_KEY, ALPACA_API_SECRET   (free IEX feed)
#      Polygon: POLYGON_API_KEY                     (free tier = 5 calls/min)
# =============================================================================

import argparse
import logging
import os
import sys
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
import yfinance as yf
from rich import box
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

# =============================================================================
#  CONFIGURATION  (tweak these)
# =============================================================================
DATA_PROVIDER = "yfinance"            # "yfinance" | "alpaca" | "polygon"
ALPACA_API_KEY = os.getenv("ALPACA_API_KEY", "")
ALPACA_API_SECRET = os.getenv("ALPACA_API_SECRET", "")
ALPACA_FEED = "iex"                   # "iex" (free) or "sip" (paid)
POLYGON_API_KEY = os.getenv("POLYGON_API_KEY", "")

# --- Day-trading filters ---
MIN_PRICE = 2.00
MAX_PRICE = 1000.00
MIN_RVOL = 1.5                        # time-of-day relative volume
MIN_GAP_PCT = 3.0                     # |pre-market / opening gap| %
MIN_INTRADAY_CHG_PCT = 2.5            # |change vs previous close| %
MIN_AVG_DAILY_VOLUME = 1_000_000
RVOL_LOOKBACK_DAYS = 20
REQUIRE_RVOL_IN_PREMARKET = False     # pre-market volume data is often sparse

# --- Technicals (5-minute candles) ---
EMA_FAST = 9
EMA_SLOW = 21
RSI_PERIOD = 14
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30
RSI_LONG_SWEET = (55, 70)
RSI_SHORT_SWEET = (30, 45)
ORB_MINUTES = 15                      # opening range length
ORB_FRESH_BARS = 2                    # breakout counts as "NEW" within N bars
VWAP_CROSS_LOOKBACK_BARS = 3          # reclaim/rejection window

# --- Dashboard / engine ---
ALERT_SCORE = 8
REFRESH_SECONDS = 60
MAX_WORKERS = 16
REQUEST_TIMEOUT = 10                  # seconds per HTTP request
MAX_RETRIES = 2
SCAN_TIMEOUT = 90                     # hard cap on one full scan (seconds)
MAX_ROWS = 30
SHOW_ALL_TICKERS = False              # True = also show tickers failing filters (dimmed)
DROP_AFTER_EMPTY_SCANS = 3            # skip tickers that return no data N times in a row
BASELINE_CALENDAR_DAYS = 40           # 5m history for RVOL profile (yfinance max ~60)
SCAN_CALENDAR_DAYS = 7                # 5m history fetched on each refresh
DAILY_CALENDAR_DAYS = 60
LOG_FILE = "scanner_errors.log"

# --- Entire-market mode (--market) ---
# Stage 1: Yahoo's screener searches every listed US stock server-side for movers.
# Stage 2: the top MARKET_TOP_N get the full 5-minute analysis above.
MARKET_TOP_N = 80                     # how many market movers get the deep analysis
MARKET_MIN_DAY_VOLUME = 500_000       # shares traded today (regular session)
MARKET_PREMARKET_UNIVERSE = 4000      # pre-market: max stocks checked for gaps (all small caps fit)
PREMARKET_LIST_REFRESH_SECONDS = 120  # pre-market: re-pull the full list this often; the movers it
                                      # finds are still re-analyzed on every scan
ATR_DAYS = 14                         # volatility: average true range over N days, as % of price
MARKET_EXCHANGES = ["NMS", "NGM", "NCM", "NYQ", "ASE"]   # Nasdaq, NYSE, NYSE American (no OTC)

# --- Strategy ---
#   "classic": the filters above + setup score (any direction, any price)
#   "pillars": Ross Cameron's 5 Pillars of stock selection (low-float momentum longs)
STRATEGY = "classic"
PILLAR_MIN_PRICE = 2.00               # pillar 1: price $2 - $20 (sweet spot $5 - $10)
PILLAR_MAX_PRICE = 20.00
PILLAR_MIN_CHG_PCT = 10.0             # pillar 2: up at least 10% on the day
PILLAR_MIN_RVOL = 5.0                 # pillar 3: relative volume at least 5x
PILLAR_NEWS_HOURS = 24                # pillar 4: news catalyst published within N hours
PILLAR_MAX_FLOAT = 20_000_000         # pillar 5: float under 20M shares ...
PILLAR_IDEAL_FLOAT = 10_000_000       # ... ideally under 10M
PILLAR_ALERT_MIN = 5                  # alert when this many pillars are met
PILLAR_MIN_DAY_VOLUME = 100_000       # discovery: shares traded today
PILLAR_MAX_SHARES_OUT = 150_000_000   # discovery pre-filter (float is always <= shares outstanding)
NEWS_REFRESH_MINUTES = 10

DEFAULT_WATCHLIST = [
    # Mega-cap tech / AI
    "NVDA", "TSLA", "AAPL", "AMD", "META", "AMZN", "MSFT", "GOOGL", "NFLX", "AVGO",
    "PLTR", "SMCI", "ARM", "TSM", "MU", "INTC", "QCOM", "MRVL", "ON", "CRWD",
    "PANW", "NET", "DDOG", "SNOW", "SHOP", "UBER", "ABNB",
    # Crypto-linked
    "COIN", "MSTR", "MARA", "RIOT", "CLSK", "HOOD",
    # High-beta growth / retail favorites
    "SOFI", "UPST", "AFRM", "RIVN", "LCID", "NIO", "XPEV", "LI", "CVNA", "GME",
    "AMC", "ROKU", "DKNG", "RBLX", "SNAP", "PINS", "PYPL", "IONQ", "RGTI", "SOUN",
    "HIMS", "ASTS", "RKLB", "OKLO", "ENPH", "FSLR", "CELH",
    # China / international
    "BABA", "PDD", "JD",
    # Large-cap movers
    "BA", "DIS", "NKE", "F", "GM", "CCL", "AAL", "UAL", "XOM", "OXY", "JPM", "BAC",
    # ETFs
    "SPY", "QQQ", "IWM", "DIA", "TQQQ", "SQQQ", "SOXL", "ARKK",
]

# NYSE full-day holidays (early closes are treated as normal days)
NYSE_HOLIDAYS = {
    date(2025, 1, 1), date(2025, 1, 9), date(2025, 1, 20), date(2025, 2, 17), date(2025, 4, 18),
    date(2025, 5, 26), date(2025, 6, 19), date(2025, 7, 4), date(2025, 9, 1),
    date(2025, 11, 27), date(2025, 12, 25),
    date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
    date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25),
    date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26), date(2027, 5, 31),
    date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6), date(2027, 11, 25), date(2027, 12, 24),
}

# =============================================================================
#  CONSTANTS & LOGGING
# =============================================================================
ET = ZoneInfo("America/New_York")
PRE_OPEN, REG_OPEN, REG_CLOSE, AH_CLOSE = 4 * 60, 9 * 60 + 30, 16 * 60, 20 * 60
PRE_LEN, REG_LEN = REG_OPEN - PRE_OPEN, REG_CLOSE - REG_OPEN

logging.getLogger("yfinance").setLevel(logging.CRITICAL)
logging.getLogger("urllib3").setLevel(logging.CRITICAL)
log = logging.getLogger("scanner")
log.setLevel(logging.INFO)
log.propagate = False
try:
    _fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    _fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(_fh)
except OSError:
    log.addHandler(logging.NullHandler())


class RateLimitError(Exception):
    pass


class NoDataError(Exception):
    pass


def market_session(now_et: datetime) -> str:
    if now_et.weekday() >= 5 or now_et.date() in NYSE_HOLIDAYS:
        return "CLOSED"
    m = now_et.hour * 60 + now_et.minute
    if PRE_OPEN <= m < REG_OPEN:
        return "PRE-MARKET"
    if REG_OPEN <= m < REG_CLOSE:
        return "MARKET OPEN"
    if REG_CLOSE <= m < AH_CLOSE:
        return "AFTER-HOURS"
    return "CLOSED"


def pct(a, b):
    if a is None or b is None or not np.isfinite(a) or not np.isfinite(b) or b == 0:
        return None
    return (a - b) / b * 100.0


def _is_rate_limit(exc: Exception) -> bool:
    s = str(exc)
    return (isinstance(exc, RateLimitError) or "RateLimit" in type(exc).__name__
            or "Too Many Requests" in s or "429" in s)


def with_retry(fn, *args):
    last = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            return fn(*args)
        except Exception as exc:  # noqa: BLE001
            if _is_rate_limit(exc):
                raise RateLimitError(str(exc)) from exc
            last = exc
            if attempt < MAX_RETRIES:
                time.sleep(0.5 * (2 ** attempt))
    raise last


# =============================================================================
#  DATA PROVIDERS  (swap here: every provider returns the same DataFrame shape)
#  Columns: Open, High, Low, Close, Volume  |  index: tz-aware America/New_York
# =============================================================================
def normalize_bars(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        raise NoDataError("no data returned")
    df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    idx = pd.DatetimeIndex(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx
    df.index = idx.tz_convert(ET)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["Close"])
    df["Volume"] = df["Volume"].fillna(0).astype(float)
    if len(df) > 2 and pd.Series(df.index).diff().median() < pd.Timedelta(hours=12):
        df = clean_intraday(df)
    if df.empty:
        raise NoDataError("no valid bars")
    return df


def clean_intraday(df: pd.DataFrame) -> pd.DataFrame:
    """Repair the junk bars data feeds sometimes return, mostly in pre-market and
    after-hours: missing or stale opens, impossible highs/lows, one-bar price spikes.
    Regular-session bars only get missing values filled; their prices are never changed."""
    df = df[np.isfinite(df["Close"]) & (df["Close"] > 0)].copy()
    if len(df) < 3:
        return df
    mins = minutes_of(df.index)
    ext = (mins < REG_OPEN) | (mins >= REG_CLOSE)
    c = df["Close"].to_numpy(float)
    step = (pd.Series(np.abs(np.diff(c, prepend=c[0])))
            .rolling(40, min_periods=5).median().bfill().to_numpy())
    step = np.maximum(step, c * 0.0005)

    # 1. drop isolated extended-hours closes far from their neighbours
    med = pd.Series(c).rolling(5, center=True, min_periods=3).median().to_numpy()
    spike = ext & (np.abs(c - med) > np.maximum(8 * step, c * 0.03))
    if spike.any():
        df, mins, ext, step = df[~spike].copy(), mins[~spike], ext[~spike], step[~spike]
        c = df["Close"].to_numpy(float)

    o = df["Open"].to_numpy(float)
    h = df["High"].to_numpy(float)
    lo = df["Low"].to_numpy(float)
    prev_c = np.r_[np.nan, c[:-1]]
    dates = np.array(df.index.date)
    gap = np.r_[True, (dates[1:] != dates[:-1]) | (np.diff(mins) != 5)]   # session start / data gap
    tol = np.maximum(5 * step, c * 0.005)

    # 2. missing open -> previous close; stale/garbage extended-hours open -> previous close
    o = np.where(np.isfinite(o) & (o > 0), o, np.where(np.isfinite(prev_c), prev_c, c))
    bad_open = ext & ~gap & np.isfinite(prev_c) & (np.abs(o - prev_c) > tol)
    o[bad_open] = prev_c[bad_open]

    # 3. highs/lows must contain the body; clip absurd extended-hours wicks
    top, bot = np.maximum(o, c), np.minimum(o, c)
    h = np.where(np.isfinite(h) & (h > 0), h, top)
    lo = np.where(np.isfinite(lo) & (lo > 0), lo, bot)
    h, lo = np.maximum(h, top), np.minimum(lo, bot)
    wick = np.maximum(3 * step, c * 0.0025)
    h = np.where(ext, np.minimum(h, top + wick), h)
    lo = np.where(ext, np.maximum(lo, bot - wick), lo)

    df["Open"], df["High"], df["Low"] = o, h, lo
    return df


class DataProvider(ABC):
    name = "base"
    max_workers = MAX_WORKERS

    @abstractmethod
    def intraday(self, ticker: str, calendar_days: int) -> pd.DataFrame:
        """5-minute bars incl. pre/post market."""

    @abstractmethod
    def daily(self, ticker: str, calendar_days: int) -> pd.DataFrame:
        """Daily bars."""


class YFinanceProvider(DataProvider):
    name = "yfinance"
    max_workers = MAX_WORKERS

    def intraday(self, ticker, calendar_days):
        start = (datetime.now(ET) - timedelta(days=min(calendar_days, 58))).date()
        end = (datetime.now(ET) + timedelta(days=1)).date()
        df = yf.Ticker(ticker).history(start=start, end=end, interval="5m", prepost=True,
                                       auto_adjust=False, actions=False, timeout=REQUEST_TIMEOUT)
        return normalize_bars(df)

    def daily(self, ticker, calendar_days):
        start = (datetime.now(ET) - timedelta(days=calendar_days)).date()
        end = (datetime.now(ET) + timedelta(days=1)).date()
        df = yf.Ticker(ticker).history(start=start, end=end, interval="1d",
                                       auto_adjust=False, actions=False, timeout=REQUEST_TIMEOUT)
        return normalize_bars(df)


class AlpacaProvider(DataProvider):
    name = "alpaca"
    max_workers = 8
    URL = "https://data.alpaca.markets/v2/stocks/{sym}/bars"

    def __init__(self):
        if not (ALPACA_API_KEY and ALPACA_API_SECRET):
            raise SystemExit("Set ALPACA_API_KEY and ALPACA_API_SECRET environment variables.")
        self._local = threading.local()

    def _session(self):
        if not hasattr(self._local, "s"):
            s = requests.Session()
            s.headers.update({"APCA-API-KEY-ID": ALPACA_API_KEY,
                              "APCA-API-SECRET-KEY": ALPACA_API_SECRET})
            self._local.s = s
        return self._local.s

    def _bars(self, ticker, timeframe, calendar_days):
        start = (datetime.now(timezone.utc) - timedelta(days=calendar_days))
        params = {"timeframe": timeframe, "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "limit": 10000, "adjustment": "raw", "feed": ALPACA_FEED, "sort": "asc"}
        rows, token = [], None
        while True:
            if token:
                params["page_token"] = token
            r = self._session().get(self.URL.format(sym=ticker.replace("-", ".")), params=params,
                                    timeout=REQUEST_TIMEOUT)
            if r.status_code == 429:
                raise RateLimitError("Alpaca 429")
            r.raise_for_status()
            j = r.json()
            rows.extend(j.get("bars") or [])
            token = j.get("next_page_token")
            if not token:
                break
        if not rows:
            raise NoDataError("no data returned")
        df = pd.DataFrame(rows)
        df.index = pd.to_datetime(df["t"], utc=True)
        df = df.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
        return normalize_bars(df)

    def intraday(self, ticker, calendar_days):
        return self._bars(ticker, "5Min", calendar_days)

    def daily(self, ticker, calendar_days):
        return self._bars(ticker, "1Day", calendar_days)


class PolygonProvider(DataProvider):
    name = "polygon"
    max_workers = 4
    URL = "https://api.polygon.io/v2/aggs/ticker/{sym}/range/{mult}/{span}/{start}/{end}"

    def __init__(self):
        if not POLYGON_API_KEY:
            raise SystemExit("Set the POLYGON_API_KEY environment variable.")
        self._local = threading.local()

    def _session(self):
        if not hasattr(self._local, "s"):
            self._local.s = requests.Session()
        return self._local.s

    def _aggs(self, ticker, mult, span, calendar_days):
        end = datetime.now(ET).date() + timedelta(days=1)
        start = end - timedelta(days=calendar_days + 1)
        url = self.URL.format(sym=ticker.replace("-", "."), mult=mult, span=span, start=start, end=end)
        r = self._session().get(url, params={"adjusted": "true", "sort": "asc", "limit": 50000,
                                             "apiKey": POLYGON_API_KEY}, timeout=REQUEST_TIMEOUT)
        if r.status_code == 429:
            raise RateLimitError("Polygon 429")
        r.raise_for_status()
        res = r.json().get("results") or []
        if not res:
            raise NoDataError("no data returned")
        df = pd.DataFrame(res)
        df.index = pd.to_datetime(df["t"], unit="ms", utc=True)
        df = df.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
        return normalize_bars(df)

    def intraday(self, ticker, calendar_days):
        return self._aggs(ticker, 5, "minute", calendar_days)

    def daily(self, ticker, calendar_days):
        return self._aggs(ticker, 1, "day", calendar_days)


def make_provider(name: str) -> DataProvider:
    name = name.lower()
    if name == "alpaca":
        return AlpacaProvider()
    if name == "polygon":
        return PolygonProvider()
    return YFinanceProvider()


# =============================================================================
#  INDICATORS
# =============================================================================
def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    out = out.where(~((loss == 0) & (gain > 0)), 100.0)
    out = out.where(~((loss == 0) & (gain == 0)), 50.0)
    return out


def vwap_series(bars: pd.DataFrame):
    if bars.empty or bars["Volume"].sum() <= 0:
        return None
    tp = (bars["High"] + bars["Low"] + bars["Close"]) / 3
    cv = bars["Volume"].cumsum()
    return ((tp * bars["Volume"]).cumsum() / cv.replace(0, np.nan)).ffill()


def minutes_of(idx: pd.DatetimeIndex) -> np.ndarray:
    return (idx.hour * 60 + idx.minute).to_numpy()


# =============================================================================
#  BASELINE (prev close, avg volume, time-of-day volume profile) - cached daily
# =============================================================================
@dataclass
class Baseline:
    ref_date: date
    prev_close: float
    avg_daily_volume: float
    reg_profile: pd.Series
    pre_profile: pd.Series
    atr_pct: float = None                 # average daily range as % of price (volatility)


def build_profile(df, ref_date, start_min, end_min) -> pd.Series:
    mins = minutes_of(df.index)
    dates = np.array(df.index.date)
    mask = (mins >= start_min) & (mins < end_min) & (dates < ref_date)
    d = df[mask]
    if d.empty:
        return pd.Series(dtype=float)
    keep = sorted(set(d.index.date))[-RVOL_LOOKBACK_DAYS:]
    d = d[pd.Index(d.index.date).isin(keep)]
    tmp = pd.DataFrame({"date": d.index.date, "off": minutes_of(d.index) - start_min,
                        "vol": d["Volume"].to_numpy()})
    piv = tmp.pivot_table(index="off", columns="date", values="vol", aggfunc="sum")
    piv = piv.reindex(range(0, end_min - start_min, 5)).fillna(0).cumsum()
    return piv.mean(axis=1)


def atr_percent(daily: pd.DataFrame, days: int = None):
    """Average true range over the last N complete days, as % of the last close."""
    days = days or ATR_DAYS
    d = daily.dropna(subset=["High", "Low", "Close"])
    if len(d) < 3:
        return None
    prev = d["Close"].shift(1)
    tr = pd.concat([d["High"] - d["Low"], (d["High"] - prev).abs(), (d["Low"] - prev).abs()],
                   axis=1).max(axis=1).iloc[1:].tail(days)
    last = float(d["Close"].iloc[-1])
    if tr.empty or not last > 0:
        return None
    return float(tr.mean() / last * 100)


def build_baseline(intra: pd.DataFrame, daily: pd.DataFrame) -> Baseline:
    ref = intra.index[-1].date()
    prior = daily[np.array(daily.index.date) < ref]
    if not prior.empty:
        prev_close = float(prior["Close"].iloc[-1])
        avg_vol = float(prior["Volume"].tail(RVOL_LOOKBACK_DAYS).mean())
    else:
        mins, dates = minutes_of(intra.index), np.array(intra.index.date)
        old = intra[(dates < ref) & (mins >= REG_OPEN) & (mins < REG_CLOSE)]
        prev_close = float(old["Close"].iloc[-1]) if not old.empty else float("nan")
        avg_vol = float(old.groupby(old.index.date)["Volume"].sum().mean()) if not old.empty else 0.0
    mins_all, dates_all = minutes_of(intra.index), np.array(intra.index.date)
    if len(prior) >= 3 and {"High", "Low"} <= set(prior.columns):
        atr = atr_percent(prior)
    else:                                   # build daily bars from the intraday history
        reg = intra[(dates_all < ref) & (mins_all >= REG_OPEN) & (mins_all < REG_CLOSE)]
        agg = reg.groupby(reg.index.date).agg(High=("High", "max"), Low=("Low", "min"), Close=("Close", "last"))
        atr = atr_percent(agg)
    return Baseline(ref, prev_close, avg_vol,
                    build_profile(intra, ref, REG_OPEN, REG_CLOSE),
                    build_profile(intra, ref, PRE_OPEN, REG_OPEN), atr)


def compute_rvol(profile: pd.Series, bars: pd.DataFrame, start_min: int, length: int,
                 now_et):
    if profile.empty:
        return None
    today_vol = float(bars["Volume"].sum()) if not bars.empty else 0.0
    if now_et is None:
        expected = float(profile.iloc[-1])
    else:
        off = now_et.hour * 60 + now_et.minute + now_et.second / 60 - start_min
        off = min(max(off, 0.0), float(length))
        k = int(off // 5) * 5
        frac = max((off - k) / 5, 0.2)
        prev = float(profile.get(k - 5, 0.0)) if k >= 5 else 0.0
        cur = float(profile.get(k, profile.iloc[-1]))
        expected = prev + frac * (cur - prev)
    if not np.isfinite(expected) or expected <= 0:
        return None
    return today_vol / expected


# =============================================================================
#  ANALYSIS & SCORING
# =============================================================================
@dataclass
class ScanResult:
    ticker: str
    price: float = None
    day_chg: float = None
    gap: float = None
    rvol: float = None
    vwap_diff: float = None
    rsi: float = None
    flags: list = field(default_factory=list)
    score: int = 0
    bias: str = "-"
    passed: bool = False
    fail_reasons: list = field(default_factory=list)
    error: str = None
    stale: bool = False
    volume: float = None                  # today's volume in the active session
    float_shares: float = None
    float_estimated: bool = False         # True when only shares outstanding was available
    news_title: str = ""
    news_url: str = ""
    news_source: str = ""
    news_age_h: float = None
    pillars: int = None                   # 0-5 in pillars mode
    pillar_checks: dict = field(default_factory=dict)
    alert: bool = False                   # this result should trigger an alert
    alert_key: tuple = ()
    atr_pct: float = None                 # volatility: average daily range as % of price
    asset: str = "stock"                  # "stock" or "future"
    move_atr: float = None                # futures: today's move in ATRs (signed)
    vol_expansion: float = None           # futures: 5-day ATR / 20-day ATR


def score_side(side, m):
    s = 1 if side == "LONG" else -1
    pts = 0
    rv = m["rvol"]
    if rv is not None:
        pts += 3 if rv >= 4 else 2 if rv >= 2.5 else 1 if rv >= MIN_RVOL else 0
    if (m["day_chg"] is not None and s * m["day_chg"] >= MIN_INTRADAY_CHG_PCT) or \
            (m["gap"] is not None and s * m["gap"] >= MIN_GAP_PCT):
        pts += 1
    if m["vwap_diff"] is not None:
        if s * m["vwap_diff"] > 0:
            pts += 1
        if (side == "LONG" and m["vwap_reclaim"]) or (side == "SHORT" and m["vwap_reject"]):
            pts += 1
    if m["ema_f"] is not None and m["ema_s"] is not None:
        if s * (m["ema_f"] - m["ema_s"]) > 0:
            pts += 1
            if s * (m["price"] - m["ema_f"]) > 0:
                pts += 1
    r = m["rsi"]
    if r is not None:
        if side == "LONG":
            pts += 1 if RSI_LONG_SWEET[0] <= r <= RSI_LONG_SWEET[1] else -1 if r > RSI_OVERBOUGHT else 0
        else:
            pts += 1 if RSI_SHORT_SWEET[0] <= r <= RSI_SHORT_SWEET[1] else -1 if r < RSI_OVERSOLD else 0
    if m["orb_dir"] == s:
        pts += 2 if m["orb_fresh"] else 1
    return max(1, min(10, pts))


def analyze(ticker: str, df: pd.DataFrame, bl: Baseline, now_et: datetime,
            session: str) -> ScanResult:
    mins, dates = minutes_of(df.index), np.array(df.index.date)
    ref = bl.ref_date
    is_ref = dates == ref
    reg = (mins >= REG_OPEN) & (mins < REG_CLOSE)
    pre = (mins >= PRE_OPEN) & (mins < REG_OPEN)
    ind = df[((dates < ref) & reg) | (is_ref & (mins >= PRE_OPEN) & (mins < AH_CLOSE))]
    if len(ind) < 5:
        raise NoDataError("insufficient bars")

    res = ScanResult(ticker)
    price = float(ind["Close"].iloc[-1])
    reg_today, pre_today = df[is_ref & reg], df[is_ref & pre]
    day_chg = pct(price, bl.prev_close)
    gap = pct(float(reg_today["Open"].iloc[0]), bl.prev_close) if not reg_today.empty else day_chg
    live = session in ("PRE-MARKET", "MARKET OPEN") and ref == now_et.date()
    res.stale = session in ("PRE-MARKET", "MARKET OPEN") and not live

    # --- RVOL (same time of day) ---
    if session == "PRE-MARKET" and live:
        rvol = compute_rvol(bl.pre_profile, pre_today, PRE_OPEN, PRE_LEN, now_et)
        vbars = pre_today
    else:
        rvol = compute_rvol(bl.reg_profile, reg_today, REG_OPEN, REG_LEN,
                            now_et if (session == "MARKET OPEN" and live) else None)
        vbars = reg_today

    # --- VWAP ---
    vwap_diff, reclaim, reject = None, False, False
    vw = vwap_series(vbars)
    if vw is not None and np.isfinite(vw.iloc[-1]):
        vwap_diff = pct(price, float(vw.iloc[-1]))
        if live and len(vbars) > 1:
            c, v = vbars["Close"].to_numpy(), vw.to_numpy()
            n = VWAP_CROSS_LOOKBACK_BARS
            wc, wv = c[-n - 1:-1], v[-n - 1:-1]
            if c[-1] > v[-1] and np.any(wc < wv):
                reclaim = True
            elif c[-1] < v[-1] and np.any(wc > wv):
                reject = True

    # --- EMA / RSI ---
    close = ind["Close"]
    ema_f = float(ema(close, EMA_FAST).iloc[-1]) if len(close) >= EMA_FAST else None
    ema_s = float(ema(close, EMA_SLOW).iloc[-1]) if len(close) >= EMA_SLOW else None
    r_series = rsi(close, RSI_PERIOD)
    r_val = float(r_series.iloc[-1]) if len(close) > RSI_PERIOD and np.isfinite(r_series.iloc[-1]) else None

    # --- Opening Range Breakout ---
    orb_dir, orb_fresh = 0, False
    if not reg_today.empty:
        rm = minutes_of(reg_today.index)
        orb = reg_today[rm < REG_OPEN + ORB_MINUTES]
        post = reg_today[rm >= REG_OPEN + ORB_MINUTES]
        if not orb.empty and not post.empty:
            orh, orl = float(orb["High"].max()), float(orb["Low"].min())
            c = post["Close"].to_numpy()
            for direction, flag in ((1, c > orh), (-1, c < orl)):
                if flag[-1]:
                    j = len(flag) - 1
                    while j > 0 and flag[j - 1]:
                        j -= 1
                    orb_dir = direction
                    orb_fresh = (len(flag) - j) <= ORB_FRESH_BARS and session == "MARKET OPEN" and live
                    break

    m = dict(price=price, day_chg=day_chg, gap=gap, rvol=rvol, vwap_diff=vwap_diff,
             vwap_reclaim=reclaim, vwap_reject=reject, ema_f=ema_f, ema_s=ema_s,
             rsi=r_val, orb_dir=orb_dir, orb_fresh=orb_fresh)
    long_s, short_s = score_side("LONG", m), score_side("SHORT", m)
    if long_s != short_s:
        bias = "LONG" if long_s > short_s else "SHORT"
    else:
        bias = "LONG" if (day_chg or 0) >= 0 else "SHORT"

    # --- Flags ---
    flags = []
    if orb_dir:
        arrow = "\u2191" if orb_dir > 0 else "\u2193"
        flags.append(f"ORB{arrow} NEW" if orb_fresh else f"ORB{arrow}")
    if reclaim:
        flags.append("VWAP reclaim")
    if reject:
        flags.append("VWAP reject")
    if ema_f is not None and ema_s is not None:
        flags.append("EMA bull" if ema_f > ema_s else "EMA bear")
    if r_val is not None:
        if r_val > RSI_OVERBOUGHT:
            flags.append("RSI OB")
        elif r_val < RSI_OVERSOLD:
            flags.append("RSI OS")
    if gap is not None and abs(gap) >= MIN_GAP_PCT:
        flags.append(f"Gap{'↑' if gap > 0 else '↓'}")
    if rvol is not None and rvol >= 2.5:
        flags.append("Vol spike")
    if gap is not None and rvol is not None and abs(gap) >= MIN_GAP_PCT and rvol >= 2.5:
        flags.append("Catalyst?")
    if res.stale:
        flags.append("prev session")

    # --- Filters ---
    reasons = []
    if not (MIN_PRICE <= price <= MAX_PRICE):
        reasons.append("price")
    if not np.isfinite(bl.avg_daily_volume) or bl.avg_daily_volume < MIN_AVG_DAILY_VOLUME:
        reasons.append("liquidity")
    if not (abs(gap or 0) >= MIN_GAP_PCT or abs(day_chg or 0) >= MIN_INTRADAY_CHG_PCT):
        reasons.append("move")
    if rvol is None:
        if not (session == "PRE-MARKET" and not REQUIRE_RVOL_IN_PREMARKET):
            reasons.append("rvol n/a")
    elif rvol < MIN_RVOL:
        reasons.append("rvol")

    res.price, res.day_chg, res.gap, res.rvol = price, day_chg, gap, rvol
    res.volume = float(vbars["Volume"].sum()) if not vbars.empty else 0.0
    res.vwap_diff, res.rsi, res.flags = vwap_diff, r_val, flags
    res.score, res.bias = max(long_s, short_s), bias
    res.atr_pct = bl.atr_pct
    res.passed, res.fail_reasons = not reasons, reasons
    res.alert = res.passed and res.score >= ALERT_SCORE
    res.alert_key = (ticker, bias)
    return res


# =============================================================================
#  5 PILLARS  (float + news from Yahoo, cached)
# =============================================================================
def _parse_time(v):
    """News publish time -> aware UTC datetime (handles ISO strings and epoch numbers)."""
    if v is None:
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(float(v), tz=timezone.utc)
        txt = str(v).strip().replace("Z", "+00:00")
        if txt.isdigit():
            return datetime.fromtimestamp(int(txt), tz=timezone.utc)
        dt = datetime.fromisoformat(txt)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None


def parse_news(items):
    """yfinance news (old or new format) -> list of (published_utc, title, url, source), newest first."""
    out = []
    for it in items or []:
        c = it.get("content") if isinstance(it.get("content"), dict) else it
        title = (c.get("title") or "").strip()
        when = _parse_time(c.get("pubDate") or c.get("displayTime") or c.get("providerPublishTime"))
        if not title or when is None:
            continue
        url = ""
        for k in ("canonicalUrl", "clickThroughUrl"):
            if isinstance(c.get(k), dict) and c[k].get("url"):
                url = c[k]["url"]
                break
        url = url or c.get("link") or ""
        prov = c.get("provider")
        source = (prov.get("displayName") if isinstance(prov, dict) else prov) or c.get("publisher") or ""
        out.append((when, title, url, source))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


class Fundamentals:
    """Float (cached per day, saved to disk) and latest news (cached a few minutes)."""

    def __init__(self, cache_file="fundamentals_cache.json"):
        self.cache_file = cache_file
        self.lock = threading.Lock()
        self.floats = {}          # ticker -> [date_iso, float_or_None, estimated]
        self.news = {}            # ticker -> (fetched_monotonic, parsed list)
        try:
            import json
            with open(cache_file, "r", encoding="utf-8") as fh:
                self.floats = json.load(fh).get("floats", {})
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            import json
            with self.lock:
                data = {"floats": dict(self.floats)}
            tmp = self.cache_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.replace(tmp, self.cache_file)
        except OSError:
            pass

    def float_shares(self, ticker):
        today = datetime.now(ET).date().isoformat()
        with self.lock:
            hit = self.floats.get(ticker)
        if hit and hit[0] == today:
            return hit[1], bool(hit[2])
        try:
            info = yf.Ticker(ticker).get_info() or {}
        except Exception as exc:  # noqa: BLE001
            if _is_rate_limit(exc):
                raise RateLimitError(str(exc)) from exc
            log.info("%s float lookup failed: %s", ticker, exc)
            return (hit[1], bool(hit[2])) if hit else (None, False)
        fl, est = info.get("floatShares"), False
        if not fl:
            fl, est = info.get("sharesOutstanding") or info.get("impliedSharesOutstanding"), True
        try:
            fl = float(fl) if fl else None
        except (TypeError, ValueError):
            fl = None
        with self.lock:
            self.floats[ticker] = [today, fl, est]
        self._save()
        return fl, est

    def latest_news(self, ticker):
        now = time.monotonic()
        with self.lock:
            hit = self.news.get(ticker)
        if hit and now - hit[0] < NEWS_REFRESH_MINUTES * 60:
            items = hit[1]
        else:
            try:
                items = parse_news(yf.Ticker(ticker).get_news(count=8))
            except Exception as exc:  # noqa: BLE001
                if _is_rate_limit(exc):
                    raise RateLimitError(str(exc)) from exc
                log.info("%s news lookup failed: %s", ticker, exc)
                items = hit[1] if hit else []
            with self.lock:
                self.news[ticker] = (now, items)
        return items[0] if items else None


def fmt_shares(v):
    if v is None:
        return "n/a"
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= div:
            return f"{v / div:.1f}{suf}"
    return f"{v:.0f}"


def apply_pillars(res: ScanResult, fund: Fundamentals) -> ScanResult:
    """Grade a result on the 5 Pillars and decide whether it's shown / alerted."""
    chg = res.day_chg or 0.0
    p_price = res.price is not None and PILLAR_MIN_PRICE <= res.price <= PILLAR_MAX_PRICE
    p_chg = chg >= PILLAR_MIN_CHG_PCT
    p_rvol = res.rvol is not None and res.rvol >= PILLAR_MIN_RVOL
    near = p_price and chg >= PILLAR_MIN_CHG_PCT / 2        # worth the float/news lookups
    p_news = p_float = False
    if near:
        fl, est = fund.float_shares(res.ticker)
        res.float_shares, res.float_estimated = fl, est
        p_float = fl is not None and fl <= PILLAR_MAX_FLOAT
        item = fund.latest_news(res.ticker)
        if item:
            when, title, url, source = item
            age = (datetime.now(timezone.utc) - when).total_seconds() / 3600
            res.news_title, res.news_url, res.news_source, res.news_age_h = title, url, source, max(age, 0.0)
            p_news = age <= PILLAR_NEWS_HOURS
    res.pillar_checks = {"price": p_price, "change": p_chg, "rvol": p_rvol, "news": p_news, "float": p_float}
    res.pillars = sum(res.pillar_checks.values())

    extra = []
    if p_news:
        age = res.news_age_h
        when = f"{age * 60:.0f}m" if age < 1 else f"{age:.0f}h"
        extra.append(f"NEWS {when}: {res.news_title[:70]}")
    if res.float_shares is not None:
        tag = "Ultra-low float" if res.float_shares <= PILLAR_IDEAL_FLOAT else "Float"
        extra.append(f"{tag} {fmt_shares(res.float_shares)}{'*' if res.float_estimated else ''}")
    res.flags = extra + res.flags

    res.passed = near
    res.fail_reasons = [k for k, ok in res.pillar_checks.items() if not ok]
    res.alert = res.pillars >= PILLAR_ALERT_MIN
    res.alert_key = (res.ticker, "5P")
    return res


# =============================================================================
#  ENTIRE-MARKET DISCOVERY  (Yahoo screener: whole US market in a few requests)
# =============================================================================
@dataclass
class MarketCandidate:
    ticker: str
    name: str
    price: float
    chg: float
    volume: float
    avg_volume: float
    activity: float


def _num(q, key):
    v = q.get(key)
    if isinstance(v, dict):                       # some responses wrap numbers as {"raw": x}
        v = v.get("raw")
    try:
        v = float(v)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _screen_pages(query, sort_field, max_rows, sort_asc=False, partial_ok=False):
    """Page through screener results. partial_ok: if a later page fails, keep what we have."""
    quotes, total = [], 0
    for offset in range(0, max(max_rows, 1), 250):
        try:
            res = yf.screen(query, offset=offset, size=min(250, max_rows - offset),
                            sortField=sort_field, sortAsc=sort_asc)
        except Exception as exc:  # noqa: BLE001
            if partial_ok and quotes:
                log.warning("screener page at offset %d failed (%s); using %d rows", offset, exc, len(quotes))
                break
            if _is_rate_limit(exc):
                raise RateLimitError(str(exc)) from exc
            raise
        page = res.get("quotes") or []
        quotes.extend(page)
        total = int(res.get("total") or len(quotes))
        if len(page) < 250 or offset + 250 >= total:
            break
    return quotes, total


def _base_filters():
    if STRATEGY == "pillars":
        # small caps: wider price band so stocks crossing $2 / $20 aren't missed; no avg-volume
        # floor (low-float runners usually trade little until their news day)
        return [yf.EquityQuery("eq", ["region", "us"]),
                yf.EquityQuery("is-in", ["exchange"] + list(MARKET_EXCHANGES)),
                yf.EquityQuery("btwn", ["intradayprice", PILLAR_MIN_PRICE * 0.75, PILLAR_MAX_PRICE * 1.25]),
                yf.EquityQuery("lt", ["totalsharesoutstanding", PILLAR_MAX_SHARES_OUT])]
    return [yf.EquityQuery("eq", ["region", "us"]),
            yf.EquityQuery("is-in", ["exchange"] + list(MARKET_EXCHANGES)),
            yf.EquityQuery("btwn", ["intradayprice", MIN_PRICE, MAX_PRICE]),
            yf.EquityQuery("gte", ["avgdailyvol3m", MIN_AVG_DAILY_VOLUME])]


def _rank(cands, top_n):
    """Biggest movers weighted by unusual and absolute (dollar) volume."""
    for c in cands:
        rv = (c.volume / c.avg_volume) if c.avg_volume else 1.0
        dollar = max(c.price * c.volume, 10.0)
        c.activity = abs(c.chg) * np.sqrt(max(rv, 0.05)) * np.log10(dollar)
    by_dollar = sorted(cands, key=lambda c: -(c.price * c.volume))[:max(5, top_n // 8)]
    picked = {c.ticker: c for c in by_dollar}
    for c in sorted(cands, key=lambda c: -c.activity):
        if len(picked) >= top_n:
            break
        picked.setdefault(c.ticker, c)
    return sorted(picked.values(), key=lambda c: -c.activity)


def _to_candidate(q, chg_key="regularMarketChangePercent"):
    sym = q.get("symbol")
    price = _num(q, "regularMarketPrice")
    if not sym or price is None or "^" in sym:
        return None
    chg = _num(q, chg_key)
    return MarketCandidate(sym, q.get("shortName") or q.get("longName") or sym, price,
                           chg if chg is not None else 0.0,
                           _num(q, "regularMarketVolume") or 0.0,
                           _num(q, "averageDailyVolume3Month") or 0.0, 0.0)


_PREMARKET_CACHE = {"key": None, "time": 0.0, "quotes": [], "total": 0}


def _premarket_universe(base, sort_field):
    """Every stock matching the base filters (up to MARKET_PREMARKET_UNIVERSE), re-pulled at
    most every PREMARKET_LIST_REFRESH_SECONDS. Each pull returns fresh pre-market quotes."""
    key = (STRATEGY, sort_field, json_key(base), MARKET_PREMARKET_UNIVERSE)
    c = _PREMARKET_CACHE
    if c["key"] == key and time.monotonic() - c["time"] < PREMARKET_LIST_REFRESH_SECONDS:
        return c["quotes"], c["total"]
    try:
        quotes, total = _screen_pages(yf.EquityQuery("and", base), sort_field,
                                      MARKET_PREMARKET_UNIVERSE, partial_ok=True)
    except RateLimitError:
        if c["key"] == key and c["quotes"]:
            log.warning("rate limited; reusing pre-market list from %.0fs ago", time.monotonic() - c["time"])
            return c["quotes"], c["total"]
        raise
    c.update(key=key, time=time.monotonic(), quotes=quotes, total=total)
    return quotes, total


def json_key(queries):
    import json
    return json.dumps([q.to_dict() for q in queries], sort_keys=True, default=str)


def discover_market(session: str, top_n: int = None):
    """Return (candidates, info) for the whole US market, best movers first."""
    top_n = top_n or MARKET_TOP_N
    base = _base_filters()
    pillars = STRATEGY == "pillars"
    lo_price, hi_price = ((PILLAR_MIN_PRICE * 0.75, PILLAR_MAX_PRICE * 1.25) if pillars
                          else (MIN_PRICE, MAX_PRICE))
    min_move = PILLAR_MIN_CHG_PCT / 2 if pillars else MIN_INTRADAY_CHG_PCT

    def moving_enough(chg):
        return chg >= min_move if pillars else abs(chg) >= min_move    # pillars: gainers only

    if session == "PRE-MARKET":
        # Yahoo can't filter on pre-market change, so pull the most liquid stocks and
        # rank them by their pre-market move from the returned quotes.
        quotes, total = _premarket_universe(base, "dayvolume" if pillars else "avgdailyvol3m")
        cands = []
        for q in quotes:
            c = _to_candidate(q)
            if c is None:
                continue
            pm, pm_price = _num(q, "preMarketChangePercent"), _num(q, "preMarketPrice")
            if pm is None and pm_price and c.price:
                pm = (pm_price - c.price) / c.price * 100
            if pm is None:
                continue
            c.chg, c.price = pm, pm_price or c.price
            c.volume = _num(q, "preMarketVolume") or 0.0
            cands.append(c)
        movers = [c for c in cands if (moving_enough(c.chg) if pillars else abs(c.chg) >= MIN_GAP_PCT / 2)]
        if movers:
            for c in movers:                        # pre-market volume is rarely reported
                c.activity = abs(c.chg) * np.log10(max(c.avg_volume * c.price, 10.0))
            ranked = sorted(movers, key=lambda c: -c.activity)[:top_n]
            return ranked, {"source": "Yahoo screener (pre-market)", "checked": len(quotes),
                            "found": len(movers), "total": total,
                            "coverage": f"checked {len(quotes):,} of {total:,} stocks"}
        coverage = f"checked {len(quotes):,} of {total:,} stocks"
        if cands:                                   # quotes are there, nothing is gapping yet
            return [], {"source": "Yahoo screener (pre-market)", "checked": len(quotes), "found": 0,
                        "total": total, "coverage": coverage}
        liquid = [c for c in (_to_candidate(q) for q in quotes) if c][:top_n]
        return liquid, {"source": "Yahoo screener (most liquid; no pre-market quotes yet)",
                        "checked": len(quotes), "found": len(liquid), "total": total,
                        "coverage": coverage}

    try:
        if pillars:
            q = yf.EquityQuery("and", base + [
                yf.EquityQuery("gt", ["dayvolume", PILLAR_MIN_DAY_VOLUME]),
                yf.EquityQuery("gt", ["percentchange", min_move])])
            quotes, total = _screen_pages(q, "percentchange", 500)
            quotes += _screen_pages(q, "dayvolume", 250)[0]
            source = "Yahoo screener (US small-cap gainers)"
        else:
            moving = yf.EquityQuery("or", [
                yf.EquityQuery("gt", ["percentchange", MIN_INTRADAY_CHG_PCT]),
                yf.EquityQuery("lt", ["percentchange", -MIN_INTRADAY_CHG_PCT])])
            q = yf.EquityQuery("and", base + [
                yf.EquityQuery("gt", ["dayvolume", MARKET_MIN_DAY_VOLUME]), moving])
            quotes, total = _screen_pages(q, "dayvolume", 500)
            quotes += _screen_pages(q, "percentchange", 250)[0]
            quotes += _screen_pages(q, "percentchange", 250, sort_asc=True)[0]
            source = "Yahoo screener (entire US market)"
    except RateLimitError:
        raise
    except Exception as exc:  # noqa: BLE001  -> fall back to Yahoo's predefined lists
        log.warning("custom screener failed (%s); using predefined screens", exc)
        quotes, total = [], 0
        names = (("small_cap_gainers", "day_gainers", "aggressive_small_caps") if pillars
                 else ("most_actives", "day_gainers", "day_losers", "small_cap_gainers"))
        for name in names:
            try:
                quotes += (yf.screen(name, count=250).get("quotes") or [])
            except Exception as exc2:  # noqa: BLE001
                log.warning("predefined screen %s failed: %s", name, exc2)
        if not quotes:
            raise
        source = "Yahoo predefined movers lists"

    uniq = {}
    for q in quotes:
        c = _to_candidate(q)
        if c and lo_price <= c.price <= hi_price and moving_enough(c.chg):
            uniq[c.ticker] = c
    ranked = _rank(list(uniq.values()), top_n)
    return ranked, {"source": source, "checked": len(quotes), "found": len(uniq),
                    "total": total or len(uniq)}


# =============================================================================
#  SCANNER ENGINE
# =============================================================================
class Scanner:
    def __init__(self, provider: DataProvider, tickers: list, fundamentals: "Fundamentals" = None):
        self.provider = provider
        self.tickers = tickers
        self.fundamentals = fundamentals or Fundamentals()
        self.baselines = {}
        self.empty_counts = {}
        self.dropped = set()
        self.lock = threading.Lock()

    def _load(self, t):
        df = with_retry(self.provider.intraday, t, BASELINE_CALENDAR_DAYS)
        daily = with_retry(self.provider.daily, t, DAILY_CALENDAR_DAYS)
        bl = build_baseline(df, daily)
        with self.lock:
            self.baselines[t] = bl
        return df, bl

    def _scan_one(self, t, now_et, session) -> ScanResult:
        try:
            with self.lock:
                bl = self.baselines.get(t)
            if bl is None:
                df, bl = self._load(t)
            else:
                df = with_retry(self.provider.intraday, t, SCAN_CALENDAR_DAYS)
                if df.index[-1].date() != bl.ref_date:      # new trading day -> rebuild
                    df, bl = self._load(t)
            res = analyze(t, df, bl, now_et, session)
            if STRATEGY == "pillars":
                res = apply_pillars(res, self.fundamentals)
            with self.lock:
                self.empty_counts[t] = 0
            return res
        except RateLimitError as exc:
            log.warning("%s rate limited: %s", t, exc)
            return ScanResult(t, error="rate-limit")
        except NoDataError as exc:
            with self.lock:
                self.empty_counts[t] = self.empty_counts.get(t, 0) + 1
                if self.empty_counts[t] >= DROP_AFTER_EMPTY_SCANS:
                    self.dropped.add(t)
            log.info("%s no data: %s", t, exc)
            return ScanResult(t, error="no data")
        except Exception as exc:  # noqa: BLE001
            log.exception("%s failed: %s", t, exc)
            return ScanResult(t, error=type(exc).__name__)

    def scan(self):
        now_et = datetime.now(ET)
        session = market_session(now_et)
        todo = [t for t in self.tickers if t not in self.dropped]
        with self.lock:
            counts_before, dropped_before = dict(self.empty_counts), set(self.dropped)
        results, t0 = {}, time.monotonic()
        pool = ThreadPoolExecutor(max_workers=self.provider.max_workers)
        futs = {pool.submit(self._scan_one, t, now_et, session): t for t in todo}
        try:
            for f in as_completed(futs, timeout=SCAN_TIMEOUT):
                results[futs[f]] = f.result()
        except FuturesTimeout:
            for f, t in futs.items():
                if t not in results:
                    results[t] = ScanResult(t, error="timeout")
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        out = list(results.values())
        errors = [r for r in out if r.error]
        if todo and len(errors) == len(out):
            # Nothing came back at all: a network/provider outage, not dead tickers.
            with self.lock:
                self.empty_counts, self.dropped = counts_before, dropped_before
        stats = dict(session=session, scanned=len(todo), ok=len(out) - len(errors),
                     errors=len(errors), passed=sum(r.passed for r in out),
                     rate_limited=sum(r.error == "rate-limit" for r in out),
                     duration=time.monotonic() - t0, when=now_et, dropped=len(self.dropped))
        return out, stats


# =============================================================================
#  DASHBOARD
# =============================================================================
SESSION_STYLE = {"PRE-MARKET": "bold black on yellow", "MARKET OPEN": "bold black on green",
                 "AFTER-HOURS": "bold white on magenta", "CLOSED": "bold white on red"}


def _pct_text(v, digits=2):
    if v is None:
        return Text("n/a", style="dim")
    return Text(f"{v:+.{digits}f}%", style="green" if v > 0 else "red" if v < 0 else "white")


def _score_style(s):
    return "bold bright_green" if s >= ALERT_SCORE else "yellow" if s >= 6 else "white" if s >= 4 else "dim"


@dataclass
class ViewState:
    results: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    new_alerts: set = field(default_factory=set)
    alert_log: deque = field(default_factory=lambda: deque(maxlen=6))
    status: str = "Starting..."
    provider: str = ""
    interval: int = REFRESH_SECONDS
    warnings: list = field(default_factory=list)


def build_view(st: ViewState):
    now = datetime.now(ET)
    session = market_session(now)
    head = Table.grid(expand=True)
    head.add_column()
    head.add_column(justify="right")
    head.add_row(
        Text.assemble(("  DAY-TRADE SCANNER  ", "bold cyan"), (f" {session} ", SESSION_STYLE[session]),
                      (f"   {now:%a %b %d %H:%M:%S} ET", "white")),
        Text(st.status, style="bold yellow"))
    s = st.stats
    if s:
        head.add_row(
            Text(f"  Provider: {st.provider}  |  Scanned {s['scanned']}  |  OK {s['ok']}  |  "
                 f"Passed filters {s['passed']}  |  Errors {s['errors']}  |  "
                 f"Scan time {s['duration']:.1f}s  |  Last scan {s['when']:%H:%M:%S}", style="dim"),
            Text(f"Refresh every {st.interval}s", style="dim"))

    table = Table(box=box.SIMPLE_HEAVY, expand=True, header_style="bold white on grey23",
                  row_styles=["", "on grey11"])
    for name, just in (("Rank", "right"), ("Ticker", "left"), ("Price", "right"), ("% Chg", "right"),
                       ("Gap %", "right"), ("RVOL", "right"), ("VWAP Diff", "right"),
                       ("RSI", "right"), ("Setup / Catalyst Flag", "left"), ("Score", "center"),
                       ("Bias", "center")):
        table.add_column(name, justify=just, no_wrap=(name != "Setup / Catalyst Flag"))

    good = [r for r in st.results if not r.error]
    passed = sorted([r for r in good if r.passed], key=lambda r: (-r.score, -(r.rvol or 0)))
    rows = passed + (sorted([r for r in good if not r.passed], key=lambda r: -r.score)
                     if SHOW_ALL_TICKERS else [])
    for i, r in enumerate(rows[:MAX_ROWS], 1):
        is_new = r.alert_key in st.new_alerts
        row_style = None
        if is_new:
            row_style = "bold black on bright_green" if r.bias == "LONG" else "bold white on red"
        elif not r.passed:
            row_style = "dim"
        rv = Text("n/a", style="dim") if r.rvol is None else \
            Text(f"{r.rvol:.2f}x", style="bold yellow" if r.rvol >= 2.5 else "white")
        rs = Text("n/a", style="dim") if r.rsi is None else Text(
            f"{r.rsi:.0f}", style="red" if r.rsi > RSI_OVERBOUGHT else "green" if r.rsi < RSI_OVERSOLD else "white")
        flags = ", ".join(r.flags) if r.passed else ", ".join(r.flags + [f"fails: {'/'.join(r.fail_reasons)}"])
        bias = Text(r.bias, style="bold green" if r.bias == "LONG" else "bold red")
        table.add_row(str(i), Text(r.ticker + (" *" if is_new else ""), style="bold"),
                      f"{r.price:,.2f}", _pct_text(r.day_chg), _pct_text(r.gap), rv,
                      _pct_text(r.vwap_diff), rs, flags, Text(str(r.score), style=_score_style(r.score)),
                      bias, style=row_style)
    if not rows:
        table.add_row("", "", "", "", "", "", "", "", Text(
            "No tickers pass the filters right now." if st.stats else "Waiting for first scan...",
            style="dim italic"), "", "")

    foot = []
    if st.alert_log:
        foot.append(Text("Recent alerts: " + "   ".join(st.alert_log), style="bold bright_green"))
    for w in st.warnings:
        foot.append(Text(w, style="bold red"))
    foot.append(Text(f"* = new score >= {ALERT_SCORE} setup this scan.  Filters: ${MIN_PRICE:g}-${MAX_PRICE:g}, "
                     f"RVOL >= {MIN_RVOL}x, gap >= {MIN_GAP_PCT}% or move >= {MIN_INTRADAY_CHG_PCT}%, "
                     f"avg vol >= {MIN_AVG_DAILY_VOLUME:,}.  Errors logged to {LOG_FILE}.  Ctrl+C to quit.",
                     style="dim"))
    return Group(Panel(head, border_style="cyan", padding=(0, 0)), table, *foot)


# =============================================================================
#  MAIN
# =============================================================================
def load_watchlist(path: str) -> list:
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0]
            for tok in line.replace(",", " ").split():
                tok = tok.strip().upper()
                if tok and tok not in out:
                    out.append(tok)
    return out


def main():
    ap = argparse.ArgumentParser(description="Real-time US day-trading setup scanner")
    ap.add_argument("--watchlist", help="path to .txt file of tickers (one per line or comma separated)")
    ap.add_argument("--merge", action="store_true", help="merge --watchlist with the built-in list")
    ap.add_argument("--interval", type=int, default=REFRESH_SECONDS, help="refresh seconds")
    ap.add_argument("--provider", default=DATA_PROVIDER, choices=["yfinance", "alpaca", "polygon"])
    ap.add_argument("--once", action="store_true", help="run a single scan and exit")
    ap.add_argument("--pillars", action="store_true",
                    help="use Ross Cameron's 5 Pillars (price $2-20, up 10%%+, RVOL 5x+, news, low float)")
    ap.add_argument("--market", action="store_true",
                    help="scan the entire US market (top movers); --watchlist adds your tickers")
    args = ap.parse_args()

    global STRATEGY
    if args.pillars:
        STRATEGY = "pillars"
    tickers = [] if args.market else list(DEFAULT_WATCHLIST)
    if args.watchlist:
        try:
            custom = load_watchlist(args.watchlist)
        except OSError as exc:
            sys.exit(f"Could not read watchlist: {exc}")
        tickers = list(dict.fromkeys(tickers + custom)) if (args.merge or args.market) else custom
    if not tickers and not args.market:
        sys.exit("Watchlist is empty.")

    console = Console()
    provider = make_provider(args.provider)
    scanner = Scanner(provider, tickers)
    st = ViewState(provider=provider.name, interval=max(5, args.interval))
    prev_alerts = set()
    backoff = 1

    base_tickers = list(tickers)

    def run_scan():
        nonlocal prev_alerts, backoff
        market_note = None
        if args.market:
            try:
                cands, info = discover_market(market_session(datetime.now(ET)))
                scanner.tickers = list(dict.fromkeys([c.ticker for c in cands] + base_tickers))
                market_note = (f"Entire market via {info['source']}: {info['found']} movers found, "
                               f"top {len(cands)} analyzed.")
            except Exception as exc:  # noqa: BLE001
                log.exception("market discovery failed: %s", exc)
                scanner.tickers = base_tickers or list(DEFAULT_WATCHLIST)
                market_note = f"Market screener unavailable ({type(exc).__name__}); scanning watchlist."
        results, stats = scanner.scan()
        current = {r.alert_key for r in results if not r.error and r.alert}
        new = current - prev_alerts
        prev_alerts = current
        st.results, st.stats, st.new_alerts = results, stats, new
        for tk, tag in sorted(new):
            st.alert_log.appendleft(f"{stats['when']:%H:%M} {tk} {'5/5 pillars' if tag == '5P' else tag}")
        st.warnings = [market_note] if market_note else []
        if stats["rate_limited"] and stats["rate_limited"] >= max(3, stats["scanned"] // 4):
            backoff = min(backoff * 2, 8)
            st.warnings.append(f"Rate limited by {provider.name}: slowing refresh x{backoff}.")
        else:
            backoff = 1
        if stats["dropped"]:
            st.warnings.append(f"Skipping {stats['dropped']} ticker(s) that returned no data: "
                               + ", ".join(sorted(scanner.dropped)))
        return bool(new)

    if args.once:
        with console.status("Scanning the market..." if args.market else f"Scanning {len(tickers)} tickers..."):
            run_scan()
        st.status = "Single scan complete"
        console.print(build_view(st))
        return

    try:
        with Live(build_view(st), console=console, refresh_per_second=4, screen=False) as live:
            while True:
                st.status = f"Scanning {len(scanner.tickers) - len(scanner.dropped)} tickers..."
                live.update(build_view(st))
                try:
                    if run_scan():
                        console.bell()
                except Exception as exc:  # noqa: BLE001  (never let the loop die)
                    log.exception("scan loop error: %s", exc)
                    st.warnings = [f"Scan failed ({type(exc).__name__}); retrying next cycle."]
                deadline = time.monotonic() + st.interval * backoff
                while (remaining := deadline - time.monotonic()) > 0:
                    st.status = f"Next refresh in {int(remaining) + 1}s"
                    live.update(build_view(st))
                    time.sleep(min(1.0, remaining))
    except KeyboardInterrupt:
        console.print("\n[bold cyan]Scanner stopped.[/]")


if __name__ == "__main__":
    main()

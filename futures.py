# =============================================================================
#  futures.py  -  5 Pillars, adapted for futures
# -----------------------------------------------------------------------------
#  Ross Cameron's 5 Pillars are written for small-cap stocks. Futures have no
#  float and no $2-$20 price band, so each pillar is translated:
#    1. Liquid          average daily volume >= FUT_MIN_AVG_VOLUME contracts
#    2. Big move        today's move >= FUT_MIN_MOVE_ATR x its 14-day ATR (up or down)
#    3. Relative volume >= FUT_MIN_RVOL x normal for this time of the session
#    4. News catalyst   a headline on the contract within FUT_NEWS_HOURS
#    5. Vol expanding   5-day ATR >= FUT_EXPANSION x 20-day ATR
#  Sessions follow CME Globex: 6:00 PM ET (previous day) to 5:00 PM ET.
#  Data: Yahoo Finance continuous front-month contracts (e.g. CL=F).
# =============================================================================

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import stock_scanner as eng

FUTURES = [
    # symbol, name, group
    ("ES=F", "E-mini S&P 500", "Index"), ("NQ=F", "E-mini Nasdaq-100", "Index"),
    ("YM=F", "E-mini Dow", "Index"), ("RTY=F", "E-mini Russell 2000", "Index"),
    ("CL=F", "Crude Oil (WTI)", "Energy"), ("BZ=F", "Brent Crude", "Energy"),
    ("NG=F", "Natural Gas", "Energy"), ("RB=F", "RBOB Gasoline", "Energy"),
    ("HO=F", "Heating Oil", "Energy"),
    ("GC=F", "Gold", "Metals"), ("SI=F", "Silver", "Metals"), ("HG=F", "Copper", "Metals"),
    ("PL=F", "Platinum", "Metals"), ("PA=F", "Palladium", "Metals"),
    ("ZC=F", "Corn", "Grains"), ("ZS=F", "Soybeans", "Grains"), ("ZW=F", "Chicago Wheat", "Grains"),
    ("KE=F", "KC Wheat", "Grains"), ("ZM=F", "Soybean Meal", "Grains"), ("ZL=F", "Soybean Oil", "Grains"),
    ("KC=F", "Coffee", "Softs"), ("SB=F", "Sugar", "Softs"), ("CC=F", "Cocoa", "Softs"),
    ("CT=F", "Cotton", "Softs"),
    ("LE=F", "Live Cattle", "Livestock"), ("HE=F", "Lean Hogs", "Livestock"), ("GF=F", "Feeder Cattle", "Livestock"),
    ("ZN=F", "10-Year T-Note", "Rates"), ("ZB=F", "30-Year T-Bond", "Rates"), ("ZF=F", "5-Year T-Note", "Rates"),
    ("ZT=F", "2-Year T-Note", "Rates"),
    ("6E=F", "Euro FX", "FX"), ("6J=F", "Japanese Yen", "FX"), ("6B=F", "British Pound", "FX"),
    ("6A=F", "Australian Dollar", "FX"), ("6C=F", "Canadian Dollar", "FX"), ("DX=F", "US Dollar Index", "FX"),
    ("BTC=F", "Bitcoin (CME)", "Crypto"), ("ETH=F", "Ether (CME)", "Crypto"),
]
FUTURES_NAMES = {s: n for s, n, _ in FUTURES}
FUTURES_GROUPS = {s: g for s, _, g in FUTURES}

FUT_SYMBOLS = [s for s, _, _ in FUTURES]
FUT_MIN_AVG_VOLUME = 20_000          # pillar 1: contracts per day
FUT_MIN_MOVE_ATR = 1.0               # pillar 2: today's move in ATRs
FUT_MIN_RVOL = 2.0                   # pillar 3
FUT_NEWS_HOURS = 12                  # pillar 4
FUT_EXPANSION = 1.2                  # pillar 5: ATR(5) / ATR(20)
FUT_ALERT_MIN = 5
FUT_MAX_WORKERS = 8
FUT_HISTORY_DAYS = 40
FUT_SCAN_DAYS = 7
LIVE_MAX_AGE_MIN = 20                # data older than this = not live (no alerts)

SESSION_LEN = 23 * 60                # 6:00 PM -> 5:00 PM ET
RTH_OPEN, RTH_CLOSE = 9 * 60 + 30, 16 * 60

PILLAR_NAMES = [("liquidity", "Liquid: 20K+ contracts a day"), ("move", "Big move: 1+ ATR today"),
                ("rvol", "Relative volume 2x+"), ("news", "News catalyst"),
                ("expansion", "Volatility expanding (5-day vs 20-day range)")]


def pillar_names():
    return [("liquidity", f"Liquid: {eng.fmt_shares(FUT_MIN_AVG_VOLUME)}+ contracts a day"),
            ("move", f"Big move: {FUT_MIN_MOVE_ATR:g}+ ATR today"),
            ("rvol", f"Relative volume {FUT_MIN_RVOL:g}x+"), ("news", "News catalyst"),
            ("expansion", f"Volatility expanding ({FUT_EXPANSION:g}x 5-day vs 20-day range)")]


def globex_status(now_et: datetime) -> str:
    """CME Globex hours (approximate; holiday schedules aren't modelled)."""
    wd, m = now_et.weekday(), now_et.hour * 60 + now_et.minute
    if now_et.date() in eng.NYSE_HOLIDAYS and m < 18 * 60:
        return "GLOBEX CLOSED"
    if wd == 5 or (wd == 6 and m < 18 * 60) or (wd == 4 and m >= 17 * 60):
        return "GLOBEX CLOSED"
    if 17 * 60 <= m < 18 * 60:
        return "DAILY BREAK"
    return "GLOBEX OPEN"


def session_dates(idx: pd.DatetimeIndex) -> np.ndarray:
    """Trading-session date of each bar (a bar at 6 PM or later belongs to the next day)."""
    return np.array((idx + pd.Timedelta(hours=6)).date)


def session_offsets(idx: pd.DatetimeIndex) -> np.ndarray:
    """Minutes since the 6 PM session open."""
    return ((idx.hour * 60 + idx.minute).to_numpy() - 18 * 60) % 1440


def fmt_price(p) -> str:
    if p is None or not np.isfinite(p):
        return "n/a"
    if abs(p) < 0.1:
        return f"{p:,.6f}"
    if abs(p) < 10:
        return f"{p:,.4f}"
    return f"{p:,.2f}"


@dataclass
class FutBaseline:
    session: object
    prev_close: float
    avg_volume: float
    atr: float                     # 14-day ATR in price points
    atr_pct: float
    expansion: float               # ATR(5) / ATR(20)
    profile: pd.Series             # session offset -> average cumulative volume


def session_bars(df: pd.DataFrame) -> pd.DataFrame:
    sd = session_dates(df.index)
    g = df.groupby(sd)
    return pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
                         "Close": g["Close"].last(), "Volume": g["Volume"].sum()})


def build_baseline(df: pd.DataFrame) -> FutBaseline:
    sd = session_dates(df.index)
    cur = sd[-1]
    prior = df[sd < cur]
    if prior.empty:
        raise eng.NoDataError("no previous session")
    daily = session_bars(prior)
    daily = daily[daily["Volume"] > 0]
    prev_close = float(prior["Close"].iloc[-1])
    prev = daily["Close"].shift(1)
    tr = pd.concat([daily["High"] - daily["Low"], (daily["High"] - prev).abs(), (daily["Low"] - prev).abs()],
                   axis=1).max(axis=1).iloc[1:]
    atr14 = float(tr.tail(14).mean()) if len(tr) else float("nan")
    atr5, atr20 = float(tr.tail(5).mean()) if len(tr) else np.nan, float(tr.tail(20).mean()) if len(tr) else np.nan
    expansion = atr5 / atr20 if atr20 and np.isfinite(atr20) and atr20 > 0 else None
    # time-of-session volume profile over the last 20 sessions
    keep = sorted(set(sd[sd < cur]))[-20:]
    p = prior[pd.Index(session_dates(prior.index)).isin(keep)]
    tmp = pd.DataFrame({"s": session_dates(p.index), "off": session_offsets(p.index) // 5 * 5,
                        "v": p["Volume"].to_numpy()})
    piv = tmp.pivot_table(index="off", columns="s", values="v", aggfunc="sum")
    profile = piv.reindex(range(0, SESSION_LEN, 5)).fillna(0).cumsum().mean(axis=1)
    return FutBaseline(cur, prev_close, float(daily["Volume"].tail(20).mean()) if len(daily) else 0.0,
                       atr14, atr14 / prev_close * 100 if prev_close else None, expansion, profile)


def _rvol(bl: FutBaseline, sess: pd.DataFrame, now_et, live: bool):
    if bl.profile.empty or sess.empty:
        return None
    vol = float(sess["Volume"].sum())
    if live:
        off = ((now_et.hour * 60 + now_et.minute + now_et.second / 60) - 18 * 60) % 1440
    else:
        off = float(session_offsets(sess.index)[-1]) + 5
    off = min(max(off, 0.0), float(SESSION_LEN))
    k = int(off // 5) * 5
    frac = max((off - k) / 5, 0.2)
    prev = float(bl.profile.get(k - 5, 0.0)) if k >= 5 else 0.0
    cur = float(bl.profile.get(k, bl.profile.iloc[-1]))
    expected = prev + frac * (cur - prev)
    return vol / expected if expected > 0 else None


def analyze(sym: str, df: pd.DataFrame, bl: FutBaseline, now_et: datetime, fund) -> eng.ScanResult:
    sd = session_dates(df.index)
    sess = df[sd == bl.session]
    if sess.empty:
        raise eng.NoDataError("no bars this session")
    res = eng.ScanResult(sym)
    res.asset = "future"
    price = float(sess["Close"].iloc[-1])
    age_min = (now_et - df.index[-1].to_pydatetime()).total_seconds() / 60
    live = globex_status(now_et) == "GLOBEX OPEN" and age_min <= LIVE_MAX_AGE_MIN
    res.stale = not live
    res.price, res.day_chg = price, eng.pct(price, bl.prev_close)
    res.gap = eng.pct(float(sess["Open"].iloc[0]), bl.prev_close)
    res.volume = float(sess["Volume"].sum())
    res.atr_pct = bl.atr_pct
    res.vol_expansion = bl.expansion
    move = (price - bl.prev_close) / bl.atr if bl.atr and np.isfinite(bl.atr) and bl.atr > 0 else None
    res.move_atr = move
    res.rvol = _rvol(bl, sess, now_et, live)

    # VWAP for the session, reclaim/reject over the last few bars
    vw = eng.vwap_series(sess)
    reclaim = reject = False
    if vw is not None and np.isfinite(vw.iloc[-1]):
        res.vwap_diff = eng.pct(price, float(vw.iloc[-1]))
        if live and len(sess) > 1:
            c, v = sess["Close"].to_numpy(), vw.to_numpy()
            n = eng.VWAP_CROSS_LOOKBACK_BARS
            if c[-1] > v[-1] and np.any(c[-n - 1:-1] < v[-n - 1:-1]):
                reclaim = True
            elif c[-1] < v[-1] and np.any(c[-n - 1:-1] > v[-n - 1:-1]):
                reject = True
    close = df["Close"]
    ema_f = float(eng.ema(close, eng.EMA_FAST).iloc[-1])
    ema_s = float(eng.ema(close, eng.EMA_SLOW).iloc[-1])
    r_series = eng.rsi(close, eng.RSI_PERIOD)
    res.rsi = float(r_series.iloc[-1]) if np.isfinite(r_series.iloc[-1]) else None

    # opening range at the 9:30 ET cash open inside this session
    orb_dir, orb_fresh = 0, False
    mins = (sess.index.hour * 60 + sess.index.minute).to_numpy()
    on_day = np.array(sess.index.date) == bl.session
    orb = sess[on_day & (mins >= RTH_OPEN) & (mins < RTH_OPEN + eng.ORB_MINUTES)]
    post = sess[on_day & (mins >= RTH_OPEN + eng.ORB_MINUTES)]
    if not orb.empty and not post.empty:
        orh, orl = float(orb["High"].max()), float(orb["Low"].min())
        c = post["Close"].to_numpy()
        for direction, flag in ((1, c > orh), (-1, c < orl)):
            if flag[-1]:
                j = len(flag) - 1
                while j > 0 and flag[j - 1]:
                    j -= 1
                orb_dir, orb_fresh = direction, (len(flag) - j) <= eng.ORB_FRESH_BARS and live
                break

    # setup score: the stock engine's scorer, with "big move" measured in ATRs
    equiv = None if move is None else move * eng.MIN_INTRADAY_CHG_PCT / max(FUT_MIN_MOVE_ATR, 1e-9)
    m = dict(price=price, day_chg=equiv, gap=None, rvol=res.rvol, vwap_diff=res.vwap_diff,
             vwap_reclaim=reclaim, vwap_reject=reject, ema_f=ema_f, ema_s=ema_s, rsi=res.rsi,
             orb_dir=orb_dir, orb_fresh=orb_fresh)
    long_s, short_s = eng.score_side("LONG", m), eng.score_side("SHORT", m)
    res.bias = "LONG" if (move or 0) > 0 else "SHORT" if (move or 0) < 0 else ("LONG" if long_s >= short_s else "SHORT")
    res.score = long_s if res.bias == "LONG" else short_s

    # the five pillars
    p_liq = bl.avg_volume >= FUT_MIN_AVG_VOLUME
    p_move = move is not None and abs(move) >= FUT_MIN_MOVE_ATR
    p_rvol = res.rvol is not None and res.rvol >= FUT_MIN_RVOL
    p_exp = bl.expansion is not None and bl.expansion >= FUT_EXPANSION
    p_news = False
    if fund is not None and p_liq:
        item = fund.latest_news(sym)
        if item:
            when, title, url, source = item
            age = (datetime.now(timezone.utc) - when).total_seconds() / 3600
            res.news_title, res.news_url, res.news_source, res.news_age_h = title, url, source, max(age, 0.0)
            p_news = age <= FUT_NEWS_HOURS
    res.pillar_checks = {"liquidity": p_liq, "move": p_move, "rvol": p_rvol, "news": p_news, "expansion": p_exp}
    res.pillars = sum(res.pillar_checks.values())

    flags = []
    if p_news:
        a = res.news_age_h
        flags.append(f"NEWS {a * 60:.0f}m: {res.news_title[:70]}" if a < 1 else f"NEWS {a:.0f}h: {res.news_title[:70]}")
    if move is not None:
        flags.append(f"Move {move:+.1f} ATR")
    if bl.expansion is not None:
        flags.append(f"Range {bl.expansion:.2f}x")
    if orb_dir:
        arrow = "\u2191" if orb_dir > 0 else "\u2193"
        flags.append(f"ORB{arrow} NEW" if orb_fresh else f"ORB{arrow}")
    if reclaim:
        flags.append("VWAP reclaim")
    if reject:
        flags.append("VWAP reject")
    flags.append("EMA bull" if ema_f > ema_s else "EMA bear")
    if res.rsi is not None and (res.rsi > eng.RSI_OVERBOUGHT or res.rsi < eng.RSI_OVERSOLD):
        flags.append("RSI OB" if res.rsi > eng.RSI_OVERBOUGHT else "RSI OS")
    if not live:
        flags.append("not live")
    res.flags = flags
    res.passed = p_liq
    res.fail_reasons = [k for k, ok in res.pillar_checks.items() if not ok]
    res.alert = live and res.pillars >= FUT_ALERT_MIN
    res.alert_key = (sym, "F5P", res.bias)
    return res


def chart_data(df: pd.DataFrame, bl: FutBaseline) -> dict:
    """What the chart needs for the current session."""
    sd = session_dates(df.index)
    day = df[sd == bl.session]
    mins = (day.index.hour * 60 + day.index.minute).to_numpy()
    on_day = np.array(day.index.date) == bl.session
    rth = on_day & (mins >= RTH_OPEN) & (mins < RTH_CLOSE)
    orb = on_day & (mins >= RTH_OPEN) & (mins < RTH_OPEN + eng.ORB_MINUTES)
    close = df["Close"]
    vw = eng.vwap_series(day)
    idx = np.arange(len(day))
    if rth.any():
        first, last = idx[rth][0], idx[rth][-1]
        shade = [~rth & (idx < first), ~rth & (idx > last)]      # overnight before / after the cash session
    else:
        shade = [~rth]
    return {"day": day, "shade": shade,
            "ema_fast": eng.ema(close, eng.EMA_FAST).reindex(day.index).to_numpy(),
            "ema_slow": eng.ema(close, eng.EMA_SLOW).reindex(day.index).to_numpy(),
            "vwap": [(np.ones(len(day), dtype=bool), None if vw is None else vw.to_numpy())],
            "orb": (orb, rth), "prev_close": bl.prev_close,
            "date_label": f"Session {pd.Timestamp(bl.session):%a %b %d}", "currency": ""}


class FuturesScanner:
    def __init__(self, fundamentals=None):
        self.provider = eng.YFinanceProvider()
        self.fundamentals = fundamentals
        self.baselines = {}
        self.bars = {}
        self.lock = threading.Lock()

    def _load(self, sym):
        df = eng.with_retry(self.provider.intraday, sym, FUT_HISTORY_DAYS)
        bl = build_baseline(df)
        with self.lock:
            self.baselines[sym] = bl
        return df, bl

    def _scan_one(self, sym, now_et):
        try:
            with self.lock:
                bl = self.baselines.get(sym)
            if bl is None:
                df, bl = self._load(sym)
            else:
                df = eng.with_retry(self.provider.intraday, sym, FUT_SCAN_DAYS)
                if session_dates(df.index[-1:])[0] != bl.session:
                    df, bl = self._load(sym)
            with self.lock:
                self.bars[sym] = df
            return analyze(sym, df, bl, now_et, self.fundamentals)
        except eng.RateLimitError:
            return self._err(sym, "rate-limit")
        except eng.NoDataError:
            return self._err(sym, "no data")
        except Exception as exc:  # noqa: BLE001
            eng.log.exception("futures %s failed: %s", sym, exc)
            return self._err(sym, type(exc).__name__)

    @staticmethod
    def _err(sym, msg):
        r = eng.ScanResult(sym, error=msg)
        r.asset = "future"
        return r

    def scan(self):
        now_et = datetime.now(eng.ET)
        syms = list(dict.fromkeys(FUT_SYMBOLS))
        t0, results = time.monotonic(), {}
        pool = ThreadPoolExecutor(max_workers=FUT_MAX_WORKERS)
        futs = {pool.submit(self._scan_one, s, now_et): s for s in syms}
        try:
            for f in as_completed(futs, timeout=eng.SCAN_TIMEOUT):
                results[futs[f]] = f.result()
        except FuturesTimeout:
            for s in syms:
                results.setdefault(s, self._err(s, "timeout"))
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        out = [results[s] for s in syms if s in results]
        errors = sum(1 for r in out if r.error)
        return out, {"scanned": len(syms), "ok": len(out) - errors, "errors": errors,
                     "status": globex_status(now_et), "duration": time.monotonic() - t0, "when": now_et,
                     "rate_limited": sum(1 for r in out if r.error == "rate-limit")}

    def chart(self, sym):
        with self.lock:
            df, bl = self.bars.get(sym), self.baselines.get(sym)
        return None if df is None or bl is None else chart_data(df, bl)

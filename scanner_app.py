#!/usr/bin/env python3
# =============================================================================
#  scanner_app.py  -  Stock Scanner desktop app (Windows)
# -----------------------------------------------------------------------------
#  Uses stock_scanner.py (same folder) as its scanning engine.
#
#  RUN FROM SOURCE:   pip install -r requirements.txt
#                     python scanner_app.py
#  BUILD AN .EXE:     double-click build_exe.bat
#
#  Settings, watchlist, alert history and error log are stored in:
#      %APPDATA%\StockScanner\
# =============================================================================

import csv
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")


def _data_dir() -> Path:
    base = os.getenv("APPDATA") or str(Path.home())
    p = Path(base) / "StockScanner"
    p.mkdir(parents=True, exist_ok=True)
    return p


_HERE = str(Path(__file__).resolve().parent)    # find stock_scanner.py / updater.py
if _HERE not in sys.path:                         # even after the chdir below
    sys.path.insert(0, _HERE)


def _self_test():
    """`StockScanner.exe --self-test`: import everything the app needs, exit 0 if OK.
    Used by the release build and by the updater before it swaps in a new version."""
    import tempfile
    import traceback
    report = os.path.join(tempfile.gettempdir(), "stockscanner_selftest.txt")
    try:
        import importlib
        from zoneinfo import ZoneInfo
        for mod in ("numpy", "pandas", "pandas.testing", "pandas._libs.testing", "pyqtgraph",
                    "requests", "yfinance", "curl_cffi", "PySide6.QtCore", "PySide6.QtGui",
                    "PySide6.QtWidgets", "stock_scanner", "theme", "updater", "futures"):
            importlib.import_module(mod)
        ZoneInfo("America/New_York")
        if not os.path.isdir(sys.modules["theme"].asset_path("")):
            raise RuntimeError("assets folder missing")
        with open(report, "w", encoding="utf-8") as fh:
            fh.write("OK\n")
        os._exit(0)
    except BaseException:  # noqa: BLE001
        try:
            with open(report, "w", encoding="utf-8") as fh:
                fh.write(traceback.format_exc())
        except OSError:
            pass
        os._exit(3)


if "--self-test" in sys.argv:
    _self_test()

DATA_DIR = _data_dir()
os.chdir(DATA_DIR)                       # engine's error log lands in the data folder

import json                                                    # noqa: E402

import numpy as np                                             # noqa: E402
import pyqtgraph as pg                                         # noqa: E402
import requests                                                # noqa: E402
from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QObject, QPointF,  # noqa: E402
                            QRectF, QSettings, QSortFilterProxyModel, Qt, QThread,
                            QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QFont, QIcon,  # noqa: E402
                           QPainter, QPicture)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,  # noqa: E402
                               QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QSpinBox, QSplitter,
                               QStatusBar, QSystemTrayIcon, QTableView, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

import stock_scanner as eng                                    # noqa: E402
import futures as fut                                          # noqa: E402
import theme as th                                             # noqa: E402
import updater as upd                                          # noqa: E402

APP_NAME = "Stock Scanner"
APP_VERSION = "1.6.0"                    # stamped from the git tag by the release build
UPDATE_REPO_DEFAULT = "hottemper13-design/Stock-Scanner"                 # GitHub "owner/repo" that publishes releases
UPDATE_CHECK_HOURS = 6
STATE_FILE = DATA_DIR / "state.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
HISTORY_FILE = DATA_DIR / "alert_history.csv"
HISTORY_FIELDS = ["time_et", "session", "strategy", "ticker", "pillars", "bias", "score", "price",
                  "pct_chg", "gap_pct", "rvol", "float", "vwap_diff_pct", "rsi", "news", "flags"]

# =============================================================================
#  SETTINGS
# =============================================================================
DEFAULTS = {
    "MIN_PRICE": 2.0, "MAX_PRICE": 1000.0, "MIN_RVOL": 1.5, "MIN_GAP_PCT": 3.0,
    "MIN_INTRADAY_CHG_PCT": 2.5, "MIN_AVG_DAILY_VOLUME": 1_000_000,
    "REQUIRE_RVOL_IN_PREMARKET": False,
    "EMA_FAST": 9, "EMA_SLOW": 21, "RSI_PERIOD": 14, "RSI_OVERBOUGHT": 70, "RSI_OVERSOLD": 30,
    "RSI_LONG_LO": 55, "RSI_LONG_HI": 70, "RSI_SHORT_LO": 30, "RSI_SHORT_HI": 45,
    "ORB_MINUTES": 15, "ALERT_SCORE": 8,
    "REFRESH_SECONDS": 60, "PROVIDER": "yfinance",
    "ALPACA_API_KEY": "", "ALPACA_API_SECRET": "", "POLYGON_API_KEY": "",
    "SOUND": True, "DESKTOP_POPUPS": True,
    "NTFY_ENABLED": False, "NTFY_SERVER": "https://ntfy.sh", "NTFY_TOPIC": "",
    "PUSH_COOLDOWN_MIN": 30, "PUSH_PRE": True, "PUSH_OPEN": True, "PUSH_AFTER": False,
    "MINIMIZE_TO_TRAY": False, "SHOW_FAILED": False,
    "UNIVERSE": "market", "MARKET_TOP_N": 80, "MARKET_MIN_DAY_VOLUME": 500_000,
    "MARKET_PREMARKET_UNIVERSE": 4000, "MARKET_INCLUDE_WATCHLIST": False,
    "WATCHLIST": list(eng.DEFAULT_WATCHLIST),
    "CHECK_UPDATES": True, "AUTO_INSTALL_UPDATES": True, "UPDATE_REPO": "",
    "BANNER_TITLE": "Stock Scanner", "SKIPPED_UPDATE": "",
    "STRATEGY": "pillars", "PILLAR_MIN_PRICE": 2.0, "PILLAR_MAX_PRICE": 20.0, "PILLAR_MIN_CHG_PCT": 10.0,
    "PILLAR_MIN_RVOL": 5.0, "PILLAR_NEWS_HOURS": 24, "PILLAR_MAX_FLOAT": 20_000_000,
    "PILLAR_IDEAL_FLOAT": 10_000_000, "PILLAR_ALERT_MIN": 5,
    "SETTINGS_VERSION": 2, "ASSET": "stocks",
    "FUTURES_ENABLED": True, "PUSH_FUTURES": True, "FUT_MIN_AVG_VOLUME": 20_000, "FUT_MIN_MOVE_ATR": 1.0,
    "FUT_MIN_RVOL": 2.0, "FUT_NEWS_HOURS": 12, "FUT_EXPANSION": 1.2, "FUT_ALERT_MIN": 5,
    "FUT_SYMBOLS": ", ".join(fut.FUT_SYMBOLS),
}
ENGINE_KEYS = ["MIN_PRICE", "MAX_PRICE", "MIN_RVOL", "MIN_GAP_PCT", "MIN_INTRADAY_CHG_PCT",
               "MIN_AVG_DAILY_VOLUME", "REQUIRE_RVOL_IN_PREMARKET", "EMA_FAST", "EMA_SLOW",
               "RSI_PERIOD", "RSI_OVERBOUGHT", "RSI_OVERSOLD", "ORB_MINUTES", "ALERT_SCORE",
               "ALPACA_API_KEY", "ALPACA_API_SECRET", "POLYGON_API_KEY",
               "MARKET_TOP_N", "MARKET_MIN_DAY_VOLUME", "MARKET_PREMARKET_UNIVERSE",
               "STRATEGY", "PILLAR_MIN_PRICE", "PILLAR_MAX_PRICE", "PILLAR_MIN_CHG_PCT", "PILLAR_MIN_RVOL",
               "PILLAR_NEWS_HOURS", "PILLAR_MAX_FLOAT", "PILLAR_IDEAL_FLOAT", "PILLAR_ALERT_MIN"]


def load_settings() -> dict:
    s = json.loads(json.dumps(DEFAULTS))
    saved = {}
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        for k, v in saved.items():
            if k in s:
                s[k] = v
    except (OSError, ValueError):
        pass
    if int(saved.get("SETTINGS_VERSION") or 1) < 2:
        # v1.5: pre-market now checks every small cap; lift the old 1,000 default
        if s["MARKET_PREMARKET_UNIVERSE"] == 1000:
            s["MARKET_PREMARKET_UNIVERSE"] = 4000
        s["SETTINGS_VERSION"] = 2
    if not s["NTFY_TOPIC"]:
        s["NTFY_TOPIC"] = "scanner-" + secrets.token_hex(5)   # private-ish random topic
    if not s["WATCHLIST"]:
        s["WATCHLIST"] = list(eng.DEFAULT_WATCHLIST)
    save_settings(s)
    return s


def save_settings(s: dict):
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(s, fh, indent=2)
    os.replace(tmp, SETTINGS_FILE)


def apply_to_engine(s: dict):
    for k in ENGINE_KEYS:
        setattr(eng, k, s[k])
    for k in ("FUT_MIN_AVG_VOLUME", "FUT_MIN_MOVE_ATR", "FUT_MIN_RVOL", "FUT_NEWS_HOURS", "FUT_EXPANSION",
              "FUT_ALERT_MIN"):
        setattr(fut, k, s[k])
    syms = [t.strip().upper() for t in re.split(r"[\s,;]+", s.get("FUT_SYMBOLS") or "") if t.strip()]
    fut.FUT_SYMBOLS = syms or [x for x, _, _ in fut.FUTURES]
    eng.RSI_LONG_SWEET = (s["RSI_LONG_LO"], s["RSI_LONG_HI"])
    eng.RSI_SHORT_SWEET = (s["RSI_SHORT_LO"], s["RSI_SHORT_HI"])


# =============================================================================
#  ENGINE GLUE
# =============================================================================
class CachingProvider(eng.DataProvider):
    """Wraps any engine provider and keeps the latest intraday bars for charting."""

    def __init__(self, inner: eng.DataProvider):
        self.inner = inner
        self.name = inner.name
        self.max_workers = inner.max_workers
        self.cache = {}
        self.lock = threading.Lock()

    def intraday(self, ticker, calendar_days):
        df = self.inner.intraday(ticker, calendar_days)
        with self.lock:
            self.cache[ticker] = df
        return df

    def daily(self, ticker, calendar_days):
        return self.inner.daily(ticker, calendar_days)

    def bars(self, ticker):
        with self.lock:
            return self.cache.get(ticker)


class ScanWorker(QObject):
    finished = Signal(list, dict)
    futures_done = Signal(list, dict)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.scanner = None
        self.universe = "market"
        self.watchlist = []
        self.include_watchlist = False
        self.futures = None                       # FuturesScanner when enabled

    def _discover(self):
        """Pick this scan's tickers. Returns (names, note)."""
        if self.universe != "market":
            self.scanner.tickers = list(self.watchlist)
            return {}, f"Watchlist: {len(self.watchlist)} tickers"
        try:
            cands, info = eng.discover_market(eng.market_session(datetime.now(eng.ET)))
        except Exception as exc:  # noqa: BLE001
            eng.log.exception("market discovery failed: %s", exc)
            self.scanner.tickers = list(self.watchlist)
            return {}, f"Market screener unavailable ({type(exc).__name__}) - scanning your watchlist instead"
        tickers = [c.ticker for c in cands]
        if self.include_watchlist:
            tickers += self.watchlist
        self.scanner.tickers = list(dict.fromkeys(tickers))
        names = {c.ticker: c.name for c in cands}
        cov = f" ({info['coverage']})" if info.get("coverage") else ""
        return names, (f"Entire market: {info['found']} movers found via {info['source']}{cov} - "
                       f"top {len(cands)} analyzed")

    @Slot()
    def run(self):
        try:
            names, note = self._discover()
            results, stats = self.scanner.scan()
            stats["names"], stats["universe_note"] = names, note
            self.finished.emit(results, stats)              # stocks show up right away
        except Exception as exc:  # noqa: BLE001
            eng.log.exception("scan failed: %s", exc)
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        if self.futures is not None:                         # then futures
            try:
                fres, fstats = self.futures.scan()
                self.futures_done.emit(fres, fstats)
            except Exception as exc:  # noqa: BLE001
                eng.log.exception("futures scan failed: %s", exc)
                self.futures_done.emit([], {"error": f"{type(exc).__name__}: {exc}"})


def send_push(server: str, topic: str, title: str, body: str, tags: str = "chart_with_upwards_trend",
              priority: str = "high", blocking: bool = False):
    """Send an ntfy push notification. Returns (ok, message) when blocking."""
    def go():
        try:
            r = requests.post(f"{server.rstrip('/')}/{topic}", data=body.encode("utf-8"),
                              headers={"Title": title.encode("latin-1", "replace").decode("latin-1"),
                                       "Priority": priority, "Tags": tags},
                              timeout=10)
            r.raise_for_status()
            return True, "sent"
        except Exception as exc:  # noqa: BLE001
            eng.log.warning("push failed: %s", exc)
            return False, str(exc)
    if blocking:
        return go()
    threading.Thread(target=go, daemon=True).start()
    return True, "queued"


def play_alert_sound():
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:  # noqa: BLE001
        QApplication.beep()


def fmt_price_for(r, p=None):
    p = r.price if p is None else p
    if getattr(r, "asset", "stock") == "future":
        return fut.fmt_price(p)
    if p is None or not np.isfinite(p):
        return "n/a"
    return f"{p:,.2f}" if abs(p) >= 1 else f"{p:,.4f}"


def fmt_pct(v):
    return "n/a" if v is None else f"{v:+.2f}%"


def result_flags(r) -> str:
    return ", ".join(r.flags) if r.passed else ", ".join(r.flags + [f"fails: {'/'.join(r.fail_reasons)}"])


# =============================================================================
#  LOOK & FEEL
# =============================================================================
GREEN, RED = th.MINT, QColor("#ff6f91")
YELLOW, DIM, TEXT = th.GOLD, QColor("#8f7364"), th.CREAM
ALERT_LONG_BG, ALERT_SHORT_BG = QColor(111, 227, 176, 70), QColor(255, 111, 145, 80)


def dark_palette(app: QApplication):
    th.apply(app)


def make_icon(size: int = 64) -> QIcon:
    return th.make_donut_icon(size)


# =============================================================================
#  RESULTS TABLE MODEL
# =============================================================================
COLS = ["Rank", "Ticker", "Pillars", "Price", "% Chg", "Gap %", "Volume", "RVOL", "Move", "ATR %", "Float",
        "VWAP Diff", "RSI", "Setup / Catalyst Flag", "Score", "Bias"]
(C_RANK, C_TICK, C_PILL, C_PRICE, C_CHG, C_GAP, C_VOL, C_RVOL, C_MOVE, C_ATR, C_FLOAT, C_VWAP, C_RSI, C_FLAG,
 C_SCORE, C_BIAS) = range(16)
NUMERIC_COLS = {C_RANK, C_PILL, C_PRICE, C_CHG, C_GAP, C_VOL, C_RVOL, C_MOVE, C_ATR, C_FLOAT, C_VWAP, C_RSI,
                C_SCORE}
HIGH_ATR_PCT = 8.0                       # highlight stocks that move this much on an average day


def heat(r) -> float:
    """Today's move, boosted for naturally volatile stocks (ATR % vs a 5% baseline)."""
    boost = min(max((r.atr_pct or 5.0) / 5.0, 0.6), 2.0)
    return abs(r.day_chg or 0.0) * boost
PILLAR_NAMES = [("price", "Price $2-$20"), ("change", "Up 10%+ today"), ("rvol", "Relative volume 5x+"),
                ("news", "News catalyst"), ("float", "Low float")]


def fmt_volume(v):
    if v is None:
        return "n/a"
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= div:
            return f"{v / div:.2f}{suf}"
    return f"{v:.0f}"


class ResultsModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.new_alerts = set()
        self.alert_score = 8
        self.names = {}

    def set_rows(self, rows, new_alerts, alert_score, names=None):
        self.beginResetModel()
        self.rows, self.new_alerts, self.alert_score = rows, new_alerts, alert_score
        self.names = names or {}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return COLS[section]
        return None

    def _raw(self, rank, r, c):
        pill = None if r.pillars is None else r.pillars + min(heat(r), 999) / 1000
        return [rank, r.ticker, pill, r.price, r.day_chg, r.gap, r.volume, r.rvol, r.move_atr, r.atr_pct,
                r.float_shares, r.vwap_diff, r.rsi, result_flags(r), r.score, r.bias][c]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        rank, r = self.rows[index.row()]
        c = index.column()
        is_new = r.alert_key in self.new_alerts
        if role == Qt.ItemDataRole.UserRole + 1 and c == C_PILL:
            names = fut.PILLAR_NAMES if r.asset == "future" else PILLAR_NAMES
            return [r.pillar_checks.get(k, False) for k, _ in names] if r.pillar_checks else None
        v = self._raw(rank, r, c)

        if role == Qt.ItemDataRole.DisplayRole:
            if c == C_TICK:
                return r.ticker + ("  \u2605" if is_new else "")
            if c == C_PILL:
                return ""
            if c == C_FLOAT:
                return "n/a" if v is None else eng.fmt_shares(v) + ("*" if r.float_estimated else "")
            if v is None:
                return "n/a"
            if c == C_PRICE:
                return fmt_price_for(r)
            if c in (C_CHG, C_GAP, C_VWAP):
                return fmt_pct(v)
            if c == C_VOL:
                return fmt_volume(v)
            if c == C_RVOL:
                return f"{v:.2f}x"
            if c == C_ATR:
                return f"{v:.1f}%"
            if c == C_MOVE:
                return f"{v:+.1f} ATR"
            if c == C_RSI:
                return f"{v:.0f}"
            return str(v)
        if role == Qt.ItemDataRole.UserRole:                       # sort key
            if c in NUMERIC_COLS:
                return float("-inf") if v is None else float(v)
            return str(v)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if c in NUMERIC_COLS:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if c == C_BIAS:
                return int(Qt.AlignmentFlag.AlignCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.BackgroundRole and is_new:
            return QBrush(ALERT_LONG_BG if r.bias == "LONG" else ALERT_SHORT_BG)
        if role == Qt.ItemDataRole.ForegroundRole:
            if is_new:
                return QBrush(QColor("white"))
            if not r.passed:
                return QBrush(DIM)
            if c in (C_CHG, C_GAP, C_VWAP, C_MOVE) and v is not None:
                return QBrush(GREEN if v > 0 else RED if v < 0 else TEXT)
            if c == C_RVOL and v is not None and v >= 2.5:
                return QBrush(YELLOW)
            if c == C_ATR and v is not None and v >= HIGH_ATR_PCT:
                return QBrush(YELLOW)
            if c == C_RSI and v is not None:
                return QBrush(RED if v > eng.RSI_OVERBOUGHT else GREEN if v < eng.RSI_OVERSOLD else TEXT)
            if c == C_SCORE:
                return QBrush(GREEN if v >= self.alert_score else YELLOW if v >= 6 else TEXT if v >= 4 else DIM)
            if c == C_BIAS:
                return QBrush(GREEN if v == "LONG" else RED)
            return QBrush(TEXT)
        if role == Qt.ItemDataRole.FontRole:
            if is_new or c in (C_TICK, C_BIAS) or (c == C_SCORE and r.score >= self.alert_score):
                f = QFont()
                f.setBold(True)
                return f
        if role == Qt.ItemDataRole.ToolTipRole:
            if c == C_FLAG:
                return result_flags(r)
            if c == C_TICK:
                return self.names.get(r.ticker, r.ticker)
            if c == C_PILL and r.pillar_checks:
                names = fut.pillar_names() if r.asset == "future" else PILLAR_NAMES
                lines = [("\u2714 " if r.pillar_checks.get(k) else "\u2718 ") + label for k, label in names]
                if r.news_title:
                    lines.append(f"\nLatest news ({r.news_source}, {r.news_age_h:.0f}h ago):\n{r.news_title}")
                return "\n".join(lines)
            if c == C_ATR:
                return f"Average daily range over the last {eng.ATR_DAYS} days, as % of price"
            if c == C_MOVE:
                return "Move since the previous session's close, in average daily ranges (ATR)"
            if c == C_FLOAT and r.float_estimated:
                return "Float not reported; showing shares outstanding"
        return None


# =============================================================================
#  CHART
# =============================================================================
class CandlestickItem(pg.GraphicsObject):
    def __init__(self, data):
        super().__init__()
        self.data = data
        self.picture = QPicture()
        p = QPainter(self.picture)
        w = 0.35
        for x, o, h, lo, c in data:
            if not all(np.isfinite(v) for v in (o, h, lo, c)):
                continue
            col = GREEN if c >= o else RED
            p.setPen(pg.mkPen(col, width=1))
            p.drawLine(QPointF(x, lo), QPointF(x, h))
            p.setBrush(pg.mkBrush(col))
            top, bot = max(o, c), min(o, c)
            p.drawRect(QRectF(x - w, bot, 2 * w, max(top - bot, 1e-9)))
        p.end()

    def paint(self, p, *args):
        p.drawPicture(0, 0, self.picture)

    def boundingRect(self):
        return QRectF(self.picture.boundingRect())


class TimeAxis(pg.AxisItem):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.labels = []

    def tickStrings(self, values, scale, spacing):
        out = []
        for v in values:
            i = int(round(v))
            out.append(self.labels[i] if 0 <= i < len(self.labels) else "")
        return out


class VolumeAxis(pg.AxisItem):
    def tickStrings(self, values, scale, spacing):
        return [fmt_volume(v) if v > 0 else "" for v in values]


class ChartWidget(QWidget):
    def __init__(self):
        super().__init__()
        pg.setConfigOptions(antialias=True, background=th.CARD.name(), foreground=th.CREAM_DIM.name())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        self.title = QLabel("Click a ticker to see its 5-minute chart")
        self.title.setObjectName("chartTitle")
        self.title.setStyleSheet("font-size:15px; font-weight:800; padding:2px 4px 6px 4px;")
        self.title.setWordWrap(True)
        self.title.setOpenExternalLinks(True)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        lay.addWidget(self.title)
        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setBackground(th.CARD)
        self.glw.setStyleSheet("border:0;")
        lay.addWidget(self.glw)
        self.ax_price, self.ax_vol = TimeAxis(orientation="bottom"), TimeAxis(orientation="bottom")
        self.price = self.glw.addPlot(row=0, col=0, axisItems={"bottom": self.ax_price})
        self.vol = self.glw.addPlot(row=1, col=0, axisItems={"bottom": self.ax_vol,
                                                              "right": VolumeAxis(orientation="right")})
        self.glw.ci.layout.setRowStretchFactor(0, 4)
        self.glw.ci.layout.setRowStretchFactor(1, 1)
        self.vol.setXLink(self.price)
        axis_pen = pg.mkPen(th.CARD_EDGE.lighter(130))
        for plt in (self.price, self.vol):
            plt.showGrid(x=False, y=True, alpha=0.12)
            plt.setMouseEnabled(x=True, y=False)
            plt.getViewBox().setBackgroundColor(th.CHOC)
            for ax in ("right", "bottom", "left"):
                plt.getAxis(ax).setPen(axis_pen)
                plt.getAxis(ax).setTextPen(pg.mkPen(th.CREAM_DIM))
                plt.getAxis(ax).setStyle(tickFont=th.font(8.5, QFont.Weight.Bold))
        self.price.showAxis("right")
        self.price.hideAxis("left")
        self.vol.showAxis("right")
        self.vol.hideAxis("left")
        self.legend = self.price.addLegend(offset=(10, 10), labelTextColor=th.CREAM.name(),
                                           brush=pg.mkBrush(36, 22, 15, 200), pen=pg.mkPen(th.CARD_EDGE))

    def clear(self, msg="Click a ticker to see its 5-minute chart"):
        self.price.clear()
        self.vol.clear()
        self.title.setText(msg)

    def show_ticker(self, res, df, bl, name=""):
        """Stock chart: today's pre-market, regular session and after-hours."""
        if df is None or bl is None:
            self.clear(f"{res.ticker}: no chart data yet")
            return
        dates = np.array(df.index.date)
        mins = eng.minutes_of(df.index)
        ref = bl.ref_date
        day = df[(dates == ref) & (mins >= eng.PRE_OPEN) & (mins < eng.AH_CLOSE)]
        if day.empty:
            self.clear(f"{res.ticker}: no bars for {ref}")
            return
        dm = eng.minutes_of(day.index)
        reg = (dm >= eng.REG_OPEN) & (dm < eng.REG_CLOSE)
        reg_all = (mins >= eng.REG_OPEN) & (mins < eng.REG_CLOSE)
        ind = df[((dates < ref) & reg_all) | ((dates == ref) & (mins >= eng.PRE_OPEN) & (mins < eng.AH_CLOSE))]
        vwaps = []
        for mask in ((dm < eng.REG_OPEN), reg):
            seg = day[mask]
            vw = eng.vwap_series(seg) if not seg.empty else None
            vwaps.append((mask, None if vw is None else vw.to_numpy()))
        cd = {"day": day, "shade": [dm < eng.REG_OPEN, dm >= eng.REG_CLOSE],
              "ema_fast": eng.ema(ind["Close"], eng.EMA_FAST).reindex(day.index).to_numpy(),
              "ema_slow": eng.ema(ind["Close"], eng.EMA_SLOW).reindex(day.index).to_numpy(),
              "vwap": vwaps, "orb": (reg & (dm < eng.REG_OPEN + eng.ORB_MINUTES), reg),
              "prev_close": bl.prev_close, "date_label": f"{ref:%a %b %d}", "currency": "$"}
        self.render(res, cd, name)

    def render(self, res, cd, name=""):
        """Draw candles, EMAs, VWAP, opening range, previous close and volume."""
        self.price.clear()
        self.vol.clear()
        day = cd["day"]
        if day is None or day.empty:
            self.clear(f"{res.ticker}: no bars yet")
            return
        cur = cd.get("currency", "$")
        x = np.arange(len(day))
        labels = list(day.index.strftime("%H:%M"))
        self.ax_price.labels = labels
        self.ax_vol.labels = labels

        for mask in cd["shade"]:                    # outside the main session
            if mask.any():
                xs = x[mask]
                region = pg.LinearRegionItem(values=(xs[0] - 0.5, xs[-1] + 0.5), movable=False,
                                             brush=pg.mkBrush(195, 155, 255, 12))
                region.setZValue(-10)
                for line in region.lines:
                    line.setPen(pg.mkPen(None))
                self.price.addItem(region)

        o, h, lo, c, v = (day[k].to_numpy() for k in ("Open", "High", "Low", "Close", "Volume"))
        self.price.addItem(CandlestickItem(list(zip(x, o, h, lo, c))))
        self.price.plot(x, cd["ema_fast"], pen=pg.mkPen(th.BLUE, width=1.6), name=f"EMA {eng.EMA_FAST}")
        self.price.plot(x, cd["ema_slow"], pen=pg.mkPen(th.PURPLE, width=1.6), name=f"EMA {eng.EMA_SLOW}")
        first = True
        for mask, values in cd["vwap"]:
            if values is not None and mask.any():
                self.price.plot(x[mask], values, pen=pg.mkPen(th.PINK, width=2.4),
                                name="VWAP" if first else None)
                first = False
        orb_mask, session_mask = cd["orb"]
        if orb_mask.any() and (session_mask & ~orb_mask).any():
            orh, orl = h[orb_mask].max(), lo[orb_mask].min()
            x0, x1 = x[orb_mask][0], x[session_mask][-1]
            dash = pg.mkPen(th.CREAM_DIM, width=1.2, style=Qt.PenStyle.DashLine)
            self.price.plot([x0, x1], [orh, orh], pen=dash, name="Opening range")
            self.price.plot([x0, x1], [orl, orl], pen=dash)
        pc = cd["prev_close"]
        if pc is not None and np.isfinite(pc):
            self.price.addItem(pg.InfiniteLine(pos=pc, angle=0,
                                               pen=pg.mkPen(th.GOLD, width=1.6, style=Qt.PenStyle.DashLine)))
            tag = pg.TextItem(f" Prev close {cur}{fmt_price_for(res, pc)} ", color="#2a1a10",
                              fill=pg.mkBrush(th.GOLD), anchor=(1, 1.15))
            tag.setFont(th.font(8.5, QFont.Weight.Black))
            tag.setPos(x[-1], pc)
            self.price.addItem(tag)

        brushes = [pg.mkBrush(111, 227, 176, 160) if cc >= oo else pg.mkBrush(255, 111, 145, 160)
                   for oo, cc in zip(o, c)]
        self.vol.addItem(pg.BarGraphItem(x=x, height=v, width=0.7, brushes=brushes, pen=pg.mkPen(None)))
        self.price.setXRange(-1, len(x), padding=0.01)
        ymin, ymax = float(np.nanmin(np.r_[lo, o, c])), float(np.nanmax(np.r_[h, o, c]))
        if pc is not None and np.isfinite(pc):
            ymin, ymax = min(ymin, pc), max(ymax, pc)
        pad = (ymax - ymin) * 0.05 or 0.01
        self.price.setYRange(ymin - pad, ymax + pad, padding=0)
        self.vol.setYRange(0, float(np.nanmax(v)) * 1.1 if np.nanmax(v) > 0 else 1, padding=0)

        rv = "n/a" if res.rvol is None else f"{res.rvol:.2f}x"
        col = th.MINT.name() if res.bias == "LONG" else th.PINK.name()
        chg_col = th.MINT.name() if (res.day_chg or 0) >= 0 else th.PINK.name()
        dim = th.CREAM_DIM.name()
        extra = f" &nbsp;&#183;&nbsp; Move {res.move_atr:+.1f} ATR" if res.move_atr is not None else ""
        self.title.setText(
            f"<span style='font-family:{th.DISPLAY_FONT}; font-size:24px; font-weight:700'>{res.ticker}</span>"
            f" <span style='color:{dim}'>&nbsp;{name if name != res.ticker else ''}</span>"
            f" &nbsp; <span style='font-family:{th.DISPLAY_FONT}; font-size:20px'>{cur}{fmt_price_for(res)}</span>"
            f" <span style='color:{chg_col}; font-size:16px'>&nbsp;{fmt_pct(res.day_chg)}</span>"
            f" &nbsp; <span style='color:{col}'>Score {res.score} {res.bias}</span>"
            f"<br><span style='color:{dim}'>Vol {fmt_volume(res.volume)} &nbsp;&#183;&nbsp; RVOL {rv}{extra}"
            f" &nbsp;&#183;&nbsp; {cd['date_label']} &nbsp;&#183;&nbsp; "
            f"{', '.join(f for f in res.flags if not f.startswith(('NEWS', 'Float', 'Ultra-low float', 'Move')))}</span>"
            + self._pillar_line(res))

    def _pillar_line(self, res):
        if res.pillars is None:
            return ""
        col = th.MINT.name() if res.pillars == 5 else th.PINK.name()
        if res.asset == "future":
            exp = "n/a" if res.vol_expansion is None else f"{res.vol_expansion:.2f}x"
            detail = f"Move {res.move_atr or 0:+.1f} ATR &nbsp;&#183;&nbsp; Range {exp} (5-day vs 20-day)"
        else:
            detail = f"Float {eng.fmt_shares(res.float_shares)}{'*' if res.float_estimated else ''}"
        line = (f"<br><span style='color:{col}'><b>{res.pillars}/5 pillars</b></span>"
                f"<span style='color:{th.CREAM_DIM.name()}'> &nbsp;&#183;&nbsp; {detail}</span>")
        if res.news_title:
            esc = res.news_title.replace("&", "&amp;").replace("<", "&lt;")
            age = res.news_age_h or 0
            when = f"{age * 60:.0f}m" if age < 1 else f"{age:.0f}h"
            link = (f"<a style='color:{th.GOLD.name()}' href='{res.news_url}'>{esc}</a>" if res.news_url
                    else esc)
            line += (f"<span style='color:{th.CREAM_DIM.name()}'> &nbsp;&#183;&nbsp; {res.news_source} "
                     f"{when} ago: </span>{link}")
        return line


# =============================================================================
#  DIALOGS
# =============================================================================
SETTINGS_SPEC = {
    "Filters": [
        ("MIN_PRICE", "Min price ($)", "float", 0, 100000, 0.5, 2),
        ("MAX_PRICE", "Max price ($)", "float", 0, 100000, 10, 2),
        ("MIN_RVOL", "Min relative volume (x)", "float", 0, 50, 0.1, 2),
        ("MIN_GAP_PCT", "Min gap (%)", "float", 0, 100, 0.5, 2),
        ("MIN_INTRADAY_CHG_PCT", "Min change vs prev close (%)", "float", 0, 100, 0.5, 2),
        ("MIN_AVG_DAILY_VOLUME", "Min avg daily volume (shares)", "int", 0, 2_000_000_000, 100_000),
        ("REQUIRE_RVOL_IN_PREMARKET", "Require RVOL data in pre-market", "bool"),
    ],
    "Technicals": [
        ("EMA_FAST", "Fast EMA", "int", 2, 100, 1),
        ("EMA_SLOW", "Slow EMA", "int", 3, 400, 1),
        ("RSI_PERIOD", "RSI period", "int", 2, 100, 1),
        ("RSI_OVERBOUGHT", "RSI overbought", "int", 50, 100, 1),
        ("RSI_OVERSOLD", "RSI oversold", "int", 0, 50, 1),
        ("RSI_LONG_LO", "Long sweet spot: low", "int", 0, 100, 1),
        ("RSI_LONG_HI", "Long sweet spot: high", "int", 0, 100, 1),
        ("RSI_SHORT_LO", "Short sweet spot: low", "int", 0, 100, 1),
        ("RSI_SHORT_HI", "Short sweet spot: high", "int", 0, 100, 1),
        ("ORB_MINUTES", "Opening range (minutes)", "int", 5, 60, 5),
        ("ALERT_SCORE", "Alert when score is at least", "int", 1, 10, 1),
    ],
    "Alerts": [
        ("SOUND", "Play a sound on new alerts", "bool"),
        ("DESKTOP_POPUPS", "Show Windows pop-up notifications", "bool"),
        ("NTFY_ENABLED", "Send push notifications to my phone (ntfy)", "bool"),
        ("NTFY_TOPIC", "ntfy topic", "str"),
        ("NTFY_SERVER", "ntfy server", "str"),
        ("PUSH_COOLDOWN_MIN", "Don't re-send the same setup for (minutes)", "int", 0, 1440, 5),
        ("PUSH_PRE", "Push during pre-market", "bool"),
        ("PUSH_OPEN", "Push during market hours", "bool"),
        ("PUSH_AFTER", "Push during after-hours", "bool"),
    ],
    "5 Pillars": [
        ("PILLAR_MIN_PRICE", "1. Min price ($)", "float", 0.1, 1000, 0.5, 2),
        ("PILLAR_MAX_PRICE", "1. Max price ($)", "float", 0.5, 5000, 1, 2),
        ("PILLAR_MIN_CHG_PCT", "2. Min % up on the day", "float", 1, 500, 1, 1),
        ("PILLAR_MIN_RVOL", "3. Min relative volume (x)", "float", 1, 100, 0.5, 1),
        ("PILLAR_NEWS_HOURS", "4. News counts if within (hours)", "int", 1, 168, 1),
        ("PILLAR_MAX_FLOAT", "5. Max float (shares)", "int", 100_000, 2_000_000_000, 1_000_000),
        ("PILLAR_IDEAL_FLOAT", "5. Ideal float (shares)", "int", 100_000, 2_000_000_000, 1_000_000),
        ("PILLAR_ALERT_MIN", "Alert when pillars met reach", "int", 1, 5, 1),
    ],
    "Futures": [
        ("FUTURES_ENABLED", "Scan futures every refresh (Futures tab)", "bool"),
        ("PUSH_FUTURES", "Push futures alerts to my phone", "bool"),
        ("FUT_MIN_AVG_VOLUME", "1. Liquid: min contracts a day", "int", 0, 10_000_000, 5_000),
        ("FUT_MIN_MOVE_ATR", "2. Big move: min ATRs today", "float", 0.1, 10, 0.1, 1),
        ("FUT_MIN_RVOL", "3. Min relative volume (x)", "float", 0.5, 50, 0.5, 1),
        ("FUT_NEWS_HOURS", "4. News counts if within (hours)", "int", 1, 168, 1),
        ("FUT_EXPANSION", "5. Vol expanding: min 5-day / 20-day range", "float", 0.5, 5, 0.05, 2),
        ("FUT_ALERT_MIN", "Alert when pillars met reach", "int", 1, 5, 1),
        ("FUT_SYMBOLS", "Contracts (Yahoo symbols, comma separated)", "str"),
    ],
    "Market scan": [
        ("MARKET_TOP_N", "Deep-analyze the top N market movers", "int", 10, 300, 10),
        ("MARKET_MIN_DAY_VOLUME", "Min shares traded today", "int", 0, 2_000_000_000, 100_000),
        ("MARKET_PREMARKET_UNIVERSE", "Pre-market: max stocks to check for gaps", "int", 250, 8000, 250),
        ("MARKET_INCLUDE_WATCHLIST", "Always include my watchlist too", "bool"),
    ],
    "Data && App": [
        ("PROVIDER", "Data provider", "choice", ["yfinance", "alpaca", "polygon"]),
        ("ALPACA_API_KEY", "Alpaca API key", "secret"),
        ("ALPACA_API_SECRET", "Alpaca API secret", "secret"),
        ("POLYGON_API_KEY", "Polygon API key", "secret"),
        ("REFRESH_SECONDS", "Refresh every (seconds)", "int", 10, 3600, 5),
        ("BANNER_TITLE", "Banner title", "str"),
        ("MINIMIZE_TO_TRAY", "Keep running in the system tray when closed", "bool"),
        ("CHECK_UPDATES", "Check for updates automatically", "bool"),
        ("AUTO_INSTALL_UPDATES", "Install updates automatically while the market is closed", "bool"),
        ("UPDATE_REPO", "Update source (GitHub owner/repo; blank = built-in)", "str"),
    ],
}


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(520)
        self.settings = settings
        self.widgets = {}
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)
        for tab_name, fields in SETTINGS_SPEC.items():
            page = QWidget()
            form = QFormLayout(page)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
            for spec in fields:
                key, label, kind = spec[0], spec[1], spec[2]
                if kind == "float":
                    w = QDoubleSpinBox()
                    w.setRange(spec[3], spec[4])
                    w.setSingleStep(spec[5])
                    w.setDecimals(spec[6])
                    w.setValue(float(settings[key]))
                elif kind == "int":
                    w = QSpinBox()
                    w.setRange(spec[3], spec[4])
                    w.setSingleStep(spec[5])
                    w.setGroupSeparatorShown(True)
                    w.setValue(int(settings[key]))
                elif kind == "bool":
                    w = QCheckBox()
                    w.setChecked(bool(settings[key]))
                elif kind == "choice":
                    w = QComboBox()
                    w.addItems(spec[3])
                    w.setCurrentText(settings[key])
                else:
                    w = QLineEdit(str(settings[key]))
                    if kind == "secret":
                        w.setEchoMode(QLineEdit.EchoMode.Password)
                self.widgets[key] = w
                form.addRow(label, w)
            if tab_name == "Alerts":
                test = QPushButton("Send test notification")
                test.clicked.connect(self.test_push)
                form.addRow("", test)
                info = QLabel(
                    "<b>Phone setup:</b> install the free <b>ntfy</b> app (iPhone or Android), tap "
                    "<b>+</b>, and subscribe to the topic above. Anyone who knows the topic name can "
                    "read it, so keep the random name.")
                info.setWordWrap(True)
                info.setStyleSheet(f"color:{th.CREAM_DIM.name()};")
                form.addRow(info)
            if tab_name == "5 Pillars":
                info = QLabel(
                    "Ross Cameron's 5 Pillars of stock selection: price $2-$20 (sweet spot $5-$10), up "
                    "10%+, relative volume 5x+, a news catalyst today, and low float (under 20M, "
                    "ideally under 10M). Float and news come from Yahoo; a * after a float means only "
                    "shares outstanding was available. Switch strategies with the toggle on the main "
                    "window.")
                info.setWordWrap(True)
                info.setStyleSheet(f"color:{th.CREAM_DIM.name()};")
                form.addRow(info)
            if tab_name == "Futures":
                info = QLabel(
                    "5 Pillars adapted for futures (futures have no float or $2-$20 band): 1. liquid, "
                    "2. a big move measured in average daily ranges (ATR), up or down, 3. relative volume "
                    "for this time of the Globex session (6 PM-5 PM ET), 4. a news headline, 5. volatility "
                    "expanding. Data is Yahoo's continuous front-month contract (e.g. CL=F). Futures "
                    "alerts only fire on live data while Globex is open.")
                info.setWordWrap(True)
                info.setStyleSheet(f"color:{th.CREAM_DIM.name()};")
                form.addRow(info)
            if tab_name == "Market scan":
                info = QLabel(
                    "<b>Entire market</b> mode uses Yahoo's screener to search every Nasdaq, NYSE "
                    "and NYSE American stock for movers on volume, using your Filters tab "
                    "(price, % move, avg volume). The top N by move x volume get the full "
                    "5-minute analysis. Higher N finds more but scans slower and risks rate "
                    "limits; 50-120 works well. ETFs and OTC stocks are excluded "
                    "(add ETFs like SPY to your watchlist and tick the box above).")
                info.setWordWrap(True)
                info.setStyleSheet(f"color:{th.CREAM_DIM.name()};")
                form.addRow(info)
            if tab_name == "Data && App":
                info = QLabel("API keys are stored on this PC in settings.json. Only needed for "
                              "Alpaca or Polygon; yfinance needs no key.")
                info.setWordWrap(True)
                info.setStyleSheet(f"color:{th.CREAM_DIM.name()};")
                form.addRow(info)
            tabs.addTab(page, tab_name)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel |
                                QDialogButtonBox.StandardButton.RestoreDefaults)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        btns.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(self.restore_defaults)
        lay.addWidget(btns)

    def _value(self, key):
        w = self.widgets[key]
        if isinstance(w, (QDoubleSpinBox, QSpinBox)):
            return w.value()
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QComboBox):
            return w.currentText()
        return w.text().strip()

    def values(self) -> dict:
        return {k: self._value(k) for k in self.widgets}

    def restore_defaults(self):
        for key, w in self.widgets.items():
            if key in ("NTFY_TOPIC", "ALPACA_API_KEY", "ALPACA_API_SECRET", "POLYGON_API_KEY"):
                continue
            d = DEFAULTS[key]
            if isinstance(w, (QDoubleSpinBox, QSpinBox)):
                w.setValue(d)
            elif isinstance(w, QCheckBox):
                w.setChecked(d)
            elif isinstance(w, QComboBox):
                w.setCurrentText(d)
            else:
                w.setText(str(d))

    def test_push(self):
        topic, server = self._value("NTFY_TOPIC"), self._value("NTFY_SERVER")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", topic):
            QMessageBox.warning(self, "ntfy", "Topic may only use letters, numbers, - and _.")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        ok, msg = send_push(server, topic, "Stock Scanner test",
                            "Push notifications are working. Alerts will arrive here.",
                            tags="white_check_mark", priority="default", blocking=True)
        QApplication.restoreOverrideCursor()
        if ok:
            QMessageBox.information(self, "ntfy", f"Test sent to topic '{topic}'. Check your phone.")
        else:
            QMessageBox.warning(self, "ntfy", f"Could not send: {msg}")

    def accept(self):
        v = self.values()
        problems = []
        if v["MIN_PRICE"] >= v["MAX_PRICE"]:
            problems.append("Min price must be below max price.")
        if v["EMA_FAST"] >= v["EMA_SLOW"]:
            problems.append("Fast EMA must be shorter than slow EMA.")
        if v["RSI_LONG_LO"] > v["RSI_LONG_HI"] or v["RSI_SHORT_LO"] > v["RSI_SHORT_HI"]:
            problems.append("RSI sweet-spot low must not exceed high.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v["NTFY_TOPIC"]):
            problems.append("ntfy topic may only use letters, numbers, - and _.")
        if not v["NTFY_SERVER"].startswith(("http://", "https://")):
            problems.append("ntfy server must start with https://")
        if v["PROVIDER"] == "alpaca" and not (v["ALPACA_API_KEY"] and v["ALPACA_API_SECRET"]):
            problems.append("Alpaca needs both an API key and secret.")
        if v["UPDATE_REPO"] and not upd.valid_repo(v["UPDATE_REPO"]):
            problems.append("Update source must look like owner/repo.")
        if not re.fullmatch(r"[A-Za-z0-9=.^\-,;\s]+", v["FUT_SYMBOLS"] or "x"):
            problems.append("Futures contracts must be Yahoo symbols like CL=F, separated by commas.")
        if v["PROVIDER"] == "polygon" and not v["POLYGON_API_KEY"]:
            problems.append("Polygon needs an API key.")
        if problems:
            QMessageBox.warning(self, "Settings", "\n".join(problems))
            return
        super().accept()


class WatchlistDialog(QDialog):
    def __init__(self, tickers, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Watchlist")
        self.resize(380, 560)
        lay = QVBoxLayout(self)
        add_row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("Add tickers, e.g.  GOOG, AMD  NFLX")
        self.entry.returnPressed.connect(self.add)
        add_btn = QPushButton("Add")
        add_btn.clicked.connect(self.add)
        add_row.addWidget(self.entry)
        add_row.addWidget(add_btn)
        lay.addLayout(add_row)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setSortingEnabled(True)
        lay.addWidget(self.list)
        self.count = QLabel()
        lay.addWidget(self.count)
        row = QHBoxLayout()
        for text, fn in (("Remove selected", self.remove), ("Import .txt", self.import_txt),
                         ("Export .txt", self.export_txt), ("Reset", self.reset)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self.set_tickers(tickers)

    def tickers(self):
        return sorted(self.list.item(i).text() for i in range(self.list.count()))

    def set_tickers(self, tickers):
        self.list.clear()
        self.list.addItems(sorted(set(tickers)))
        self._update_count()

    def _update_count(self):
        self.count.setText(f"{self.list.count()} tickers")

    def add(self):
        toks = [t.strip().upper() for t in re.split(r"[\s,;]+", self.entry.text()) if t.strip()]
        bad = [t for t in toks if not re.fullmatch(r"[A-Z0-9.\-^=]{1,12}", t)]
        if bad:
            QMessageBox.warning(self, "Watchlist", "Not valid tickers: " + ", ".join(bad))
            return
        self.set_tickers(self.tickers() + toks)
        self.entry.clear()

    def remove(self):
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))
        self._update_count()

    def import_txt(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import watchlist", "", "Text files (*.txt);;All files (*)")
        if path:
            try:
                self.set_tickers(self.tickers() + eng.load_watchlist(path))
            except OSError as exc:
                QMessageBox.warning(self, "Watchlist", str(exc))

    def export_txt(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export watchlist", "watchlist.txt", "Text files (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(self.tickers()) + "\n")

    def reset(self):
        self.set_tickers(eng.DEFAULT_WATCHLIST)

    def accept(self):
        if not self.tickers():
            QMessageBox.warning(self, "Watchlist", "Add at least one ticker.")
            return
        super().accept()


class HistoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Alert history")
        self.resize(1100, 520)
        lay = QVBoxLayout(self)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        self.info = QLabel()
        row.addWidget(self.info)
        row.addStretch()
        for text, fn in (("Refresh", self.load), ("Open in Excel", self.open_csv),
                         ("Clear history", self.clear_history), ("Close", self.accept)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.load()

    def load(self):
        rows = []
        if HISTORY_FILE.exists():
            with open(HISTORY_FILE, "r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
        rows.reverse()
        self.table.setSortingEnabled(False)
        self.table.clear()
        self.table.setColumnCount(len(HISTORY_FIELDS))
        self.table.setHorizontalHeaderLabels(HISTORY_FIELDS)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, f in enumerate(HISTORY_FIELDS):
                item = QTableWidgetItem(r.get(f, ""))
                if f == "bias":
                    item.setForeground(QBrush(GREEN if r.get(f) == "LONG" else RED))
                self.table.setItem(i, j, item)
        self.table.setSortingEnabled(True)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.info.setText(f"{len(rows)} alerts  |  {HISTORY_FILE}")

    def open_csv(self):
        if not HISTORY_FILE.exists():
            QMessageBox.information(self, "Alert history", "No alerts recorded yet.")
            return
        if hasattr(os, "startfile"):
            os.startfile(str(HISTORY_FILE))
        else:
            QMessageBox.information(self, "Alert history", str(HISTORY_FILE))

    def clear_history(self):
        if HISTORY_FILE.exists() and QMessageBox.question(
                self, "Clear history", "Delete all saved alerts? This can't be undone.") == \
                QMessageBox.StandardButton.Yes:
            HISTORY_FILE.unlink()
            self.load()


# =============================================================================
#  AUTO-UPDATE
# =============================================================================
class UpdateManager(QObject):
    """Runs update checks/downloads on background threads; results come back as signals."""
    checked = Signal(object, str, bool)          # UpdateInfo | None, error text, manual?
    progress = Signal(int)
    downloaded = Signal(object, str)             # UpdateInfo, path to verified new exe
    failed = Signal(str)

    def check(self, repo: str, manual: bool):
        def go():
            try:
                self.checked.emit(upd.check_latest(repo, APP_VERSION), "", manual)
            except Exception as exc:  # noqa: BLE001
                self.checked.emit(None, str(exc), manual)
        threading.Thread(target=go, daemon=True).start()

    def download(self, info):
        def go():
            try:
                path = upd.download(info, Path(sys.executable).parent, APP_VERSION, self.progress.emit)
                if upd.is_frozen():
                    try:
                        upd.self_test(path)          # never install a build that can't start
                    except upd.UpdateError:
                        try:
                            path.unlink()
                        except OSError:
                            pass
                        raise
                self.downloaded.emit(info, str(path))
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(str(exc))
        threading.Thread(target=go, daemon=True).start()


# =============================================================================
#  MAIN WINDOW
# =============================================================================
class MainWindow(QMainWindow):
    request_scan = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME}  v{APP_VERSION}")
        self.icon = make_icon(256)
        self.setWindowIcon(self.icon)
        self.settings = load_settings()
        apply_to_engine(self.settings)

        self.results, self.stats = [], {}
        self.fut_results, self.fut_stats = [], {}
        self.prev_fut_alerts, self.new_stock_alerts, self.new_fut_alerts = set(), set(), set()
        self.fut_pending = False
        self.fut_error = ""
        self.prev_alerts, self.new_alerts = set(), set()
        self.push_sent = {}
        self.busy = False
        self.running = True
        self.pending_rebuild = False
        self.quitting = False
        self.backoff = 1
        self.next_scan_at = time.monotonic()
        self.selected_ticker = None
        self.last_error = ""
        self.names = dict(fut.FUTURES_NAMES)
        self.update_info = None
        self.update_path = None
        self.downloading = False
        self.install_when_ready = False
        self.load_state()

        # Worker thread
        self.thread = QThread(self)
        self.worker = ScanWorker()
        self.worker.moveToThread(self.thread)
        self.request_scan.connect(self.worker.run)
        self.worker.finished.connect(self.on_scan_done)
        self.worker.failed.connect(self.on_scan_failed)
        self.worker.futures_done.connect(self.on_futures_done)
        self.thread.start()
        self.build_scanner()

        self._build_ui()
        self._build_tray()
        self._restore_geometry()

        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.clock.start(1000)
        QTimer.singleShot(300, self.scan_now)

        # Auto-update: clean leftovers, check shortly after start, then every few hours
        upd.cleanup_old_versions()
        self.updater = UpdateManager()
        self.updater.checked.connect(self.on_update_checked)
        self.updater.progress.connect(self.on_update_progress)
        self.updater.downloaded.connect(self.on_update_downloaded)
        self.updater.failed.connect(self.on_update_failed)
        QTimer.singleShot(20_000, lambda: self.check_updates(manual=False))
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(lambda: self.check_updates(manual=False))
        self.update_timer.start(UPDATE_CHECK_HOURS * 3600 * 1000)
        if "--updated" in sys.argv:
            QTimer.singleShot(1500, self.announce_updated)

    # ---------- setup ----------
    def build_scanner(self):
        try:
            inner = eng.make_provider(self.settings["PROVIDER"])
        except SystemExit as exc:
            QMessageBox.warning(self, APP_NAME, f"{exc}\nFalling back to yfinance.")
            self.settings["PROVIDER"] = "yfinance"
            save_settings(self.settings)
            inner = eng.make_provider("yfinance")
        self.provider = CachingProvider(inner)
        if not hasattr(self, "fundamentals"):
            self.fundamentals = eng.Fundamentals(str(DATA_DIR / "fundamentals_cache.json"))
        self.scanner = eng.Scanner(self.provider, list(self.settings["WATCHLIST"]), self.fundamentals)
        if not hasattr(self, "futures_scanner"):
            self.futures_scanner = fut.FuturesScanner(self.fundamentals)
        self.worker.scanner = self.scanner
        self.sync_worker()

    def sync_worker(self):
        self.worker.universe = self.settings["UNIVERSE"]
        self.worker.watchlist = list(self.settings["WATCHLIST"])
        self.worker.include_watchlist = self.settings["MARKET_INCLUDE_WATCHLIST"]
        self.worker.futures = self.futures_scanner if self.settings["FUTURES_ENABLED"] else None

    def _build_ui(self):
        root = th.SprinkleBackground()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(26, 0, 26, 8)
        outer.setSpacing(10)

        self.banner = th.Banner(self.settings.get("BANNER_TITLE") or "Stock Scanner",
                                "Fresh day-trade setups, baked every minute")
        outer.addWidget(self.banner)

        # control row: segmented universe toggle, pill buttons, session pill
        row = QHBoxLayout()
        row.setSpacing(8)
        self.asset_toggle = th.Segmented([("Stocks", "stocks"), ("Futures", "futures")], self.settings["ASSET"])
        self.asset_toggle.changed.connect(self.on_asset_changed)
        row.addWidget(self.asset_toggle)
        row.addSpacing(6)
        self.universe_toggle = th.Segmented([("Entire market", "market"), ("My watchlist", "watchlist")],
                                            self.settings["UNIVERSE"])
        self.universe_toggle.changed.connect(self.on_universe_changed)
        row.addWidget(self.universe_toggle)
        self.strategy_toggle = th.Segmented([("5 Pillars", "pillars"), ("Classic", "classic")],
                                            self.settings["STRATEGY"])
        self.strategy_toggle.changed.connect(self.on_strategy_changed)
        row.addWidget(self.strategy_toggle)
        row.addSpacing(6)
        self.act_pause = th.pill_button("Pause")
        self.act_pause.clicked.connect(self.toggle_pause)
        scan_btn = th.pill_button("Scan now")
        scan_btn.setShortcut("F5")
        scan_btn.clicked.connect(self.scan_now)
        for text, fn in (("Settings", self.open_settings), ("Watchlist", self.open_watchlist),
                         ("Alert history", lambda: HistoryDialog(self).exec()),
                         ("Data folder", self.open_data_folder),
                         ("Check for updates", lambda: self.check_updates(manual=True))):
            b = th.pill_button(text)
            b.clicked.connect(fn)
            setattr(self, "btn_" + text.lower().replace(" ", "_"), b)
        for b in (self.act_pause, scan_btn, self.btn_settings, self.btn_watchlist,
                  self.btn_alert_history, self.btn_data_folder, self.btn_check_for_updates):
            row.addWidget(b)
        self.update_btn = th.pill_button("", accent=True)
        self.update_btn.clicked.connect(self.on_update_button)
        self.update_btn.hide()
        row.addSpacing(6)
        row.addWidget(self.update_btn)
        row.addStretch()
        self.clock_lbl = QLabel()
        self.clock_lbl.setObjectName("dim")
        self.session_lbl = QLabel()
        self.session_lbl.setObjectName("sessionPill")
        row.addWidget(self.clock_lbl)
        row.addWidget(self.session_lbl)
        outer.addLayout(row)

        # setups card
        table_card = th.Card()
        tl = QVBoxLayout(table_card)
        tl.setContentsMargins(20, 14, 20, 12)
        head = QHBoxLayout()
        title = QLabel()
        self.card_title = title
        title.setObjectName("cardTitle")
        self.count_lbl = QLabel()
        self.count_lbl.setObjectName("cardBadge")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a ticker...")
        self.search.setMaximumWidth(190)
        self.show_failed = QCheckBox("Show tickers that fail filters")
        self.show_failed.setChecked(self.settings["SHOW_FAILED"])
        self.show_failed.toggled.connect(self.on_show_failed)
        head.addWidget(title)
        head.addSpacing(10)
        head.addWidget(self.count_lbl)
        head.addStretch()
        head.addWidget(self.show_failed)
        head.addSpacing(8)
        head.addWidget(self.search)
        tl.addLayout(head)

        self.model = ResultsModel()
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.proxy.setFilterKeyColumn(1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.search.textChanged.connect(self.proxy.setFilterFixedString)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.score_delegate = th.ScoreDelegate(lambda: eng.ALERT_SCORE, self.table)
        self.bias_delegate = th.BiasDelegate(self.table)
        self.table.setItemDelegate(th.GlazeDelegate(self.table))
        self.table.setItemDelegateForColumn(C_SCORE, self.score_delegate)
        self.pillars_delegate = th.PillarsDelegate(self.table)
        self.table.setItemDelegateForColumn(C_PILL, self.pillars_delegate)
        self.table.setItemDelegateForColumn(C_BIAS, self.bias_delegate)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        for i in range(len(COLS)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(C_FLAG, QHeaderView.ResizeMode.Stretch)
        self.table.selectionModel().currentRowChanged.connect(self.on_row_selected)
        tl.addWidget(self.table)

        chart_card = th.Card()
        cl = QVBoxLayout(chart_card)
        cl.setContentsMargins(2, 2, 2, 2)
        self.chart = ChartWidget()
        cl.addWidget(self.chart)

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(table_card)
        self.splitter.addWidget(chart_card)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        outer.addWidget(self.splitter, 1)
        self.setCentralWidget(root)

        sb = QStatusBar()
        sb.setSizeGripEnabled(False)
        self.setStatusBar(sb)
        self.status_lbl = QLabel("Starting...")
        sb.addWidget(self.status_lbl, 1)
        self.apply_strategy_view()
        self.tick()

    def _build_tray(self):
        self.tray = QSystemTrayIcon(self.icon, self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        menu.addAction("Show", self.show_normal)
        menu.addAction("Scan now", self.scan_now)
        menu.addSeparator()
        menu.addAction("Quit", self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.show_normal() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _restore_geometry(self):
        qs = QSettings("StockScanner", "App")
        geo = qs.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        else:
            self.resize(1400, 900)
        split = qs.value("splitter")
        if split:
            self.splitter.restoreState(split)

    # ---------- scanning ----------
    def scan_now(self):
        if self.busy:
            return
        self.busy = True
        self.sync_worker()
        self.fut_pending = self.worker.futures is not None
        if self.settings["UNIVERSE"] == "market":
            self.status_lbl.setText("Searching the entire market for movers, then analyzing the top ones...")
        else:
            n = len(self.settings["WATCHLIST"])
            self.status_lbl.setText(f"Scanning {n} watchlist tickers with {self.provider.name}...")
        self.request_scan.emit()

    @Slot(list, dict)
    def on_scan_done(self, results, stats):
        self.busy = False
        self.results, self.stats = results, stats
        self.names.update(stats.get("names") or {})
        keep = set(self.scanner.tickers)
        with self.provider.lock:                 # free memory for tickers no longer scanned
            for t in [t for t in self.provider.cache if t not in keep]:
                del self.provider.cache[t]
        if not self.settings["FUTURES_ENABLED"]:
            self.fut_results, self.fut_stats, self.new_fut_alerts = [], {}, set()
        current = {r.alert_key for r in results if not r.error and r.alert}
        self.new_stock_alerts = current - self.prev_alerts
        self.prev_alerts = current
        self.new_alerts = self.new_stock_alerts | self.new_fut_alerts
        if stats["rate_limited"] and stats["rate_limited"] >= max(3, stats["scanned"] // 4):
            self.backoff = min(self.backoff * 2, 8)
        else:
            self.backoff = 1
        self.next_scan_at = time.monotonic() + self.settings["REFRESH_SECONDS"] * self.backoff
        self.last_error = ""
        self.refresh_table()
        if self.new_stock_alerts:
            self.handle_alerts(stats, self.new_stock_alerts)
        self.busy = self.fut_pending                  # still busy until futures finish
        if self.pending_rebuild:
            self.pending_rebuild = False
            self.build_scanner()
            self.next_scan_at = time.monotonic()
        self.update_status()

    @Slot(list, dict)
    def on_futures_done(self, results, fstats):
        self.fut_pending = False
        self.busy = False
        if fstats.get("error"):
            self.fut_error = fstats["error"]
        else:
            self.fut_error = ""
            self.fut_results, self.fut_stats = results, fstats
            current = {r.alert_key for r in results if not r.error and r.alert}
            self.new_fut_alerts = current - self.prev_fut_alerts
            self.prev_fut_alerts = current
            self.new_alerts = self.new_stock_alerts | self.new_fut_alerts
            if self.futures_tab():
                self.refresh_table()
            if self.new_fut_alerts:
                self.handle_alerts(self.stats or {"session": eng.market_session(datetime.now(eng.ET))},
                                   self.new_fut_alerts)
        self.update_status()

    @Slot(str)
    def on_scan_failed(self, msg):
        self.busy = False
        self.last_error = msg
        self.next_scan_at = time.monotonic() + self.settings["REFRESH_SECONDS"]
        if self.pending_rebuild:
            self.pending_rebuild = False
            self.build_scanner()
        self.update_status()

    def alert_line(self, r):
        rv = "n/a" if r.rvol is None else f"{r.rvol:.1f}x"
        news = f"  NEWS: {r.news_title[:80]}" if r.pillar_checks.get("news") else ""
        if r.asset == "future":
            return (f"{r.ticker} {self.names.get(r.ticker, '')} {r.pillars}/5 pillars {r.bias}  "
                    f"{fmt_price_for(r)} {fmt_pct(r.day_chg)}  move {r.move_atr or 0:+.1f} ATR  RVOL {rv}  "
                    f"setup {r.score}/10{news}")
        if r.pillars is not None:
            return (f"{r.ticker} {r.pillars}/5 pillars  ${r.price:,.2f} {fmt_pct(r.day_chg)}  "
                    f"RVOL {rv}  ATR {r.atr_pct or 0:.0f}%  float {eng.fmt_shares(r.float_shares)}  "
                    f"setup {r.score}/10{news}")
        return (f"{r.ticker} {r.bias} {r.score}/10  vol {fmt_volume(r.volume)}  ${r.price:,.2f} "
                f"{fmt_pct(r.day_chg)}  RVOL {rv}  {', '.join(r.flags[:3])}")

    def handle_alerts(self, stats, keys):
        session = stats.get("session") or eng.market_session(datetime.now(eng.ET))
        by_key = {r.alert_key: r for r in list(self.results) + list(self.fut_results) if not r.error}
        alerts = [by_key[k] for k in sorted(keys, key=str) if k in by_key]
        alerts.sort(key=lambda r: (-(r.pillars or 0), -r.score))
        if not alerts:
            return
        if self.settings["SOUND"]:
            play_alert_sound()
        lines = {id(r): self.alert_line(r) for r in alerts}
        if self.settings["DESKTOP_POPUPS"] and self.tray.isVisible():
            self.tray.showMessage(f"{len(alerts)} new setup(s)", "\n".join(lines[id(r)] for r in alerts[:5]),
                                  QSystemTrayIcon.MessageIcon.Information, 8000)
        # stocks: nothing logged/pushed while the stock market is closed (stale data)
        stock_ok = session != "CLOSED"
        stock_push = {"PRE-MARKET": self.settings["PUSH_PRE"], "MARKET OPEN": self.settings["PUSH_OPEN"],
                      "AFTER-HOURS": self.settings["PUSH_AFTER"]}.get(session, False)
        # futures: alerts only exist on live data while Globex is open
        to_log, to_push = [], []
        for r in alerts:
            if r.asset == "future":
                to_log.append(r)
                if self.settings["PUSH_FUTURES"]:
                    to_push.append(r)
            elif stock_ok:
                to_log.append(r)
                if stock_push:
                    to_push.append(r)
        if to_log:
            self.log_history(to_log, stats)
        if not (self.settings["NTFY_ENABLED"] and to_push):
            return
        now = time.time()
        cool = self.settings["PUSH_COOLDOWN_MIN"] * 60
        fresh = []
        for r in to_push:
            if now - self.push_sent.get(r.alert_key, 0) >= cool:
                self.push_sent[r.alert_key] = now
                fresh.append(r)
        if not fresh:
            return
        if len(fresh) == 1:
            r = fresh[0]
            kind = "futures " if r.asset == "future" else ""
            title = f"{r.ticker} {kind}{r.bias} setup - score {r.score}"
        else:
            title = f"{len(fresh)} new setups"
        tags = "chart_with_upwards_trend" if fresh[0].bias == "LONG" else "chart_with_downwards_trend"
        send_push(self.settings["NTFY_SERVER"], self.settings["NTFY_TOPIC"], title,
                  "\n".join(lines[id(r)] for r in fresh), tags=tags)

    def log_history(self, alerts, stats):
        if HISTORY_FILE.exists():                   # older layout -> keep it, start a new file
            try:
                with open(HISTORY_FILE, "r", encoding="utf-8", newline="") as fh:
                    header = next(csv.reader(fh), [])
                if header != HISTORY_FIELDS:
                    os.replace(HISTORY_FILE, HISTORY_FILE.with_name(
                        f"alert_history_before_{datetime.now():%Y%m%d_%H%M%S}.csv"))
            except OSError:
                pass
        new_file = not HISTORY_FILE.exists()
        try:
            with open(HISTORY_FILE, "a", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=HISTORY_FIELDS)
                if new_file:
                    w.writeheader()
                for r in alerts:
                    w.writerow({
                        "time_et": f"{stats['when']:%Y-%m-%d %H:%M:%S}", "session": stats["session"],
                        "strategy": ("futures 5 pillars" if r.asset == "future" else
                                     "5 pillars" if r.pillars is not None else "classic"),
                        "ticker": r.ticker, "pillars": "" if r.pillars is None else r.pillars,
                        "bias": r.bias, "score": r.score,
                        "float": "" if r.float_shares is None else f"{r.float_shares:.0f}",
                        "news": r.news_title if r.pillar_checks.get("news") else "",
                        "price": f"{r.price:.2f}",
                        "pct_chg": "" if r.day_chg is None else f"{r.day_chg:.2f}",
                        "gap_pct": "" if r.gap is None else f"{r.gap:.2f}",
                        "rvol": "" if r.rvol is None else f"{r.rvol:.2f}",
                        "vwap_diff_pct": "" if r.vwap_diff is None else f"{r.vwap_diff:.2f}",
                        "rsi": "" if r.rsi is None else f"{r.rsi:.1f}",
                        "flags": ", ".join(r.flags)})
        except OSError as exc:
            eng.log.warning("could not write history: %s", exc)

    # ---------- table / chart ----------
    def refresh_table(self):
        if self.futures_tab():
            return self.refresh_futures_table()
        good = [r for r in self.results if not r.error]
        pillars = self.settings["STRATEGY"] == "pillars"
        key = ((lambda r: (-(r.pillars or 0), -heat(r), -r.score)) if pillars
               else (lambda r: (-r.score, -heat(r), -(r.rvol or 0))))
        passed = sorted([r for r in good if r.passed], key=key)
        rows = passed
        if self.show_failed.isChecked():
            rows = rows + sorted([r for r in good if not r.passed], key=key)
        self.model.set_rows(list(enumerate(rows, 1)), self.new_alerts, eng.ALERT_SCORE, self.names)
        self.apply_strategy_view()
        if pillars:
            full = sum(1 for r in passed if r.pillars == 5)
            self.count_lbl.setText(f"{full} at 5/5  \u00b7  {len(passed)} movers" if passed else "no movers yet")
        else:
            self.count_lbl.setText(f"{len(passed)} fresh" if passed else "nothing fresh yet")
        if self.selected_ticker:
            for i, (_, r) in enumerate(self.model.rows):
                if r.ticker == self.selected_ticker:
                    idx = self.proxy.mapFromSource(self.model.index(i, 0))
                    if idx.isValid():
                        self.table.selectRow(idx.row())
                    self.show_chart(r)
                    break

    def refresh_futures_table(self):
        good = [r for r in self.fut_results if not r.error]
        key = lambda r: (-(r.pillars or 0), -abs(r.move_atr or 0), -r.score)  # noqa: E731
        liquid = sorted([r for r in good if r.passed], key=key)
        rows = liquid + (sorted([r for r in good if not r.passed], key=key) if self.show_failed.isChecked() else [])
        self.model.set_rows(list(enumerate(rows, 1)), self.new_alerts, eng.ALERT_SCORE, self.names)
        self.apply_strategy_view()
        full = sum(1 for r in liquid if r.pillars >= 5)
        self.count_lbl.setText(f"{full} at 5/5  \u00b7  {len(liquid)} contracts" if liquid else
                               ("waiting for first futures scan" if not self.fut_stats else "no data yet"))
        if self.selected_ticker:
            for i, (_, r) in enumerate(self.model.rows):
                if r.ticker == self.selected_ticker:
                    idx = self.proxy.mapFromSource(self.model.index(i, 0))
                    if idx.isValid():
                        self.table.selectRow(idx.row())
                    self.show_chart(r)
                    break

    def on_show_failed(self, checked):
        self.settings["SHOW_FAILED"] = checked
        save_settings(self.settings)
        self.refresh_table()

    def on_row_selected(self, current, _previous):
        if not current.isValid():
            return
        src = self.proxy.mapToSource(current)
        if not src.isValid() or src.row() >= len(self.model.rows):
            return
        r = self.model.rows[src.row()][1]
        self.selected_ticker = r.ticker
        self.show_chart(r)

    def show_chart(self, r):
        try:
            if r.asset == "future":
                cd = self.futures_scanner.chart(r.ticker)
                if cd is None:
                    self.chart.clear(f"{r.ticker}: no chart data yet")
                else:
                    self.chart.render(r, cd, self.names.get(r.ticker, ""))
                return
            self.chart.show_ticker(r, self.provider.bars(r.ticker), self.scanner.baselines.get(r.ticker),
                                   self.names.get(r.ticker, ""))
        except Exception as exc:  # noqa: BLE001
            eng.log.exception("chart failed for %s: %s", r.ticker, exc)
            self.chart.clear(f"{r.ticker}: chart unavailable ({type(exc).__name__})")

    # ---------- status ----------
    def tick(self):
        now = datetime.now(eng.ET)
        session = eng.market_session(now)
        if self.futures_tab():
            gs = fut.globex_status(now)
            self.session_lbl.setText(f"<span style='color:{th.SESSION_DOTS.get(gs, '#ffd166')}'>&#9679;</span>&nbsp; {gs}")
        else:
            self.session_lbl.setText(f"<span style='color:{th.SESSION_DOTS[session]}'>&#9679;</span>&nbsp; {session}")
        self.clock_lbl.setText(f"{now:%a %b %d  %H:%M:%S} ET")
        if session == "CLOSED":
            self.maybe_auto_install(session)
        if self.running and not self.busy and time.monotonic() >= self.next_scan_at:
            self.scan_now()
        if not self.busy:
            self.update_status()

    def update_status(self):
        s = self.stats
        parts = []
        if not self.running:
            parts.append("PAUSED")
        elif not self.busy:
            parts.append(f"Next scan in {max(0, int(self.next_scan_at - time.monotonic()) + 1)}s")
        if s:
            if s.get("universe_note"):
                parts.append(s["universe_note"])
            parts.append(f"{self.provider.name} | scanned {s['scanned']} | ok {s['ok']} | "
                         f"errors {s['errors']} | {s['duration']:.1f}s | last {s['when']:%H:%M:%S} ET")
            if s["scanned"] and s["ok"] == 0:
                parts.append("NO DATA RECEIVED - check your internet connection")
            if s["rate_limited"] and self.backoff > 1:
                parts.append(f"rate limited: refresh slowed x{self.backoff}")
            if self.scanner.dropped:
                parts.append("skipping (no data): " + ", ".join(sorted(self.scanner.dropped)))
            fs = self.fut_stats
            if fs:
                parts.append(f"futures: {fs['ok']}/{fs['scanned']} contracts, {fs['duration']:.1f}s, {fs['status'].lower()}")
            if self.fut_pending:
                parts.append("futures: scanning...")
            if self.fut_error:
                parts.append(f"futures scan failed: {self.fut_error}")
        if self.last_error:
            parts.append(f"last scan failed: {self.last_error}")
        if self.busy and not (self.fut_pending and self.stats):
            return
        self.status_lbl.setText("   |   ".join(parts))

    # ---------- actions ----------
    def futures_tab(self):
        return self.settings["ASSET"] == "futures"

    def apply_strategy_view(self):
        futures = self.futures_tab()
        pillars = futures or self.settings["STRATEGY"] == "pillars"
        if futures:
            self.card_title.setText("Futures 5 Pillars")
        else:
            self.card_title.setText("5 Pillars movers" if pillars else "Today's freshest setups")
        self.table.setColumnHidden(C_PILL, not pillars)
        self.table.setColumnHidden(C_FLOAT, futures or not pillars)
        self.table.setColumnHidden(C_MOVE, not futures)
        self.universe_toggle.setVisible(not futures)
        self.strategy_toggle.setVisible(not futures)

    def on_asset_changed(self, value):
        if value == self.settings["ASSET"]:
            return
        self.settings["ASSET"] = value
        save_settings(self.settings)
        if value in self.asset_toggle.buttons:
            self.asset_toggle.buttons[value].setChecked(True)
        self.selected_ticker = None
        self.chart.clear()
        self.refresh_table()
        self.tick()
        if value == "futures" and not self.settings["FUTURES_ENABLED"]:
            self.count_lbl.setText("futures scanning is off (Settings > Futures)")

    def on_strategy_changed(self, value):
        if value == self.settings["STRATEGY"]:
            return
        self.settings["STRATEGY"] = value
        save_settings(self.settings)
        if value in self.strategy_toggle.buttons:
            self.strategy_toggle.buttons[value].setChecked(True)
        apply_to_engine(self.settings)
        self.prev_alerts = set()
        self.results = []
        self.refresh_table()
        self.next_scan_at = time.monotonic()

    def on_universe_changed(self, value):
        if value == self.settings["UNIVERSE"]:
            return
        self.settings["UNIVERSE"] = value
        save_settings(self.settings)
        self.sync_worker()
        self.prev_alerts = set()                      # fresh universe, fresh alerts
        self.next_scan_at = time.monotonic()

    # ---------- auto-update ----------
    def update_repo(self):
        return self.settings.get("UPDATE_REPO") or UPDATE_REPO_DEFAULT

    def check_updates(self, manual: bool):
        if self.downloading or (not manual and not self.settings["CHECK_UPDATES"]):
            return
        repo = self.update_repo()
        if not upd.valid_repo(repo):
            if manual:
                QMessageBox.information(self, APP_NAME, "No update source is set yet "
                                        "(Settings > Data & App > Update source).")
            return
        self.updater.check(repo, manual)

    @Slot(object, str, bool)
    def on_update_checked(self, info, error, manual):
        if error:
            eng.log.warning("update check failed: %s", error)
            if manual:
                QMessageBox.warning(self, APP_NAME, f"Couldn't check for updates:\n{error}")
            return
        if info is not None and not manual and info.version == self.settings.get("SKIPPED_UPDATE"):
            return                                            # this build already failed its self-test
        if info is None or not upd.is_newer(info.version, APP_VERSION):
            if manual:
                QMessageBox.information(self, APP_NAME, f"You're on the latest version (v{APP_VERSION}).")
            return
        self.update_info = info
        self.update_btn.show()
        if not upd.is_frozen():
            self.update_btn.setText(f"Update v{info.version} available - open download page")
            return
        if self.update_path and self.update_info.version == info.version:
            return                                            # already downloaded
        if self.settings["AUTO_INSTALL_UPDATES"] or manual:
            self.install_when_ready = manual
            self.start_update_download()
        else:
            self.update_btn.setText(f"Update v{info.version} available - click to install")

    def start_update_download(self):
        if self.downloading or not self.update_info:
            return
        self.downloading = True
        self.update_btn.setText(f"Downloading v{self.update_info.version}... 0%")
        self.updater.download(self.update_info)

    @Slot(int)
    def on_update_progress(self, pct):
        if self.update_info:
            self.update_btn.setText(f"Downloading v{self.update_info.version}... {pct}%")

    @Slot(object, str)
    def on_update_downloaded(self, info, path):
        self.downloading = False
        self.update_path = path
        self.update_btn.setText(f"Update v{info.version} ready - click to restart now "
                                f"(or it installs itself when the market closes)")
        self.update_btn.setToolTip(info.notes[:1500] or info.page_url)
        if self.install_when_ready:
            self.install_update()
        else:
            self.maybe_auto_install(eng.market_session(datetime.now(eng.ET)))

    @Slot(str)
    def on_update_failed(self, msg):
        self.downloading = False
        self.install_when_ready = False
        eng.log.warning("update failed: %s", msg)
        if "self-test" in msg and self.update_info:
            self.settings["SKIPPED_UPDATE"] = self.update_info.version
            save_settings(self.settings)
            self.update_btn.setText(f"v{self.update_info.version} failed its safety check - "
                                    f"staying on v{APP_VERSION}")
            return
        self.update_btn.setText("Update download failed - will retry later (click to retry now)")

    def on_update_button(self):
        if not self.update_info:
            return
        if not upd.is_frozen():
            QDesktopServices.openUrl(QUrl(self.update_info.page_url))
        elif self.update_path:
            if QMessageBox.question(self, APP_NAME, f"Restart now to install v{self.update_info.version}?"
                                    "\n\nScanning pauses for a few seconds.") == QMessageBox.StandardButton.Yes:
                self.install_update()
        else:
            self.install_when_ready = True
            self.start_update_download()

    def maybe_auto_install(self, session):
        if (self.update_path and self.settings["AUTO_INSTALL_UPDATES"] and session == "CLOSED"
                and not self.busy and not self.downloading):
            self.install_update()

    def install_update(self):
        path, self.update_path = self.update_path, None
        if not path:
            return
        self.save_state()
        try:
            upd.apply_and_restart(Path(path), ["--updated"])
        except Exception as exc:  # noqa: BLE001
            eng.log.exception("update install failed: %s", exc)
            self.update_btn.setText(f"Update install failed: {exc}")
            return
        self.quitting = True
        self.close()

    def announce_updated(self):
        msg = f"Updated to v{APP_VERSION}."
        self.status_lbl.setText(msg)
        if self.tray.isVisible():
            self.tray.showMessage(APP_NAME, msg, QSystemTrayIcon.MessageIcon.Information, 6000)
        if self.settings["NTFY_ENABLED"]:
            send_push(self.settings["NTFY_SERVER"], self.settings["NTFY_TOPIC"],
                      f"Stock Scanner updated to v{APP_VERSION}", "The scanner restarted and is running.",
                      tags="arrows_counterclockwise", priority="low")

    # ---------- state carried across restarts ----------
    def save_state(self):
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as fh:
                json.dump({"saved": time.time(), "prev_alerts": sorted(self.prev_alerts | self.prev_fut_alerts, key=str),
                           "push_sent": [[list(k), ts] for k, ts in self.push_sent.items()]}, fh)
        except OSError as exc:
            eng.log.warning("could not save state: %s", exc)

    def load_state(self):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as fh:
                st = json.load(fh)
            STATE_FILE.unlink()
        except (OSError, ValueError):
            return
        if time.time() - float(st.get("saved", 0)) > 3600:
            return                                       # too old to matter
        keys = {tuple(x) for x in st.get("prev_alerts", [])}
        self.prev_alerts = {k for k in keys if len(k) == 2}
        self.prev_fut_alerts = {k for k in keys if len(k) == 3}
        self.push_sent = {}
        for item in st.get("push_sent", []):
            try:
                key, ts = (item[0], item[1]) if isinstance(item[0], list) else (item[:2], item[2])
                self.push_sent[tuple(key)] = float(ts)
            except (TypeError, ValueError, IndexError):
                pass

    def toggle_pause(self):
        self.running = not self.running
        self.act_pause.setText("Resume" if not self.running else "Pause")
        if self.running:
            self.next_scan_at = time.monotonic()
        self.update_status()

    def open_settings(self):
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new = dlg.values()
        rebuild = any(new[k] != self.settings[k] for k in
                      ("PROVIDER", "ALPACA_API_KEY", "ALPACA_API_SECRET", "POLYGON_API_KEY"))
        self.settings.update(new)
        save_settings(self.settings)
        apply_to_engine(self.settings)
        if rebuild:
            if self.busy:
                self.pending_rebuild = True
            else:
                self.build_scanner()
        self.banner.set_title(self.settings.get("BANNER_TITLE"))
        self.next_scan_at = time.monotonic()            # rescan with new settings
        self.refresh_table()

    def open_watchlist(self):
        dlg = WatchlistDialog(self.settings["WATCHLIST"], self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        tickers = dlg.tickers()
        self.settings["WATCHLIST"] = tickers
        save_settings(self.settings)
        self.scanner.tickers = list(tickers)
        self.scanner.dropped.difference_update(tickers)
        self.next_scan_at = time.monotonic()

    def open_data_folder(self):
        if hasattr(os, "startfile"):
            os.startfile(str(DATA_DIR))
        else:
            QMessageBox.information(self, APP_NAME, str(DATA_DIR))

    def show_normal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        self.quitting = True
        self.close()

    def closeEvent(self, event):
        if self.settings["MINIMIZE_TO_TRAY"] and not self.quitting and self.tray.isVisible():
            self.hide()
            self.tray.showMessage(APP_NAME, "Still scanning in the background. Right-click the tray "
                                  "icon to quit.", QSystemTrayIcon.MessageIcon.Information, 4000)
            event.ignore()
            return
        self.save_state()
        qs = QSettings("StockScanner", "App")
        qs.setValue("geometry", self.saveGeometry())
        qs.setValue("splitter", self.splitter.saveState())
        self.clock.stop()
        self.tray.hide()
        self.thread.quit()
        self.thread.wait(3000)
        event.accept()
        QApplication.quit()


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("StockScanner.App")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    dark_palette(app)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

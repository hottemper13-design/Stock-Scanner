# =============================================================================
#  theme.py  -  Donut-shop look for the Stock Scanner app
#  Chocolate background with sprinkles, frosted banner, hand-drawn donuts,
#  pill controls, and donut-ring score gauges. Fonts: Fredoka + Nunito (OFL).
# =============================================================================

import math
import os
import random
import sys
from datetime import date

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPalette, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QPushButton,
                               QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget)

# ---------------------------------------------------------------- palette
CHOC_DARK = QColor("#24160f")      # window background
CHOC = QColor("#2e1d16")           # banner / chart plot
CARD = QColor("#36241c")           # cards
CARD_EDGE = QColor("#4d3328")
CHIP = QColor("#422b22")           # pills / inputs
CREAM = QColor("#fbeee0")
CREAM_DIM = QColor("#c4a594")
PINK = QColor("#ff6fa5")           # frosting / down
PINK_HOT = QColor("#ff4f8e")
MINT = QColor("#6fe3b0")           # up
GOLD = QColor("#ffd166")
BLUE = QColor("#7fb2ff")
PURPLE = QColor("#c39bff")
DOUGH_LIGHT = QColor("#eab676")
DOUGH = QColor("#d39a5c")
DOUGH_DARK = QColor("#a8703f")
OUTLINE = QColor("#1c100b")

FROSTINGS = [QColor("#ff8fc0"), QColor("#7ee8c0"), QColor("#8fbaff"), QColor("#c9a2ff"),
             QColor("#ffd36e"), QColor("#fff2e4")]
SPRINKLES = [QColor("#ff8fc0"), QColor("#7fb2ff"), QColor("#ffd36e"), QColor("#7ee8c0"),
             QColor("#c9a2ff"), QColor("#fff2e4")]
SESSION_DOTS = {"PRE-MARKET": "#ffd166", "MARKET OPEN": "#6fe3b0",
                "AFTER-HOURS": "#c39bff", "CLOSED": "#ff6f91",
                "GLOBEX OPEN": "#6fe3b0", "DAILY BREAK": "#ffd166", "GLOBEX CLOSED": "#ff6f91"}

DISPLAY_FONT = "Fredoka"
BODY_FONT = "Nunito"


def holiday_hats() -> bool:
    return date.today().month == 12


def asset_path(name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def load_fonts():
    folder = asset_path("")
    if os.path.isdir(folder):
        for f in sorted(os.listdir(folder)):
            if f.lower().endswith(".ttf"):
                QFontDatabase.addApplicationFont(os.path.join(folder, f))


def font(size: float, weight=QFont.Weight.Bold, display=False) -> QFont:
    f = QFont(DISPLAY_FONT if display else BODY_FONT)
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f


def rgba(c: QColor, a: float) -> str:
    return f"rgba({c.red()},{c.green()},{c.blue()},{a})"


# ---------------------------------------------------------------- drawing
def draw_sprinkle(p: QPainter, x, y, angle, color, length=11.0, width=3.4):
    p.save()
    p.translate(x, y)
    p.rotate(angle)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(-length / 2, -width / 2, length, width), width / 2, width / 2)
    p.restore()


def sprinkle_tile(size=240, density=34, alpha=150, seed=7) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rng = random.Random(seed)
    for _ in range(density):
        c = QColor(rng.choice(SPRINKLES))
        c.setAlpha(alpha)
        x, y = rng.uniform(0, size), rng.uniform(0, size)
        a = rng.uniform(0, 180)
        for dx in (-size, 0, size):                       # wrap so the tile is seamless
            for dy in (-size, 0, size):
                draw_sprinkle(p, x + dx, y + dy, a, c, length=rng.uniform(9, 13))
    p.end()
    return pm


def paint_donut(p: QPainter, cx, cy, r, frosting: QColor, seed=0, hat=False, tilt=0.0):
    rng = random.Random(seed)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(cx, cy)
    p.rotate(tilt)
    hole = r * 0.34

    # drop shadow
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 80))
    sh = QPainterPath()
    sh.addEllipse(QPointF(r * 0.05, r * 0.12), r, r * 0.97)
    hp = QPainterPath()
    hp.addEllipse(QPointF(r * 0.05, r * 0.12), hole, hole)
    p.drawPath(sh.subtracted(hp))

    # dough
    ring = QPainterPath()
    ring.addEllipse(QPointF(0, 0), r, r)
    hpath = QPainterPath()
    hpath.addEllipse(QPointF(0, 0), hole, hole)
    ring = ring.subtracted(hpath)
    g = QRadialGradient(QPointF(-r * 0.25, -r * 0.35), r * 1.35)
    g.setColorAt(0.0, DOUGH_LIGHT)
    g.setColorAt(0.65, DOUGH)
    g.setColorAt(1.0, DOUGH_DARK)
    p.setBrush(g)
    p.drawPath(ring)

    # frosting: wavy edge, drips toward the bottom
    pts = []
    phase = rng.uniform(0, math.tau)
    n = 120
    for i in range(n):
        a = math.tau * i / n
        wobble = 0.045 * math.sin(a * 7 + phase) + 0.025 * math.sin(a * 13 + phase * 2)
        drip = 0.07 * max(0.0, math.sin(a)) * (0.5 + 0.5 * math.sin(a * 5 + phase))
        rr = r * (0.80 + wobble + drip)
        pts.append(QPointF(rr * math.cos(a), rr * math.sin(a)))
    frost = QPainterPath(pts[0])
    for pt in pts[1:]:
        frost.lineTo(pt)
    frost.closeSubpath()
    inner = QPainterPath()
    inner.addEllipse(QPointF(0, 0), hole * 1.22, hole * 1.22)
    frost = frost.subtracted(inner)
    fg = QLinearGradient(QPointF(-r, -r), QPointF(r, r))
    fg.setColorAt(0, frosting.lighter(112))
    fg.setColorAt(1, frosting.darker(108))
    p.setBrush(fg)
    p.drawPath(frost)

    # glossy highlight
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 110), max(1.5, r * 0.07), Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap))
    p.drawArc(QRectF(-r * 0.62, -r * 0.62, r * 1.24, r * 1.24), 100 * 16, 55 * 16)

    # sprinkles on the frosting
    for _ in range(int(9 + r / 6)):
        a = rng.uniform(0, math.tau)
        d = rng.uniform(hole * 1.45, r * 0.70)
        c = rng.choice([s for s in SPRINKLES if s.rgb() != frosting.rgb()])
        draw_sprinkle(p, d * math.cos(a), d * math.sin(a), rng.uniform(0, 180), c,
                      length=r * 0.17, width=r * 0.055)

    # inner edge of the hole
    p.setPen(QPen(DOUGH_DARK.darker(120), max(1.0, r * 0.04)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(0, 0), hole, hole)

    if hat:
        _paint_santa_hat(p, r)
    p.restore()


def _paint_santa_hat(p: QPainter, r):
    p.save()
    p.translate(r * 0.18, -r * 0.80)
    p.rotate(14)
    w = r * 1.05
    p.setPen(Qt.PenStyle.NoPen)
    cone = QPainterPath(QPointF(-w * 0.45, 0))
    cone.cubicTo(QPointF(-w * 0.35, -r * 0.55), QPointF(w * 0.10, -r * 0.85), QPointF(w * 0.62, -r * 0.55))
    cone.cubicTo(QPointF(w * 0.35, -r * 0.45), QPointF(w * 0.35, -r * 0.20), QPointF(w * 0.45, 0))
    cone.closeSubpath()
    rg = QLinearGradient(QPointF(0, -r * 0.8), QPointF(0, 0))
    rg.setColorAt(0, QColor("#ff4b4b"))
    rg.setColorAt(1, QColor("#c81e2b"))
    p.setBrush(rg)
    p.drawPath(cone)
    p.setBrush(QColor("#fff7f0"))
    p.drawRoundedRect(QRectF(-w * 0.55, -r * 0.13, w * 1.10, r * 0.26), r * 0.13, r * 0.13)
    p.drawEllipse(QPointF(w * 0.64, -r * 0.55), r * 0.13, r * 0.13)
    p.restore()


def make_donut_icon(size=256) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    paint_donut(p, size * 0.49, size * 0.47, size * 0.44, FROSTINGS[0], seed=3)
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- widgets
class SprinkleBackground(QWidget):
    """Chocolate backdrop with a seamless sprinkle pattern."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tile = sprinkle_tile(alpha=60, density=26, seed=11)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), CHOC_DARK)
        p.fillRect(self.rect(), QBrush(self.tile))


class Banner(QWidget):
    """Frosted title banner with donuts, like a donut-shop sign."""

    def __init__(self, title="Stock Scanner", subtitle="", parent=None):
        super().__init__(parent)
        self.title = title
        self.subtitle = subtitle
        self.tile = sprinkle_tile(alpha=230, density=30, seed=5)
        self.setMinimumHeight(168)
        self.setMaximumHeight(168)

    def set_title(self, title):
        self.title = title or "Stock Scanner"
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        rect = QRectF(1, -30, w - 2, h + 28)
        shape = QPainterPath()
        shape.addRoundedRect(rect, 34, 34)
        p.setClipPath(shape)
        p.fillRect(self.rect(), CHOC)
        p.fillRect(self.rect(), QBrush(self.tile))
        p.setClipping(False)
        p.setPen(QPen(PINK, 4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(shape)

        # title with chocolate outline and frosting fill
        f = font(40, QFont.Weight.Bold, display=True)
        path = QPainterPath()
        path.addText(0, 0, f, self.title)
        path.setFillRule(Qt.FillRule.WindingFill)
        path = path.simplified()                 # merge overlapping glyph strokes
        br = path.boundingRect()
        size = min(1.0, (w * 0.62) / max(br.width(), 1))
        p.save()
        p.translate(w / 2 - br.width() * size / 2 - br.x() * size, 90 + br.height() * size * 0.30)
        p.scale(size, size)
        p.rotate(-2)
        p.setPen(QPen(OUTLINE, 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(OUTLINE)
        p.drawPath(path.translated(2, 4))
        p.drawPath(path)
        tg = QLinearGradient(QPointF(0, br.top()), QPointF(0, br.bottom()))
        tg.setColorAt(0, QColor("#ff9cc4"))
        tg.setColorAt(1, PINK_HOT)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tg)
        p.drawPath(path)
        p.restore()

        # donuts either side of the title
        half = br.width() * size / 2
        dr = 46
        hat = holiday_hats()
        paint_donut(p, w / 2 - half - dr - 26, 92, dr, FROSTINGS[0], seed=1, hat=hat, tilt=-8)
        paint_donut(p, w / 2 + half + dr + 26, 92, dr, FROSTINGS[0], seed=2, hat=hat, tilt=8)

        if self.subtitle:
            sf = font(10.5, QFont.Weight.ExtraBold)
            p.setFont(sf)
            tw = p.fontMetrics().horizontalAdvance(self.subtitle) + 28
            pill = QRectF(w / 2 - tw / 2, h - 32, tw, 24)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(28, 16, 11, 235))
            p.drawRoundedRect(pill, 12, 12)
            p.setPen(CREAM)
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, self.subtitle)


class Card(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")


class Segmented(QWidget):
    """Pill segmented control (like BTC | Gold)."""
    changed = Signal(str)

    def __init__(self, options, current, parent=None):
        super().__init__(parent)
        self.setObjectName("segmented")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        for label, value in options:
            b = QPushButton(label)
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setChecked(value == current)
            b.clicked.connect(lambda _=False, v=value: self.changed.emit(v))
            self.group.addButton(b)
            self.buttons[value] = b
            lay.addWidget(b)

    def current(self):
        for v, b in self.buttons.items():
            if b.isChecked():
                return v
        return None


def pill_button(text, parent=None, accent=False) -> QPushButton:
    b = QPushButton(text, parent)
    b.setObjectName("pillAccent" if accent else "pill")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


# ---------------------------------------------------------------- table painters
ROW_ALT = QColor(251, 238, 224, 9)
ROW_SELECTED = QColor(255, 111, 165, 70)
ROW_LINE = QColor(77, 51, 40, 150)


class GlazeDelegate(QStyledItemDelegate):
    """Paints rows by hand: alternating chocolate, glaze for new alerts, pink selection."""

    def paint_base(self, painter, opt, index):
        r = opt.rect
        painter.save()
        if opt.features & QStyleOptionViewItem.ViewItemFeature.Alternate:
            painter.fillRect(r, ROW_ALT)
        bg = index.data(Qt.ItemDataRole.BackgroundRole)
        if bg is not None:
            painter.fillRect(r, bg)
        if opt.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(r, ROW_SELECTED)
        painter.setPen(QPen(ROW_LINE, 1))
        painter.drawLine(r.bottomLeft(), r.bottomRight())
        painter.restore()

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        self.paint_base(painter, opt, index)
        if not opt.text:
            return
        painter.save()
        painter.setFont(opt.font)
        col = QColor("white") if opt.state & QStyle.StateFlag.State_Selected and \
            index.data(Qt.ItemDataRole.ForegroundRole) is None else opt.palette.color(QPalette.ColorRole.Text)
        painter.setPen(col)
        rect = opt.rect.adjusted(10, 0, -10, 0)
        text = painter.fontMetrics().elidedText(opt.text, Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, int(opt.displayAlignment) | int(Qt.AlignmentFlag.AlignVCenter), text)
        painter.restore()

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        return QSize(s.width() + 22, max(s.height(), 36))


class ScoreDelegate(GlazeDelegate):
    """Score as a donut ring gauge with the number in the hole."""

    def __init__(self, alert_score_fn, parent=None):
        super().__init__(parent)
        self.alert_score_fn = alert_score_fn

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        self.paint_base(painter, opt, index)
        try:
            score = int(index.data(Qt.ItemDataRole.UserRole))
        except (TypeError, ValueError):
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        d = min(option.rect.height() - 6, 28)
        c = QRectF(option.rect.center().x() - d / 2, option.rect.center().y() - d / 2, d, d)
        alert = self.alert_score_fn()
        col = MINT if score >= alert else GOLD if score >= 6 else CREAM_DIM
        painter.setPen(QPen(QColor(DOUGH_DARK.red(), DOUGH_DARK.green(), DOUGH_DARK.blue(), 150), 5))
        painter.drawEllipse(c.adjusted(2.5, 2.5, -2.5, -2.5))
        pen = QPen(col, 5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(c.adjusted(2.5, 2.5, -2.5, -2.5), 90 * 16, -int(360 * 16 * score / 10))
        painter.setPen(CREAM)
        painter.setFont(font(9.5, QFont.Weight.Bold, display=True))
        painter.drawText(c, Qt.AlignmentFlag.AlignCenter, str(score))
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(44, 34)


class PillarsDelegate(GlazeDelegate):
    """Five little donuts: frosted = pillar met, plain dough ring = missed."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        self.paint_base(painter, opt, index)
        checks = index.data(Qt.ItemDataRole.UserRole + 1)
        if not checks:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r, gap = 6.5, 4
        total_w = 5 * 2 * r + 4 * gap
        x = option.rect.center().x() - total_w / 2 + r - 14
        y = option.rect.center().y()
        met = sum(1 for v in checks if v)
        for ok in checks:
            ring = QPainterPath()
            ring.addEllipse(QPointF(x, y), r, r)
            hole = QPainterPath()
            hole.addEllipse(QPointF(x, y), r * 0.38, r * 0.38)
            ring = ring.subtracted(hole)
            painter.setPen(Qt.PenStyle.NoPen)
            if ok:
                painter.setBrush(DOUGH)
                painter.drawPath(ring)
                frost = QPainterPath()
                frost.addEllipse(QPointF(x, y), r * 0.82, r * 0.82)
                frost = frost.subtracted(hole)
                painter.setBrush(MINT if met == 5 else PINK)
                painter.drawPath(frost)
            else:
                painter.setBrush(QColor(DOUGH_DARK.red(), DOUGH_DARK.green(), DOUGH_DARK.blue(), 90))
                painter.drawPath(ring)
            x += 2 * r + gap
        painter.setPen(MINT if met == 5 else CREAM if met >= 3 else CREAM_DIM)
        painter.setFont(font(9.5, QFont.Weight.Bold, display=True))
        painter.drawText(QRectF(x - r, option.rect.top(), 30, option.rect.height()),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), f"{met}/5")
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(122, 36)


class BiasDelegate(GlazeDelegate):
    """LONG / SHORT as frosted pills."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        self.paint_base(painter, opt, index)
        if text not in ("LONG", "SHORT"):
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        col = MINT if text == "LONG" else PINK
        label = ("\u25B2 " if text == "LONG" else "\u25BC ") + text
        painter.setFont(font(9, QFont.Weight.Black))
        tw = painter.fontMetrics().horizontalAdvance(label) + 18
        r = QRectF(option.rect.center().x() - tw / 2, option.rect.center().y() - 11, tw, 22)
        fill = QColor(col)
        fill.setAlpha(45)
        painter.setPen(QPen(col, 1.4))
        painter.setBrush(fill)
        painter.drawRoundedRect(r, 11, 11)
        painter.setPen(col)
        painter.drawText(r, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(96, 34)


# ---------------------------------------------------------------- app-wide style
def apply(app: QApplication):
    load_fonts()
    app.setStyle("Fusion")
    app.setFont(font(10, QFont.Weight.DemiBold))
    pal = QPalette()
    for role, col in ((QPalette.ColorRole.Window, CHOC_DARK), (QPalette.ColorRole.WindowText, CREAM),
                      (QPalette.ColorRole.Base, CARD), (QPalette.ColorRole.AlternateBase, CHOC),
                      (QPalette.ColorRole.ToolTipBase, CHIP), (QPalette.ColorRole.ToolTipText, CREAM),
                      (QPalette.ColorRole.Text, CREAM), (QPalette.ColorRole.Button, CHIP),
                      (QPalette.ColorRole.ButtonText, CREAM), (QPalette.ColorRole.Highlight, PINK),
                      (QPalette.ColorRole.HighlightedText, QColor("white")),
                      (QPalette.ColorRole.PlaceholderText, CREAM_DIM)):
        pal.setColor(role, col)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, CREAM_DIM)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, CREAM_DIM)
    app.setPalette(pal)
    app.setStyleSheet(STYLESHEET)


STYLESHEET = f"""
* {{ font-family: "{BODY_FONT}"; }}
QMainWindow, QDialog {{ background: {CHOC_DARK.name()}; }}
QToolTip {{ background: {CHIP.name()}; color: {CREAM.name()}; border: 1px solid {PINK.name()};
            border-radius: 8px; padding: 6px; }}

QFrame#card {{ background: {CARD.name()}; border: 2px solid {CARD_EDGE.name()}; border-radius: 22px; }}
QLabel {{ color: {CREAM.name()}; background: transparent; }}
QLabel#cardTitle {{ font-family: "{DISPLAY_FONT}"; font-size: 20px; font-weight: 700; }}
QLabel#cardBadge {{ color: {PINK.name()}; font-family: "{DISPLAY_FONT}"; font-size: 16px; font-weight: 700; }}
QLabel#dim {{ color: {CREAM_DIM.name()}; font-weight: 700; }}
QLabel#sessionPill {{ background: {CHIP.name()}; border: 1px solid {CARD_EDGE.name()}; border-radius: 14px;
                      padding: 4px 14px; font-weight: 800; }}

QWidget#segmented {{ background: {CHIP.name()}; border: 1px solid {CARD_EDGE.name()}; border-radius: 17px; }}
QPushButton#segment {{ background: transparent; color: {CREAM.name()}; border: 0; border-radius: 14px;
                       padding: 5px 16px; font-weight: 800; }}
QPushButton#segment:checked {{ background: {PINK.name()}; color: white; }}
QPushButton#segment:hover:!checked {{ color: {PINK.name()}; }}

QPushButton, QPushButton#pill {{ background: {CHIP.name()}; color: {CREAM.name()}; border: 1px solid {CARD_EDGE.name()};
                       border-radius: 14px; padding: 6px 16px; font-weight: 800; }}
QPushButton:hover {{ border-color: {PINK.name()}; color: white; }}
QPushButton:pressed {{ background: {CARD_EDGE.name()}; }}
QPushButton#pillAccent {{ background: {GOLD.name()}; color: #2a1a10; border: 0; border-radius: 14px;
                          padding: 6px 16px; font-weight: 900; }}
QPushButton#pillAccent:hover {{ background: #ffdf8e; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {CHIP.name()}; color: {CREAM.name()};
        border: 1px solid {CARD_EDGE.name()}; border-radius: 12px; padding: 5px 10px;
        selection-background-color: {PINK.name()}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {PINK.name()}; }}
QComboBox QAbstractItemView {{ background: {CHIP.name()}; color: {CREAM.name()}; border: 1px solid {CARD_EDGE.name()};
        selection-background-color: {PINK.name()}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 16px; border: 0; }}

QCheckBox {{ color: {CREAM.name()}; spacing: 8px; font-weight: 700; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 9px; border: 2px solid {CARD_EDGE.name()};
                        background: {CHIP.name()}; }}
QCheckBox::indicator:checked {{ background: {PINK.name()}; border-color: {PINK.name()}; }}

QTableView {{ background: transparent; alternate-background-color: {rgba(CREAM, 0.035)}; border: 0;
              color: {CREAM.name()}; gridline-color: transparent; font-size: 13px; font-weight: 700;
              selection-background-color: {rgba(PINK, 0.30)}; selection-color: white; outline: 0; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: transparent; color: {CREAM_DIM.name()}; border: 0;
              border-bottom: 2px solid {CARD_EDGE.name()}; padding: 8px 6px; font-weight: 900; font-size: 12px; }}
QHeaderView::section:hover {{ color: {PINK.name()}; }}
QTableCornerButton::section {{ background: transparent; border: 0; }}
QTableWidget {{ background: {CARD.name()}; border: 2px solid {CARD_EDGE.name()}; border-radius: 16px; }}
QListWidget {{ background: {CARD.name()}; color: {CREAM.name()}; border: 2px solid {CARD_EDGE.name()};
               border-radius: 16px; padding: 6px; font-weight: 800; }}
QListWidget::item {{ padding: 5px 8px; border-radius: 8px; }}
QListWidget::item:selected {{ background: {rgba(PINK, 0.35)}; color: white; }}

QTabWidget::pane {{ border: 2px solid {CARD_EDGE.name()}; border-radius: 16px; background: {CARD.name()}; top: -2px; }}
QTabBar::tab {{ background: {CHIP.name()}; color: {CREAM.name()}; border: 1px solid {CARD_EDGE.name()};
               border-radius: 13px; padding: 6px 14px; margin: 0 4px 8px 0; font-weight: 800; }}
QTabBar::tab:selected {{ background: {PINK.name()}; color: white; border-color: {PINK.name()}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px; }}
QScrollBar::handle:vertical {{ background: {CARD_EDGE.name()}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {PINK.name()}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 4px; }}
QScrollBar::handle:horizontal {{ background: {CARD_EDGE.name()}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: transparent; height: 10px; }}
QStatusBar {{ background: transparent; color: {CREAM_DIM.name()}; }}
QStatusBar QLabel {{ color: {CREAM_DIM.name()}; font-weight: 700; padding: 2px 6px; }}
QMenu {{ background: {CHIP.name()}; color: {CREAM.name()}; border: 1px solid {CARD_EDGE.name()}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {PINK.name()}; color: white; }}
QMessageBox QLabel {{ font-weight: 700; }}
"""

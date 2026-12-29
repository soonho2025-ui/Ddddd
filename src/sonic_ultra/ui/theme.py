"""Colours, type and style sheet. One entity keeps one colour everywhere:

original = amber, enhanced = blue, difference = violet.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPainterPath, QPen, QPixmap

BG = "#070b16"
SURFACE = "#0d1326"
RAISED = "#141c36"
LINE = "#1e2743"
TEXT = "#eaf0ff"
DIM = "#9aa6c4"
FAINT = "#6f7b9b"
BLUE = "#3d8bff"
VIOLET = "#8b5cf6"
AMBER = "#c98500"
GOOD = "#0aac23"
WARN = "#f18a59"

MODE_COLORS = {"original": AMBER, "enhanced": BLUE, "difference": VIOLET}
FAMILY = "Pretendard"
ASSETS = (Path(__file__).parent.parent / "assets").as_posix()


def load_fonts() -> None:
    for f in sorted(Path(ASSETS, "fonts").glob("*.otf")):
        QFontDatabase.addApplicationFont(str(f))


def font(px: float, weight: int = 400, tabular: bool = False, spacing: float = 0.0) -> QFont:
    f = QFont(FAMILY)
    f.setPixelSize(round(px))
    f.setWeight(QFont.Weight(weight))
    if tabular:
        f.setFeature(QFont.Tag("tnum"), 1)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + spacing)
    return f


def color(c: str, alpha: float = 1.0) -> QColor:
    q = QColor(c)
    q.setAlphaF(alpha)
    return q


STYLE = f"""
* {{ color: {TEXT}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 6px 8px; }}
QDialog, QMenu {{ background: {SURFACE}; }}
QLabel {{ background: transparent; }}
QLabel[role="dim"] {{ color: {DIM}; }}
QLabel[role="faint"] {{ color: {FAINT}; font-size: 12px; }}
QLabel[role="title"] {{ font-size: 15px; font-weight: 600; }}
QLabel[role="head"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="warn"] {{ color: {WARN}; }}
QPushButton {{ background: rgba(255,255,255,13); border: 1px solid rgba(255,255,255,20); border-radius: 9px; padding: 8px 14px; font-weight: 500; }}
QPushButton:hover {{ background: rgba(255,255,255,24); }}
QPushButton:pressed {{ background: rgba(255,255,255,9); }}
QPushButton:focus {{ border-color: {BLUE}; }}
QPushButton:disabled {{ color: {FAINT}; background: rgba(255,255,255,6); border-color: rgba(255,255,255,10); }}
QPushButton[flat="true"] {{ background: transparent; border-color: transparent; padding: 7px 10px; color: {DIM}; }}
QPushButton[flat="true"]:hover {{ color: {TEXT}; background: rgba(255,255,255,13); }}
QPushButton[flat="true"]:focus {{ border-color: {BLUE}; }}
QPushButton[primary="true"] {{ background: {BLUE}; border-color: {BLUE}; color: #04102a; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: #62a1ff; }}
QPushButton[primary="true"]:disabled {{ background: rgba(61,139,255,40); border-color: transparent; color: {DIM}; }}
QComboBox, QDoubleSpinBox, QSpinBox, QLineEdit {{ background: {BG}; border: 1px solid {LINE}; border-radius: 8px; padding: 6px 10px; min-height: 18px; selection-background-color: {BLUE}; }}
QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus, QLineEdit:focus {{ border-color: {BLUE}; }}
QComboBox::drop-down {{ border: 0; width: 28px; }}
QComboBox::down-arrow {{ image: url("{ASSETS}/chevron.png"); width: 16px; height: 16px; }}
QComboBox QAbstractItemView {{ background: {RAISED}; border: 1px solid {LINE}; outline: 0; padding: 4px; selection-background-color: rgba(61,139,255,70); }}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; }}
QDoubleSpinBox[compact="true"] {{ padding: 2px 6px; font-size: 12px; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 0; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,34); border-radius: 4px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(255,255,255,60); }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; height: 0; width: 0; }}
QTableWidget {{ background: {BG}; border: 1px solid {LINE}; border-radius: 10px; gridline-color: {LINE}; }}
QTableWidget::item {{ padding: 6px 8px; }}
QTableWidget::item:selected {{ background: rgba(61,139,255,60); color: {TEXT}; }}
QHeaderView, QHeaderView::section {{ background: {BG}; color: {DIM}; border: 0; padding: 7px 8px; font-weight: 400; }}
QProgressBar {{ background: {LINE}; border: 0; border-radius: 3px; height: 6px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {BLUE}; border-radius: 3px; }}
QMenu {{ border: 1px solid {LINE}; padding: 6px; }}
QMenu::item {{ padding: 8px 22px 8px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: rgba(61,139,255,60); }}
QCheckBox {{ spacing: 9px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {FAINT}; border-radius: 5px; background: {BG}; }}
QCheckBox::indicator:checked {{ background: {BLUE}; border-color: {BLUE}; image: url("{ASSETS}/check.png"); }}
QCheckBox::indicator:focus {{ border-color: {TEXT}; }}
QCheckBox:disabled {{ color: {FAINT}; }}
"""


def icon(name: str, size: int = 18, tint: str = TEXT) -> QIcon:
    scale = 3
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size * scale / 24, size * scale / 24)
    draw_icon(p, name, QColor(tint))
    p.end()
    pm.setDevicePixelRatio(scale)
    return QIcon(pm)


def draw_icon(p: QPainter, name: str, tint: QColor) -> None:
    """Icons on a 24 x 24 grid."""
    p.setPen(QPen(tint, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()

    def poly(*pts, close=False) -> None:
        path.moveTo(*pts[0])
        for q in pts[1:]:
            path.lineTo(*q)
        if close:
            path.closeSubpath()

    if name == "play":
        poly((8, 5), (19, 12), (8, 19), close=True)
        p.setBrush(tint)
    elif name == "pause":
        p.setBrush(tint)
        p.drawRoundedRect(QRectF(7, 5.5, 3, 13), 1, 1)
        p.drawRoundedRect(QRectF(14, 5.5, 3, 13), 1, 1)
    elif name == "volume":
        poly((4, 9.5), (8, 9.5), (12, 6), (12, 18), (8, 14.5), (4, 14.5), close=True)
        path.moveTo(15.5, 9)
        path.quadTo(18, 12, 15.5, 15)
        path.moveTo(18, 6.5)
        path.quadTo(22, 12, 18, 17.5)
    elif name == "loop":
        poly((17, 3.5), (20, 6.5), (17, 9.5))
        path.moveTo(20, 6.5)
        path.lineTo(8, 6.5)
        path.quadTo(4, 6.5, 4, 11)
        poly((7, 20.5), (4, 17.5), (7, 14.5))
        path.moveTo(4, 17.5)
        path.lineTo(16, 17.5)
        path.quadTo(20, 17.5, 20, 13)
    elif name == "chevron":
        poly((7, 10), (12, 15), (17, 10))
    elif name == "close":
        poly((6, 6), (18, 18))
        poly((18, 6), (6, 18))
    elif name == "check":
        poly((5, 12.5), (10, 17), (19, 7.5))
    elif name == "alert":
        poly((12, 6), (12, 13))
        p.drawPoint(QPointF(12, 17.5))
    p.drawPath(path)


def app_icon() -> QIcon:
    pm = QPixmap(256, 256)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(SURFACE))
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)
    for i, h in enumerate((44, 96, 150, 78, 120, 52)):
        p.setBrush(QColor(BLUE if i % 5 else VIOLET))
        p.drawRoundedRect(QRectF(48 + i * 28, 128 - h / 2, 16, h), 8, 8)
    p.end()
    return QIcon(pm)

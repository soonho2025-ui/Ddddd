"""Small hand-drawn controls."""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QVBoxLayout,
    QWidget,
)

from . import theme as T

AA = QPainter.RenderHint.Antialiasing


class Panel(QFrame):
    """Translucent sheet with a light edge on top."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(18, 16, 18, 16)
        self.box.setSpacing(10)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        g = QLinearGradient(0, 0, 0, min(180.0, r.height()))
        g.setColorAt(0, T.color("#1b2547", 0.72))
        g.setColorAt(1, T.color(T.SURFACE, 0.72))
        p.setBrush(g)
        edge = QLinearGradient(0, 0, 0, r.height())
        edge.setColorAt(0, T.color("#ffffff", 0.13))
        edge.setColorAt(1, T.color("#ffffff", 0.05))
        p.setPen(QPen(edge, 1))
        p.drawRoundedRect(r, 14, 14)


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def button(text: str, on_click=None, flat: bool = False, primary: bool = False, icon: str = "") -> QPushButton:
    w = QPushButton(text)
    if flat:
        w.setProperty("flat", "true")
    if primary:
        w.setProperty("primary", "true")
    if icon:
        w.setIcon(T.icon(icon, tint=T.DIM if flat else T.TEXT))
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click:
        w.clicked.connect(lambda _=False: on_click())
    return w


def row(*items, spacing: int = 8) -> QHBoxLayout:
    """Horizontal layout; ``None`` adds a stretch."""
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in items:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


def clear(layout) -> None:
    while layout.count():
        it = layout.takeAt(0)
        if it.widget():
            it.widget().hide()
            it.widget().deleteLater()
        elif it.layout():
            clear(it.layout())


class Switch(QAbstractButton):
    def __init__(self, text: str = "", checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setText(text)
        self.setAccessibleName(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._t = float(checked)
        self._anim = QPropertyAnimation(self, b"pos_t", self, duration=140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._move)
        self.setFont(T.font(13, 500))

    def _move(self, on: bool) -> None:
        self._anim.stop()
        if not self.isVisible():
            self.pos_t = float(on)
            return
        self._anim.setEndValue(float(on))
        self._anim.start()

    def _get(self) -> float:
        return self._t

    def _set(self, v: float) -> None:
        self._t = v
        self.update()

    pos_t = Property(float, _get, _set)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def sizeHint(self) -> QSize:
        w = 34 + (10 + self.fontMetrics().horizontalAdvance(self.text()) if self.text() else 0)
        return QSize(w + 2, 24)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        if not self.isEnabled():
            p.setOpacity(0.4)
        r = QRectF(1, self.height() / 2 - 9, 32, 18)
        p.setPen(QPen(T.color(T.TEXT if self.hasFocus() else "#ffffff", 0.9 if self.hasFocus() else 0.10), 1))
        off, on = T.color("#2a3458"), T.color(T.BLUE)
        mix = T.color("#000000")
        mix.setRgbF(*[a + (b - a) * self._t for a, b in zip(off.getRgbF()[:3], on.getRgbF()[:3], strict=True)])
        p.setBrush(mix)
        p.drawRoundedRect(r, 9, 9)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.color(T.TEXT))
        p.drawEllipse(QPointF(r.x() + 9 + 14 * self._t, r.center().y()), 6.5, 6.5)
        if self.text():
            p.setPen(T.color(T.TEXT))
            p.drawText(QRectF(43, 0, self.width() - 43, self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())


class Slider(QSlider):
    """Horizontal slider with a filled track and optional marks.

    ``limit`` (0..1) greys out the range beyond the measured safe limit.
    """

    def __init__(self, lo: float = 0.0, hi: float = 1.0, value: float = 0.0, steps: int = 200, big: bool = False) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self._lo, self._hi = lo, hi
        self.setRange(0, steps)
        self.setSingleStep(max(1, steps // 100))
        self.setPageStep(max(1, steps // 10))
        self._big = big
        self.limit = 1.0
        self.marks: list[float] = []
        self.tint = T.BLUE
        self.setMinimumWidth(60)
        self.setMinimumHeight(30 if big else 22)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_real(value)

    @property
    def real(self) -> float:
        return self._lo + (self._hi - self._lo) * self.value() / self.maximum()

    def set_real(self, v: float) -> None:
        self.setValue(round((v - self._lo) / (self._hi - self._lo) * self.maximum()))

    def wheelEvent(self, e) -> None:
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()  # scrolling a panel must not change settings

    def _span(self) -> tuple[float, float]:
        r = 10.0 if self._big else 7.0
        return r + 1, self.width() - r - 1

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self._drag(e.position().x())
            self.setFocus()
            e.accept()

    def mouseMoveEvent(self, e) -> None:
        if self.isSliderDown():
            self._drag(e.position().x())

    def mouseReleaseEvent(self, _e) -> None:
        self.setSliderDown(False)

    def _drag(self, x: float) -> None:
        a, b = self._span()
        self.setValue(round(min(1.0, max(0.0, (x - a) / (b - a))) * self.maximum()))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        if not self.isEnabled():
            p.setOpacity(0.4)
        a, b = self._span()
        y, h = self.height() / 2, 6.0 if self._big else 4.0
        x = a + (b - a) * self.value() / max(1, self.maximum())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.color("#2a3458"))
        p.drawRoundedRect(QRectF(a, y - h / 2, b - a, h), h / 2, h / 2)
        zero = a
        if self._lo < 0 < self._hi:
            zero = a + (b - a) * -self._lo / (self._hi - self._lo)
        if self._big:
            g = QLinearGradient(a, 0, b, 0)
            g.setColorAt(0, T.color(T.BLUE))
            g.setColorAt(1, T.color(T.VIOLET))
            p.setBrush(g)
        else:
            p.setBrush(T.color(self.tint))
        p.drawRoundedRect(QRectF(min(zero, x), y - h / 2, abs(x - zero), h), h / 2, h / 2)
        if self.limit < 0.999:
            lx = a + (b - a) * self.limit
            p.setBrush(T.color(T.BG, 0.55))
            p.drawRect(QRectF(lx, y - h / 2, b - lx, h))
            p.setBrush(T.color(T.WARN))
            p.drawRoundedRect(QRectF(lx - 1, y - h / 2 - 3, 2, h + 6), 1, 1)
        for m in self.marks:
            p.setBrush(T.color(T.DIM))
            p.drawRoundedRect(QRectF(a + (b - a) * m - 1, y + h / 2 + 4, 2, 5), 1, 1)
        r = 10.0 if self._big else 7.0
        p.setBrush(T.color(T.TEXT))
        p.setPen(QPen(T.color(T.BLUE if self.hasFocus() else T.BG), 2))
        p.drawEllipse(QPointF(x, y), r - 1, r - 1)

    def initStyleOption(self, option: QStyleOptionSlider) -> None:
        super().initStyleOption(option)
        option.subControls = QStyle.SubControl.SC_None


class Segments(QWidget):
    """Mutually exclusive choices in one track."""

    picked = Signal(str)

    def __init__(self, items: list[tuple[str, str]], value: str, colors: dict[str, str] | None = None, height: int = 36) -> None:
        super().__init__()
        self.items = items
        self.value = value
        self.colors = colors or {}
        self.disabled: set[str] = set()
        self._x = float([k for k, _ in items].index(value))
        self._anim = QPropertyAnimation(self, b"thumb", self, duration=150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setFont(T.font(13, 600))
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def _get(self) -> float:
        return self._x

    def _set(self, v: float) -> None:
        self._x = v
        self.update()

    thumb = Property(float, _get, _set)

    def sizeHint(self) -> QSize:
        w = max(self.fontMetrics().horizontalAdvance(t) for _, t in self.items) + 26
        return QSize(w * len(self.items) + 6, self.height())

    minimumSizeHint = sizeHint

    def set_value(self, key: str) -> None:
        if key == self.value:
            return
        self.value = key
        self._anim.stop()
        self._anim.setEndValue(float([k for k, _ in self.items].index(key)))
        self._anim.start()
        self.setAccessibleName(dict(self.items)[key])

    def choose(self, key: str) -> None:
        if key not in self.disabled and key != self.value:
            self.set_value(key)
            self.picked.emit(key)

    def set_disabled(self, keys: set[str]) -> None:
        self.disabled = keys
        self.update()

    def mousePressEvent(self, e) -> None:
        w = (self.width() - 6) / len(self.items)
        i = min(len(self.items) - 1, max(0, int((e.position().x() - 3) / w)))
        self.choose(self.items[i][0])

    def keyPressEvent(self, e) -> None:
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(Qt.Key(e.key()))
        if step is None:
            super().keyPressEvent(e)
            return
        keys = [k for k, _ in self.items if k not in self.disabled]
        if self.value in keys:
            self.choose(keys[(keys.index(self.value) + step) % len(keys)])

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(T.color(T.BLUE) if self.hasFocus() else T.color("#ffffff", 0.08), 1))
        p.setBrush(T.color(T.BG, 0.75))
        p.drawRoundedRect(r, 10, 10)
        w = (self.width() - 6) / len(self.items)
        tint = T.color(self.colors.get(self.value, T.BLUE))
        p.setPen(QPen(tint, 1))
        fill = T.color(tint.name(), 0.24)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(3.5 + self._x * w, 3.5, w - 1, self.height() - 7), 7.5, 7.5)
        for i, (k, t) in enumerate(self.items):
            p.setPen(T.color(T.FAINT, 0.6) if k in self.disabled else T.color(T.TEXT if k == self.value else T.DIM))
            p.drawText(QRectF(3 + i * w, 0, w, self.height()), Qt.AlignmentFlag.AlignCenter, t)


class EnhanceButton(QAbstractButton):
    """The one big action. Shows progress inside itself while working."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.setText(text)
        self.setMinimumHeight(58)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(T.font(17, 600, spacing=4))
        self.progress: float | None = None
        self.caption = ""
        self._hover = 0.0
        self._anim = QPropertyAnimation(self, b"glow", self, duration=180)

    def _get(self) -> float:
        return self._hover

    def _set(self, v: float) -> None:
        self._hover = v
        self.update()

    glow = Property(float, _get, _set)

    def event(self, e) -> bool:
        if e.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self._anim.stop()
            self._anim.setEndValue(1.0 if e.type() == QEvent.Type.HoverEnter else 0.0)
            self._anim.start()
        return super().event(e)

    def sizeHint(self) -> QSize:
        return QSize(260, 58)

    def set_progress(self, value: float | None, caption: str = "") -> None:
        self.progress, self.caption = value, caption
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        g = QLinearGradient(r.topLeft(), r.topRight())
        busy = self.progress is not None
        on = self.isEnabled()
        for at, c in ((0.0, "#2b74ee"), (1.0, "#7647ea")):
            g.setColorAt(at, T.color(c, (0.28 if busy else 1.0) if on else 0.18))
        p.setPen(QPen(T.color("#ffffff", (0.9 if self.hasFocus() else 0.16 + 0.24 * self._hover) if on else 0.06), 1))
        p.setBrush(g)
        p.drawRoundedRect(r, 14, 14)
        if busy:
            p.save()
            p.setClipRect(QRectF(r.x(), r.y(), r.width() * self.progress, r.height()))
            for at, c in ((0.0, "#2b74ee"), (1.0, "#7647ea")):
                g.setColorAt(at, T.color(c))
            p.setBrush(g)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, 14, 14)
            p.restore()
        elif self._hover > 0 and on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.color("#ffffff", (0.02 if self.isDown() else 0.08) * self._hover))
            p.drawRoundedRect(r, 14, 14)
        p.setPen(T.color(T.TEXT if on else T.FAINT))
        if busy:
            p.setFont(T.font(14, 600))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.caption)
        else:
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())


class RoundButton(QAbstractButton):
    def __init__(self, name: str, size: int = 44, tip: str = "") -> None:
        super().__init__()
        self.name = name
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.setAccessibleName(tip)

    def set_name(self, name: str, tip: str) -> None:
        if name != self.name:
            self.name = name
            self.setToolTip(tip)
            self.setAccessibleName(tip)
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        on = self.isEnabled()
        p.setPen(QPen(T.color(T.BLUE), 2) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(T.color(T.TEXT, (1.0 if not self.underMouse() else 0.88) if on else 0.18))
        p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        s = self.width() * 0.5 / 24
        p.translate(self.width() / 4, self.height() / 4)
        p.scale(s, s)
        T.draw_icon(p, self.name, T.color(T.BG))

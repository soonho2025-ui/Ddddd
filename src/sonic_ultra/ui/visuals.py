"""Waveform, spectrum, spectrogram, vectorscope and meters."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, QSettings, Qt, Signal
from PySide6.QtGui import QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from . import theme as T
from .live import F_HI, F_LO, Live

AA = QPainter.RenderHint.Antialiasing
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
CENTER = Qt.AlignmentFlag.AlignCenter


def gpu_wanted() -> bool:
    return QSettings().value("gpu", False, bool)


class _Raster(QWidget):
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        self.draw(p)
        p.end()


def _canvas() -> type:
    """OpenGL-backed drawing when the user asked for it and the driver has it."""
    if not gpu_wanted():
        return _Raster
    try:
        from PySide6.QtOpenGLWidgets import QOpenGLWidget
    except ImportError:
        return _Raster

    class _Gl(QOpenGLWidget):
        def paintGL(self) -> None:
            p = QPainter(self)
            p.setRenderHint(AA)
            p.fillRect(self.rect(), T.color(T.SURFACE))
            self.draw(p)
            p.end()

    return _Gl


Canvas = _canvas()


def mmss(s: float, tenths: bool = False) -> str:
    s = max(0.0, s)
    return f"{int(s) // 60}:{int(s) % 60:02d}" + (f".{int(s * 10) % 10}" if tenths else "")


def hz(f: float) -> str:
    return f"{f / 1000:g}k" if f >= 1000 else f"{f:g}"


class TimeRange(QObject):
    """Visible part of the song, shared by waveform and spectrogram."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.total = 0.0
        self.a = self.b = 0.0

    def reset(self, total: float) -> None:
        self.total, self.a, self.b = total, 0.0, total
        self.changed.emit()

    def zoom(self, factor: float, at: float) -> None:
        span = float(np.clip((self.b - self.a) * factor, min(0.05, self.total), self.total))
        ratio = (at - self.a) / max(self.b - self.a, 1e-9)
        self._place(at - ratio * span, span)

    def pan(self, seconds: float) -> None:
        self._place(self.a + seconds, self.b - self.a)

    def follow(self, t: float) -> None:
        """Turn the page when the playhead leaves the view."""
        span = self.b - self.a
        if span < self.total * 0.999 and not self.a <= t <= self.b:
            self._place(t - span * 0.05, span)

    def _place(self, a: float, span: float) -> None:
        self.a = float(np.clip(a, 0, max(0.0, self.total - span)))
        self.b = self.a + span
        self.changed.emit()


class TimeCanvas(Canvas):
    """Common mouse behaviour of the two time displays."""

    sought = Signal(float)
    looped = Signal(object)  # (start, end) seconds or None

    def __init__(self, time: TimeRange) -> None:
        super().__init__()
        self.time = time
        self.head = 0.0
        self.loop: tuple[float, float] | None = None
        self._from: float | None = None
        self._cache: QPixmap | None = None
        time.changed.connect(self.refresh)
        self.setMouseTracking(True)

    def refresh(self) -> None:
        self._cache = None
        self.update()

    def resizeEvent(self, e) -> None:
        self._cache = None
        super().resizeEvent(e)

    def set_head(self, t: float) -> None:
        if abs(self._x(t) - self._x(self.head)) > 0.3:
            self.head = t
            self.update()

    def _x(self, t: float) -> float:
        return (t - self.time.a) / max(self.time.b - self.time.a, 1e-9) * self.width()

    def _t(self, x: float) -> float:
        return float(np.clip(self.time.a + x / max(1, self.width()) * (self.time.b - self.time.a), 0, self.time.total))

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton or not self.time.total:
            return
        t = self._t(e.position().x())
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._from = t
        else:
            self.sought.emit(t)

    def mouseMoveEvent(self, e) -> None:
        if not e.buttons() & Qt.MouseButton.LeftButton:
            return
        t = self._t(e.position().x())
        if self._from is not None:
            self.loop = (min(self._from, t), max(self._from, t))
            self.update()
        else:
            self.sought.emit(t)

    def mouseReleaseEvent(self, _e) -> None:
        if self._from is not None:
            self._from = None
            if self.loop and self.loop[1] - self.loop[0] < 0.05:
                self.loop = None
            self.looped.emit(self.loop)

    def mouseDoubleClickEvent(self, _e) -> None:
        self.looped.emit(None)

    def wheelEvent(self, e) -> None:
        d = e.angleDelta()
        if abs(d.x()) > abs(d.y()):
            self.time.pan(-d.x() / 120 * (self.time.b - self.time.a) * 0.08)
        elif d.y():
            self.time.zoom(0.8 ** (d.y() / 120), self._t(e.position().x()))
        e.accept()


class WaveView(TimeCanvas):
    TOP, BOTTOM = 26, 20

    def __init__(self, time: TimeRange) -> None:
        super().__init__(time)
        self.setMinimumHeight(150)
        self.mode = "original"
        self.sections: list = []
        self._sources: dict[str, tuple] = {}
        self._shape: QPixmap | None = None
        self.preview: tuple[float, float] | None = None
        self.setAccessibleName(tr("ui.waveform"))
        self.setToolTip(tr("ui.wave_help"))

    def set_sources(self, sources: dict[str, tuple], sections: list, preview: tuple[float, float] | None) -> None:
        """``sources[mode] = (store or None, hop, minima, maxima)``."""
        self._sources, self.sections, self.preview = sources, sections, preview
        self.refresh()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.refresh()

    def _envelope(self, mode: str, cols: int) -> tuple[np.ndarray, np.ndarray] | None:
        src = self._sources.get(mode)
        if src is None or cols < 2:
            return None
        store, hop, lo, hi = src
        sr = self._sources["original"][0].sr
        edges = np.linspace(self.time.a * sr, self.time.b * sr, cols + 1)
        if store is not None and (edges[-1] - edges[0]) / cols < hop:
            a, b = int(edges[0]), min(store.frames, int(edges[-1]) + 2)
            x = store.data[a:b].mean(axis=1)
            idx = np.clip(edges[:-1].astype(int) - a, 0, max(0, x.size - 1))
            low, high = np.minimum.reduceat(x, idx), np.maximum.reduceat(x, idx)
        else:
            if lo is None or lo.size == 0:
                return None
            idx = np.clip((edges[:-1] / hop).astype(int), 0, lo.size - 1)
            low, high = np.minimum.reduceat(lo, idx), np.maximum.reduceat(hi, idx)
        return np.minimum(low, high), np.maximum(low, high)

    def _full_scale(self) -> float:
        """Level that touches the edge. Original and enhanced share it: one height, one level."""
        if self.mode == "difference":
            return max(1e-4, self._loudest("difference"))
        return max(0.05, self._loudest("original"), self._loudest("enhanced"))

    def _loudest(self, mode: str) -> float:
        _, _, lo, hi = self._sources.get(mode) or (None, 0, None, None)
        if lo is None or not lo.size:
            return 0.0
        return float(max(-lo.min(), hi.max()))

    def _blank(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        return pm

    def _render(self) -> tuple[QPixmap, QPixmap]:
        """The curve and, separately, its labels."""
        w, h = self.width(), self.height()
        shape, pm = self._blank(), self._blank()
        p = QPainter(shape)
        p.setRenderHint(AA)
        y0, y1 = self.TOP, h - self.BOTTOM
        mid, amp = (y0 + y1) / 2, (y1 - y0) / 2
        env = self._envelope(self.mode, w)
        peak = self._full_scale()
        if self.preview and self.mode != "original":
            ghost = self._envelope("original", w)  # the part that has not been rendered yet
            if ghost is not None:
                p.setOpacity(0.3)
                self._fill(p, *ghost, T.AMBER, mid, amp / peak, y0, y1)
                p.setOpacity(1.0)
                a, b = (self._x(t) for t in self.preview)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
                p.fillRect(QRectF(a, y0, b - a, y1 - y0), Qt.GlobalColor.transparent)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                p.setClipRect(QRectF(a, y0, b - a, y1 - y0))
        if env is not None:
            self._fill(p, *env, T.MODE_COLORS[self.mode], mid, amp / peak, y0, y1)
        p.end()
        p = QPainter(pm)
        p.setRenderHint(AA)
        self._ruler(p, h)
        p.setFont(T.font(12, 500))
        for s in self.sections:
            x = self._x(s.start)
            if self._x(s.end) < 0 or x > w:
                continue
            p.setPen(QPen(T.color("#ffffff", 0.12), 1))
            if x > 1:
                p.drawLine(QPointF(x, 6), QPointF(x, y1))
            room = min(self._x(s.end), w) - max(x, 0) - 14
            text = p.fontMetrics().elidedText(tr(f"section.{s.label}"), Qt.TextElideMode.ElideRight, int(room))
            if len(text) > 1:
                p.setPen(T.color(T.DIM))
                p.drawText(QRectF(max(x, 0) + 8, 4, room, 18), LEFT, text)
        if self.mode == "difference" and env is not None:
            p.setPen(T.color(T.DIM))
            p.drawText(QRectF(0, 4, w - 8, 18), RIGHT, tr("ui.zoomed", times=1 / peak))
        p.end()
        return shape, pm

    @staticmethod
    def _fill(p: QPainter, low, high, c: str, mid: float, scale: float, y0: float, y1: float) -> None:
        top = np.minimum(mid - high * scale * 0.96, mid - 0.5)
        bottom = np.maximum(mid - low * scale * 0.96, mid + 0.5)
        xs = np.arange(low.size) + 0.5
        poly = QPolygonF([QPointF(x, y) for x, y in zip(xs, top, strict=True)]
                         + [QPointF(x, y) for x, y in zip(xs[::-1], bottom[::-1], strict=True)])  # fmt: skip
        g = QLinearGradient(0, y0, 0, y1)
        light = T.color(c).lighter(135)
        g.setColorAt(0, light)
        g.setColorAt(0.5, T.color(c))
        g.setColorAt(1, light)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawPolygon(poly)

    def _ruler(self, p: QPainter, h: int) -> None:
        span = self.time.b - self.time.a
        if span <= 0:
            return
        steps = (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600)
        step = next((s for s in steps if span / s <= max(2, self.width() / 90)), 1200)
        p.setFont(T.font(11, tabular=True))
        t = np.ceil(self.time.a / step) * step
        while t <= self.time.b:
            x = self._x(t)
            if 14 < x < self.width() - 14:
                p.setPen(T.color(T.FAINT))
                text = mmss(t) if step >= 1 else f"{mmss(t)}.{round(t % 1 * 100):02d}"
                p.drawText(QRectF(x - 30, h - 17, 60, 16), CENTER, text)
            t += step

    def draw(self, p: QPainter) -> None:
        if not self.time.total:
            return
        if self._cache is None:
            self._shape, self._cache = self._render()
        p.drawPixmap(0, 0, self._cache)
        y0, y1 = self.TOP, self.height() - self.BOTTOM
        x = self._x(self.head)
        p.save()
        p.setClipRect(QRectF(0, 0, x, self.height()))
        p.drawPixmap(0, 0, self._shape)
        p.setClipRect(QRectF(x, 0, self.width(), self.height()))
        p.setOpacity(0.5)
        p.drawPixmap(0, 0, self._shape)
        p.restore()
        span = self.loop
        if span:
            a, b = self._x(span[0]), self._x(span[1])
            p.fillRect(QRectF(a, y0, b - a, y1 - y0), T.color("#ffffff", 0.08))
            p.setPen(QPen(T.color("#ffffff", 0.55), 1))
            p.drawLine(QPointF(a, y0), QPointF(a, y1))
            p.drawLine(QPointF(b, y0), QPointF(b, y1))
        p.setPen(QPen(T.color(T.TEXT), 1.5))
        p.drawLine(QPointF(x, y0 - 4), QPointF(x, y1 + 2))


def _ramp(stops: list[tuple[float, str]]) -> np.ndarray:
    at = np.linspace(0, 1, 256)
    rgb = np.array([T.color(c).getRgb()[:3] for _, c in stops], float)
    return np.stack([np.interp(at, [s for s, _ in stops], rgb[:, i]) for i in range(3)], 1).astype(np.uint8)


class SpectrogramView(TimeCanvas):
    """Energy over time; in difference mode, what was raised or lowered."""

    LEVEL = _ramp([(0, "#0a1020"), (0.35, "#12306b"), (0.7, "#3d8bff"), (1, "#e6f0ff")])
    CHANGE = _ramp([(0, "#f0ab2e"), (0.3, "#8a5c00"), (0.5, "#141c30"), (0.7, "#1f5fc4"), (1, "#7db4ff")])

    def __init__(self, time: TimeRange) -> None:
        super().__init__(time)
        self.setMinimumHeight(110)
        self._images: dict[str, QImage] = {}
        self._freqs = np.array([20.0, 20000.0])
        self.mode = "original"
        self.setAccessibleName(tr("ui.spectrogram"))

    def set_analysis(self, before, after, shift_db: float) -> None:
        self._images = {}
        if before is not None:
            a = before.spectral.spectrogram
            top = float(np.percentile(a, 99.7)) if a.size else 0.0
            level = lambda s: self._image((s - top + 75) / 80, self.LEVEL)  # noqa: E731
            self._freqs = before.spectral.spectrogram_freqs
            self._images["original"] = level(a)
            if after is not None and after.spectral.spectrogram.shape == a.shape:
                b = after.spectral.spectrogram + shift_db
                self._images["enhanced"] = level(b)
                heard = np.clip((np.maximum(a, b) - top + 80) / 15, 0, 1)  # inaudible cells stay neutral
                self._images["difference"] = self._image((b - a) * heard / 12 + 0.5, self.CHANGE)
        self.update()

    @staticmethod
    def _image(v: np.ndarray, ramp: np.ndarray) -> QImage:
        rgb = ramp[np.clip(v[::-1] * 255, 0, 255).astype(np.uint8)]
        h, w = rgb.shape[:2]
        return QImage(rgb.tobytes(), w, h, 3 * w, QImage.Format.Format_RGB888).copy()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.update()

    def draw(self, p: QPainter) -> None:
        im = self._images.get(self.mode) or self._images.get("original")
        if im is None or not self.time.total:
            return
        w, h = self.width(), self.height()
        k = im.width() / self.time.total
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, w, h), im, QRectF(self.time.a * k, 0, (self.time.b - self.time.a) * k, im.height()))
        lf = np.log(self._freqs)
        p.setFont(T.font(11, tabular=True))
        for f in (100, 1000, 10000):
            y = h - (np.log(f) - lf[0]) / (lf[-1] - lf[0]) * h
            box = QRectF(6, y - 8, 30, 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.color(T.BG, 0.6))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(T.color(T.TEXT))
            p.drawText(box, CENTER, hz(f))
        if self.mode == "difference" and "difference" in self._images:
            text = tr("ui.change_scale")
            tw = p.fontMetrics().horizontalAdvance(text) + 14
            box = QRectF(w - tw - 6, 6, tw, 18)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.color(T.BG, 0.7))
            p.drawRoundedRect(box, 4, 4)
            p.setPen(T.color(T.TEXT))
            p.drawText(box, CENTER, text)
        p.setPen(QPen(T.color(T.TEXT, 0.9), 1.5))
        x = self._x(self.head)
        p.drawLine(QPointF(x, 0), QPointF(x, h))


class SpectrumView(Canvas):
    LO, HI = -82.0, -6.0

    def __init__(self, live: Live) -> None:
        super().__init__()
        self.live = live
        self.mode = "original"
        self.setMinimumHeight(150)
        self._hover: float | None = None
        self.setMouseTracking(True)
        self.setAccessibleName(tr("ui.spectrum"))

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.update()

    def mouseMoveEvent(self, e) -> None:
        self._hover = e.position().x()
        self.update()

    def leaveEvent(self, _e) -> None:
        self._hover = None
        self.update()

    def draw(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        left, bottom = 34, 20
        pw, ph = w - left - 4, h - bottom - 6
        fx = lambda f: left + np.log(f / F_LO) / np.log(F_HI / F_LO) * pw  # noqa: E731
        fy = lambda d: 6 + (self.HI - np.clip(d, self.LO, self.HI)) / (self.HI - self.LO) * ph  # noqa: E731
        p.setFont(T.font(11, tabular=True))
        for d in range(-80, -5, 20):
            y = fy(d)
            p.setPen(QPen(T.color(T.LINE), 1))
            p.drawLine(QPointF(left, y), QPointF(w - 4, y))
            p.setPen(T.color(T.FAINT))
            p.drawText(QRectF(0, y - 8, left - 6, 16), RIGHT, str(d))
        for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000):
            p.setPen(T.color(T.FAINT))
            p.drawText(QRectF(fx(f) - 20, h - 16, 40, 16), CENTER, hz(f))
        curves = self.live.curves
        if not curves:
            return
        xs = fx(self.live.freqs)
        order = ["original", "enhanced"] if self.mode != "difference" else ["original", "difference"]
        order.sort(key=lambda k: k == self.mode)
        for k in order:
            if k not in curves:
                continue
            path = QPainterPath()
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in zip(xs, fy(curves[k]), strict=True)]))
            active = k == self.mode
            c = T.MODE_COLORS[k]
            if active:
                area = QPainterPath(path)
                area.lineTo(xs[-1], 6 + ph)
                area.lineTo(xs[0], 6 + ph)
                area.closeSubpath()
                g = QLinearGradient(0, 6, 0, 6 + ph)
                g.setColorAt(0, T.color(c, 0.42))
                g.setColorAt(1, T.color(c, 0.03))
                p.fillPath(area, g)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(T.color(c, 1.0 if active else 0.75), 2 if active else 1.4))
            p.drawPath(path)
        if self._hover is not None and left <= self._hover <= w - 4:
            self._readout(p, xs, order, curves, w, h - bottom)

    def _readout(self, p: QPainter, xs, order, curves, w: int, y1: int) -> None:
        i = int(np.argmin(np.abs(xs - self._hover)))
        p.setPen(QPen(T.color(T.DIM, 0.6), 1))
        p.drawLine(QPointF(xs[i], 6), QPointF(xs[i], y1))
        f = self.live.freqs[i]
        lines = [(None, f"{f:.0f} Hz" if f < 1000 else f"{f / 1000:.2f} kHz")]
        lines += [(T.MODE_COLORS[k], f"{curves[k][i]:.1f} dB  {tr('ab.' + k)}") for k in order if k in curves]
        p.setFont(T.font(12, 500, tabular=True))
        bw = max(p.fontMetrics().horizontalAdvance(t) for _, t in lines) + 36
        bx = xs[i] + 10 if xs[i] + bw + 14 < w else xs[i] - bw - 10
        p.setPen(QPen(T.color(T.LINE), 1))
        p.setBrush(T.color(T.BG, 0.94))
        p.drawRoundedRect(QRectF(bx, 12, bw, 18 * len(lines) + 12), 8, 8)
        for j, (c, t) in enumerate(lines):
            y = 18 + 18 * j
            if c:
                p.setPen(QPen(T.color(c), 2))
                p.drawLine(QPointF(bx + 10, y + 9), QPointF(bx + 20, y + 9))
            p.setPen(T.color(T.TEXT if c else T.DIM))
            p.drawText(QRectF(bx + (26 if c else 10), y, bw, 18), LEFT, t)


class VectorView(Canvas):
    def __init__(self, live: Live) -> None:
        super().__init__()
        self.live = live
        self.mode = "original"
        self.setMinimumSize(130, 150)
        self.setAccessibleName(tr("ui.vectorscope"))

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.update()

    def draw(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        size = min(w - 8, h - 46)
        cx, cy, r = w / 2, (h - 38) / 2, size / 2
        p.setPen(QPen(T.color(T.LINE), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF([QPointF(cx, cy - r), QPointF(cx + r, cy), QPointF(cx, cy + r), QPointF(cx - r, cy)]))
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))
        p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
        p.setFont(T.font(11))
        p.setPen(T.color(T.FAINT))
        p.drawText(QRectF(cx - r * 0.75 - 16, cy - r * 0.62 - 12, 14, 14), CENTER, "L")
        p.drawText(QRectF(cx + r * 0.75 + 2, cy - r * 0.62 - 12, 14, 14), CENTER, "R")
        z = self.live.points
        if len(z):
            # Gentle automatic zoom keeps quiet passages readable; the shape is what matters.
            g = r * 0.92 / max(0.05, float(np.abs(z).sum(axis=1).max()))
            x, y = cx + (z[:, 1] - z[:, 0]) * g, cy - (z[:, 1] + z[:, 0]) * g
            p.setRenderHint(AA, False)  # smooth dots cost ten times as much and look the same
            p.setPen(QPen(T.color(T.MODE_COLORS[self.mode], 0.5), 1))
            p.drawPoints(QPolygonF([QPointF(a, b) for a, b in zip(x, y, strict=True)]))
            p.setRenderHint(AA)
        y = h - 26
        x0, x1 = 8.0, w - 8.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.color(T.LINE))
        p.drawRoundedRect(QRectF(x0, y, x1 - x0, 4), 2, 2)
        c = self.live.correlation
        if c is not None:
            m = (x0 + x1) / 2
            x = m + c * (x1 - x0) / 2
            p.setBrush(T.color(T.WARN if c < -0.05 else T.BLUE))
            p.drawRoundedRect(QRectF(min(m, x), y, max(2, abs(x - m)), 4), 2, 2)
        p.setPen(T.color(T.FAINT))
        p.setFont(T.font(11, tabular=True))
        for text, align in (("−1", LEFT), ("0", CENTER), ("+1", RIGHT)):
            p.drawText(QRectF(x0, y + 6, x1 - x0, 16), align, text)


class MeterView(Canvas):
    """Two vertical bars with a scale. ``kind``: loudness (M, S) or peak (L, R)."""

    def __init__(self, live: Live, kind: str) -> None:
        super().__init__()
        self.live, self.kind = live, kind
        self.line: float | None = None  # programme loudness, or the true-peak ceiling
        self.setMinimumSize(96, 150)
        self.setAccessibleName(tr("ui.loudness" if kind == "loudness" else "ui.true_peak"))

    def draw(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        loud = self.kind == "loudness"
        lo, hi, step = (-41.0, -5.0, 6) if loud else (-36.0, 3.0, 6)
        values = (self.live.momentary, self.live.short_term) if loud else tuple(self.live.peak)
        names = ("M", "S") if loud else ("L", "R")
        top, bottom, left = 8, h - 40, 30
        fy = lambda v: top + (hi - np.clip(v, lo, hi)) / (hi - lo) * (bottom - top)  # noqa: E731
        p.setFont(T.font(11, tabular=True))
        d = int(np.ceil(lo / step) * step)
        while d <= hi:
            p.setPen(T.color(T.FAINT))
            p.drawText(QRectF(0, fy(d) - 8, left - 6, 16), RIGHT, str(d))
            d += step
        gap = 14.0
        bw = min(26.0, (w - left - gap - 4) / 2)
        for i, (v, n) in enumerate(zip(values, names, strict=True)):
            x = left + i * (bw + gap)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.color(T.BG))
            p.drawRoundedRect(QRectF(x, top, bw, bottom - top), 4, 4)
            if v > lo:
                hot = not loud and v > (self.line if self.line is not None else -1.0) + 0.05
                g = QLinearGradient(0, bottom, 0, top)
                g.setColorAt(0, T.color(T.WARN if hot else T.BLUE, 0.55))
                g.setColorAt(1, T.color(T.WARN if hot else T.BLUE))
                p.setBrush(g)
                p.drawRoundedRect(QRectF(x, fy(v), bw, bottom - fy(v)), 4, 4)
            if not loud and self.live.hold[i] > lo:
                p.setBrush(T.color(T.TEXT))
                p.drawRect(QRectF(x, fy(self.live.hold[i]) - 1, bw, 2))
            p.setPen(T.color(T.DIM))
            p.drawText(QRectF(x - 6, bottom + 3, bw + 12, 15), CENTER, n)
            p.setPen(T.color(T.TEXT))
            p.setFont(T.font(12, 500, tabular=True))
            shown = v if loud else self.live.hold[i]
            p.drawText(QRectF(x - 8, bottom + 18, bw + 16, 18), CENTER, f"{shown:.1f}" if shown > lo else "–")
            p.setFont(T.font(11, tabular=True))
        if self.line is not None and lo < self.line < hi:
            p.setPen(QPen(T.color(T.DIM), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(left - 3, fy(self.line)), QPointF(left + 2 * bw + gap + 3, fy(self.line)))

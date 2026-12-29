"""Main window."""

from __future__ import annotations

import time
from math import log10
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSettings, QSize, QSizeF, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QKeySequence, QLinearGradient, QPainter, QPen, QPixmap, QRadialGradient, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QProgressBar,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..core.audio import Workspace
from ..engine.batch import collect
from ..engine.report import build_report, save_html
from ..i18n import detect, language, set_language, tr
from ..playback.player import Player, output_devices
from . import theme as T
from .dialogs import BatchDialog, BlindDialog, ExportDialog, ModelsDialog, SettingsDialog, audio_filter, reveal
from .live import Live
from .panels import SidePanel
from .session import Session
from .visuals import MeterView, SpectrogramView, SpectrumView, TimeRange, VectorView, WaveView, mmss
from .widgets import AA, Panel, RoundButton, Segments, Slider, Switch, button, label, row


class Backdrop(QWidget):
    """Cached, because every translucent child asks for the area behind it."""

    def __init__(self) -> None:
        super().__init__()
        self._cache: QPixmap | None = None
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def resizeEvent(self, e) -> None:
        self._cache = None
        super().resizeEvent(e)

    def paintEvent(self, e) -> None:
        if self._cache is None:
            dpr = self.devicePixelRatioF()
            self._cache = QPixmap(self.size() * dpr)
            self._cache.setDevicePixelRatio(dpr)
            self._render(QPainter(self._cache))
        QPainter(self).drawPixmap(e.rect(), self._cache, QRectF(
            QPointF(e.rect().topLeft()) * self.devicePixelRatioF(), QSizeF(e.rect().size()) * self.devicePixelRatioF()).toRect())

    def _render(self, p: QPainter) -> None:
        p.fillRect(self.rect(), T.color(T.BG))
        for x, y, r, c, a in ((0.22, -0.05, 0.55, "#1c4fb5", 0.34), (0.86, 0.02, 0.45, "#4b2aa8", 0.26)):
            size = self.width() * r
            g = QRadialGradient(self.width() * x, self.height() * y, size)
            g.setColorAt(0, T.color(c, a))
            g.setColorAt(1, T.color(c, 0))
            p.fillRect(self.rect(), g)
        # A trace of noise hides the steps that 8-bit gradients show in dark areas.
        n = 192
        grain = np.zeros((n, n, 4), np.uint8)
        grain[..., :3] = 255
        grain[..., 3] = np.random.default_rng(1).integers(0, 7, (n, n))
        p.drawTiledPixmap(self.rect(), QPixmap.fromImage(QImage(grain.tobytes(), n, n, 4 * n, QImage.Format.Format_RGBA8888)))
        p.end()


class Wordmark(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFont(T.font(17, 600, spacing=8))
        self.setAccessibleName(APP_NAME)

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance("SONIC ULTRA AI") + 10, 30)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setPen(T.color(T.TEXT))
        box = QRectF(self.rect())
        p.drawText(box, Qt.AlignmentFlag.AlignVCenter, "SONIC ULTRA ")
        x = self.fontMetrics().horizontalAdvance("SONIC ULTRA ")
        g = QLinearGradient(x, 0, x + 26, 0)
        g.setColorAt(0, T.color("#62a1ff"))
        g.setColorAt(1, T.color("#a78bfa"))
        p.setPen(QPen(g, 1))
        p.drawText(box.adjusted(x, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "AI")


class Legend(QWidget):
    def __init__(self, keys: list[str]) -> None:
        super().__init__()
        self.setFont(T.font(12))
        self.keys = keys

    def set_keys(self, keys: list[str]) -> None:
        if keys != self.keys:
            self.keys = keys
            self.updateGeometry()
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(sum(self.fontMetrics().horizontalAdvance(tr(f"ab.{k}")) + 38 for k in self.keys), 18)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        x = 12.0
        for k in self.keys:
            text = tr(f"ab.{k}")
            p.setPen(QPen(T.color(T.MODE_COLORS[k]), 2))
            p.drawLine(int(x), 9, int(x + 14), 9)
            p.setPen(T.color(T.DIM))
            w = self.fontMetrics().horizontalAdvance(text)
            p.drawText(QRectF(x + 20, 0, w + 4, 18), Qt.AlignmentFlag.AlignVCenter, text)
            x += w + 38


class Toast(QWidget):
    """One message at the bottom. Errors stay until closed."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 10, 10, 10)
        lay.setSpacing(12)
        self.text = label("", wrap=False)
        self.action = button("", flat=True)
        self.action.clicked.connect(self._run)
        self._fn = None
        self.x = button("", self.hide, flat=True, icon="close")
        self.x.setAccessibleName(tr("ui.close"))
        self.x.setFixedSize(30, 28)
        self.x.setStyleSheet("padding: 0;")
        for w in (self.text, self.action, self.x):
            lay.addWidget(w)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.hide)
        self.error = False
        self.hide()

    def show_message(self, text: str, error: bool = False, action: str = "", fn=None) -> None:
        self.error = error
        self.text.setText(text)
        self.action.setText(action)
        self.action.setVisible(bool(action))
        self._fn = fn
        self.timer.stop()
        if not error:
            self.timer.start(9000 if action else 4500)
        self.show()
        self.place()
        self.raise_()

    def _run(self) -> None:
        if self._fn:
            self._fn()

    def place(self) -> None:
        self.adjustSize()
        p = self.parentWidget()
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 26)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        p.setPen(QPen(T.color(T.WARN if self.error else "#ffffff", 0.8 if self.error else 0.16), 1))
        p.setBrush(T.color("#17203f", 0.98))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)


class Welcome(QWidget):
    def __init__(self, window: Window) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addStretch(5)
        slogan = label(tr("app.slogan"))
        slogan.setFont(T.font(54, 600, spacing=-1))
        lay.addWidget(slogan, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(14)
        self.title = label(tr("ui.drop_title"))
        self.title.setFont(T.font(18, 500))
        lay.addWidget(self.title, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(4)
        self.text = label(tr("ui.drop_text"), "dim")
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.text)
        lay.addSpacing(20)
        self.open = button(tr("ui.open"), window.choose_file, primary=True)
        self.open.setMinimumSize(170, 44)
        lay.addWidget(self.open, 0, Qt.AlignmentFlag.AlignHCenter)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedSize(320, 6)
        self.bar.setTextVisible(False)
        self.stage = label("", "dim")
        self.stop = button(tr("ui.cancel"), window.session.cancel, flat=True)
        for w in (self.bar, self.stage, self.stop):
            lay.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(6)
        self.hot = False
        self.set_busy(False)

    def set_busy(self, on: bool) -> None:
        self.open.setVisible(not on)
        for w in (self.bar, self.stage, self.stop):
            w.setVisible(on)
        if on:
            self.bar.setValue(0)
            self.stage.setText("")

    def progress(self, f: float, stage: str) -> None:
        self.bar.setValue(round(f * 1000))
        self.stage.setText(tr(stage) if stage else "")

    def set_hot(self, on: bool) -> None:
        self.hot = on
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(T.color(T.BLUE if self.hot else "#ffffff", 0.9 if self.hot else 0.14), 1.5, Qt.PenStyle.DashLine))
        p.setBrush(T.color(T.BLUE, 0.10 if self.hot else 0.0))
        p.drawRoundedRect(r, 20, 20)


class ReturnClicks(QObject):
    """Space belongs to the transport, so Return presses the focused button."""

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(obj, QAbstractButton):
            obj.click()
            return True
        return False


class Window(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        saved = QSettings()
        set_language(str(saved.value("language", "") or detect()))
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self.setMinimumSize(1240, 720)
        self.resize(1440, 900)
        if saved.value("geometry"):
            self.restoreGeometry(saved.value("geometry"))
        self.player = Player()
        self.player.volume = float(saved.value("volume", 0.8))
        self.player.difference_boost_db = 12.0
        wanted = str(saved.value("output", ""))
        if wanted:
            self.player.device = next((i for i, n in output_devices() if n == wanted), None)
        self.session = Session(self.player, self)
        self.live = Live(self.player)
        self.expert = saved.value("expert", False, bool)
        self.blind = False
        self._warned = False
        self._was_playing = False
        self._last = time.monotonic()
        self._clicks = ReturnClicks(self)
        self.session.changed.connect(self._refresh)
        self.session.failed.connect(self._failed)
        self.session.busy.connect(self._busy)
        self.session.exported.connect(self._exported)
        self.session.progressed.connect(lambda f, s: self.welcome.progress(f, s))
        self._build()
        for key, fn in (
            ("Space", self.toggle_play), ("A", self.toggle_ab), ("D", lambda: self.set_mode("difference")),
            ("Left", lambda: self.skip(-5)), ("Right", lambda: self.skip(5)),
            (QKeySequence.StandardKey.Open, self.choose_file), (QKeySequence.StandardKey.Save, self.export),
        ):  # fmt: skip
            QShortcut(QKeySequence(key), self, fn)
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    # --- construction ------------------------------------------------------

    def _build(self) -> None:
        """Create all widgets. Runs again when language or mode changes."""
        old = self.centralWidget()
        root = Backdrop()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(20, 12, 20, 18)
        outer.setSpacing(12)
        outer.addLayout(self._header())
        self.pages = QStackedWidget()
        self.welcome = Welcome(self)
        self.pages.addWidget(self.welcome)
        self.pages.addWidget(self._studio())
        outer.addWidget(self.pages, 1)
        self.toast = Toast(root)
        self.setCentralWidget(root)
        for b in root.findChildren(QAbstractButton):
            b.installEventFilter(self._clicks)
        if old is not None:
            old.deleteLater()
        self._refresh()
        self._fit()
        root.setFocus()

    def _header(self) -> QHBoxLayout:
        self.file_name = label("")
        self.file_name.setFont(T.font(14, 600))
        self.file_info = label("", "faint")
        self.mode_pick = Segments([("simple", tr("ui.beginner")), ("expert", tr("ui.expert"))], "expert" if self.expert else "simple", height=32)
        self.mode_pick.picked.connect(self._set_expert)
        self.open_button = button(tr("ui.open"), self.choose_file)
        lay = row(Wordmark(), None, self.file_name, self.file_info, None, self.mode_pick,
                  button(tr("ui.batch"), lambda: self.show_batch(), flat=True),
                  button(tr("ui.settings"), self.show_settings, flat=True), self.open_button, spacing=10)  # fmt: skip
        return lay

    def _studio(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(12)
        self.time = TimeRange()
        self.wave = WaveView(self.time)
        self.spectrogram = SpectrogramView(self.time)
        for v in (self.wave, self.spectrogram):
            v.sought.connect(self._seek)
            v.looped.connect(self._loop)
        left.addWidget(self.wave, 4)
        left.addLayout(self._transport())

        self.visual_stack = QStackedWidget()
        visuals = QWidget()
        grid = QVBoxLayout(visuals)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        self.spectrum = SpectrumView(self.live)
        self.vector = VectorView(self.live)
        self.loudness = MeterView(self.live, "loudness")
        self.peaks = MeterView(self.live, "peak")
        self.legend = Legend(["original"])
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(self._framed("ui.spectrum", self.spectrum, self.legend, tr("ui.spectrum_unit")), 1)
        self.vector_panel = self._framed("ui.vectorscope", self.vector)
        self.vector_panel.setFixedWidth(196)
        top.addWidget(self.vector_panel)
        for name, v in (("ui.loudness", self.loudness), ("ui.true_peak", self.peaks)):
            f = self._framed(name, v)
            f.setFixedWidth(142)
            top.addWidget(f)
        grid.addLayout(top, 5)
        self.spectrogram_panel = self._framed("ui.spectrogram", self.spectrogram)
        grid.addWidget(self.spectrogram_panel, 3)
        self.vector_panel.setVisible(self.expert)
        self.spectrogram_panel.setVisible(self.expert)
        self.visual_stack.addWidget(visuals)
        hidden = label(tr("abx.hidden"), "dim")
        hidden.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.visual_stack.addWidget(hidden)
        left.addWidget(self.visual_stack, 7)
        lay.addLayout(left, 1)

        self.side = SidePanel(self.session, self.expert)
        self.side.export_clicked.connect(self.export)
        self.side.report_clicked.connect(self.open_report)
        self.side.blind_clicked.connect(self.show_blind)
        self.side.open_models.connect(self.show_models)
        lay.addWidget(self.side)
        return page

    def _framed(self, title: str, view: QWidget, extra: QWidget | None = None, unit: str = "") -> Panel:
        f = Panel()
        f.box.setContentsMargins(14, 11, 14, 11)
        f.box.setSpacing(6)
        head = label(tr(title))
        head.setFont(T.font(13, 600))
        if extra is not None:
            self.unit = label(unit, "faint")
            f.box.addLayout(row(head, self.unit, None, extra))
        else:
            f.box.addLayout(row(head, None))
        f.box.addWidget(view, 1)
        return f

    def _transport(self) -> QHBoxLayout:
        self.play = RoundButton("play", 46, tr("ui.play"))
        self.play.clicked.connect(self.toggle_play)
        self.clock = label("0:00.0")
        self.clock.setFont(T.font(20, 600, tabular=True))
        self.clock.setFixedWidth(78)
        self.total = label("", "faint")
        self.total.setFont(T.font(13, tabular=True))
        self.ab = Segments([(k, tr(f"ab.{k}")) for k in ("original", "enhanced", "difference")], "original", T.MODE_COLORS, height=42)
        self.ab.setToolTip(tr("ui.mode_help"))
        self.ab.picked.connect(self.set_mode)
        self.match = Switch(tr("ui.match"), self.player.matched)
        self.match.toggled.connect(self._set_match)
        self.boost_text = label("", "dim")
        self.boost_text.setFixedWidth(46)
        self.boost = Slider(0, 30, self.player.difference_boost_db, 30)
        self.boost.setFixedWidth(100)
        self.boost.setAccessibleName(tr("ui.boost"))
        self.boost.valueChanged.connect(self._set_boost)
        self.boost_box = QWidget()
        self.boost_box.setLayout(row(label(tr("ui.boost"), "dim"), self.boost, self.boost_text))
        self.loop_switch = Switch(tr("ui.loop"))
        self.loop_switch.setToolTip(tr("ui.loop_help"))
        self.loop_switch.toggled.connect(self._toggle_loop)
        icon = label()
        icon.setPixmap(T.icon("volume", 18, T.DIM).pixmap(18, 18))
        self.volume = Slider(0, 1, self.player.volume, 100)
        self.volume.setFixedWidth(96)
        self.volume.setAccessibleName(tr("ui.volume"))
        self.volume.setToolTip(tr("ui.volume"))
        self.volume.valueChanged.connect(lambda _: setattr(self.player, "volume", self.volume.real))
        self._set_boost()
        return row(self.play, self.clock, self.total, self.ab, self.match, self.boost_box, None,
                   self.loop_switch, icon, self.volume, spacing=12)  # fmt: skip

    # --- refresh -----------------------------------------------------------

    def _refresh(self) -> None:
        s = self.session
        a, r = s.analysis, s.result
        has = a is not None
        self.pages.setCurrentIndex(1 if has else 0)
        self.welcome.set_busy(s.working and not has)
        self.open_button.setVisible(has)
        self.mode_pick.setVisible(has)
        if not has:
            self.file_name.setText("")
            self.file_info.setText("")
            return
        from ..engine.report import _format

        name = self.fontMetrics().elidedText(s.info.name, Qt.TextElideMode.ElideMiddle, 380)
        self.file_name.setText(name)
        self.file_name.setToolTip(s.info.name)
        self.file_info.setText(_format(a))
        self.total.setText(f"/ {mmss(a.duration)}")
        if abs(self.time.total - a.duration) > 1e-6:
            self.time.reset(a.duration)
            self.live.reset()
        hop = a.time.hop
        src = {"original": (s.source, hop, a.time.wave_min, a.time.wave_max)}
        if s.preview is not None:
            src |= self._preview_shapes(hop, a.time.wave_min.size)
        elif r is not None and not r.no_action:
            t = r.after.time
            src["enhanced"] = (r.output, hop, t.wave_min, t.wave_max)
            if s.difference is not None:
                src["difference"] = (None, hop, -s.difference, s.difference)
        self.wave.set_sources(src, a.sections, s.preview_span)
        done = r is not None and not r.no_action
        shift = a.loudness.integrated - r.after.loudness.integrated if done else 0.0
        self.spectrogram.set_analysis(a, r.after if done else None, shift)
        both = s.preview is not None or done
        self.ab.set_disabled(set() if both else {"enhanced", "difference"})
        self.loudness.line = a.loudness.integrated
        self.peaks.line = s.options.ceiling_dbtp
        gain = -20 * log10(self.player.gains[0] * self.player.gains[1])
        self.match.setToolTip(tr("ui.match_help", gain=gain))
        self._sync_loop()
        self._show_mode()

    def _preview_shapes(self, hop: int, size: int) -> dict[str, tuple]:
        s = self.session
        x, y = (int(t * s.source.sr / hop) for t in s.preview_span)
        new = s.preview.data[x * hop : y * hop]
        old = s.source.data[x * hop : y * hop]
        out = {}
        for mode, wave in (("enhanced", new.mean(axis=1)), ("difference", np.abs(new - self.player.delta_gain * old).max(axis=1))):
            wave = wave[: len(wave) // hop * hop].reshape(-1, hop)[: size - x]
            low, high = np.zeros(size, np.float32), np.zeros(size, np.float32)
            high[x : x + len(wave)] = wave.max(axis=1)
            low[x : x + len(wave)] = wave.min(axis=1) if mode == "enhanced" else -high[x : x + len(wave)]
            out[mode] = (s.preview if mode == "enhanced" else None, hop, low, high)
        return out

    def _show_mode(self) -> None:
        m = "original" if self.blind else self.player.mode
        self.ab.set_value(m)
        for v in (self.wave, self.spectrogram, self.spectrum, self.vector):
            v.set_mode(m)
        self.live.reset_peaks()
        both = self.player.can_compare
        self.legend.set_keys(["original"] + ([("difference" if m == "difference" else "enhanced")] if both else []))
        self.boost_box.setVisible(m == "difference")
        self.match.setVisible(m != "difference")

    def _sync_loop(self) -> None:
        loop, sr = self.player.loop, self.player.sr
        span = (loop[0] / sr, loop[1] / sr) if loop else None
        self.wave.loop = self.spectrogram.loop = span
        self.loop_switch.blockSignals(True)
        self.loop_switch.setChecked(loop is not None)
        self.loop_switch.pos_t = float(loop is not None)
        self.loop_switch.blockSignals(False)
        self.wave.update()

    def _busy(self, on: bool) -> None:
        self.welcome.set_busy(on and self.session.analysis is None)

    def _failed(self, key: str, detail: str) -> None:
        plain = key == "error.cancelled"
        self.toast.show_message(tr(key) if plain or key != "error.generic" else f"{tr(key)} {detail[:120]}", error=not plain)

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self._last = min(0.2, now - self._last), now
        if self.session.source is None or self.pages.currentIndex() != 1:
            return
        p = self.player
        playing = p.playing
        t = p.audible_position / p.sr
        if playing:
            self.time.follow(t)
        self.wave.set_head(t)
        self.clock.setText(mmss(t, tenths=True))
        self.play.set_name("pause" if playing else "play", tr("ui.pause" if playing else "ui.play"))
        if playing and p.silent and not self._warned:
            self._warned = True
            self.toast.show_message(tr("ui.no_device"), error=True)
        if self.blind:
            return
        self.live.tick(dt)
        self.spectrum.update()
        settling = self.live.short_term > -69 or self.live.peak.max() > -100
        if playing or settling or self._was_playing:
            self.loudness.update()
            self.peaks.update()
        self._was_playing = playing
        if self.expert:
            self.spectrogram.set_head(t)
            if playing:
                self.vector.update()

    # --- actions -----------------------------------------------------------

    def choose_file(self) -> None:
        start = str(QSettings().value("open/folder", ""))
        path, _ = QFileDialog.getOpenFileName(self, tr("ui.open_title"), start, audio_filter())
        if path:
            QSettings().setValue("open/folder", str(Path(path).parent))
            self.session.open(path)

    def toggle_play(self) -> None:
        if self.session.source is None:
            return
        if self.player.playing:
            self.player.pause()
        else:
            self.player.play()

    def set_mode(self, mode: str) -> None:
        if self.blind:
            return
        self.player.mode = mode
        self._show_mode()

    def toggle_ab(self) -> None:
        self.set_mode("enhanced" if self.player.mode == "original" else "original")

    def skip(self, seconds: float) -> None:
        if self.session.source is not None:
            self._seek(self.player.position / self.player.sr + seconds)

    def _seek(self, t: float) -> None:
        if self.player.loop and not self.player.loop[0] <= t * self.player.sr < self.player.loop[1]:
            if self.session.preview is not None:
                return  # only the preview window has an enhanced version
            self._loop(None)
        self.player.seek(int(t * self.player.sr))
        self.wave.set_head(t)

    def _loop(self, span: tuple[float, float] | None) -> None:
        if self.session.preview is not None:
            self._sync_loop()
            return
        sr = self.player.sr
        self.player.loop = (int(span[0] * sr), int(span[1] * sr)) if span else None
        if self.player.loop:
            self.player.seek(self.player.loop[0])
        self._sync_loop()

    def _toggle_loop(self, on: bool) -> None:
        if not on:
            if self.session.preview is not None:
                self._sync_loop()
                return
            self._loop(None)
        else:
            self._loop(self.session.best_passage(self.session.preview_seconds))

    def _set_match(self, on: bool) -> None:
        self.player.matched = on

    def _set_boost(self) -> None:
        self.player.difference_boost_db = self.boost.real
        self.boost_text.setText(f"+{self.boost.real:.0f} dB")

    def _set_expert(self, key: str) -> None:
        self.expert = key == "expert"
        QSettings().setValue("expert", self.expert)
        QTimer.singleShot(170, self._build)  # let the switch finish moving

    def export(self) -> None:
        if self.session.source is not None and not self.session.working:
            ExportDialog(self.session, self).exec()

    def _exported(self, reports: list) -> None:
        first = reports[0]
        text = tr("export.done", name=Path(first.path).name) + "  " + tr("export.detail", peak=first.true_peak_dbtp)
        if first.notes:
            text += "\n" + "\n".join(tr(n) for n in first.notes)
        self.toast.show_message(text, action=tr("ui.show_folder"), fn=lambda: reveal(first.path))

    def open_report(self) -> None:
        if self.session.result is None:
            return
        path = Workspace.root() / "report.html"
        save_html(build_report(self.session.result, self.session.info.name), path)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def show_batch(self, paths: list[Path] | None = None) -> None:
        BatchDialog(self.session, self, paths).exec()

    def show_blind(self) -> None:
        if not self.player.can_compare:
            return
        self.player.pause()
        dialog = BlindDialog(self.session, self)
        self.set_blind(True)
        dialog.exec()
        self.set_blind(False)

    def set_blind(self, on: bool) -> None:
        self.blind = on
        self.visual_stack.setCurrentIndex(1 if on else 0)
        self.ab.setEnabled(not on)
        self._show_mode()
        self._sync_loop()

    def show_models(self) -> None:
        d = ModelsDialog(self)
        d.changed.connect(self.side.refresh)
        d.exec()

    def show_settings(self) -> None:
        d = SettingsDialog(self.session, self)
        d.language_changed.connect(self._set_language)
        d.exec()

    def _set_language(self, code: str) -> None:
        if code != language():
            set_language(code)
            QSettings().setValue("language", code)
            self._build()

    # --- events ------------------------------------------------------------

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.welcome.set_hot(True)

    def dragLeaveEvent(self, _e) -> None:
        self.welcome.set_hot(False)

    def dropEvent(self, e) -> None:
        self.welcome.set_hot(False)
        self.open_paths([Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])

    def open_paths(self, paths: list[Path]) -> None:
        found = collect(paths)
        if len(found) == 1:
            self.session.open(found[0])
        elif found:
            self.show_batch(found)
        elif paths:
            self._failed("error.format", "")

    def _fit(self) -> None:
        """Drop secondary texts when the window is narrow."""
        roomy = self.width() - self.side.width() > 960
        self.total.setVisible(roomy)
        self.unit.setVisible(roomy)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()
        if self.toast.isVisible():
            self.toast.place()

    def closeEvent(self, e) -> None:
        saved = QSettings()
        saved.setValue("geometry", self.saveGeometry())
        saved.setValue("volume", self.player.volume)
        self.timer.stop()
        self.session.close()
        Workspace.cleanup()
        super().closeEvent(e)


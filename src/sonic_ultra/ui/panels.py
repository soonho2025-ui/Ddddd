"""The right-hand side: preset, intensity, the big button and everything below it."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..analysis.analyzer import Analysis
from ..dsp.base import ParamSpec
from ..engine.pipeline import MODULES, Plan
from ..engine.presets import PRESET_ORDER
from ..engine.report import fmt, metrics
from ..i18n import reason, tr
from . import theme as T
from .session import Session
from .visuals import mmss
from .widgets import AA, EnhanceButton, Panel, Segments, Slider, Switch, button, clear, label, row

SHARED = {"target_lufs", "ceiling", "max_gr"}  # mastering parameters shown under "Advanced"


class PresetCard(QAbstractButton):
    def __init__(self, key: str, current: bool) -> None:
        super().__init__()
        self.key, self.current = key, current
        self.setMinimumSize(272, 66)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{tr('preset.' + key)}. {tr('preset.' + key + '.desc')}")

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        lit = self.current or self.hasFocus()
        p.setPen(QPen(T.color(T.BLUE), 1.2) if lit else Qt.PenStyle.NoPen)
        p.setBrush(T.color(T.BLUE, 0.16) if self.current else T.color("#ffffff", 0.07 if self.underMouse() else 0.0))
        p.drawRoundedRect(r, 9, 9)
        p.setPen(T.color(T.TEXT))
        p.setFont(T.font(13, 600, spacing=2))
        p.drawText(r.adjusted(12, 9, -10, 0), Qt.AlignmentFlag.AlignTop, tr(f"preset.{self.key}"))
        p.setPen(T.color(T.DIM))
        p.setFont(T.font(12))
        p.drawText(r.adjusted(12, 28, -10, 0), Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, tr(f"preset.{self.key}.desc"))


class PresetPopup(QFrame):
    picked = Signal(str)

    def __init__(self, current: str, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        grid = QGridLayout(self)
        grid.setContentsMargins(10, 10, 10, 10)
        grid.setSpacing(4)
        for i, k in enumerate(PRESET_ORDER):
            c = PresetCard(k, k == current)
            c.clicked.connect(lambda _=False, key=k: self._pick(key))
            grid.addWidget(c, i // 2, i % 2)
            if k == current:
                c.setFocus()

    def _pick(self, key: str) -> None:
        self.close()
        self.picked.emit(key)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        p.setPen(QPen(T.color("#ffffff", 0.14), 1))
        p.setBrush(T.color("#10182f", 0.99))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)


class PresetButton(QAbstractButton):
    def __init__(self) -> None:
        super().__init__()
        self.key = "auto"
        self.setMinimumHeight(72)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("ui.change_preset"))

    def sizeHint(self) -> QSize:
        return QSize(280, 72)

    def set_key(self, key: str) -> None:
        self.key = key
        self.setAccessibleName(f"{tr('ui.preset')}: {tr('preset.' + key)}")
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(T.color(T.BLUE) if self.hasFocus() else T.color("#ffffff", 0.18 if self.underMouse() else 0.09), 1))
        p.setBrush(T.color(T.BG, 0.7))
        p.drawRoundedRect(r, 11, 11)
        p.setPen(T.color(T.TEXT))
        p.setFont(T.font(17, 600, spacing=2))
        p.drawText(r.adjusted(14, 11, -40, 0), Qt.AlignmentFlag.AlignTop, tr(f"preset.{self.key}"))
        p.setPen(T.color(T.DIM))
        p.setFont(T.font(12))
        p.drawText(r.adjusted(14, 36, -40, 0), Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, tr(f"preset.{self.key}.desc"))
        p.translate(self.width() - 34, self.height() / 2 - 10)
        p.scale(20 / 24, 20 / 24)
        T.draw_icon(p, "chevron", T.color(T.DIM))


class ParamRow(QWidget):
    changed = Signal(float)

    def __init__(self, module: str, spec: ParamSpec, value: float) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        name = label(tr(f"param.{module}.{spec.key}"), "dim")
        self.spec = spec
        if spec.kind == "bool":
            self.switch = Switch(checked=bool(value))
            self.switch.setAccessibleName(name.text())
            self.switch.toggled.connect(lambda on: self.changed.emit(float(on)))
            lay.addWidget(name, 1)
            lay.addWidget(self.switch)
            return
        name.setFixedWidth(118)
        name.setWordWrap(True)
        steps = max(1, min(1000, round((spec.hi - spec.lo) / spec.step)))
        self.slider = Slider(spec.lo, spec.hi, value, steps)
        self.slider.setAccessibleName(name.text())
        self.box = QDoubleSpinBox()
        self.box.setProperty("compact", "true")
        self.box.setRange(spec.lo, spec.hi)
        self.box.setSingleStep(spec.step)
        self.box.setDecimals(0 if spec.step >= 1 else 2 if spec.step < 0.1 else 1)
        self.box.setSuffix(f" {spec.unit}" if spec.unit else "")
        self.box.setFixedWidth(78)
        self.box.setAccessibleName(name.text())
        self.box.setValue(value)
        self.box.setKeyboardTracking(False)
        self.slider.valueChanged.connect(self._from_slider)
        self.box.valueChanged.connect(self._from_box)
        lay.addWidget(name)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.box)

    def _from_slider(self) -> None:
        self.box.blockSignals(True)
        self.box.setValue(self.slider.real)
        self.box.blockSignals(False)
        self.changed.emit(self.slider.real)

    def _from_box(self, v: float) -> None:
        self.slider.blockSignals(True)
        self.slider.set_real(v)
        self.slider.blockSignals(False)
        self.slider.update()
        self.changed.emit(v)

    def show_value(self, v: float) -> None:
        if self.spec.kind == "bool":
            self.switch.blockSignals(True)
            self.switch.setChecked(bool(v))
            self.switch.pos_t = float(bool(v))
            self.switch.blockSignals(False)
        elif not self.slider.isSliderDown() and not self.box.hasFocus():
            for w in (self.slider, self.box):
                w.blockSignals(True)
            self.slider.set_real(v)
            self.box.setValue(v)
            for w in (self.slider, self.box):
                w.blockSignals(False)
            self.slider.update()


class ModuleRow(QWidget):
    """Bypass, strength with its safe limit, and every parameter of one module."""

    def __init__(self, key: str, session: Session) -> None:
        super().__init__()
        self.key, self.session = key, session
        self.module = MODULES[key]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 7, 0, 7)
        lay.setSpacing(8)
        name = tr(f"module.{key}")
        self.switch = Switch()
        self.switch.setAccessibleName(name)
        self.switch.toggled.connect(lambda on: session.override(key, enabled=on))
        title = label(name)
        title.setFont(T.font(13, 600))
        self.state = label("", "faint")
        self.more = button("", self._toggle, flat=True, icon="chevron")
        self.more.setAccessibleName(f"{tr('ui.details')}: {name}")
        self.more.setCheckable(True)
        self.more.setFixedSize(30, 28)
        self.more.setStyleSheet("padding: 0;")
        lay.addLayout(row(self.switch, title, None, self.state, self.more, spacing=6))
        self.body: QWidget | None = None
        self._plan: Plan | None = None
        self._known = False

    def _toggle(self) -> None:
        if self.body is None:
            self._build_body()
        self.body.setVisible(self.more.isChecked())
        if self._plan is not None:
            self.show_plan(self._plan, self._known)

    def _build_body(self) -> None:
        self.body = QWidget()
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(42, 0, 2, 4)
        lay.setSpacing(7)
        lay.addWidget(label(tr(f"module.{self.key}.desc"), "dim", wrap=True))
        self.why = label("", "faint", wrap=True)
        lay.addWidget(self.why)
        self.strength = None
        if self.key != "mastering":
            self.strength = Slider(0, 1, 0, 100)
            self.strength.setAccessibleName(f"{tr(f'module.{self.key}')} {tr('ui.strength')}")
            self.strength.valueChanged.connect(lambda _: self.session.override(self.key, strength=self.strength.real))
            self.strength_text = label("", "dim")
            self.strength_text.setFixedWidth(40)
            head = label(tr("ui.strength"))
            head.setFixedWidth(118)
            lay.addLayout(row(head, self.strength, self.strength_text))
        self.params: dict[str, ParamRow] = {}
        for spec in self.module.specs:
            if self.key == "mastering" and spec.key in SHARED:
                continue
            w = ParamRow(self.key, spec, spec.default)
            w.changed.connect(lambda v, k=spec.key: self.session.override(self.key, param=(k, v)))
            self.params[spec.key] = w
            lay.addWidget(w)
        self.layout().addWidget(self.body)

    def show_plan(self, plan: Plan, known: bool) -> None:
        self._plan, self._known = plan, known
        m = plan.modules[self.key]
        self.switch.blockSignals(True)
        if self.switch.isChecked() != m.enabled:
            self.switch.setChecked(m.enabled)
            self.switch.pos_t = float(m.enabled)
        self.switch.blockSignals(False)
        limited = known and m.enabled and plan.limit(self.key) < 0.995
        idle = m.idle and plan.effective(self.key) > 0
        if self.key == "mastering" or not m.enabled:
            self.state.setText("")
        elif idle:
            self.state.setText(tr("ui.idle"))
        elif limited:
            self.state.setText(tr("ui.applied_limit", pct=plan.effective(self.key) * 100, limit=m.safe_max * 100))
        else:
            self.state.setText(tr("ui.applied", pct=plan.effective(self.key) * 100))
        if self.body is None or not self.more.isChecked():
            return
        lines = [reason(r) for r in m.reasons] if m.enabled else [reason(m.disabled_reason)]
        if idle:
            lines.append(tr("skip.idle"))
        self.why.setText("\n".join(t for t in lines if t))
        self.why.setVisible(bool(self.why.text()))
        if self.strength is not None:
            self.strength.setEnabled(m.enabled)
            self.strength.limit = plan.limit(self.key) if known else 1.0
            if not self.strength.isSliderDown():
                self.strength.blockSignals(True)
                self.strength.set_real(m.strength)
                self.strength.blockSignals(False)
            self.strength.update()
            self.strength_text.setText(f"{m.strength * 100:.0f}%")
        for k, w in self.params.items():
            w.setEnabled(m.enabled)
            w.show_value(m.params.get(k, w.spec.default))


def separator() -> QFrame:
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet("background: rgba(255,255,255,16);")
    return f


def scroller(inner: QWidget) -> QScrollArea:
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    s.setWidget(inner)
    s.setFrameShape(QFrame.Shape.NoFrame)
    return s


class ModulesTab(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(0)
        self.pending = label(tr("ui.limits_pending"), "faint", wrap=True)
        lay.addWidget(self.pending)
        self.rows: dict[str, ModuleRow] = {}
        group = ""
        for k, m in MODULES.items():
            if m.group != group:
                group = m.group
                head = label(tr(f"group.{group}"), "dim")
                head.setContentsMargins(0, 14, 0, 4)
                lay.addWidget(head)
            r = ModuleRow(k, session)
            self.rows[k] = r
            lay.addWidget(r)
            lay.addWidget(separator())
        self.reset = button(tr("ui.reset"), session.clear_overrides, flat=True)
        lay.addSpacing(8)
        lay.addWidget(self.reset, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)

    def refresh(self) -> None:
        got = self.session.current_plan()
        self.reset.setVisible(bool(self.session.options.overrides))
        if got is None:
            return
        plan, known = got
        self.pending.setVisible(not known)
        for r in self.rows.values():
            r.show_plan(plan, known)


def analysis_rows(a: Analysis) -> dict[str, str]:
    """Everything that was measured, as text."""
    i = a.info
    out: dict[str, str] = {}
    if i is not None:
        kind = "lossless" if not i.lossy_codec else "lossy"
        if kind == "lossless" and a.lossy.suspected:
            kind = "lossy_suspected"
        out["format"] = f"{i.codec.upper()}, {tr('value.' + kind)}"
        out["bitrate"] = f"{i.bitrate_bps / 1000:.0f} kbps"
        if i.bit_depth:
            out["bitdepth"] = f"{i.bit_depth} bit" + (" float" if i.is_float else "")
    out["samplerate"] = f"{a.sr / 1000:g} kHz"
    out["duration"] = mmss(a.duration)
    out |= {k: fmt(k, v) for k, v in metrics(a).items()}
    none = tr("value.none")
    out["hum"] = f"{a.hum.base_hz:.0f} Hz" if a.hum.base_hz else none
    out["cutoff"] = f"{a.lossy.cutoff_hz / 1000:.1f} kHz" if a.lossy.cutoff_hz else tr("value.full_band")
    out["sibilance"] = tr("ui.sibilance_value", rate=a.tone.sibilance_events_per_min)
    out["boom"] = f"{a.tone.boom_freq:.0f} Hz, {a.tone.boom_excess_db:+.1f} dB" if a.tone.boom_excess_db > 3 else none
    res = a.tone.resonances
    out["resonance"] = ", ".join(f"{q[0]:.0f} Hz" for q in res[:3]) if res else none
    out["profile"] = tr(f"profile.{a.profile.label}")
    out["vocal"] = tr("ui.confidence", pct=a.vocal * 100)
    out["tempo"] = f"{a.profile.tempo:.0f} BPM" if a.profile.tempo else tr("value.unknown")
    out["sections"] = ", ".join(f"{mmss(s.start)} {tr('section.' + s.label)}" for s in a.sections)
    return out


class AnalysisTab(QWidget):
    FIXED = ("format", "bitrate", "bitdepth", "samplerate", "duration", "profile", "vocal", "tempo", "sections")

    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 10, 0)

    def refresh(self) -> None:
        clear(self.box)
        s = self.session
        if s.analysis is None:
            return
        done = s.result is not None and not s.result.no_action
        before, after = analysis_rows(s.analysis), analysis_rows(s.result.after) if done else {}
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        line = 0
        if done:
            grid.addWidget(label(tr("ui.col_before"), "faint"), line, 1, Qt.AlignmentFlag.AlignRight)
            grid.addWidget(label(tr("ui.col_after"), "faint"), line, 2, Qt.AlignmentFlag.AlignRight)
            line += 1
        order = [k for k in before if k not in self.FIXED] + [k for k in self.FIXED if k in before]
        for k in order:
            if k == "format":
                grid.addWidget(separator(), line, 0, 1, 3)
                line += 1
            grid.addWidget(label(tr(f"field.{k}"), "dim"), line, 0, Qt.AlignmentFlag.AlignTop)
            wide = k in self.FIXED or not done
            v = label(before[k], wrap=k in ("sections", "resonance"))
            v.setFont(T.font(13, 500, tabular=True))
            v.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(v, line, 1, 1, 2 if wide else 1)
            if not wide:
                w = label(after[k], wrap=k == "resonance")
                w.setFont(T.font(13, 500, tabular=True))
                w.setAlignment(Qt.AlignmentFlag.AlignRight)
                grid.addWidget(w, line, 2)
            line += 1
        self.box.addWidget(host)
        self.box.addWidget(label(tr("ui.estimated"), "faint", wrap=True))
        self.box.addStretch(1)


class AdvancedTab(QWidget):
    open_models = Signal()

    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(9)
        o = session.options

        self.target = QComboBox()
        self.target.addItem(tr("ui.target_auto"), None)
        for v in (-9.0, -11.0, -12.0, -14.0, -16.0, -18.0, -23.0):
            self.target.addItem(f"{v:.0f} LUFS", v)
        self.target.setCurrentIndex(max(0, self.target.findData(o.target_lufs)))
        self.target.currentIndexChanged.connect(lambda _: session.set_options(target_lufs=self.target.currentData()))
        self.target.setAccessibleName(tr("ui.target"))
        lay.addLayout(row(label(tr("ui.target")), None, self.target))
        lay.addWidget(label(tr("ui.target_help"), "faint", wrap=True))
        self.ceiling = self._spin(-6.0, 0.0, 0.1, " dBTP", o.ceiling_dbtp, lambda v: session.set_options(ceiling_dbtp=v))
        self.ceiling.setAccessibleName(tr("ui.ceiling"))
        lay.addLayout(row(label(tr("ui.ceiling")), None, self.ceiling))
        self.max_gr = self._spin(-0.5, 12.0, 0.5, " dB", -0.5 if o.max_gr is None else o.max_gr,
                                 lambda v: session.set_options(max_gr=None if v < 0 else v))  # fmt: skip
        self.max_gr.setSpecialValueText(tr("ui.target_auto"))
        self.max_gr.setAccessibleName(tr("ui.max_gr"))
        lay.addLayout(row(label(tr("ui.max_gr")), None, self.max_gr))
        self.length = QComboBox()
        for v in (10.0, 15.0, 20.0, 30.0):
            self.length.addItem(f"{v:.0f} s", v)
        self.length.setCurrentIndex(self.length.findData(session.preview_seconds))
        self.length.currentIndexChanged.connect(self._set_length)
        self.length.setAccessibleName(tr("ui.preview_length"))
        lay.addLayout(row(label(tr("ui.preview_length")), None, self.length))
        self.unlock = Switch(tr("ui.unlock"), o.unlock_safety)
        self.unlock.toggled.connect(lambda on: session.set_options(unlock_safety=on))
        lay.addWidget(self.unlock)
        lay.addWidget(label(tr("ui.unlock_help"), "faint", wrap=True))
        lay.addWidget(separator())

        lay.addWidget(label(tr("ui.reference"), "title"))
        lay.addWidget(label(tr("ui.reference_help"), "faint", wrap=True))
        self.ref_name = label("", wrap=True)
        self.ref_load = button(tr("ui.reference_load"), self._load_reference)
        self.ref_clear = button(tr("ui.reference_clear"), session.clear_reference, flat=True)
        lay.addWidget(self.ref_name)
        lay.addLayout(row(self.ref_load, self.ref_clear, None))
        self.amount = Slider(0, 1, o.reference_amount, 100)
        self.amount.setAccessibleName(tr("ui.reference_amount"))
        self.amount.valueChanged.connect(lambda _: session.set_options(reference_amount=self.amount.real))
        lay.addLayout(row(label(tr("ui.reference_amount"), "dim"), self.amount))
        lay.addWidget(separator())

        lay.addWidget(label(tr("ui.stems"), "title"))
        lay.addWidget(label(tr("ui.stems_help"), "faint", wrap=True))
        self.stems_state = label("", "dim", wrap=True)
        lay.addWidget(self.stems_state)
        self.stems_use = Switch(tr("ui.stems_use"))
        self.stems_use.toggled.connect(lambda on: session.set_options(use_stems=on))
        lay.addWidget(self.stems_use)
        self.stems_run = button(tr("ui.stems_run"), session.separate_stems)
        lay.addLayout(row(self.stems_run, button(tr("ui.models"), self.open_models.emit, flat=True), None))
        lay.addStretch(1)

    def _set_length(self) -> None:
        self.session.preview_seconds = self.length.currentData()
        self.session.options_changed.emit()

    @staticmethod
    def _spin(lo, hi, step, suffix, value, fn) -> QDoubleSpinBox:
        b = QDoubleSpinBox()
        b.setRange(lo, hi)
        b.setSingleStep(step)
        b.setDecimals(1)
        b.setSuffix(suffix)
        b.setValue(value)
        b.setKeyboardTracking(False)
        b.setFixedWidth(120)
        b.valueChanged.connect(fn)
        return b

    def _load_reference(self) -> None:
        from .dialogs import audio_filter

        path, _ = QFileDialog.getOpenFileName(self, tr("ui.reference_load"), "", audio_filter())
        if path:
            self.session.load_reference(path)

    def refresh(self) -> None:
        from ..ai import runtime

        s = self.session
        self.ref_name.setText(s.reference_name)
        has = s.options.reference is not None
        self.ref_name.setVisible(has)
        self.ref_clear.setVisible(has)
        self.amount.setEnabled(has)
        ready = runtime.best_model() is not None
        if s.stems is not None:
            q = s.stems.quality
            self.stems_state.setText(tr("ui.stems_quality", model=s.stems.model, device=s.stems.device, residual=q.residual_db,
                                        state=tr("ui.stems_usable" if q.usable else "ui.stems_unusable")))  # fmt: skip
        else:
            self.stems_state.setText("" if ready else tr("ui.stems_none"))
        self.stems_state.setVisible(bool(self.stems_state.text()))
        self.stems_run.setEnabled(ready and not s.working and s.stems is None)
        self.stems_use.setVisible(s.stems is not None)
        self.stems_use.blockSignals(True)
        self.stems_use.setChecked(s.options.use_stems)
        self.stems_use.pos_t = float(s.options.use_stems)
        self.stems_use.blockSignals(False)


class SummaryView(QWidget):
    """What was found, and after processing what was done about it."""

    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 10, 0)
        self.box.setSpacing(10)

    def _item(self, title: str, text: str, icon: str = "", tint: str = T.DIM) -> None:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        if icon:
            pic = label()
            pic.setPixmap(T.icon(icon, 16, tint).pixmap(16, 16))
            lay.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        if title:
            t = label(title)
            t.setFont(T.font(13, 600))
            col.addWidget(t)
        if text:
            col.addWidget(label(text, "dim", wrap=True))
        lay.addLayout(col, 1)
        self.box.addWidget(w)

    def refresh(self) -> None:
        clear(self.box)
        s = self.session
        r = s.result
        if s.analysis is None:
            return
        if r is not None and r.no_action:
            clean = s.options.preset == "auto" or s.analysis.silent
            big = label(tr("result.no_action" if clean else "result.no_action_preset"), wrap=True)
            big.setFont(T.font(15, 600))
            self.box.addWidget(big)
            self.box.addStretch(1)
            return
        got = s.current_plan()
        if got is None:
            return
        plan = r.plan if r is not None else got[0]
        self.box.addWidget(label(tr("ui.done") if r is not None else tr("ui.found"), "title"))
        if r is not None and r.verification is not None:
            failed = r.verification.failed()
            if failed:
                what = ", ".join(tr(f"guard.{c.key}") if c.key not in ("finite", "format", "alignment") else tr(f"check.{c.key}") for c in failed)
                self._item("", tr("ui.checks_failed", what=what), "alert", T.WARN)
            else:
                self._item("", tr("ui.checks_passed", n=len(r.verification.checks)), "check", T.GOOD)
            if r.adjustments:
                self._item("", tr("ui.adjusted", n=len(r.adjustments)))
            gain = r.after.loudness.integrated - r.before.loudness.integrated
            self._item("", tr("ui.loudness_diff", gain=gain) if abs(gain) >= 0.1 else tr("ui.loudness_same"))
        for note in plan.notes:
            self._item("", reason(note), "alert", T.DIM)
        shown = 0
        for k, m in plan.modules.items():
            if plan.effective(k) <= 0 or m.idle:
                continue
            text = "\n".join(reason(q) for q in m.reasons)
            if k == "mastering" and not any(q[0] != "why.ceiling" for q in m.reasons):
                continue
            self._item(tr(f"module.{k}"), text)
            shown += 1
        if not shown and r is None:
            self._item("", tr("ui.found_none"))
        self.box.addStretch(1)


class SidePanel(QWidget):
    export_clicked = Signal()
    report_clicked = Signal()
    blind_clicked = Signal()
    open_models = Signal()

    def __init__(self, session: Session, expert: bool) -> None:
        super().__init__()
        self.session, self.expert = session, expert
        self.setFixedWidth(404 if expert else 348)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        top = Panel()
        self.preset = PresetButton()
        self.preset.set_key(session.options.preset)
        self.preset.clicked.connect(self._choose_preset)
        top.box.addWidget(self.preset)
        self.amount_text = label("", "")
        self.amount_text.setFont(T.font(20, 600, tabular=True))
        self.hint = label("", "faint")
        top.box.addSpacing(2)
        top.box.addLayout(row(label(tr("ui.intensity"), "dim"), None, self.hint, self.amount_text))
        self.amount = Slider(0, 1, session.options.intensity, 100, big=True)
        self.amount.marks = [0.5]
        self.amount.setAccessibleName(tr("ui.intensity"))
        self.amount.setToolTip(tr("ui.intensity_help"))
        self.amount.valueChanged.connect(self._amount_changed)
        top.box.addWidget(self.amount)
        self.go = EnhanceButton(tr("ui.enhance"))
        self.go.setToolTip(tr("ui.enhance_help"))
        self.go.clicked.connect(lambda: None if session.working else session.enhance())
        top.box.addSpacing(4)
        top.box.addWidget(self.go)
        self.try_button = button("", self._preview, icon="play")
        self.try_button.setToolTip(tr("ui.preview_help"))
        self.stop = button(tr("ui.cancel"), session.cancel)
        top.box.addWidget(self.try_button)
        top.box.addWidget(self.stop)
        lay.addWidget(top)

        low = Panel()
        self.summary = SummaryView(session)
        self.tabs: dict[str, QWidget] = {}
        self.scrolls: dict[str, QScrollArea] = {}
        if expert:
            self.modules, self.analysis = ModulesTab(session), AnalysisTab(session)
            self.advanced = AdvancedTab(session)
            self.advanced.open_models.connect(self.open_models)
            self.tabs = {"summary": self.summary, "modules": self.modules, "analysis": self.analysis, "advanced": self.advanced}
            names = {"summary": "report.value", "modules": "ui.modules", "analysis": "ui.analysis", "advanced": "ui.advanced"}
            self.pick = Segments([(k, tr(names[k])) for k in self.tabs], "modules", height=34)
            self.pick.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.pick.picked.connect(self.show_tab)
            low.box.addWidget(self.pick)
            for k, w in self.tabs.items():
                self.scrolls[k] = scroller(w)
                low.box.addWidget(self.scrolls[k], 1)
        else:
            self.tabs = {"summary": self.summary}
            self.scrolls = {"summary": scroller(self.summary)}
            low.box.addWidget(self.scrolls["summary"], 1)
        lay.addWidget(low, 1)

        self.report = button(tr("ui.report"), self.report_clicked.emit)
        self.export = button(tr("ui.export"), self.export_clicked.emit, primary=True)
        self.export.setMinimumHeight(40)
        self.report.setMinimumHeight(40)
        self.blind = button(tr("abx.title"), self.blind_clicked.emit)
        self.blind.setMinimumHeight(40)
        lay.addLayout(row(self.report, self.blind))
        lay.addWidget(self.export)
        self._tab = "modules" if expert else "summary"
        self.show_tab(self._tab)
        session.options_changed.connect(self.refresh_options)
        session.changed.connect(self.refresh)
        session.busy.connect(self.refresh_busy)  # a lambda would outlive this panel when the view is rebuilt
        session.progressed.connect(self._progress)
        self._amount_label()
        self.refresh()

    def show_tab(self, key: str) -> None:
        self._tab = key
        for k, w in self.scrolls.items():
            w.setVisible(k == key)
        self.tabs[key].refresh()

    def _choose_preset(self) -> None:
        pop = PresetPopup(self.session.options.preset, self)
        pop.adjustSize()
        at = self.preset.mapToGlobal(QPoint(self.preset.width() - pop.width(), self.preset.height() + 6))
        pop.move(at)
        pop.picked.connect(lambda k: self.session.set_options(preset=k, overrides={}))
        pop.show()

    def _amount_changed(self) -> None:
        self._amount_label()
        self.session.set_options(intensity=self.amount.real)

    def _amount_label(self) -> None:
        v = self.amount.real
        self.amount_text.setText(f"{v * 100:.0f}%")
        self.hint.setText(tr("ui.recommended") if abs(v - 0.5) < 0.005 else tr("ui.safe_limit") if v > 0.995 else "")

    def _preview(self) -> None:
        loop, src = self.session.player.loop, self.session.source
        span = (loop[0] / src.sr, loop[1] / src.sr) if loop and src is not None and self.session.preview is None else None
        if span and span[1] - span[0] < 2.0:
            span = None
        self.session.make_preview(span)

    def _progress(self, f: float, stage: str) -> None:
        self.go.set_progress(f, f"{tr(stage)}  {f * 100:.0f}%" if stage else f"{f * 100:.0f}%")

    def refresh_busy(self) -> None:
        s = self.session
        busy, ready = s.working, s.analysis is not None
        if busy:
            self.go.set_progress(0.0, "")
        else:
            self.go.set_progress(None)
        self.go.setEnabled(ready)
        self.try_button.setVisible(not busy)
        self.try_button.setEnabled(ready)
        self.stop.setVisible(busy)
        self.export.setEnabled(ready and not busy)
        self.blind.setEnabled(s.player.can_compare and not busy)
        self.report.setEnabled(s.result is not None and not busy)

    def refresh_options(self) -> None:
        o = self.session.options
        self.preset.set_key(o.preset)
        self.try_button.setText(tr("ui.preview", seconds=self.session.preview_seconds))
        self.tabs[self._tab].refresh() if self._tab != "advanced" else None

    def refresh(self) -> None:
        self.refresh_options()
        self.refresh_busy()
        self.tabs[self._tab].refresh()

"""Everything the window does, without any widget: load, analyse, enhance, preview, export.

Work runs in one background thread at a time. A newer request cancels the
running one; its results are dropped. All signals arrive in the GUI thread.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from ..analysis.analyzer import Analysis, analyze
from ..core.audio import AudioStore
from ..core.errors import CancelledError
from ..core.job import CancelToken, Progress
from ..engine.batch import error_key
from ..engine.enhancer import EnhanceOptions, EnhanceResult, ModuleOverride, enhance, make_plan
from ..engine.pipeline import Plan
from ..engine.preview import difference_envelope, predicted_preview, render_preview, smart_preview
from ..engine.reference import ReferenceProfile
from ..engine.report import build_report, save_html
from ..io import ExportReport, ExportSpec, export, load
from ..io.decoder import MediaInfo
from ..playback.player import Player

_log = logging.getLogger(__name__)


class Worker(QThread):
    progressed = Signal(float, str)
    succeeded = Signal(object)
    failed = Signal(str, str)

    def __init__(self, fn: Callable[[Progress], Any], after: list[threading.Event], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.setStackSize(16 << 20)  # macOS gives threads of Qt only half a megabyte
        self._fn = fn
        # Cancelled jobs that may still be reading the audio. Their events and not
        # the threads: Qt deletes a finished thread while others still look at it.
        self._after = after
        self.over = threading.Event()
        self.token = CancelToken()
        self._last = (0.0, "")

    def _report(self, f: float, stage: str) -> None:
        now = time.monotonic()
        if stage != self._last[1] or now - self._last[0] > 0.04 or f >= 1:
            self._last = (now, stage)
            self.progressed.emit(f, stage)

    def run(self) -> None:
        for job in self._after:
            job.wait()
        self._after = []
        try:
            self.token.check()
            result = self._fn(Progress(self._report, self.token))
        except CancelledError:
            self.failed.emit("error.cancelled", "")
        except Exception as e:
            _log.exception("background job failed")
            self.failed.emit(error_key(e), str(e))
        else:
            self.succeeded.emit(result)
        finally:
            self.over.set()


class Session(QObject):
    """State of the open song. ``changed`` tells the window to refresh."""

    changed = Signal()
    options_changed = Signal()
    busy = Signal(bool)
    progressed = Signal(float, str)
    failed = Signal(str, str)
    enhanced = Signal()
    exported = Signal(object)

    def __init__(self, player: Player, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.player = player
        self.options = EnhanceOptions()
        self.info: MediaInfo | None = None
        self.source: AudioStore | None = None
        self.analysis: Analysis | None = None
        self.result: EnhanceResult | None = None
        self.preview: AudioStore | None = None
        self.preview_span: tuple[float, float] | None = None
        self.stems = None
        self.reference_name = ""
        self.preview_seconds = 15.0
        self.difference = None  # envelope of enhanced minus original
        self._generation = 0  # changes with the audio or its stems
        self._calibrated: tuple[Any, Plan, list] | None = None
        self._worker: Worker | None = None
        self._old: list[Worker] = []
        self._again = QTimer(self, singleShot=True, interval=450)
        self._again.timeout.connect(self._rerun)

    # --- jobs --------------------------------------------------------------

    @property
    def working(self) -> bool:
        return self._worker is not None

    def _start(self, fn: Callable[[Progress], Any], done: Callable[[Any], None], drop: Callable[[Any], None] | None = None) -> None:
        self.cancel(silent=True)
        w = Worker(fn, [old.over for old in self._old], self)
        self._worker = w

        def finish(result: Any) -> None:
            if self._worker is not w:
                if drop:
                    drop(result)  # superseded: free its buffers
                return
            self._worker = None
            self.busy.emit(False)
            done(result)

        def fail(key: str, detail: str) -> None:
            if self._worker is not w:
                return
            self._worker = None
            self.busy.emit(False)
            self.failed.emit(key, detail)

        w.progressed.connect(lambda f, s: self._worker is w and self.progressed.emit(f, s))
        w.succeeded.connect(finish)
        w.failed.connect(fail)
        w.finished.connect(lambda: self._retire(w))
        self._old.append(w)
        self.busy.emit(True)
        w.start()

    def _retire(self, w: Worker) -> None:
        if w in self._old:
            self._old.remove(w)
        w.deleteLater()

    def cancel(self, silent: bool = False) -> None:
        self._again.stop()
        w, self._worker = self._worker, None
        if w is not None:
            w.token.cancel()
            self.busy.emit(False)
            if not silent:
                self.failed.emit("error.cancelled", "")

    def close(self) -> None:
        self.cancel(silent=True)
        self.player.close()
        for w in list(self._old):
            w.wait(10000)
        self._forget_result()
        for s in (self.source, self.stems):
            if s is not None:
                s.close()
        self.source = self.stems = None

    # --- open --------------------------------------------------------------

    def open(self, path: str | Path) -> None:
        def job(p: Progress):
            store, info = load(path, p.sub(0, 0.25, "step.load"))
            try:
                return store, info, analyze(store, info, p.sub(0.25, 1.0, "step.analyze"))
            except BaseException:
                store.close()
                raise

        def done(r) -> None:
            old, stems = self.source, self.stems
            self._forget_result()
            self.source, self.info, self.analysis = r
            self.stems = None
            self._generation += 1
            self.options = replace(self.options, overrides={}, use_stems=False)
            self.player.load(self.source)
            for s in (old, stems):
                if s is not None:
                    s.close()
            self.changed.emit()

        self._start(job, done, lambda r: r[0].close())

    def _forget_result(self) -> None:
        self.player.set_enhanced(None)
        if self.result is not None and self.result.output is not self.source:
            self.result.output.close()
        if self.preview is not None:
            self.preview.close()
        self.result = self.preview = self.preview_span = self.difference = None

    # --- options -----------------------------------------------------------

    def set_options(self, **changes) -> None:
        """Apply new settings; an existing result or preview is refreshed shortly after."""
        self.options = replace(self.options, **changes)
        self.options_changed.emit()
        if self.result is not None or self.preview is not None:
            self._again.start()

    def override(self, module: str, **changes) -> None:
        o = dict(self.options.overrides)
        cur = deepcopy(o.get(module, ModuleOverride()))
        if "param" in changes:
            key, value = changes.pop("param")
            cur.params[key] = value
        for k, v in changes.items():
            setattr(cur, k, v)
        o[module] = cur
        self.set_options(overrides=o)

    def clear_overrides(self) -> None:
        self.set_options(overrides={})

    def _rerun(self) -> None:
        if self.source is None:
            return
        if self.preview is not None:
            self.make_preview(self.preview_span)
        elif self.result is not None:
            self.enhance()

    def _key(self, opt: EnhanceOptions) -> Any:
        """Everything the calibration depends on. The intensity slider is not part of it."""
        return (self._generation, opt.preset, opt.ceiling_dbtp, opt.target_lufs, opt.max_gr, opt.use_stems, opt.unlock_safety,
                opt.reference and opt.reference.name, opt.reference_amount, repr(sorted(opt.overrides.items())))  # fmt: skip

    def _calibrated_plan(self, p: Progress, opt: EnhanceOptions, stems) -> tuple[Plan, list]:
        key, known = self._key(opt), self._calibrated
        if known is None or known[0] != key:
            plan, findings = make_plan(self.source, self.analysis, opt, stems, p)
            known = self._calibrated = (key, plan, findings)
        plan = deepcopy(known[1])
        plan.intensity = opt.intensity
        return plan, known[2]

    def current_plan(self) -> tuple[Plan, bool] | None:
        """Plan for the present settings, and whether its safe limits were measured."""
        if self.source is None or self.analysis is None:
            return None
        opt, known = self.options, self._calibrated
        if known is not None and known[0] == self._key(opt):
            plan = deepcopy(known[1])
            plan.intensity = opt.intensity
            return plan, True
        return make_plan(self.source, self.analysis, opt, self.stems if opt.use_stems else None, calibrate=False)[0], False

    # --- enhance and preview -----------------------------------------------

    def enhance(self) -> None:
        if self.source is None or self.analysis is None:
            return
        source, a, opt = self.source, self.analysis, self.options
        stems = self.stems if opt.use_stems else None

        def job(p: Progress):
            plan, findings = self._calibrated_plan(p.sub(0, 0.15, "step.plan"), opt, stems)
            r = enhance(source, a, opt, stems, p.sub(0.15, 0.98), plan, findings)
            if r.no_action:
                return r, None
            gain = r.verification.delta_gain if r.verification else 1.0
            return r, difference_envelope(source, r.output, gain, a.time.hop, p.sub(0.98, 1.0, "step.compare"))

        def done(both) -> None:
            r, difference = both
            known = self._calibrated
            if known is not None and known[0] == self._key(opt):  # the module list shows this plan
                for k, m in r.plan.modules.items():
                    known[1].modules[k].idle = m.idle
            mode = self.player.mode
            self._forget_result()
            self.result, self.difference = r, difference
            if not r.no_action:
                dg = r.verification.delta_gain if r.verification else 1.0
                self.player.set_enhanced(r.output, r.gain_original, r.gain_enhanced, dg)
                self.player.mode = mode if mode != "original" else "enhanced"
                self.player.loop = None
            self.changed.emit()
            self.enhanced.emit()

        self._start(job, done, lambda r: None if r[0].output is source else r[0].output.close())

    def make_preview(self, span: tuple[float, float] | None = None) -> None:
        """Smart preview: the passage where processing matters most, ready in a moment."""
        if self.source is None or self.analysis is None:
            return
        source, a, opt = self.source, self.analysis, self.options
        stems, seconds = (self.stems if opt.use_stems else None), self.preview_seconds

        def job(p: Progress):
            plan, findings = self._calibrated_plan(p.sub(0, 0.5, "step.plan"), opt, stems)
            if plan.is_bypass():
                return EnhanceResult(plan, source, a, a, no_action=True, findings=findings)
            window = span or predicted_preview(a, seconds)
            store, go, ge = render_preview(source, a, plan, window, stems, p.sub(0.5, 1.0, "step.render"))
            return plan, store, go, ge, window

        def done(r) -> None:
            if isinstance(r, EnhanceResult):
                self._forget_result()
                self.result = r
                self.changed.emit()
                self.enhanced.emit()
                return
            _, store, go, ge, window = r
            mode, playing = self.player.mode, self.player.playing
            fresh = self.preview is None
            self._forget_result()
            self.preview, self.preview_span = store, window
            self.player.set_enhanced(store, go, ge, 10 ** ((go - ge) / 20))
            self.player.mode = mode if mode != "original" else "enhanced"
            self.player.loop = (int(window[0] * source.sr), int(window[1] * source.sr))
            if fresh or not playing:
                self.player.seek(int(window[0] * source.sr))
            self.player.play()
            self.changed.emit()

        self._start(job, done, lambda r: None if isinstance(r, EnhanceResult) else r[1].close())

    def best_passage(self, seconds: float = 15.0) -> tuple[float, float] | None:
        """Where the finished result differs most from the original."""
        if self.source is None or self.analysis is None:
            return None
        if self.result is None or self.result.no_action:
            return predicted_preview(self.analysis, seconds)
        r = self.result
        gain = r.verification.delta_gain if r.verification else 1.0
        return smart_preview(self.source, r.output, gain, self.analysis, seconds)

    # --- reference, stems, export ------------------------------------------

    def load_reference(self, path: str | Path) -> None:
        def job(p: Progress):
            store, info = load(path, p.sub(0, 0.25, "step.load"))
            try:
                return ReferenceProfile.from_analysis(analyze(store, info, p.sub(0.25, 1.0, "step.analyze")), info.name)
            finally:
                store.close()

        def done(ref: ReferenceProfile) -> None:
            self.reference_name = ref.name
            self.set_options(reference=ref)
            self.changed.emit()

        self._start(job, done)

    def clear_reference(self) -> None:
        self.reference_name = ""
        self.set_options(reference=None)
        self.changed.emit()

    def separate_stems(self) -> None:
        from ..ai import runtime
        from ..ai.separate import load_model, separate

        source = self.source
        card = runtime.best_model()
        if source is None or card is None:
            self.failed.emit("error.model", "")
            return

        def done(stems) -> None:
            self.stems = stems
            self._generation += 1
            self.set_options(use_stems=True)
            self.changed.emit()

        self._start(lambda p: separate(source, load_model(card), card.key, p.sub(0, 1, "step.separate")), done, lambda s: s.close())

    def export(self, path: str | Path, spec: ExportSpec, with_stems=False, with_report=False, overwrite=False) -> None:
        r, source, info = self.result, self.source, self.info
        if source is None or info is None:
            return
        out = r.output if r is not None else source
        modified = r is not None and not r.no_action
        stems = self.stems if with_stems else None

        def job(p: Progress) -> list[ExportReport]:
            share = 1.0 if stems is None else 0.4
            done = [export(out, path, spec, info.path, modified, overwrite, p.sub(0, share, "step.export"))]
            if with_report and r is not None:
                save_html(build_report(r, info.name, done[0]), Path(done[0].path).with_suffix(".html"))
            if stems is not None:
                base = Path(done[0].path)
                part = 0.6 / len(stems.stores)
                for i, (name, store) in enumerate(stems.stores.items()):
                    q = p.sub(0.4 + i * part, 0.4 + (i + 1) * part, "step.export")
                    done.append(export(store, base.with_name(f"{base.stem} - {name}{base.suffix}"), spec, info.path, progress=q))
            return done

        self._start(job, self.exported.emit)

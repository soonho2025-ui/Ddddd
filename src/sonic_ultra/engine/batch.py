"""Processes many files one after another. One bad file never stops the rest."""

from __future__ import annotations

import errno
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..analysis.analyzer import analyze
from ..core.errors import CancelledError, SonicError
from ..core.job import CancelToken, Progress
from ..io import INPUT_EXTENSIONS, ExportReport, ExportSpec, export, load
from .enhancer import EnhanceOptions, enhance
from .report import build_report, save_html

_log = logging.getLogger(__name__)


@dataclass
class BatchItem:
    path: Path
    state: str = "waiting"  # waiting | running | done | kept | failed | cancelled
    progress: float = 0.0
    stage: str = ""
    error: str = ""  # translation key
    detail: str = ""
    export: ExportReport | None = None
    loudness: tuple[float, float] | None = None
    modules: list[str] = field(default_factory=list)
    separation: object | None = None  # StemQuality when stems were used


@dataclass
class BatchOptions:
    output_dir: Path
    enhance: EnhanceOptions = field(default_factory=EnhanceOptions)
    export: ExportSpec = field(default_factory=ExportSpec)
    suffix: str = " (SONIC ULTRA)"
    write_report: bool = False
    copy_untouched: bool = False  # also export songs that needed no processing


def error_key(e: BaseException) -> str:
    if isinstance(e, SonicError):
        return e.code
    if isinstance(e, OSError) and e.errno == errno.ENOSPC:
        return "error.no_space"
    return "error.generic"


def collect(paths: list[Path]) -> list[Path]:
    """Expand folders and keep supported audio files, without duplicates."""
    out: list[Path] = []
    for p in paths:
        found = sorted(q for q in p.rglob("*") if q.is_file()) if p.is_dir() else [p]
        for q in found:
            if q.suffix.lower() in INPUT_EXTENSIONS and not q.name.startswith(".") and q not in out:
                out.append(q)
    return out


def run_batch(
    items: list[BatchItem],
    opt: BatchOptions,
    changed: Callable[[BatchItem], None] | None = None,
    cancel: CancelToken | None = None,
) -> list[BatchItem]:
    cancel = cancel or CancelToken()
    notify = changed or (lambda item: None)
    for item in items:
        if item.state != "waiting":
            continue
        if cancel.cancelled:
            item.state = "cancelled"
            notify(item)
            continue
        _process(item, opt, notify, cancel)
    return items


def _separate(source, progress: Progress):
    from ..ai import runtime
    from ..ai.separate import load_model, separate
    from ..core.errors import ModelUnavailableError

    card = runtime.best_model()
    if card is None:
        raise ModelUnavailableError("no separation model is ready")
    return separate(source, load_model(card), card.key, progress)


def _process(item: BatchItem, opt: BatchOptions, notify, cancel: CancelToken) -> None:
    def report(f: float, stage: str) -> None:
        item.progress, item.stage = f, stage
        notify(item)

    p = Progress(report, cancel)
    item.state = "running"
    source = result = stems = None
    try:
        source, info = load(item.path, p.sub(0, 0.05, "step.load"))
        a = analyze(source, info, p.sub(0.05, 0.25, "step.analyze"))
        start = 0.25
        if opt.enhance.use_stems and not a.silent:
            stems = _separate(source, p.sub(0.25, 0.6, "step.separate"))
            item.separation = stems.quality
            start = 0.6
        result = enhance(source, a, opt.enhance, stems, p.sub(start, 0.9))
        item.modules = result.plan.audible()
        item.loudness = (a.loudness.integrated, result.after.loudness.integrated)
        if result.no_action and not opt.copy_untouched:
            item.state = "kept"
        else:
            target = opt.output_dir / f"{item.path.stem}{opt.suffix}"
            item.export = export(
                result.output, target, opt.export, item.path,
                modified=not result.no_action, progress=p.sub(0.9, 1.0, "step.export"),
            )  # fmt: skip
            item.state = "kept" if result.no_action else "done"
        if opt.write_report:
            opt.output_dir.mkdir(parents=True, exist_ok=True)
            save_html(build_report(result, item.path.name, item.export), opt.output_dir / f"{item.path.stem}{opt.suffix}.html")
        item.progress = 1.0
    except CancelledError:
        item.state, item.error = "cancelled", "error.cancelled"
    except Exception as e:
        if not isinstance(e, SonicError):  # expected failures need no stack trace
            _log.exception("batch item failed")
        item.state, item.error, item.detail = "failed", error_key(e), str(e)
    finally:
        if result is not None and result.output is not source:
            result.output.close()
        if stems is not None:
            stems.close()
        if source is not None:
            source.close()
    notify(item)

"""Command line interface. Uses the same engine as the desktop application."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .core.audio import Workspace
from .core.errors import SonicError
from .core.job import CancelToken, Progress
from .i18n import LANGUAGES, detect, reason, set_language, tr
from .io.encoder import BIT_DEPTHS, BITRATES, SAMPLE_RATES


class _Bar:
    def __init__(self, quiet: bool) -> None:
        self.on = not quiet and sys.stderr.isatty()

    def __call__(self, f: float, stage: str) -> None:
        if self.on:
            text = tr(stage) if stage else ""
            sys.stderr.write(f"\r\033[K{f * 100:5.1f}%  {text}")
            if f >= 1:
                sys.stderr.write("\r\033[K")
            sys.stderr.flush()


def _parser() -> argparse.ArgumentParser:
    from .engine.presets import PRESET_ORDER

    p = argparse.ArgumentParser(prog="sonic-ultra-cli", description="SONIC ULTRA AI: Hear Every Detail.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--lang", choices=sorted(LANGUAGES), default=None)
    p.add_argument("--quiet", action="store_true", help="no progress display")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="measure files without changing anything")
    a.add_argument("files", nargs="+", type=Path)

    e = sub.add_parser("enhance", help="enhance files or folders")
    e.add_argument("files", nargs="+", type=Path)
    e.add_argument("-o", "--output", type=Path, default=None, help="output folder (default: next to each file)")
    e.add_argument("-p", "--preset", choices=PRESET_ORDER, default="auto")
    e.add_argument("-i", "--intensity", type=float, default=50.0, help="0-100; 100 is the measured safe limit of the song")
    e.add_argument("-f", "--format", choices=("wav", "flac", "mp3", "aac"), default="flac")
    e.add_argument("--bits", type=int, choices=(16, 24, 32), default=24, help="32 is float and WAV only")
    e.add_argument("--bitrate", type=int, choices=BITRATES["mp3"], default=320, help="kbps for MP3 and AAC")
    e.add_argument("--rate", type=int, choices=SAMPLE_RATES, default=None, help="output sample rate (default: keep)")
    e.add_argument("--ceiling", type=float, default=-1.0, help="true-peak ceiling in dBTP")
    e.add_argument("--lufs", type=float, default=None, help="target loudness (default: as the original or preset)")
    e.add_argument("--reference", type=Path, default=None, help="song whose tonal balance to move toward")
    e.add_argument("--stems", action="store_true", help="use AI stem separation if a model is ready")
    e.add_argument("--report", action="store_true", help="also write an HTML report")
    e.add_argument("--copy-untouched", action="store_true", help="also export songs that needed nothing")

    sub.add_parser("models", help="list optional AI models")
    d = sub.add_parser("download-model", help="download the weights of an AI model")
    d.add_argument("model")
    return p


def _analyze(files: list[Path], bar: _Bar) -> int:
    from .analysis.analyzer import analyze
    from .engine.batch import collect
    from .engine.planner import build_plan
    from .engine.report import _mmss, fmt, metrics
    from .io import load

    code = 0
    for f in collect(files) or files:
        try:
            p = Progress(bar)
            store, info = load(f, p.sub(0, 0.2, "step.load"))
            a = analyze(store, info, p.sub(0.2, 1.0, "step.analyze"))
        except SonicError as e:
            print(f"{f}: {tr(e.code)} ({e})", file=sys.stderr)
            code = 1
            continue
        print(f"\n{info.name}")
        depth = f"{info.bit_depth} bit" if info.bit_depth else f"{info.bitrate_bps / 1000:.0f} kbps"
        print(f"  {tr('field.format')}: {info.codec.upper()}, {info.sr} Hz, {info.channels} ch, {depth}, {_mmss(info.duration)}")
        for k, v in metrics(a).items():
            print(f"  {tr('field.' + k)}: {fmt(k, v)}")
        cut = a.lossy.cutoff_hz
        print(f"  {tr('field.cutoff')}: {f'{cut:.0f} Hz' if cut else tr('value.full_band')}")
        print(f"  {tr('field.profile')}: {tr('profile.' + a.profile.label)}")
        parts = ", ".join(f"{_mmss(s.start)} {tr('section.' + s.label)}" for s in a.sections)
        print(f"  {tr('field.sections')}: {parts}")
        plan = build_plan(a)
        found = [reason(r) for m in plan.modules.values() if m.enabled for r in m.reasons]
        print("  " + ("\n  ".join(f"- {t}" for t in found) if found else tr("result.no_action")))
        store.close()
    return code


def _enhance(o: argparse.Namespace, bar: _Bar) -> int:
    from .analysis.analyzer import analyze
    from .engine.batch import BatchItem, BatchOptions, collect, run_batch
    from .engine.enhancer import EnhanceOptions
    from .engine.reference import ReferenceProfile
    from .io import ExportSpec, load

    bits = o.bits
    if o.format in BIT_DEPTHS and bits not in BIT_DEPTHS[o.format]:
        print(f"{o.format.upper()}: {', '.join(map(str, BIT_DEPTHS[o.format]))} bit", file=sys.stderr)
        return 2
    files = collect(o.files)
    missing = [f for f in o.files if not f.exists()]
    for f in missing:
        print(f"{f}: {tr('error.format')}", file=sys.stderr)
    if not files:
        return 1
    ref = None
    if o.reference:
        store, info = load(o.reference)
        ref = ReferenceProfile.from_analysis(analyze(store, info), info.name)
        store.close()
    opt = EnhanceOptions(preset=o.preset, intensity=min(1.0, max(0.0, o.intensity / 100)), ceiling_dbtp=o.ceiling,
                         target_lufs=o.lufs, reference=ref, use_stems=o.stems)  # fmt: skip
    spec = ExportSpec(format=o.format, bit_depth=bits, bitrate_kbps=o.bitrate, sample_rate=o.rate, ceiling_dbtp=o.ceiling)
    cancel = CancelToken()
    failed = len(missing)
    try:
        for f in files:
            item = BatchItem(f)
            out = o.output or f.parent
            run_batch([item], BatchOptions(out, opt, spec, write_report=o.report, copy_untouched=o.copy_untouched),
                      lambda q: bar(q.progress, q.stage), cancel)  # fmt: skip
            if item.state == "done":
                b, a = item.loudness
                print(f"{f.name} -> {item.export.path}  ({b:.1f} -> {a:.1f} LUFS, {item.export.true_peak_dbtp:.1f} dBTP)")
                print("  " + ", ".join(tr(f"module.{k}") for k in item.modules))
                if q := item.separation:
                    found = ", ".join(tr(f"stem.{k}") for k in q.presence_db if q.has(k)) or "-"
                    print("  " + tr("report.separation", residual=q.residual_db, found=found))
                for n in item.export.notes:
                    print(f"  {tr(n)}")
            elif item.state == "kept":
                print(f"{f.name}: {tr('result.no_action' if o.preset == 'auto' else 'result.no_action_preset')}")
            else:
                failed += 1
                print(f"{f.name}: {tr(item.error)} {item.detail}", file=sys.stderr)
    except KeyboardInterrupt:
        print(tr("error.cancelled"), file=sys.stderr)
        return 130
    return 1 if failed else 0


def _models() -> int:
    from .ai import runtime

    for m in runtime.MODELS.values():
        st = runtime.status(m)
        print(f"{m.key}  [{tr('model.status.' + st)}]  {m.license}\n  {tr(m.notes)}\n  {m.source}")
        if st == "install":
            print(f"  {runtime.install_hint(m)}")
    return 0


def _download(key: str, bar: _Bar) -> int:
    from .ai import runtime

    if key not in runtime.MODELS:
        print(", ".join(runtime.MODELS), file=sys.stderr)
        return 2
    runtime.download(runtime.MODELS[key], Progress(bar, stage="step.download"))
    print(tr("model.status.ready"))
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # a song title must not stop a job because the terminal lacks a letter
            stream.reconfigure(errors="replace")
    o = _parser().parse_args(argv)
    set_language(o.lang or detect())
    bar = _Bar(o.quiet)
    try:
        if o.cmd == "analyze":
            return _analyze(o.files, bar)
        if o.cmd == "enhance":
            return _enhance(o, bar)
        if o.cmd == "models":
            return _models()
        return _download(o.model, bar)
    except SonicError as e:
        print(f"{tr(e.code)} ({e})", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        Workspace.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())

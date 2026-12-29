"""Writing results. The source file can never be the target.

Order of operations: optional sample-rate conversion, true-peak re-check
(conversion and lossy coding both move inter-sample peaks), then word-length
reduction with TPDF dither only when it is needed.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from ..analysis.loudness import true_peak
from ..core.audio import AudioStore, Workspace
from ..core.errors import EncodeError
from ..core.job import Progress
from . import ffmpeg
from .resample import resample_store

EXTENSIONS = {"wav": ".wav", "flac": ".flac", "mp3": ".mp3", "aac": ".m4a"}
BIT_DEPTHS = {"wav": (16, 24, 32), "flac": (16, 24)}  # 32 = IEEE float
BITRATES = {"mp3": (320, 256, 192), "aac": (320, 256, 192)}
SAMPLE_RATES = (44100, 48000, 88200, 96000, 176400, 192000)
_LOSSY_MAX_SR = 48000
_BLOCK = 1 << 18


@dataclass
class ExportSpec:
    format: str = "wav"
    bit_depth: int = 24
    bitrate_kbps: int = 320
    sample_rate: int | None = None  # None keeps the source rate
    dither: str = "auto"  # auto | on | off
    ceiling_dbtp: float = -1.0
    copy_tags: bool = True


@dataclass
class ExportReport:
    path: str
    sample_rate: int
    true_peak_dbtp: float
    trim_db: float = 0.0  # gain applied so conversion/codec peaks respect the ceiling
    dithered: bool = False
    clipped_samples: int = 0
    notes: list[str] = field(default_factory=list)  # translation keys


def unique_path(path: Path) -> Path:
    """Append ``(2)``, ``(3)`` ... instead of replacing an existing file."""
    if not path.exists():
        return path
    for i in range(2, 10000):
        candidate = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise EncodeError("could not find a free file name")


def _same_file(a: Path, b: Path) -> bool:
    try:
        if a.exists() and b.exists():
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def export(
    store: AudioStore,
    path: str | os.PathLike,
    spec: ExportSpec,
    source_path: str | os.PathLike | None = None,
    modified: bool = True,
    overwrite: bool = False,
    progress: Progress | None = None,
) -> ExportReport:
    """Encode ``store``.

    ``modified`` is False when the signal is the untouched source; then no gain
    trim is applied, and a same-depth export is bit-identical to the source.
    """
    progress = progress or Progress()
    if spec.format not in EXTENSIONS:
        raise EncodeError(f"unknown output format: {spec.format}")
    if spec.format in BIT_DEPTHS and spec.bit_depth not in BIT_DEPTHS[spec.format]:
        raise EncodeError(f"{spec.format.upper()} does not support {spec.bit_depth}-bit output here")
    target = Path(path)
    if target.suffix.lower() != EXTENSIONS[spec.format]:
        target = target.with_name(target.name + EXTENSIONS[spec.format])
    if source_path is not None and _same_file(target, Path(source_path)):
        raise EncodeError("the original file is never overwritten; choose another name")
    if not overwrite:
        target = unique_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)

    report = ExportReport(path=os.fspath(target), sample_rate=store.sr, true_peak_dbtp=0.0)
    out_sr = spec.sample_rate or store.sr
    lossy = spec.format in ("mp3", "aac")
    if lossy and out_sr > _LOSSY_MAX_SR:
        out_sr = 48000 if out_sr % 48000 == 0 else 44100
        report.notes.append("export.note.lossy_rate")
    work = store
    if out_sr != store.sr:
        work = resample_store(store, out_sr, progress.sub(0.0, 0.3))
        report.sample_rate = out_sr
        modified = True

    tmp = target.with_name(f".{target.stem}.{os.getpid()}.part{target.suffix}")
    try:
        trim = 0.0
        tp = float(true_peak(work, progress.sub(0.3, 0.4)).max())
        if modified and tp > spec.ceiling_dbtp + 0.02:
            trim = spec.ceiling_dbtp - tp
        if lossy:
            tp_out = _encode_lossy(work, tmp, spec, trim, progress.sub(0.4, 0.8))
            if tp_out > max(0.0, spec.ceiling_dbtp):
                # The codec pushed peaks past full scale: players would clip.
                trim -= tp_out - max(-0.1, spec.ceiling_dbtp) + 0.05
                report.notes.append("export.note.codec_headroom")
                tp_out = _encode_lossy(work, tmp, spec, trim, progress.sub(0.8, 0.98))
            report.true_peak_dbtp = tp_out
        else:
            _write_pcm(work, tmp, spec, trim, report, progress.sub(0.4, 0.95))
            report.true_peak_dbtp = tp + trim
        report.trim_db = trim
        if spec.copy_tags and source_path is not None:
            _copy_tags(Path(source_path), tmp, spec.format)
        os.replace(tmp, target)
    except (sf.LibsndfileError, OSError) as exc:
        raise EncodeError(f"could not write {target.name}: {exc}") from exc
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        if work is not store:
            work.close()
    progress.report(1.0)
    return report


def _on_grid(work: AudioStore, scale: float) -> bool:
    for a in range(0, work.frames, _BLOCK):
        y = np.asarray(work.data[a : a + _BLOCK], dtype=np.float64) * scale
        if not np.array_equal(y, np.rint(y)):
            return False
    return True


def _write_pcm(work, tmp, spec, trim_db, report, progress) -> None:
    fmt = spec.format.upper()
    container = fmt
    size = work.frames * work.channels * (spec.bit_depth // 8)
    if fmt == "WAV" and size > 0xFFFFFFFF - 4096:
        container = "RF64"  # plain WAV cannot exceed 4 GiB
    gain = 10 ** (trim_db / 20) if trim_db else None
    if spec.bit_depth == 32:
        with sf.SoundFile(os.fspath(tmp), "w", work.sr, work.channels, "FLOAT", format=container) as f:
            for a in range(0, work.frames, _BLOCK):
                block = np.asarray(work.data[a : a + _BLOCK])
                f.write((block * gain if gain else block).astype(np.float32))
                progress.report(min(1.0, (a + _BLOCK) / work.frames))
        return
    scale = float(1 << (spec.bit_depth - 1))
    # Truncating to 16 bits without dither turns fades and reverb tails into
    # correlated distortion. At 24 bits the error sits near -144 dBFS, below any
    # converter's own noise, so "auto" leaves it alone.
    # Samples already on the target grid (an untouched 16-bit source) need none.
    dither = spec.dither == "on" or (
        spec.dither == "auto" and spec.bit_depth == 16 and not (gain is None and _on_grid(work, scale))
    )
    report.dithered = dither
    rng = np.random.default_rng(0x50C1)
    with sf.SoundFile(
        os.fspath(tmp), "w", work.sr, work.channels, f"PCM_{spec.bit_depth}", format=container
    ) as f:
        for a in range(0, work.frames, _BLOCK):
            x = np.asarray(work.data[a : a + _BLOCK], dtype=np.float64)
            y = x * (scale * gain) if gain else x * scale
            if dither:
                y = y + rng.random(y.shape) - rng.random(y.shape)
            y = np.rint(y)
            over = (y > scale - 1) | (y < -scale)
            n_over = int(np.count_nonzero(over & (np.abs(x * (gain or 1.0)) > 1.0)))
            report.clipped_samples += n_over
            np.clip(y, -scale, scale - 1, out=y)
            if spec.bit_depth == 16:
                f.write(y.astype(np.int16))
            else:
                f.write(y.astype(np.int32) << 8)
            progress.report(min(1.0, (a + _BLOCK) / work.frames))


def _encode_lossy(work, tmp, spec, trim_db, progress) -> float:
    """Encode with FFmpeg, decode the result again and return its true peak."""
    if spec.format == "mp3":
        if "libmp3lame" not in ffmpeg.available_encoders():
            raise EncodeError("this FFmpeg build has no MP3 encoder (libmp3lame)")
        codec = ["-c:a", "libmp3lame", "-b:a", f"{spec.bitrate_kbps}k", "-compression_level", "0"]
        muxer = "mp3"
    else:
        enc = ffmpeg.best_aac_encoder()
        if enc is None:
            raise EncodeError("this FFmpeg build has no AAC encoder")
        codec = ["-c:a", enc, "-b:a", f"{spec.bitrate_kbps}k"]
        muxer = "ipod"
    args = ["-v", "error", "-y", "-f", "f32le", "-ar", str(work.sr), "-ac", str(work.channels),
            "-i", "pipe:0", *codec, "-f", muxer, ffmpeg.file_url(tmp)]  # fmt: skip
    gain = np.float32(10 ** (trim_db / 20))
    err_path = Workspace.new_file(".err")
    try:
        with open(err_path, "wb+") as err:
            cmd = [ffmpeg.require_ffmpeg(), "-hide_banner", *args]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err,
                                    **ffmpeg._no_window())  # fmt: skip
            try:
                for a in range(0, work.frames, _BLOCK):
                    block = np.ascontiguousarray(work.data[a : a + _BLOCK], dtype=np.float32)
                    proc.stdin.write((block * gain).tobytes())
                    progress.report(0.8 * min(1.0, (a + _BLOCK) / work.frames))
                proc.stdin.close()
            except BrokenPipeError:
                pass
            except BaseException:
                proc.kill()
                raise
            finally:
                code = proc.wait()
            if code != 0:
                err.seek(0)
                raise EncodeError(err.read().decode("utf-8", "replace").strip()[-400:] or "encoder failed")
    finally:
        err_path.unlink(missing_ok=True)
    from .decoder import load

    decoded, _ = load(tmp, progress.sub(0.8, 0.95))
    tp = float(true_peak(decoded).max())
    decoded.close()
    return tp


def _copy_tags(source: Path, target: Path, fmt: str) -> None:
    """Copy text tags by remuxing without re-encoding. Failure only loses tags."""
    if fmt == "wav" or ffmpeg.find_ffmpeg() is None or not source.is_file():
        return
    muxer = {"flac": "flac", "mp3": "mp3", "aac": "ipod"}[fmt]
    tagged = target.with_name(target.name + ".tag")
    args = ["-v", "error", "-y", "-i", ffmpeg.file_url(target), "-i", ffmpeg.file_url(source),
            "-map", "0:a:0", "-map_metadata", "1", "-map_metadata:s:a", "1:s:a",
            "-c", "copy", "-f", muxer, ffmpeg.file_url(tagged)]  # fmt: skip
    try:
        result = ffmpeg.run(args)
        if result.returncode == 0 and tagged.stat().st_size > 0:
            os.replace(tagged, target)
    except OSError:
        pass
    finally:
        tagged.unlink(missing_ok=True)

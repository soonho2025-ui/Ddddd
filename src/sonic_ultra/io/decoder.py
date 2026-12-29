"""Reading audio files into :class:`AudioStore` without altering a single sample.

libsndfile handles PCM containers (WAV, AIFF, FLAC, CAF) and Ogg; FFmpeg
handles MP3, AAC, M4A and ALAC. If the first choice fails the other one is
tried, because extensions are often wrong.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from ..core.audio import AudioStore, Workspace
from ..core.errors import AudioFormatError
from ..core.job import Progress
from . import ffmpeg

INPUT_EXTENSIONS = (
    ".mp3", ".wav", ".flac", ".aac", ".m4a", ".mp4", ".alac", ".ogg", ".oga",
    ".opus", ".aiff", ".aif", ".aifc", ".caf", ".w64", ".rf64",
)  # fmt: skip

LOSSY_CODECS = {"mp3", "mp3float", "mp2", "aac", "vorbis", "opus", "ac3", "eac3", "wmav2", "wmapro"}
_SNDFILE_FIRST = {".wav", ".flac", ".aiff", ".aif", ".aifc", ".ogg", ".oga", ".opus", ".caf", ".w64", ".rf64"}
_SUBTYPE_BITS = {
    "PCM_S8": 8, "PCM_U8": 8, "PCM_16": 16, "PCM_24": 24, "PCM_32": 32, "FLOAT": 32, "DOUBLE": 64,
}  # fmt: skip
_MIN_FRAMES = 1024
_BLOCK = 1 << 18


@dataclass
class MediaInfo:
    path: str
    size_bytes: int
    container: str
    codec: str
    lossy_codec: bool
    sr: int
    channels: int
    frames: int
    bit_depth: int | None  # None for lossy codecs, which have no PCM word length
    is_float: bool
    bitrate_bps: int
    bitrate_from_stream: bool  # False: derived from file size and duration

    @property
    def name(self) -> str:
        return Path(self.path).name

    @property
    def duration(self) -> float:
        return self.frames / self.sr if self.sr else 0.0

    def as_dict(self) -> dict:
        d = asdict(self)
        d["duration"] = self.duration
        return d


def _average_bitrate(size: int, frames: int, sr: int) -> int:
    return int(size * 8 * sr / frames) if frames else 0


def probe(path: str | os.PathLike) -> MediaInfo:
    """Read format information without decoding the whole file."""
    p = Path(path)
    if not p.is_file():
        raise AudioFormatError(f"file not found: {p.name}")
    size = p.stat().st_size
    if size == 0:
        raise AudioFormatError(f"file is empty: {p.name}")
    first, second = (_probe_sndfile, _probe_ffmpeg)
    if p.suffix.lower() not in _SNDFILE_FIRST:
        first, second = second, first
    try:
        return first(p, size)
    except Exception as exc:
        try:
            return second(p, size)
        except Exception:
            raise AudioFormatError(f"unsupported or damaged audio file: {p.name} ({exc})") from exc


def _probe_sndfile(p: Path, size: int) -> MediaInfo:
    i = sf.info(os.fspath(p))
    sub = i.subtype
    codec = {"VORBIS": "vorbis", "OPUS": "opus"}.get(sub, "")
    if sub.startswith("MPEG_LAYER"):
        codec = "mp3"
    lossy = bool(codec)
    if not codec:
        codec = "flac" if i.format == "FLAC" else f"pcm {sub.lower().replace('pcm_', '')}"
    return MediaInfo(
        path=os.fspath(p), size_bytes=size, container=i.format, codec=codec, lossy_codec=lossy,
        sr=i.samplerate, channels=i.channels, frames=i.frames,
        bit_depth=None if lossy else _SUBTYPE_BITS.get(sub, 16),
        is_float=sub in ("FLOAT", "DOUBLE"),
        bitrate_bps=_average_bitrate(size, i.frames, i.samplerate), bitrate_from_stream=False,
    )  # fmt: skip


def _probe_ffmpeg(p: Path, size: int) -> MediaInfo:
    s = ffmpeg.probe_stream(p)
    lossy = s.codec in LOSSY_CODECS
    frames = int(round((s.duration or 0.0) * s.sr))
    rate = s.stream_bitrate or s.container_bitrate or _average_bitrate(size, frames, s.sr)
    return MediaInfo(
        path=os.fspath(p), size_bytes=size, container=s.container, codec=s.codec.replace("float", ""),
        lossy_codec=lossy, sr=s.sr, channels=s.channels, frames=frames,
        bit_depth=None if lossy else s.bits, is_float=s.sample_fmt.startswith(("flt", "dbl")) and not lossy,
        bitrate_bps=rate, bitrate_from_stream=s.stream_bitrate is not None,
    )  # fmt: skip


def load(path: str | os.PathLike, progress: Progress | None = None) -> tuple[AudioStore, MediaInfo]:
    """Decode a whole file. The source file is only ever opened for reading."""
    progress = progress or Progress()
    p = Path(path)
    info = probe(p)
    if info.channels not in (1, 2):
        raise AudioFormatError(f"only mono and stereo are supported, this file has {info.channels} channels")
    if not 8000 <= info.sr <= 384000:
        raise AudioFormatError(f"unsupported sample rate: {info.sr} Hz")
    order = [_load_sndfile, _load_ffmpeg]
    if p.suffix.lower() not in _SNDFILE_FIRST:
        order.reverse()
    failure: Exception | None = None
    store = None
    for loader in order:
        try:
            store = loader(p, info, progress)
            break
        except (sf.LibsndfileError, AudioFormatError, RuntimeError, OSError) as exc:
            failure = failure or exc
    if store is None:
        raise AudioFormatError(f"could not decode {p.name}: {failure}")
    if store.frames < _MIN_FRAMES:
        raise AudioFormatError(f"audio is too short to analyse: {p.name}")
    _reject_non_finite(store, p.name)
    if store.frames != info.frames:
        info.frames = store.frames
        if not info.bitrate_from_stream:
            info.bitrate_bps = _average_bitrate(info.size_bytes, info.frames, info.sr)
    progress.report(1.0)
    return store, info


def _reject_non_finite(store: AudioStore, name: str) -> None:
    if store.data.dtype.kind != "f":
        return
    for a in range(0, store.frames, _BLOCK * 4):
        if not np.isfinite(store.data[a : a + _BLOCK * 4]).all():
            raise AudioFormatError(f"file contains NaN or infinite samples: {name}")


def _load_sndfile(p: Path, info: MediaInfo, progress: Progress) -> AudioStore:
    with sf.SoundFile(os.fspath(p)) as f:
        dtype = np.float64 if f.subtype in ("PCM_32", "DOUBLE") else np.float32
        store = AudioStore.allocate(f.frames, f.channels, f.samplerate, dtype)
        pos = 0
        while pos < f.frames:
            block = f.read(min(_BLOCK, f.frames - pos), dtype=dtype.__name__, always_2d=True)
            if len(block) == 0:
                break
            store.data[pos : pos + len(block)] = block
            pos += len(block)
            progress.report(pos / f.frames)
        if pos < f.frames:  # truncated file: keep what really decoded
            store.data = store.data[:pos]
    return store


def _load_ffmpeg(p: Path, info: MediaInfo, progress: Progress) -> AudioStore:
    wide = info.bit_depth == 32 and not info.lossy_codec
    dtype, fmt = (np.float64, "f64le") if wide else (np.float32, "f32le")
    raw = Workspace.new_file(".dec")
    expected = max(1, info.frames * info.channels * np.dtype(dtype).itemsize)
    args = ["-v", "error", "-i", ffmpeg.file_url(p), "-map", "0:a:0", "-f", fmt, "-"]
    import subprocess

    err_path = Workspace.new_file(".err")
    done = 0
    try:
        with open(raw, "wb") as out, open(err_path, "wb+") as err:
            proc = ffmpeg.popen(args, stdout=subprocess.PIPE, stderr=err)
            try:
                while chunk := proc.stdout.read(1 << 20):
                    out.write(chunk)
                    done += len(chunk)
                    progress.report(min(0.99, done / expected))
            except BaseException:
                proc.kill()
                raise
            finally:
                proc.stdout.close()
                code = proc.wait()
            if code != 0 and done == 0:
                err.seek(0)
                raise AudioFormatError(err.read().decode("utf-8", "replace").strip()[-400:] or "decode failed")
        return AudioStore.from_raw_file(raw, info.channels, info.sr, dtype)
    except BaseException:
        raw.unlink(missing_ok=True)
        raise
    finally:
        err_path.unlink(missing_ok=True)

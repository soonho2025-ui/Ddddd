"""Locating and running the FFmpeg command line tool.

FFmpeg is used only for what libsndfile cannot do: MP3/AAC/M4A/ALAC decoding
and MP3/AAC encoding. Paths are always passed with the ``file:`` protocol so a
name such as ``http:song.mp3`` or ``-x.mp3`` can never be read as a URL or an
option.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ..core.errors import AudioFormatError


def _no_window() -> dict:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


@functools.lru_cache(maxsize=1)
def find_ffmpeg() -> str | None:
    override = os.environ.get("SONIC_ULTRA_FFMPEG")
    if override and Path(override).is_file():
        return override
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


def require_ffmpeg() -> str:
    exe = find_ffmpeg()
    if exe is None:
        raise AudioFormatError(
            "FFmpeg was not found. Install the 'imageio-ffmpeg' package or put ffmpeg on PATH."
        )
    return exe


def popen(args: list[str], **kwargs) -> subprocess.Popen:
    cmd = [require_ffmpeg(), "-hide_banner", "-nostdin", *args]
    return subprocess.Popen(cmd, **kwargs, **_no_window())


def run(args: list[str], stdin_ok: bool = False) -> subprocess.CompletedProcess:
    cmd = [require_ffmpeg(), "-hide_banner", *([] if stdin_ok else ["-nostdin"]), *args]
    return subprocess.run(cmd, capture_output=True, **_no_window())


def file_url(path: Path | str) -> str:
    return "file:" + os.fspath(path)


@functools.lru_cache(maxsize=1)
def available_encoders() -> frozenset[str]:
    if find_ffmpeg() is None:
        return frozenset()
    text = run(["-encoders"]).stdout.decode("utf-8", "replace")
    return frozenset(re.findall(r"^\s*A[\w.]{5}\s+(\S+)", text, re.M))


def best_aac_encoder() -> str | None:
    """Prefer the higher-quality encoders when this FFmpeg build has them."""
    have = available_encoders()
    for name in ("libfdk_aac", "aac_at", "aac"):
        if name in have:
            return name
    return None


@dataclass
class StreamProbe:
    container: str
    codec: str
    sr: int
    channels: int
    sample_fmt: str
    bits: int | None
    stream_bitrate: int | None
    container_bitrate: int | None
    duration: float | None


_LAYOUTS = {"mono": 1, "stereo": 2, "2.1": 3, "quad": 4, "5.0": 5, "5.1": 6, "7.1": 8}


def probe_stream(path: Path) -> StreamProbe:
    text = run(["-i", file_url(path)]).stderr.decode("utf-8", "replace")
    m = re.search(r"Stream #\S+.*?: Audio: (.+)", text)
    if not m:
        raise AudioFormatError("no audio stream found")
    desc = m.group(1)
    codec = re.match(r"[\w]+", desc).group(0)
    sr = re.search(r"(\d+) Hz", desc)
    if not sr:
        raise AudioFormatError("audio stream has no sample rate")
    after = [p.strip() for p in desc[sr.end() :].lstrip(", ").split(",")]
    layout = re.sub(r"\(.*?\)", "", after[0]).strip() if after else ""
    channels = _LAYOUTS.get(layout)
    if channels is None:
        n = re.match(r"(\d+) channels", layout)
        channels = int(n.group(1)) if n else 0
    fmt = after[1].split()[0] if len(after) > 1 else ""
    bits_m = re.search(r"\((\d+) bit\)", desc)
    bits = int(bits_m.group(1)) if bits_m else {"s16": 16, "s16p": 16, "s32": 32, "s32p": 32}.get(fmt)
    rate = re.search(r"(\d+) kb/s", desc)
    dur = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    total = re.search(r"Duration:.*?bitrate: (\d+) kb/s", text)
    container = re.search(r"Input #0, (\S+?),? from", text)
    return StreamProbe(
        container=container.group(1).strip(",") if container else "",
        codec=codec,
        sr=int(sr.group(1)),
        channels=channels,
        sample_fmt=fmt,
        bits=bits,
        stream_bitrate=int(rate.group(1)) * 1000 if rate else None,
        container_bitrate=int(total.group(1)) * 1000 if total else None,
        duration=(int(dur[1]) * 3600 + int(dur[2]) * 60 + float(dur[3])) if dur else None,
    )

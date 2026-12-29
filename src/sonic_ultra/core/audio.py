"""Audio buffers that live in RAM or, for large files, in a memory-mapped file."""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import uuid
from pathlib import Path

import numpy as np

# Above this size a buffer is backed by a temporary memory-mapped file, so an
# hour-long 192 kHz recording does not have to fit in physical memory.
MEMMAP_THRESHOLD_BYTES = 768 * 1024 * 1024


def _hold(file) -> bool:
    """Lock an open file for this process. The system releases it even after a crash."""
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


class Workspace:
    """Private temporary directory for one process; removed on exit.

    Decoded audio is the user's own music, so the directory is created with
    owner-only permissions (``mkdtemp`` guarantees 0700 on POSIX) and never
    leaves the machine. After a crash or a power cut the next start removes
    what was left: a folder whose lock can be taken has no living owner.
    """

    PREFIX = "sonic-ultra-"
    LOCK = ".lock"
    _lock = threading.Lock()
    _root: Path | None = None
    _held = None

    @classmethod
    def root(cls) -> Path:
        with cls._lock:
            if cls._root is None or not cls._root.exists():
                cls._sweep()
                cls._root = Path(tempfile.mkdtemp(prefix=cls.PREFIX))
                cls._held = open(cls._root / cls.LOCK, "wb+")  # noqa: SIM115  stays open on purpose
                _hold(cls._held)
            return cls._root

    @classmethod
    def _sweep(cls) -> None:
        for folder in Path(tempfile.gettempdir()).glob(cls.PREFIX + "*"):
            try:
                with open(folder / cls.LOCK, "rb+") as f:
                    orphan = _hold(f)
            except OSError:
                continue  # not ours, or just being created
            if orphan:
                shutil.rmtree(folder, ignore_errors=True)

    @classmethod
    def new_file(cls, suffix: str) -> Path:
        return cls.root() / f"{uuid.uuid4().hex}{suffix}"

    @classmethod
    def cleanup(cls) -> None:
        with cls._lock:
            if cls._root is not None:
                if cls._held is not None:
                    cls._held.close()
                    cls._held = None
                shutil.rmtree(cls._root, ignore_errors=True)
                cls._root = None


class AudioStore:
    """PCM audio as a ``(frames, channels)`` float array plus its sample rate.

    ``float32`` represents every 16- and 24-bit integer sample exactly.
    32-bit integer and 64-bit float sources use ``float64`` so that loading
    never discards information.
    """

    def __init__(self, data: np.ndarray, sr: int, path: Path | None = None) -> None:
        if data.ndim != 2:
            raise ValueError("audio must be shaped (frames, channels)")
        self.data = data
        self.sr = int(sr)
        self._path = path

    @classmethod
    def allocate(
        cls,
        frames: int,
        channels: int,
        sr: int,
        dtype=np.float32,
        threshold: int | None = None,
    ) -> AudioStore:
        limit = MEMMAP_THRESHOLD_BYTES if threshold is None else threshold
        size = frames * channels * np.dtype(dtype).itemsize
        if size > limit:
            path = Workspace.new_file(".pcm")
            mm = np.memmap(path, dtype=dtype, mode="w+", shape=(frames, channels))
            return cls(mm, sr, path)
        return cls(np.zeros((frames, channels), dtype=dtype), sr)

    @classmethod
    def from_raw_file(cls, path: Path, channels: int, sr: int, dtype) -> AudioStore:
        """Adopt an interleaved raw PCM file; small files are pulled into RAM."""
        size = os.path.getsize(path)
        frames = size // (np.dtype(dtype).itemsize * channels)
        if frames == 0:
            path.unlink(missing_ok=True)
            return cls(np.zeros((0, channels), dtype=dtype), sr)
        if size > MEMMAP_THRESHOLD_BYTES:
            mm = np.memmap(path, dtype=dtype, mode="r", shape=(frames, channels))
            return cls(mm, sr, path)
        data = np.fromfile(path, dtype=dtype, count=frames * channels)
        path.unlink(missing_ok=True)
        return cls(data.reshape(frames, channels), sr)

    @property
    def frames(self) -> int:
        return self.data.shape[0]

    @property
    def channels(self) -> int:
        return self.data.shape[1]

    @property
    def duration(self) -> float:
        return self.frames / self.sr if self.sr else 0.0

    @property
    def is_memmap(self) -> bool:
        return self._path is not None

    def read(self, start: int, stop: int) -> np.ndarray:
        """Return ``(channels, n)`` float64, zero-padded outside the file."""
        n = stop - start
        out = np.zeros((self.channels, n), dtype=np.float64)
        a, b = max(0, start), min(self.frames, stop)
        if b > a:
            out[:, a - start : b - start] = self.data[a:b].T
        return out

    def blocks(self, size: int):
        """Yield ``(start, block)`` with ``block`` shaped ``(channels, n)`` float64."""
        for a in range(0, self.frames, size):
            b = min(self.frames, a + size)
            yield a, self.data[a:b].T.astype(np.float64)

    def close(self) -> None:
        if self._path is not None:
            self.data = np.zeros((0, self.channels), dtype=np.float32)
            try:
                self._path.unlink(missing_ok=True)
            except OSError:
                pass  # Windows keeps mapped files locked; Workspace.cleanup retries.
            self._path = None

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

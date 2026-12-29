"""Sample-rate conversion with libsoxr at its highest quality setting.

Used only when the user asks for another output rate, or a codec cannot store
the source rate. A conversion never adds information, so nothing in the
application treats a higher rate as an improvement.
"""

from __future__ import annotations

import numpy as np
import soxr

from ..core.audio import AudioStore
from ..core.job import Progress

_BLOCK = 1 << 18


def resample_store(store: AudioStore, target_sr: int, progress: Progress | None = None) -> AudioStore:
    progress = progress or Progress()
    if target_sr == store.sr:
        return store
    frames = int(round(store.frames * target_sr / store.sr))
    out = AudioStore.allocate(frames, store.channels, target_sr, store.data.dtype)
    stream = soxr.ResampleStream(store.sr, target_sr, store.channels, dtype=store.data.dtype.name, quality="VHQ")
    pos = 0
    for a in range(0, store.frames, _BLOCK):
        b = min(store.frames, a + _BLOCK)
        y = stream.resample_chunk(np.ascontiguousarray(store.data[a:b]), last=b == store.frames)
        n = min(len(y), frames - pos)
        if n > 0:
            out.data[pos : pos + n] = y[:n]
            pos += n
        progress.report(b / store.frames)
    return out

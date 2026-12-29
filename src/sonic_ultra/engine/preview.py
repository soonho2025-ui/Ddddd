"""Finds the passage where the processing makes the most difference."""

from __future__ import annotations

from copy import deepcopy

import numpy as np
from scipy.ndimage import uniform_filter1d

from ..analysis.analyzer import Analysis
from ..analysis.loudness import measure, true_peak
from ..core.audio import AudioStore
from ..core.job import Progress
from .pipeline import ORDER, Plan, render


def _best_window(score: np.ndarray, rate: float, seconds: float, onsets: np.ndarray | None = None) -> tuple[float, float]:
    n = max(1, int(seconds * rate))
    if score.size <= n:
        return 0.0, score.size / rate
    c = np.concatenate([[0.0], np.cumsum(score)])
    start = int(np.argmax(c[n:] - c[:-n]))
    t = start / rate
    if onsets is not None and onsets.size:  # start on a section border when one is near
        near = onsets[np.argmin(np.abs(onsets - t))]
        if abs(near - t) < seconds * 0.25 and near + seconds <= score.size / rate:
            t = float(near)
    return t, t + seconds


def smart_preview(source: AudioStore, output: AudioStore, gain: float, a: Analysis, seconds: float = 15.0) -> tuple[float, float]:
    """Window with the largest audible change relative to the music (after rendering)."""
    seconds = float(np.clip(seconds, 10.0, 30.0))
    hop = source.sr // 10
    n = source.frames // hop
    change, level = np.zeros(n), np.zeros(n)
    for i in range(0, n, 256):
        j = min(n, i + 256)
        x = np.asarray(source.data[i * hop : j * hop], np.float64)
        y = np.asarray(output.data[i * hop : j * hop], np.float64)
        d = np.diff(y - gain * x, axis=0, prepend=0)  # first difference de-emphasises rumble
        e = np.diff(x, axis=0, prepend=0)
        change[i:j] = (d**2).reshape(j - i, -1).mean(axis=1)
        level[i:j] = (e**2).reshape(j - i, -1).mean(axis=1)
    rel = 10 * np.log10((change + 1e-14) / (level + 1e-10))
    loud = level > 0.03 * np.percentile(level, 90)
    score = np.where(loud, np.clip(rel + 50, 0, 50), 0.0)
    return _best_window(uniform_filter1d(score, 5), 10.0, seconds, np.array([s.start for s in a.sections]))


def predicted_preview(a: Analysis, seconds: float = 15.0) -> tuple[float, float]:
    """Before anything is rendered: where are the measured problems densest?"""
    seconds = float(np.clip(seconds, 10.0, 30.0))
    n = max(1, int(np.ceil(a.duration)))
    score = np.zeros(n)
    d = a.clipping.density[:n]
    if d.size and d.max() > 0:
        score[: d.size] += 2 * d / d.max()
    for e in a.clicks.certain if a.clicks.convincing else []:
        score[min(n - 1, int(e[1] / a.sr))] += 1.0
    s = a.spectral
    hi = s.band_avg[:, (s.centres > 2500) & (s.centres < 7000)].sum(axis=1)
    lo = s.band_avg[:, (s.centres > 300) & (s.centres < 2000)].sum(axis=1)
    ratio = 10 * np.log10((hi + 1e-12) / (lo + 1e-12))
    idx = np.minimum(n - 1, (np.arange(ratio.size) / s.frame_rate).astype(int))
    cnt = np.maximum(np.bincount(idx, minlength=n), 1)
    r = np.bincount(idx, weights=ratio, minlength=n) / cnt
    score += np.clip((r - np.median(r)) / 6, 0, 1.5)
    st = a.loudness.short_term[::10][:n]
    if st.size:
        score[: st.size] += np.clip((st - (a.loudness.integrated - 4)) / 6, 0, 1.0)
        score[: st.size] *= np.clip((st - (a.loudness.integrated - 14)) / 8, 0, 1.0)  # fades show nothing
    return _best_window(score, 1.0, seconds, np.array([q.start for q in a.sections]))


def render_preview(
    source: AudioStore, a: Analysis, plan: Plan, span: tuple[float, float], stems=None, progress: Progress | None = None
) -> tuple[AudioStore, float, float]:
    """Render only ``span`` (seconds) through the export pipeline.

    Returns a store as long as the song, silent outside the window, plus the
    playback gains (dB, original and preview) that equalise loudness inside it.
    The mastering gain normally follows from the loudness of the whole song; for
    a preview it is taken from the window, which can differ by a constant level.
    """
    progress = progress or Progress()
    sr = source.sr
    s, e = max(0, int(span[0] * sr)), min(source.frames, int(span[1] * sr))
    before = measure(source, s, e).integrated
    chain = [k for k in ORDER if k != "mastering"]
    part = render(source, plan, chain, s, e, stems, progress.sub(0, 0.8))
    m = plan.modules["mastering"]
    if m.enabled:
        plan = deepcopy(plan)
        m = plan.modules["mastering"]
        level = measure(part).integrated
        if plan.target_lufs is not None:
            goal = plan.target_lufs + before - a.loudness.integrated
        else:
            goal = before
        gain = goal - level if level > -70 and before > -70 else 0.0
        over = float(true_peak(part).max()) + gain - m.params.get("ceiling", -1.0) - m.params.get("max_gr", 3.0)
        m.data["gain_db"] = float(gain - max(0.0, over))
        done = render(part, plan, ["mastering"], progress=progress.sub(0.8, 0.95))
        part.close()
        part = done
    after = measure(part).integrated
    full = AudioStore.allocate(source.frames, source.channels, sr, source.data.dtype)
    full.data[s:e] = part.data
    part.close()
    d = after - before
    progress.report(1.0)
    return (full, 0.0, -d) if d > 0 else (full, d, 0.0)


def difference_envelope(source: AudioStore, output: AudioStore, gain: float, hop: int, progress: Progress | None = None):
    """Largest absolute difference per ``hop`` frames, for drawing."""
    progress = progress or Progress()
    out = np.zeros(-(-source.frames // hop), np.float32)
    size = hop * 1024
    for a in range(0, source.frames, size):
        d = np.abs(output.data[a : a + size] - gain * source.data[a : a + size]).max(axis=1)
        starts = np.arange(0, d.size, hop)
        out[a // hop : a // hop + starts.size] = np.maximum.reduceat(d, starts)
        progress.report(min(1.0, (a + size) / source.frames))
    return out

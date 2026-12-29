"""Finds the passage where the processing makes the most difference."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import uniform_filter1d

from ..analysis.analyzer import Analysis
from ..core.audio import AudioStore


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
    for e in a.clicks.events:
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
    return _best_window(score, 1.0, seconds, np.array([q.start for q in a.sections]))

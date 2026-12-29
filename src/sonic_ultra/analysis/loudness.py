"""ITU-R BS.1770-4 loudness, EBU Tech 3342 loudness range and true peak.

The implementation is checked against pyloudnorm and FFmpeg's ``ebur128``
filter (a port of libebur128) in ``tests/test_loudness.py``.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass

import numpy as np
from scipy import signal

from ..core.audio import AudioStore
from ..core.job import Progress

SILENCE_LUFS = -120.0
ABSOLUTE_GATE = -70.0
_OFFSET = -0.691


@functools.lru_cache(maxsize=16)
def k_weighting_sos(sr: int) -> np.ndarray:
    """K-weighting for any sample rate.

    BS.1770 only tabulates coefficients for 48 kHz. These are the analogue
    prototype parameters that reproduce that table, the same ones libebur128
    uses, re-mapped with the bilinear transform.
    """
    f0, gain, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = np.tan(np.pi * f0 / sr)
    vh = 10 ** (gain / 20)
    vb = vh**0.4996667741545416
    a0 = 1 + k / q + k * k
    shelf = [
        (vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0,
        1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0,
    ]  # fmt: skip
    f0, q = 38.13547087602444, 0.5003270373238773
    k = np.tan(np.pi * f0 / sr)
    a0 = 1 + k / q + k * k
    high = [1.0, -2.0, 1.0, 1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    return np.array([shelf, high])


def _lufs(power):
    return _OFFSET + 10 * np.log10(np.maximum(power, 1e-14))


@dataclass
class LoudnessResult:
    integrated: float  # LUFS; SILENCE_LUFS when nothing passes the gate
    lra: float  # LU
    max_momentary: float
    max_short_term: float
    momentary: np.ndarray  # LUFS every 100 ms (window ends at that instant)
    short_term: np.ndarray


def gated_loudness(block_power: np.ndarray) -> float:
    """Two-stage gating over 400 ms block powers."""
    above = block_power[_lufs(block_power) > ABSOLUTE_GATE]
    if above.size == 0:
        return SILENCE_LUFS
    gate = _lufs(above.mean()) - 10.0
    kept = above[_lufs(above) > gate]
    return float(_lufs(kept.mean())) if kept.size else SILENCE_LUFS


def _loudness_range(short_power: np.ndarray) -> float:
    above = short_power[_lufs(short_power) > ABSOLUTE_GATE]
    if above.size < 2:
        return 0.0
    gate = _lufs(above.mean()) - 20.0
    kept = _lufs(above[_lufs(above) > gate])
    if kept.size < 2:
        return 0.0
    lo, hi = np.percentile(kept, [10, 95])
    return float(hi - lo)


def _moving_mean(x: np.ndarray, n: int) -> np.ndarray:
    c = np.concatenate([[0.0], np.cumsum(x)])
    return (c[n:] - c[:-n]) / n


class LoudnessMeter:
    """Streaming meter. Feed ``(channels, n)`` blocks of any size."""

    def __init__(self, sr: int, channels: int) -> None:
        self.sr = sr
        self.hop = int(round(sr / 10))
        self._sos = k_weighting_sos(sr)
        self._zi = np.zeros((self._sos.shape[0], channels, 2))
        self._partial = 0.0
        self._fill = 0
        self.powers: list[float] = []

    def feed(self, x: np.ndarray) -> None:
        y, self._zi = signal.sosfilt(self._sos, x, axis=-1, zi=self._zi)
        e = np.einsum("ij,ij->j", y, y)
        pos = 0
        if self._fill:
            take = min(self.hop - self._fill, e.size)
            self._partial += float(e[:take].sum())
            self._fill += take
            pos = take
            if self._fill == self.hop:
                self.powers.append(self._partial / self.hop)
                self._partial, self._fill = 0.0, 0
        whole = (e.size - pos) // self.hop
        if whole:
            seg = e[pos : pos + whole * self.hop].reshape(whole, self.hop)
            self.powers.extend((seg.sum(axis=1) / self.hop).tolist())
            pos += whole * self.hop
        if pos < e.size:
            self._partial += float(e[pos:].sum())
            self._fill += e.size - pos

    def window(self, hops: int) -> float:
        """Loudness of the most recent ``hops`` x 100 ms (4 = momentary, 30 = short-term)."""
        if not self.powers:
            return SILENCE_LUFS
        return float(max(SILENCE_LUFS, _lufs(np.mean(self.powers[-hops:]))))

    def integrated(self) -> float:
        p = np.asarray(self.powers)
        if p.size < 4:
            return self.window(4)
        return gated_loudness(_moving_mean(p, 4))

    def result(self) -> LoudnessResult:
        p = np.asarray(self.powers, dtype=np.float64)
        if p.size < 4:  # shorter than one gating block: ungated mean
            total = float(p.mean()) if p.size else self._partial / max(1, self._fill)
            p = np.full(4, total)
        m = _moving_mean(p, 4)
        s = _moving_mean(p, 30) if p.size >= 30 else np.array([p.mean()])
        momentary = np.maximum(_lufs(m), SILENCE_LUFS)
        short = np.maximum(_lufs(s), SILENCE_LUFS)
        return LoudnessResult(
            integrated=gated_loudness(m),
            lra=_loudness_range(s),
            max_momentary=float(momentary.max()),
            max_short_term=float(short.max()),
            momentary=momentary.astype(np.float32),
            short_term=short.astype(np.float32),
        )


def measure(
    store: AudioStore, start: int = 0, stop: int | None = None, progress: Progress | None = None
) -> LoudnessResult:
    progress = progress or Progress()
    stop = store.frames if stop is None else stop
    meter = LoudnessMeter(store.sr, store.channels)
    size = 1 << 19
    for a in range(start, stop, size):
        b = min(stop, a + size)
        meter.feed(store.data[a:b].T.astype(np.float64))
        progress.report((b - start) / max(1, stop - start))
    return meter.result()


# --- true peak -------------------------------------------------------------


@functools.lru_cache(maxsize=4)
def _tp_filter(up: int) -> np.ndarray:
    """Linear-phase interpolator; 32 taps either side keeps 20 kHz flat at 44.1 kHz."""
    half = 32 * up
    n = np.arange(-half, half + 1)
    h = np.sinc(n / up) * np.kaiser(2 * half + 1, 8.0)
    # Unity DC gain for every polyphase branch, so a constant stays constant.
    for p in range(up):
        h[p::up] /= h[p::up].sum()
    return h


def oversampling_factor(sr: int) -> int:
    return 8 if sr <= 50000 else 4 if sr <= 100000 else 2


def true_peak_block(x: np.ndarray, sr: int, context: int = 0) -> np.ndarray:
    """Per-channel linear true peak of ``(channels, n)``; edges are zero-padded.

    ``context`` frames at both ends feed the interpolator but are not measured.
    """
    up = oversampling_factor(sr)
    h = _tp_filter(up)
    y = signal.upfirdn(h, x, up=up, axis=-1)
    if context:
        d = (len(h) - 1) // 2
        y = y[:, d + context * up : d + (x.shape[-1] - context) * up]
        x = x[:, context : x.shape[-1] - context]
    return np.maximum(np.abs(y).max(axis=-1), np.abs(x).max(axis=-1))


def true_peak(store: AudioStore, progress: Progress | None = None) -> np.ndarray:
    """Per-channel true peak in dBTP."""
    progress = progress or Progress()
    size, pad = 1 << 17, 64
    peak = np.zeros(store.channels)
    starts = list(range(0, store.frames, size))
    sample = np.array([np.abs(store.data[a : a + size]).max() if store.frames else 0.0 for a in starts])
    # Loudest blocks first: a block whose sample peak is 12 dB under the running
    # true peak cannot overtake it, so quiet passages are skipped safely.
    for i, k in enumerate(np.argsort(-sample)):
        if sample[k] * 4.0 < peak.min():
            break
        a = starts[k]
        x = store.read(a - pad, min(store.frames, a + size) + pad)
        peak = np.maximum(peak, true_peak_block(x, store.sr, context=pad))  # block borders are not peaks
        progress.report((i + 1) / len(starts))
    return 20 * np.log10(np.maximum(peak, 1e-9))


def sample_peak(store: AudioStore) -> np.ndarray:
    peak = np.zeros(store.channels)
    for a in range(0, store.frames, 1 << 20):
        peak = np.maximum(peak, np.abs(store.data[a : a + (1 << 20)]).max(axis=0))
    return 20 * np.log10(np.maximum(peak, 1e-9))

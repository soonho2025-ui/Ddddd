"""Zero-phase and linear-phase building blocks.

Everything here is delay-free after compensation. Zero relative phase between
the processed and dry signal is what lets every module mix wet/dry without comb
filtering, and lets the difference monitor null exactly what was not changed.
"""

from __future__ import annotations

import functools

import numpy as np
from scipy import signal

from ..core.jit import jit


@functools.lru_cache(maxsize=64)
def butter_sos(order: int, freq, kind: str, sr: int) -> np.ndarray:
    wn = np.asarray(freq, dtype=float)
    return signal.butter(order, np.minimum(wn, sr * 0.49), kind, fs=sr, output="sos")


def zero_phase(sos: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Forward-backward filtering; magnitude is squared, phase cancels."""
    pad = min(x.shape[-1] - 1, 4096)
    return signal.sosfiltfilt(sos, x, axis=-1, padtype="odd", padlen=pad)


def lowpass0(x: np.ndarray, freq: float, sr: int, order: int = 2) -> np.ndarray:
    """Zero-phase low-pass, -6 dB at ``freq`` (Linkwitz-Riley magnitude)."""
    return zero_phase(butter_sos(order, float(freq), "lowpass", sr), x)


def highpass0(x: np.ndarray, freq: float, sr: int, order: int = 2) -> np.ndarray:
    return zero_phase(butter_sos(order, float(freq), "highpass", sr), x)


def bandpass0(x: np.ndarray, lo: float, hi: float, sr: int, order: int = 1) -> np.ndarray:
    return zero_phase(butter_sos(order, (float(lo), float(hi)), "bandpass", sr), x)


def split_bands(x: np.ndarray, freqs: list[float], sr: int, order: int = 2) -> list[np.ndarray]:
    """Split into ``len(freqs) + 1`` zero-phase bands that sum back to ``x`` exactly."""
    bands, rest = [], x
    for f in freqs:
        low = lowpass0(rest, f, sr, order)
        bands.append(low)
        rest = rest - low
    bands.append(rest)
    return bands


def design_curve_fir(freqs: np.ndarray, gain_db: np.ndarray, sr: int, taps: int) -> np.ndarray:
    """Linear-phase FIR that follows a gain curve given on arbitrary frequencies."""
    n = 1 << int(np.ceil(np.log2(taps * 2)))
    grid = np.arange(n // 2 + 1) * sr / n
    g = np.interp(np.log2(np.maximum(grid, 1.0)), np.log2(np.maximum(freqs, 1.0)), gain_db)
    h = np.fft.irfft(10 ** (g / 20), n)
    h = np.roll(h, taps // 2)[:taps]
    return h * np.hanning(taps + 2)[1:-1]


def apply_curve(x: np.ndarray, freqs: np.ndarray, gain_db: np.ndarray, sr: int) -> np.ndarray:
    """Static linear-phase equaliser, latency compensated.

    Broad curves decay within milliseconds, so linear-phase pre-ringing stays
    far below audibility; narrow static curves are never requested.
    """
    taps = 4095 * max(1, int(round(sr / 44100))) | 1
    h = design_curve_fir(np.asarray(freqs, float), np.asarray(gain_db, float), sr, taps)
    h[taps // 2] -= 1.0  # filter only the change
    return x + signal.oaconvolve(x, h[None, :], mode="same", axes=-1)


def peaking_sos(freq: float, gain_db: float, bandwidth_hz: float, sr: int) -> np.ndarray:
    """RBJ peaking biquad with an absolute bandwidth in Hz."""
    a = 10 ** (gain_db / 40)
    w = 2 * np.pi * freq / sr
    alpha = np.sin(w) * bandwidth_hz / (2 * freq)
    a0 = 1 + alpha / a
    return np.array([[(1 + alpha * a) / a0, -2 * np.cos(w) / a0, (1 - alpha * a) / a0,
                      1.0, -2 * np.cos(w) / a0, (1 - alpha / a) / a0]])  # fmt: skip


@jit
def smooth_attack_release(x, attack: float, release: float, init: float):
    """One-pole follower: ``attack`` when rising, ``release`` when falling (coefficients)."""
    y = np.empty_like(x)
    s = init
    for i in range(x.shape[0]):
        c = attack if x[i] > s else release
        s = c * s + (1.0 - c) * x[i]
        y[i] = s
    return y


@jit
def smooth_bands(x, attack: float, release: float):
    """Attack/release smoothing over time for ``(frames, bands)``; starts settled."""
    y = np.empty_like(x)
    bands = x.shape[1]
    for b in range(bands):
        s = x[0, b]
        for t in range(x.shape[0]):
            v = x[t, b]
            c = attack if v > s else release
            s = c * s + (1.0 - c) * v
            y[t, b] = s
    return y


def time_coef(ms: float, rate: float) -> float:
    return float(np.exp(-1.0 / max(1e-6, ms * 1e-3 * rate)))

"""Log-spaced frequency bands and smoothing helpers."""

from __future__ import annotations

import functools

import numpy as np


@functools.lru_cache(maxsize=64)
def log_bands(sr: int, n_fft: int, per_octave: int, f_lo: float, f_hi: float) -> tuple[np.ndarray, np.ndarray]:
    """Triangular bands. Returns ``(centres, weights[bands, bins])``.

    Weights of neighbouring bands sum to one at every bin inside the range, so
    band energies add up and band gains interpolate smoothly.
    """
    f_hi = min(f_hi, sr / 2 * 0.98)
    freqs = np.arange(n_fft // 2 + 1) * sr / n_fft
    count = max(2, int(np.floor(per_octave * np.log2(f_hi / f_lo))) + 1)
    centres = f_lo * 2 ** (np.arange(count) / per_octave)
    pos = np.log2(np.maximum(freqs, 1e-3) / f_lo) * per_octave
    weights = np.maximum(0.0, 1.0 - np.abs(pos[None, :] - np.arange(count)[:, None]))
    # Below the FFT resolution a band may hold no bin; borrow the nearest one.
    empty = weights.sum(axis=1) < 1e-6
    for b in np.flatnonzero(empty):
        weights[b, int(np.argmin(np.abs(freqs - centres[b])))] = 1.0
    return centres, weights.astype(np.float32)


def interp_gain(centres: np.ndarray, gain_db: np.ndarray, freqs: np.ndarray) -> np.ndarray:
    """Interpolate band gains ``(..., bands)`` to FFT bins on a log-frequency axis."""
    x = np.log2(np.maximum(freqs, centres[0] * 1e-3))
    xp = np.log2(centres)
    idx = np.clip(np.searchsorted(xp, x) - 1, 0, len(xp) - 2)
    frac = np.clip((x - xp[idx]) / (xp[idx + 1] - xp[idx]), 0.0, 1.0)
    return gain_db[..., idx] * (1 - frac) + gain_db[..., idx + 1] * frac


@functools.lru_cache(maxsize=64)
def _smoother(centres: tuple, octaves: float, exclude: float) -> np.ndarray:
    x = np.log2(np.asarray(centres))
    d = np.abs(x[:, None] - x[None, :])
    w = np.exp(-0.5 * (d / (octaves / 2)) ** 2)
    if exclude > 0:
        w[d < exclude] = 0.0
    return w / w.sum(axis=1, keepdims=True)


def smooth_octaves(centres: np.ndarray, values: np.ndarray, octaves: float, exclude: float = 0.0) -> np.ndarray:
    """Gaussian smoothing over log frequency along the last axis.

    With ``exclude`` a band does not contribute to its own reference, which is
    what makes a resonance stand out against its surroundings.
    """
    return values @ _smoother(tuple(np.round(centres, 6)), octaves, exclude).T


def bump(freqs: np.ndarray, lo: float, hi: float, edge_octaves: float = 0.35) -> np.ndarray:
    """Raised-cosine window on log frequency: 1 inside [lo, hi], 0 outside the edges."""
    x = np.log2(np.maximum(freqs, 1e-3))
    a, b = np.log2(lo), np.log2(hi)
    up = np.clip((x - (a - edge_octaves)) / edge_octaves, 0, 1)
    down = np.clip(((b + edge_octaves) - x) / edge_octaves, 0, 1)
    return (0.5 - 0.5 * np.cos(np.pi * up)) * (0.5 - 0.5 * np.cos(np.pi * down))

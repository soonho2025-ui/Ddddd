"""Short-time Fourier transform on an absolute sample grid.

Two properties matter for sound quality and for preview/export parity:

* Frames start at multiples of ``hop`` counted from the first sample of the
  *file*, not of the chunk. A chunk rendered alone therefore sees exactly the
  same frames as a full render.
* Modules never resynthesise the signal. They synthesise only the *change*
  ``(G - 1) * X`` and add it to the untouched input, so wherever the gain is
  one the output equals the input bit for bit.
"""

from __future__ import annotations

import functools

import numpy as np
from scipy import fft as sfft


def rate_factor(sr: int) -> int:
    """1 up to 50 kHz, 2 up to 100 kHz, 4 above; keeps window lengths constant in ms."""
    return 1 if sr <= 50000 else 2 if sr <= 100000 else 4


@functools.lru_cache(maxsize=16)
def sqrt_hann(n: int) -> np.ndarray:
    return np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32)


class Stft:
    """sqrt-Hann analysis and synthesis with 75 % overlap (perfect reconstruction)."""

    def __init__(self, n_fft: int, hop: int | None = None) -> None:
        self.n = n_fft
        self.hop = hop or n_fft // 4
        if n_fft % self.hop:
            raise ValueError("hop must divide n_fft")
        self.win = sqrt_hann(n_fft)
        self._norm = 1.0 / float((self.win.astype(np.float64) ** 2).sum() / self.hop)

    @property
    def bins(self) -> int:
        return self.n // 2 + 1

    def freqs(self, sr: int) -> np.ndarray:
        return np.arange(self.bins) * sr / self.n

    def frame_count(self, n: int) -> int:
        return (n + self.n - self.hop + self.hop - 1) // self.hop

    def frame_centers(self, n: int) -> np.ndarray:
        """Centre of every frame in samples relative to the block start."""
        return np.arange(self.frame_count(n)) * self.hop - (self.n - self.hop) + self.n // 2

    def analyze(self, x: np.ndarray) -> np.ndarray:
        """``(channels, n)`` -> complex64 ``(channels, frames, bins)``."""
        ch, n = x.shape
        frames = self.frame_count(n)
        pad = self.n - self.hop
        buf = np.zeros((ch, pad + frames * self.hop + pad), dtype=np.float32)
        buf[:, pad : pad + n] = x
        view = np.lib.stride_tricks.sliding_window_view(buf, self.n, axis=-1)[:, :: self.hop][:, :frames]
        return sfft.rfft(view * self.win, axis=-1)

    def synthesize(self, spec: np.ndarray, n: int) -> np.ndarray:
        """Inverse of :meth:`analyze`; returns float64 ``(channels, n)``."""
        ch, frames, _ = spec.shape
        y = sfft.irfft(spec, n=self.n, axis=-1) * self.win
        pad = self.n - self.hop
        out = np.zeros((ch, pad + frames * self.hop + pad), dtype=np.float64)
        r = self.n // self.hop
        # Overlap-add r interleaved sets of non-overlapping frames.
        for k in range(r):
            part = y[:, k::r]
            m = part.shape[1]
            if m:
                a = k * self.hop
                out[:, a : a + m * self.n] += part.reshape(ch, -1)
        return out[:, pad : pad + n] * self._norm

    def apply_gain(self, x: np.ndarray, spec: np.ndarray, gain: np.ndarray) -> np.ndarray:
        """Return ``x`` with a real time-frequency gain, computed as input plus change."""
        delta = spec * (gain.astype(np.float32) - np.float32(1.0))
        if not np.any(delta):
            return x
        return x + self.synthesize(delta, x.shape[-1])

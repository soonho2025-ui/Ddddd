"""Numbers behind the moving displays, computed from the audio itself."""

from __future__ import annotations

import numpy as np
from scipy import fft as sfft

from ..analysis.loudness import SILENCE_LUFS, LoudnessMeter, true_peak_block
from ..core.audio import AudioStore
from ..playback.player import Player

BANDS = 180
F_LO, F_HI = 20.0, 20000.0
FLOOR = -100.0


class BandSpectrum:
    """Level in constant-percentage bands, so pink noise reads as a flat line."""

    def __init__(self, sr: int) -> None:
        self.sr = sr
        self.n = 1 << int(np.ceil(np.log2(sr * 0.17)))
        self.window = np.hanning(self.n).astype(np.float32)
        self.freqs = np.geomspace(F_LO, F_HI, BANDS)
        half = 2 ** (1 / 24)  # each band is 1/12 octave wide
        self._k = np.clip(np.stack([self.freqs / half, self.freqs * half]) * self.n / sr, 0, self.n // 2)
        self._scale = 2.0 / (self.window**2).sum() / self.n * 2  # full-scale sine = 0 dB

    def __call__(self, x: np.ndarray) -> np.ndarray:
        """``x``: (n, channels), newest frame last."""
        m = x.mean(axis=1) if x.shape[1] == 1 else None
        parts = [m] if m is not None else [x[:, 0], x[:, 1]]
        p = sum(np.abs(sfft.rfft(c * self.window)) ** 2 for c in parts) / len(parts)
        cum = np.concatenate([[0.0], np.cumsum(p)])
        grid = np.arange(cum.size)
        lo, hi = np.interp(self._k + 0.5, grid, cum)
        return np.maximum(10 * np.log10((hi - lo) * self._scale + 1e-12), FLOOR)


def segment(store: AudioStore, end: int, n: int) -> np.ndarray:
    """``n`` frames that finish at ``end``, zero-padded before the start."""
    a, b = max(0, end - n), max(0, min(end, store.frames))
    x = np.zeros((n, store.channels), np.float32)
    if b > a:
        x[n - (end - a) : n - (end - a) + (b - a)] = store.data[a:b]
    return x


class Live:
    """Polled by the window about 30 times a second."""

    def __init__(self, player: Player) -> None:
        self.player = player
        self._bands: BandSpectrum | None = None
        self._meter: LoudnessMeter | None = None
        self._mark = 0
        self._pos = -1
        self.curves: dict[str, np.ndarray] = {}
        self.points = np.zeros((0, 2), np.float32)
        self.correlation: float | None = None
        self.momentary = self.short_term = SILENCE_LUFS
        self.peak = np.full(2, -120.0)
        self.hold = np.full(2, -120.0)

    def reset(self) -> None:
        self._meter = None
        self._mark = self.player._written
        self.momentary = self.short_term = SILENCE_LUFS
        self.reset_peaks()
        self.points = self.points[:0]
        self.correlation = None

    def reset_peaks(self) -> None:
        """Held maxima belong to one version of the song only."""
        self.hold[:] = -120.0
        self.peak[:] = -120.0

    @property
    def freqs(self) -> np.ndarray:
        return self._bands.freqs if self._bands else np.geomspace(F_LO, F_HI, BANDS)

    def tick(self, dt: float) -> None:
        self._spectra(dt)
        self._meters(dt)

    def _spectra(self, dt: float) -> None:
        s = self.player._state
        if s.original is None:
            self.curves = {}
            return
        if self._bands is None or self._bands.sr != s.original.sr:
            self._bands = BandSpectrum(s.original.sr)
            self.curves = {}
        b = self._bands
        playing = self.player.playing
        end = self.player.audible_position if playing else self.player.position
        if not playing:
            end = min(s.original.frames, end + b.n // 2)
            if end == self._pos and ("enhanced" in self.curves) == (s.enhanced is not None):
                return
        self._pos = end
        go, ge = (s.gain_original, s.gain_enhanced) if s.matched else (1.0, 1.0)
        x = segment(s.original, end, b.n)
        new = {"original": b(x * go)}
        if s.enhanced is not None:
            e = segment(s.enhanced, end, b.n)
            new["enhanced"] = b(e * ge)
            new["difference"] = b(e * ge - x * (s.delta_gain * ge))
        for k, v in new.items():
            old = self.curves.get(k)
            if old is not None and playing:
                rate = np.where(v > old, 1 - np.exp(-dt / 0.03), 1 - np.exp(-dt / 0.18))
                v = old + (v - old) * rate
            new[k] = v
        self.curves = new

    def _meters(self, dt: float) -> None:
        p = self.player
        if self._meter is None or self._meter.sr != p.sr:
            self._meter = LoudnessMeter(p.sr, 2)
        fall = 24.0 * dt
        if not p.playing:
            self.peak = np.maximum(self.peak - fall * 2, -120)
            self.momentary = max(SILENCE_LUFS, self.momentary - fall * 2)
            self.short_term = max(SILENCE_LUFS, self.short_term - fall)
            self._mark = p._written
            return
        x, self._mark = p.since(self._mark)
        if len(x) == 0:
            return
        y = x.T.astype(np.float64)
        self._meter.feed(y)
        if len(self._meter.powers) > 60:
            del self._meter.powers[:-30]
        self.momentary, self.short_term = self._meter.window(4), self._meter.window(30)
        near = p.recent(len(x) + 64).T.astype(np.float64)
        now = 20 * np.log10(np.maximum(true_peak_block(near, p.sr, 32), 1e-6))
        self.peak = np.maximum(now, self.peak - fall)
        self.hold = np.maximum(self.hold, now)
        z = p.recent(4096)
        self.points = z[::2]
        e = (z**2).mean(axis=0)
        self.correlation = float((z[:, 0] * z[:, 1]).mean() / np.sqrt(e[0] * e[1])) if e.min() > 1e-9 else None

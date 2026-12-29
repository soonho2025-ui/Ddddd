"""Objective comparison of two time-aligned signals.

These numbers describe *side effects*. None of them is a quality score, and
the application never condenses them into one.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..analysis.loudness import LoudnessMeter, true_peak_block
from ..analysis.spectral import third_octave
from ..dsp.bands import log_bands
from ..dsp.stft import Stft, rate_factor

EPS = 1e-14


def _db(p):
    return 10 * np.log10(np.maximum(p, EPS))


def loudness_of(x: np.ndarray, sr: int) -> float:
    m = LoudnessMeter(sr, x.shape[0])
    m.feed(x)
    return m.integrated()


@dataclass
class Comparison:
    loudness_change: float = 0.0  # LU
    true_peak: float = -120.0  # dBTP after processing
    crest_change: float = 0.0  # dB, after minus before
    band_freqs: np.ndarray = field(default_factory=lambda: np.zeros(0))
    band_change: np.ndarray = field(default_factory=lambda: np.zeros(0))  # loudness-matched, dB
    mono_loss_change: float = 0.0  # dB, negative = more cancellation in mono
    correlation_change: float = 0.0
    added_db: float = -120.0  # content that is not an equalised copy of the input, rel. to output
    detail_loss_db: float = 0.0  # mean level change of quiet audible cells above 4 kHz

    def band_max(self, lo: float, hi: float) -> float:
        s = (self.band_freqs >= lo) & (self.band_freqs <= hi)
        return float(self.band_change[s].max()) if s.any() else 0.0

    def band_min(self, lo: float, hi: float) -> float:
        s = (self.band_freqs >= lo) & (self.band_freqs <= hi)
        return float(self.band_change[s].min()) if s.any() else 0.0


class Reference:
    """Cached measurements of the untouched side, so many candidates compare quickly."""

    def __init__(self, x: np.ndarray, sr: int) -> None:
        self.x, self.sr = x, sr
        self.st = Stft(2048 * rate_factor(sr), 1024 * rate_factor(sr))
        self.freqs = self.st.freqs(sr)
        self.spec = self.st.analyze(x)
        self.loud = loudness_of(x, sr)
        self.crest = self._crest(x)
        self.power = self._ltas(self.spec)
        self.stereo = self._stereo(x)
        _, self.weights = log_bands(sr, self.st.n, 3, 40.0, 18000.0)

    @staticmethod
    def _crest(x):
        # Short-term crest: median over 0.4 s blocks, robust against single peaks.
        n = x.shape[1] // 16384
        if n < 1:
            return 0.0
        b = x[:, : n * 16384].reshape(x.shape[0], n, 16384)
        ms = (b**2).mean(axis=2).mean(axis=0)
        pk = np.abs(b).max(axis=(0, 2))
        ok = ms > 0.02 * ms.max() + 1e-12
        return float(np.median(20 * np.log10(pk[ok] + 1e-9) - _db(ms[ok]))) if ok.any() else 0.0

    @staticmethod
    def _ltas(spec):
        return (spec.real**2 + spec.imag**2).sum(axis=0).mean(axis=0).astype(np.float64)

    @staticmethod
    def _stereo(x):
        if x.shape[0] != 2:
            return 0.0, 1.0
        ll, rr, lr = (x[0] ** 2).sum(), (x[1] ** 2).sum(), (x[0] * x[1]).sum()
        loss = _db((ll + rr + 2 * lr) / 2) - _db(ll + rr)
        return float(max(loss, -40.0)), float(lr / np.sqrt(ll * rr + EPS))

    def compare(self, y: np.ndarray) -> Comparison:
        sr, c = self.sr, Comparison()
        spec = self.st.analyze(y)
        loud = loudness_of(y, sr)
        c.loudness_change = loud - self.loud
        c.true_peak = float(20 * np.log10(true_peak_block(y, sr).max() + 1e-9))
        c.crest_change = self._crest(y) - self.crest
        f, before = third_octave(self.freqs, self.power)
        _, after = third_octave(self.freqs, self._ltas(spec))
        audible = before > before.max() - 60
        c.band_freqs = f
        c.band_change = np.where(audible, after - before - c.loudness_change, 0.0)
        loss, corr = self._stereo(y)
        c.mono_loss_change, c.correlation_change = loss - self.stereo[0], corr - self.stereo[1]

        # Best smooth complex gain per 1/3 octave and 5 frames; what it cannot
        # explain was added: distortion, noise, synthetic content.
        cells = lambda q: _pool(np.stack([v @ self.weights.T for v in q]))  # noqa: E731
        xx = cells(self.spec.real**2 + self.spec.imag**2)
        yy = cells(spec.real**2 + spec.imag**2)
        cross = spec * np.conj(self.spec)
        xy = cells(cross.real) ** 2 + cells(cross.imag) ** 2
        residual = np.maximum(yy - xy / np.maximum(xx, 1e-12), 0).sum()
        c.added_db = float(_db(residual / max(yy.sum(), EPS)))

        # Quiet but audible detail above 4 kHz: did it survive?
        sel = self.freqs[None, :] > 0
        hi = (self.freqs > 4000) & (self.freqs < 15000)
        a = _db((self.spec[:, :, hi].real ** 2 + self.spec[:, :, hi].imag ** 2).sum(axis=0))
        b = _db((spec[:, :, hi].real ** 2 + spec[:, :, hi].imag ** 2).sum(axis=0))
        del sel
        lo_q, hi_q = np.percentile(a, [40, 70])
        cellsel = (a > lo_q) & (a < hi_q) & (a > -15)
        if cellsel.any():
            c.detail_loss_db = float((b - a)[cellsel].mean() - c.loudness_change)
        return c


def _pool(a: np.ndarray) -> np.ndarray:
    n = a.shape[1] // 5 * 5
    if n == 0:
        return a.sum(axis=1, keepdims=True)
    return a[:, :n].reshape(a.shape[0], -1, 5, a.shape[2]).sum(axis=2)


def musical_noise_ratio(before: np.ndarray, after: np.ndarray, sr: int, quiet: float = 0.1) -> float:
    """Growth of spectral kurtosis in the quietest frames.

    Isolated random tones left by a noise reducer make the distribution of bin
    powers more peaky. 1.0 means unchanged; values above about 2 are audible.
    """
    st = Stft(1024 * rate_factor(sr), 512 * rate_factor(sr))
    f = st.freqs(sr)
    sel = (f > 1500) & (f < 12000)
    a = np.abs(st.analyze(before)[0][:, sel]) ** 2
    b = np.abs(st.analyze(after)[0][:, sel]) ** 2
    e = a.sum(axis=1)
    live = e > 1e-8
    if live.sum() < 20:
        return 1.0
    pick = live & (e <= np.percentile(e[live], max(100 * quiet, 5)))
    k = lambda p: (p[pick] ** 2).mean(axis=0) / np.maximum(p[pick].mean(axis=0), 1e-20) ** 2  # noqa: E731
    return float(np.median(k(b)) / max(np.median(k(a)), 1e-6))


def alignment(original: np.ndarray, processed: np.ndarray, max_lag: int = 4096) -> tuple[int, float]:
    """Delay (samples) and least-squares gain of ``processed`` against ``original``."""
    a, b = original.mean(axis=0), processed.mean(axis=0)
    n = 1 << int(np.ceil(np.log2(a.size + max_lag)))
    xc = np.fft.irfft(np.conj(np.fft.rfft(a, n)) * np.fft.rfft(b, n), n)
    lags = np.r_[np.arange(0, max_lag + 1), np.arange(-max_lag, 0)]
    v = np.r_[xc[: max_lag + 1], xc[-max_lag:]]
    lag = int(lags[int(np.argmax(v))])
    if lag >= 0:
        x, y = original[:, : original.shape[1] - lag], processed[:, lag:]
    else:
        x, y = original[:, -lag:], processed[:, :lag]
    e = float((x * x).sum())
    return lag, float((x * y).sum() / e) if e > 0 else 1.0

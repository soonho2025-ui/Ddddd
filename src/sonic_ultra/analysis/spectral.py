"""One pass over the file that yields every spectral statistic the analysers share."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import fft as sfft

from ..core.audio import AudioStore
from ..core.job import Progress
from ..dsp.bands import log_bands
from ..dsp.stft import rate_factor

BANDS_PER_OCTAVE = 6
BAND_LO = 25.0
BLOCK_FRAMES = 8  # frames averaged into one "block spectrum" (0.37 s)
MAX_BLOCKS = 1600
SPECTROGRAM_ROWS = 224
SPECTROGRAM_COLS = 2400


@dataclass
class SpectralFeatures:
    sr: int
    n_fft: int
    hop: int
    freqs: np.ndarray
    centres: np.ndarray  # band centre frequencies
    # Power is scaled so that summing over bins gives mean square (dBFS).
    ltas_l: np.ndarray
    ltas_r: np.ndarray
    ltas_x: np.ndarray  # real cross spectrum L.R
    band_l: np.ndarray  # (frames, bands)
    band_r: np.ndarray
    band_x: np.ndarray
    blocks: np.ndarray  # (channels, blocks, bins) averaged spectra
    block_pos: np.ndarray  # frame index of each block
    flux: np.ndarray  # onset strength per frame
    spectrogram: np.ndarray  # (rows, cols) dB, low frequency first
    spectrogram_freqs: np.ndarray

    @property
    def frame_rate(self) -> float:
        return self.sr / self.hop

    @property
    def ltas(self) -> np.ndarray:
        """Channel-average power per bin."""
        return 0.5 * (self.ltas_l + self.ltas_r)

    @property
    def band_mid(self) -> np.ndarray:
        return np.maximum(0.25 * (self.band_l + self.band_r + 2 * self.band_x), 0.0)

    @property
    def band_side(self) -> np.ndarray:
        return np.maximum(0.25 * (self.band_l + self.band_r - 2 * self.band_x), 0.0)

    @property
    def band_avg(self) -> np.ndarray:
        return 0.5 * (self.band_l + self.band_r)


def extract(store: AudioStore, progress: Progress | None = None) -> SpectralFeatures:
    progress = progress or Progress()
    r = rate_factor(store.sr)
    n_fft, hop = 4096 * r, 2048 * r
    sr = store.sr
    win = np.hanning(n_fft + 1)[:-1].astype(np.float32)
    scale = 2.0 / (n_fft * float((win.astype(np.float64) ** 2).sum()))
    freqs = np.arange(n_fft // 2 + 1) * sr / n_fft
    centres, weights = log_bands(sr, n_fft, BANDS_PER_OCTAVE, BAND_LO, 20000.0)
    frames = max(1, (store.frames - n_fft) // hop + 1)
    stereo = store.channels == 2

    n_blocks = max(1, frames // BLOCK_FRAMES)
    stride = max(1, int(np.ceil(n_blocks / MAX_BLOCKS)))
    block_idx = np.arange(0, n_blocks, stride)
    blocks = np.zeros((store.channels, len(block_idx), freqs.size), np.float32)
    block_slot = {int(b): i for i, b in enumerate(block_idx)}

    ltas = np.zeros((3, freqs.size))
    band = np.zeros((3, frames, centres.size), np.float32)
    flux = np.zeros(frames, np.float32)
    prev_log = None

    spec_f = np.geomspace(20.0, min(20000.0, sr / 2 * 0.98), SPECTROGRAM_ROWS)
    edges = np.searchsorted(freqs, np.append(spec_f, spec_f[-1] * spec_f[1] / spec_f[0]))
    lo_edge = np.minimum(edges[:-1], freqs.size - 1)
    hi_edge = np.maximum(edges[1:], lo_edge + 1)
    cols = min(SPECTROGRAM_COLS, frames)
    col_of = (np.arange(frames) * cols // frames).astype(int)
    sgram = np.zeros((cols, SPECTROGRAM_ROWS))
    counts = np.bincount(col_of, minlength=cols)

    step = BLOCK_FRAMES * 32
    for a in range(0, frames, step):
        b = min(frames, a + step)
        x = store.read(a * hop, (b - 1) * hop + n_fft).astype(np.float32)
        view = np.lib.stride_tricks.sliding_window_view(x, n_fft, axis=-1)[:, ::hop]
        spec = sfft.rfft(view * win, axis=-1)
        p = (spec.real**2 + spec.imag**2) * scale
        pl = p[0]
        pr = p[1] if stereo else p[0]
        px = (spec[0] * np.conj(spec[1])).real * scale if stereo else p[0]
        for i, q in enumerate((pl, pr, px)):
            ltas[i] += q.sum(axis=0, dtype=np.float64)
            band[i, a:b] = q @ weights.T
        for k in range(a // BLOCK_FRAMES, b // BLOCK_FRAMES):
            slot = block_slot.get(k)
            if slot is not None:
                s = k * BLOCK_FRAMES - a
                blocks[:, slot] = p[:, s : s + BLOCK_FRAMES].mean(axis=1)
        avg = 0.5 * (pl + pr)
        cum = np.concatenate([np.zeros((b - a, 1)), np.cumsum(avg, axis=1, dtype=np.float64)], axis=1)
        rows = (cum[:, hi_edge] - cum[:, lo_edge]) / (hi_edge - lo_edge)
        np.add.at(sgram, col_of[a:b], rows)
        logb = np.log10(0.5 * (band[0, a:b] + band[1, a:b]) + 1e-10)
        if prev_log is None:
            prev_log = logb[:1]
        d = np.diff(np.concatenate([prev_log, logb]), axis=0)
        flux[a:b] = np.maximum(d, 0).mean(axis=1)
        prev_log = logb[-1:]
        progress.report(b / frames)

    ltas /= frames
    sgram = 10 * np.log10(np.maximum(sgram / counts[:, None], 1e-14))
    return SpectralFeatures(
        sr=sr, n_fft=n_fft, hop=hop, freqs=freqs, centres=centres,
        ltas_l=ltas[0], ltas_r=ltas[1], ltas_x=ltas[2],
        band_l=band[0], band_r=band[1], band_x=band[2],
        blocks=blocks, block_pos=block_idx * BLOCK_FRAMES, flux=flux,
        spectrogram=sgram.T.astype(np.float32), spectrogram_freqs=spec_f,
    )  # fmt: skip


def third_octave(freqs: np.ndarray, power: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Band power in ISO-like 1/3-octave bands (centres, dB)."""
    centres = 1000.0 * 2 ** (np.arange(-16, 14) / 3.0)
    centres = centres[centres * 2 ** (1 / 6) < freqs[-1]]
    cum = np.concatenate([[0.0], np.cumsum(power)])
    df = freqs[1] - freqs[0]
    # Fractional edges avoid the staircase that whole-bin sums give at low frequency.
    pos = lambda f: np.interp(f / df + 0.5, np.arange(cum.size), cum)  # noqa: E731
    e = pos(centres * 2 ** (1 / 6)) - pos(centres * 2 ** (-1 / 6))
    return centres, 10 * np.log10(np.maximum(e, 1e-14))

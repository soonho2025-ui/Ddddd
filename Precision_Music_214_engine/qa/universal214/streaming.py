"""Bounded-memory streaming analysis (spec 5.3).

Sample buffers are bounded by the block size plus fixed filter/frame history. Per-file metadata grows
only with the number of 100 ms loudness hops and STFT frames (a few floats per frame), never with samples.

Each streamed quantity is defined to be identical to the whole-file computation:
  * K-weighting: biquad state carried across blocks
  * 100 ms hop powers -> 400 ms / 3 s blocks exactly as k_loud._block_ms (requires 0.4*sr = 4*hop, 3*sr = 30*hop)
  * true peak: windowed-sinc oversampling with carried history and zero edges, like k_loud.oversample
  * STFT frames (center=True, zero padding) for onset flux and chroma, frame positions identical to k_spectral.stft
"""
import tracemalloc

import numpy as np

from . import k_loud as kl, k_spectral as ks, k_time as kt, k_pitch as kp, io213


class _Frames:
    """Streaming STFT framer with the exact frame grid of ks.stft(center=True)."""

    def __init__(self, n_fft, hop):
        self.n, self.h = n_fft, hop
        self.buf = np.zeros(n_fft // 2)   # left zero pad of center=True
        self.w = ks.hann(n_fft)

    def push(self, x):
        self.buf = np.r_[self.buf, x]
        out = []
        while len(self.buf) >= self.n:
            out.append(np.fft.rfft(self.buf[: self.n] * self.w))
            self.buf = self.buf[self.h:]
        return out

    def flush(self, total_len):
        """Right zero pad n_fft//2 and emit the remaining frames of the whole-file grid."""
        n_frames_total = 1 + (max(total_len + 2 * (self.n // 2), self.n) - self.n) // self.h
        pad = np.zeros(self.n // 2 + max(0, self.n - (total_len + 2 * (self.n // 2))))
        self.buf = np.r_[self.buf, pad]
        out = []
        while len(self.buf) >= self.n:
            out.append(np.fft.rfft(self.buf[: self.n] * self.w))
            self.buf = self.buf[self.h:]
        return out, n_frames_total


class StreamAnalyzer:
    def __init__(self, sr, channels, onset=True, chroma=True):
        self.sr, self.ch = sr, channels
        self.nh = int(round(0.1 * sr))
        self.w = kl.channel_weights(channels)
        self.kz = [None] * channels
        # running cumulative sum of the squared K-weighted samples of each channel (the sequential np.cumsum of
        # k_loud._block_ms, carried across blocks) and its values at the 100 ms hop boundaries
        self.cum = np.zeros(channels)
        self.cum_at = [np.zeros(channels)]
        self.peak = 0.0
        self.sumsq = 0.0
        self.n = 0
        self.L = 4 if sr < 96000 else (2 if sr < 192000 else 1)
        taps = 32 * self.L + 1
        self.H = int(np.ceil(((taps - 1) // 2) / self.L)) + 1
        self.tp_hist = np.zeros((self.H, channels))     # left zero edge
        self.tp = 0.0
        self.onset = onset; self.chroma = chroma
        if onset:
            nf, hp = ks.choose_resolution(sr, "onset")
            self.of = _Frames(nf, hp); self.prev_logmag = None; self.flux = [0.0]; self.o_rate = sr / hp
        if chroma:
            self.cf = _Frames(8192, 4096)
            f = np.fft.rfftfreq(8192, 1 / sr)
            m = (f >= 55.0) & (f <= min(5000.0, sr / 2))
            self.cm = m
            self.pc = np.mod(np.round(kp.hz_to_midi(f[m])), 12).astype(int)
            self.csum = np.zeros(12); self.cframes = 0

    def _tp_block(self, buf, final=False):
        hi = len(buf) if final else len(buf) - self.H
        for c in range(self.ch):
            y = kl.oversample(buf[:, c], self.L)
            seg = y[self.H * self.L: hi * self.L]
            if len(seg):
                self.tp = max(self.tp, float(np.max(np.abs(seg))))

    def push(self, x):
        x = np.asarray(x, float)
        if x.ndim == 1:
            x = x[:, None]
        self.n += len(x)
        self.peak = max(self.peak, float(np.max(np.abs(x))) if len(x) else 0.0)
        self.sumsq += float(np.sum(x * x))
        # loudness hops
        kw = np.empty_like(x)
        for c in range(self.ch):
            kw[:, c], self.kz[c] = kl.kweight(x[:, c], self.sr, self.kz[c])
        sq = kw * kw
        p0 = self.n - len(x)                      # global index of this block's first sample
        first = (p0 // self.nh + 1) * self.nh     # first hop boundary j with p0 < j
        idx = np.arange(first, self.n + 1, self.nh) - p0
        if len(idx):
            for_ch = []
            for c in range(self.ch):
                cs = np.cumsum(np.r_[self.cum[c], sq[:, c]])
                for_ch.append(cs[idx])
                self.cum[c] = cs[-1]
            self.cum_at.extend(np.stack(for_ch, 1))
        else:
            for c in range(self.ch):
                self.cum[c] = np.cumsum(np.r_[self.cum[c], sq[:, c]])[-1]
        # true peak with carried history
        buf = np.r_[self.tp_hist, x]
        if len(buf) > 2 * self.H:
            self._tp_block(buf)
            self.tp_hist = buf[-2 * self.H:]
        else:
            self.tp_hist = buf
        mono = x.mean(1)
        if self.onset:
            for F in self.of.push(mono):
                self._onset_frame(F)
        if self.chroma:
            for F in self.cf.push(mono):
                self._chroma_frame(F)

    def _onset_frame(self, F):
        L = np.log1p(1000 * np.abs(F))
        if self.prev_logmag is not None:
            self.flux.append(float(np.maximum(L - self.prev_logmag, 0).sum()))
        self.prev_logmag = L

    def _chroma_frame(self, F):
        P = (np.abs(F) ** 2)[self.cm]
        C = np.bincount(self.pc, P, 12)
        self.csum += C / (C.sum() + 1e-20); self.cframes += 1

    def finish(self):
        buf = np.r_[self.tp_hist, np.zeros((self.H, self.ch))]
        self._tp_block(buf, final=True)
        if self.onset:
            fr, _ = self.of.flush(self.n)
            for F in fr:
                self._onset_frame(F)
        if self.chroma:
            fr, _ = self.cf.flush(self.n)
            for F in fr:
                self._chroma_frame(F)
        C = np.array(self.cum_at).reshape(-1, self.ch)
        w = list(self.w)
        out = {"frames": self.n, "duration_s": self.n / self.sr, "sample_peak_dbfs": float(kl.db(self.peak)),
               "rms_dbfs": float(kl.db(np.sqrt(self.sumsq / max(1, self.n * self.ch)))),
               "true_peak_dbtp": float(kl.db(max(self.tp, self.peak))), "true_peak_lin": float(max(self.tp, self.peak)),
               "oversampling": self.L}
        nb = int(round(0.4 * self.sr)); ns = int(round(3.0 * self.sr))
        exact_grid = nb == 4 * self.nh and ns == 30 * self.nh
        out["block_grid_exact"] = exact_grid

        def blocks(k):
            # k_loud.loudness_blocks: per channel (c[s + nb] - c[s]) / nb * w, channels summed in order
            tot = None
            for c in range(self.ch):
                if w[c] == 0:
                    continue
                cc = C[:, c]
                z = ((cc[k:] - cc[:-k]) / (k * self.nh) if len(cc) > k else np.zeros(0)) * w[c]
                tot = z if tot is None else tot + z
            return np.zeros(0) if tot is None else tot
        if exact_grid:
            z = blocks(4)
            st = blocks(30)
            out["integrated_lufs"], out["gating"] = kl.integrated_from_blocks(z)
            out["lra"], _ = kl.lra_from_short_term(kl.lufs_from_power(st))
            out["loudness_blocks"] = z
        if self.onset:
            flux = np.array(self.flux)
            flux = np.maximum(flux - np.convolve(flux, np.ones(9) / 9, "same"), 0)
            out["onset_env"] = flux
            t = kt.tempo(flux, self.o_rate)
            out["tempo"] = t
        if self.chroma and self.cframes:
            out["key"] = kp.key(self.csum)
        return out


def analyze_file(path, block_frames=1 << 16, measure_memory=False, onset=True, chroma=True):
    info = io213.probe(path)
    if measure_memory:
        tracemalloc.start()
    sa = StreamAnalyzer(info["sr"], info["channels"], onset, chroma)
    blocks = 0
    for b in io213.blocks(path, block_frames, info):
        sa.push(b); blocks += 1
    out = sa.finish()
    out["blocks"] = blocks
    out["block_frames"] = block_frames
    if measure_memory:
        cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        out["peak_traced_bytes"] = peak
        out["file_bytes"] = info["bytes"]
        out["decoded_float64_bytes_if_loaded"] = info["frames"] * info["channels"] * 8 if info.get("frames") else None
    return out

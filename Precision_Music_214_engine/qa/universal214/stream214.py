"""Bounded-memory streaming transforms with checkpoint / resume (long-file mode).

Every stage reproduces the whole-file implementation in k_process on a block stream, carrying exactly the state
that implementation carries from one sample (or frame) to the next:

  GAIN, POLARITY, WIDTH ............ per-sample, no state
  PEQ .............................. biquad section state (same sosfilt path as the whole-file call)
  COMPRESSOR ....................... detector envelope state
  DITHER ........................... the two TPDF uniform streams of the whole-file call, read from two generators,
                                     the second advanced by frames x channels draws
  TIME_STRETCH ..................... STFT framer + phase-vocoder phase state + overlap-add buffers
  PITCH_SHIFT (no formant option) .. TIME_STRETCH stream followed by a windowed-sinc resampler stream
  RESONANCE ........................ two passes: long-term spectrum + persistence counts, then PEQ
  DENOISE .......................... two passes: power spectrogram kept on disk (np.memmap) so the per-bin
                                     percentile of the noise estimate is the whole-file one; then frame recursion
  LIMITER .......................... one pass per iteration of the whole-file algorithm (look-ahead minimum,
                                     release recursion, oversampled peak), stopping on the streamed true peak
  ALIGN ............................ integer delays exactly; fractional delays with a windowed-sinc FIR, which is
                                     not the whole-file FFT phase ramp (difference measured, reported)

Equivalence with the whole-file functions is measured by ``verify`` (used by the tests and recorded in runs).
Checkpoints (``run_passes``) store the complete stage state and the output position atomically, so an interrupted
run resumes mid-file and produces the same bytes as an uninterrupted one.
"""
import math
import os
import pickle
import struct
import time

import numpy as np

from . import k_loud as kl, k_spectral as ks, k_process as kp, k_time as kt

try:
    from . import native as _native
except Exception:  # pragma: no cover
    _native = None


def _use_native():
    return _native is not None and _native.available()


# ------------------------------------------------------------------------------------------------ stages

class Stage:
    exact = True
    latency_note = None

    def process(self, x):
        raise NotImplementedError

    def finish(self):
        return None


class Gain(Stage):
    def __init__(self, db):
        self.db = db

    def process(self, x):
        return np.asarray(x, float) * 10 ** (self.db / 20)


class Polarity(Stage):
    def __init__(self, channels):
        self.channels = tuple(channels)

    def process(self, x):
        y = np.array(x, float)
        for c in self.channels:
            y[:, c] = -y[:, c]
        return y


class Width(Stage):
    def __init__(self, side_gain):
        self.sg = side_gain

    def process(self, x):
        if self.sg == 1.0:
            return np.array(x, float)
        m = (x[:, 0] + x[:, 1]) / 2; s = (x[:, 0] - x[:, 1]) / 2 * self.sg
        return np.stack([m + s, m - s], 1)


class Peq(Stage):
    def __init__(self, bands, sr, channels):
        self.sos = [ks.biquad(k, f, sr, q, g) for k, f, q, g in bands]
        self.z = [None] * channels

    def process(self, x):
        if not self.sos:
            return np.array(x, float)
        y = np.empty_like(np.asarray(x, float))
        for c in range(x.shape[1]):
            if _use_native():
                y[:, c], self.z[c] = _native.sos(self.sos, x[:, c], self.z[c])
            else:
                y[:, c], self.z[c] = ks.sosfilt(self.sos, x[:, c], self.z[c])
        return y


def _envelope_from(det, a, r, v):
    e = np.empty(len(det))
    for i, s in enumerate(np.abs(det).tolist()):
        v = a * v + (1 - a) * s if s > v else r * v + (1 - r) * s
        e[i] = v
    return e, v


class Compressor(Stage):
    def __init__(self, sr, threshold_db=-20.0, ratio=2.0, knee_db=6.0, attack_ms=10.0, release_ms=120.0, makeup_db=0.0):
        self.p = dict(threshold_db=threshold_db, ratio=ratio, knee_db=knee_db, makeup_db=makeup_db)
        self.identity = ratio == 1.0 and makeup_db == 0.0
        if _use_native():
            self.a = np.exp(-1.0 / (sr * attack_ms / 1000)); self.r = np.exp(-1.0 / (sr * release_ms / 1000))
            self.how = "native"
        else:
            self.a = math.exp(-1.0 / (sr * attack_ms / 1000)); self.r = math.exp(-1.0 / (sr * release_ms / 1000))
            self.how = "numpy"
        self.v = 0.0

    def process(self, x):
        X = np.asarray(x, float)
        if self.identity:
            return X.copy()
        det = np.sqrt(np.mean(X ** 2, 1))
        if self.how == "native":
            env, self.v = _native.envelope_from(det, self.a, self.r, self.v)
        else:
            env, self.v = _envelope_from(det, self.a, self.r, self.v)
        p = self.p
        lev = 20 * np.log10(env + 1e-12)
        over = lev - p["threshold_db"]
        k, ratio = p["knee_db"], p["ratio"]
        gr = np.where(over <= -k / 2, 0.0, np.where(over >= k / 2, over * (1 - 1 / ratio),
                                                     (1 - 1 / ratio) * (over + k / 2) ** 2 / (2 * k)))
        g = 10 ** ((p["makeup_db"] - gr) / 20)
        return X * g[:, None]


class Dither(Stage):
    def __init__(self, bits, seed, total_frames, channels):
        self.q = 2.0 ** (1 - bits)
        self.ga = np.random.default_rng(seed)
        self.gb = np.random.default_rng(seed)
        self.gb.bit_generator.advance(int(total_frames) * int(channels))

    def process(self, x):
        x = np.asarray(x, float)
        d = (self.ga.random(x.shape) - self.gb.random(x.shape)) * self.q
        y = np.round((x + d) / self.q) * self.q
        return np.clip(y, -1.0, 1.0 - self.q)


class _Framer:
    """Frames of ks.stft(center=True) for one channel, in order."""

    def __init__(self, n_fft, hop, total_len):
        self.n, self.h = n_fft, hop
        self.total = total_len
        padded = total_len + 2 * (n_fft // 2)
        if padded < n_fft:
            padded = n_fft
        self.n_frames = 1 + (padded - n_fft) // hop
        self.buf = np.zeros(n_fft // 2)
        self.done = 0
        self.w = ks.hann(n_fft)
        self.right = padded - total_len - n_fft // 2   # zeros appended at the end

    def push(self, x, final=False):
        self.buf = np.r_[self.buf, x]
        if final:
            self.buf = np.r_[self.buf, np.zeros(self.n // 2 + max(0, self.right - self.n // 2))]
        out = []
        while len(self.buf) >= self.n and self.done < self.n_frames:
            out.append(self.buf[: self.n] * self.w)
            self.buf = self.buf[self.h:]
            self.done += 1
        return out


class _Ola:
    """Overlap-add of windowed frames placed every `hop` samples; emits finished samples, trimmed by `skip` at the
    start and zero-padded/cut to `length`, normalised by the summed squared window where it exceeds `thr`."""

    def __init__(self, n_fft, hop, skip, length, thr):
        self.n, self.h, self.skip, self.length, self.thr = n_fft, hop, skip, length, thr
        self.w2 = ks.hann(n_fft) ** 2
        self.y = np.zeros(0); self.ws = np.zeros(0)
        self.base = 0          # absolute index of self.y[0]
        self.k = 0             # frames added
        self.emitted = 0       # samples emitted after the skip

    def add(self, frames):
        for f in frames:
            pos = self.k * self.h - self.base
            need = pos + self.n - len(self.y)
            if need > 0:
                self.y = np.r_[self.y, np.zeros(need)]; self.ws = np.r_[self.ws, np.zeros(need)]
            self.y[pos:pos + self.n] += f
            self.ws[pos:pos + self.n] += self.w2
            self.k += 1
        return self._emit(self.k * self.h - self.base)

    def _emit(self, ready):
        ready = min(ready, len(self.y))
        seg_y, seg_w = self.y[:ready], self.ws[:ready]
        out = seg_y.copy()
        nz = seg_w > self.thr
        out[nz] /= seg_w[nz]
        self.y, self.ws = self.y[ready:], self.ws[ready:]
        start = self.base
        self.base += ready
        lo = max(0, self.skip - start)
        out = out[lo:]
        room = self.length - self.emitted
        out = out[:max(0, room)]
        self.emitted += len(out)
        return out

    def finish(self):
        out = self._emit(len(self.y))
        if self.emitted < self.length:
            out = np.r_[out, np.zeros(self.length - self.emitted)]
            self.emitted = self.length
        return out


class TimeStretchMono:
    def __init__(self, rate, n_in, n_fft=2048, hop=None):
        self.rate = rate
        self.ha = hop or n_fft // 4
        self.hs = int(round(self.ha * rate))
        self.n_fft = n_fft
        self.fr = _Framer(n_fft, self.ha, n_in)
        self.omega = 2 * np.pi * np.arange(n_fft // 2 + 1) * self.ha / n_fft
        self.prev_angle = None
        self.phase = None
        target = int(round(n_in * rate))
        self.ola = _Ola(n_fft, self.hs, n_fft // 2, target, 1e-8)
        self.w = ks.hann(n_fft)

    def _frame(self, seg):
        S = np.fft.rfft(seg)
        ang = np.angle(S)
        mag = np.abs(S)
        if self.prev_angle is None:
            self.phase = ang.copy()
        else:
            dphi = ang - self.prev_angle - self.omega
            dphi = dphi - 2 * np.pi * np.round(dphi / (2 * np.pi))
            inst = (self.omega + dphi) / self.ha
            m = mag
            pk = np.r_[False, (m[1:-1] > m[:-2]) & (m[1:-1] >= m[2:]), False]
            idx = np.flatnonzero(pk)
            adv = inst * self.hs
            if len(idx):
                near = idx[np.clip(np.searchsorted((idx[1:] + idx[:-1]) / 2, np.arange(len(m))), 0, len(idx) - 1)]
                self.phase = self.phase[near] + adv[near] + (ang - ang[near])
            else:
                self.phase = self.phase + adv
        self.prev_angle = ang
        out = mag * np.exp(1j * self.phase)
        return np.fft.irfft(out, n=self.n_fft) * self.w

    def process(self, x, final=False):
        return self.ola.add([self._frame(s) for s in self.fr.push(x, final)])

    def finish(self):
        y = self.process(np.zeros(0), final=True)
        return np.r_[y, self.ola.finish()]


class ResampleMono:
    """Stream form of k_process._resample_ratio (same per-output-sample arithmetic, same summation order)."""

    def __init__(self, ratio, n_in, taps_per_side=32, beta=8.6):
        self.ratio = ratio
        self.T = taps_per_side
        self.n_in = n_in
        self.n_out = int(math.floor(n_in * ratio))
        self.cutoff = min(1.0, ratio) * 0.95
        self.win = np.kaiser(2 * taps_per_side + 1, beta)
        self.buf = np.zeros(0); self.off = 0     # absolute index of buf[0]
        self.k = 0
        self.got = 0

    def _out(self, final):
        T = self.T
        if self.k >= self.n_out:
            return np.zeros(0)
        # outputs whose input support [base-T+1, base+T] is available (or the input has ended)
        hi_k = self.n_out if final else int(math.floor((self.got - T - 1) * self.ratio))
        hi_k = max(self.k, min(self.n_out, hi_k))
        ks_ = np.arange(self.k, hi_k)
        while len(ks_) and not final:
            t_last = ks_[-1:] / self.ratio
            if int(np.floor(t_last)[0]) + T < self.got:
                break
            ks_ = ks_[:-1]
        if not len(ks_):
            return np.zeros(0)
        t = np.arange(self.n_out)[ks_[0]:ks_[-1] + 1] / self.ratio
        base = np.floor(t).astype(int); frac = t - base
        lo = base[0] - T + 1
        need_lo = lo - self.off
        # gather with zero padding outside [0, n_in)
        span_lo, span_hi = lo, base[-1] + T + 1
        seg = np.zeros(span_hi - span_lo)
        a0, a1 = max(span_lo, self.off), min(span_hi, self.off + len(self.buf))
        if a1 > a0:
            seg[a0 - span_lo:a1 - span_lo] = self.buf[a0 - self.off:a1 - self.off]
        y = np.zeros(len(ks_))
        for k in range(-T + 1, T + 1):
            d = k - frac
            y += self.cutoff * np.sinc(self.cutoff * d) * self.win[k + T] * seg[base + k - span_lo]
        self.k = ks_[-1] + 1
        drop = (int(math.floor(self.k / self.ratio)) - T - 2) - self.off
        if drop > 0 and not final:
            self.buf = self.buf[drop:]; self.off += drop
        _ = need_lo
        return y

    def process(self, x, final=False):
        self.buf = np.r_[self.buf, x]
        self.got += len(x)
        return self._out(final)

    def finish(self):
        return self._out(True)


class _PerChannel(Stage):
    """Runs one mono stream object per channel and keeps the channels aligned."""

    def __init__(self, make, channels):
        self.st = [make() for _ in range(channels)]
        self.pend = [np.zeros(0) for _ in range(channels)]

    def _align(self, outs):
        for c, o in enumerate(outs):
            self.pend[c] = np.r_[self.pend[c], o]
        n = min(len(p) for p in self.pend)
        y = np.stack([p[:n] for p in self.pend], 1)
        self.pend = [p[n:] for p in self.pend]
        return y

    def process(self, x):
        return self._align([s.process(np.asarray(x, float)[:, c]) for c, s in enumerate(self.st)])

    def finish(self):
        return self._align([s.finish() for s in self.st])


class TimeStretch(_PerChannel):
    def __init__(self, rate, n_in, channels):
        super().__init__(lambda: TimeStretchMono(rate, n_in), channels)


class _PitchMono:
    def __init__(self, semitones, n_in):
        r = 2 ** (semitones / 12)
        self.ts = TimeStretchMono(r, n_in)
        self.rs = ResampleMono(1 / r, int(round(n_in * r)))
        self.n = n_in
        self.emitted = 0

    def _cap(self, y):
        room = self.n - self.emitted
        y = y[:max(0, room)]
        self.emitted += len(y)
        return y

    def process(self, x):
        return self._cap(self.rs.process(self.ts.process(x)))

    def finish(self):
        y = self.rs.process(self.ts.finish(), final=True)
        y = np.r_[y, self.rs.finish()]
        y = self._cap(y)
        if self.emitted < self.n:
            y = np.r_[y, np.zeros(self.n - self.emitted)]
            self.emitted = self.n
        return y


class PitchShift(_PerChannel):
    def __init__(self, semitones, n_in, channels):
        super().__init__(lambda: _PitchMono(semitones, n_in), channels)


class AlignInt(Stage):
    """Integer delay, length kept: d > 0 prepends d zeros and drops the last d samples; d < 0 (the stem leads)
    drops the first |d| samples and appends |d| zeros, as k_time.frac_delay_fir with an integer delay."""

    def __init__(self, delay, channels, total):
        self.d = int(delay)
        self.ch = channels
        self.buf = np.zeros((max(self.d, 0), channels))
        self.skip = max(-self.d, 0)
        self.left = total
        self.out_n = 0

    def process(self, x):
        x = np.asarray(x, float)
        if self.d >= 0:
            z = np.r_[self.buf, x]
            y, self.buf = z[:len(x)], z[len(x):]
        else:
            k = min(len(x), self.skip)
            self.skip -= k
            y = x[k:]
        y = y[:max(0, self.left - self.out_n)]
        self.out_n += len(y)
        return y

    def finish(self):
        if self.d < 0:
            z = np.zeros((max(0, self.left - self.out_n), self.ch))
            self.out_n += len(z)
            return z
        return None


class AlignFrac(Stage):
    """Stream form of k_time.frac_delay_fir (windowed-sinc FIR, latency compensated, integer part as a shift).
    The whole-file ALIGN uses an FFT phase ramp instead; the two differ (measured by ``verify``)."""
    exact = False

    def __init__(self, delay, channels, total, taps=64, beta=8.0):
        i = int(math.floor(delay)); fr = delay - i
        n = np.arange(taps) - (taps // 2 - 1) - fr
        h = np.sinc(n) * np.kaiser(taps, beta)
        self.h = h / h.sum()
        self.taps, self.i, self.total, self.ch = taps, i, total, channels
        self.lat = taps // 2 - 1
        self.hist = np.zeros((taps - 1, channels))   # zero history = start of the full convolution
        self.conv_n = 0       # samples of the full convolution produced so far
        self.out_n = 0
        self.shift = np.zeros((max(i, 0), channels))
        self.skip = max(-i, 0)      # negative integer part (the signal leads): drop |i| at the start, zeros at the end
        self.emitted = 0

    def _conv(self, X):
        z = np.r_[self.hist, X]
        y = np.stack([np.convolve(z[:, c], self.h, "valid") for c in range(self.ch)], 1)
        self.hist = z[-(self.taps - 1):]
        return y

    def _emit(self, y):
        # full-convolution index j = conv_n + k; the FIR output keeps j in [lat, lat + total)
        j0 = self.conv_n
        self.conv_n += len(y)
        lo = max(0, self.lat - j0)
        y = y[lo:]
        room = self.total - self.out_n
        y = y[:max(0, room)]
        self.out_n += len(y)
        if self.i > 0:
            z = np.r_[self.shift, y]
            y, self.shift = z[:len(y)], z[len(y):]
        elif self.i < 0:
            k = min(len(y), self.skip)
            self.skip -= k
            y = y[k:]
        self.emitted += len(y)
        return y

    def process(self, x):
        return self._emit(self._conv(np.asarray(x, float)))

    def finish(self):
        y = self._emit(self._conv(np.zeros((self.taps - 1, self.ch))))
        if self.i < 0:
            z = np.zeros((max(0, self.total - self.emitted), self.ch))
            self.emitted += len(z)
            y = np.r_[y, z]
        return y


# ------------------------------------------------------------------------------------------------ passes

class RawWriter:
    """Headerless float64 interleaved samples: bounded memory, exact (no quantisation between passes)."""

    def __init__(self, path, channels, resume_frames=0):
        self.path, self.ch = path, channels
        mode = "r+b" if resume_frames and os.path.exists(path) else "wb"
        self.fh = open(path, mode)
        if resume_frames:
            self.fh.truncate(resume_frames * channels * 8)
            self.fh.seek(resume_frames * channels * 8)
        self.frames = resume_frames

    def write(self, y):
        if len(y):
            np.ascontiguousarray(y, "<f8").tofile(self.fh)
            self.frames += len(y)

    def flush(self):
        self.fh.flush(); os.fsync(self.fh.fileno())

    def close(self):
        self.fh.close()


def raw_blocks(path, channels, block_frames, start=0, total=None):
    n = os.path.getsize(path) // (8 * channels) if total is None else total
    with open(path, "rb") as fh:
        fh.seek(start * channels * 8)
        pos = start
        while pos < n:
            k = min(block_frames, n - pos)
            a = np.fromfile(fh, "<f8", k * channels).reshape(-1, channels)
            if not len(a):
                break
            pos += len(a)
            yield a


class TpMeter:
    """Exact streaming true peak (same oversampling and edges as k_loud.true_peak)."""

    def __init__(self, sr, channels):
        from . import streaming as stm
        self.sa = stm.StreamAnalyzer(sr, channels, onset=False, chroma=False)

    def push(self, y):
        self.sa.push(y)

    def result(self):
        r = self.sa.finish()
        return r


def _atomic_pickle(obj, path):
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        pickle.dump(obj, fh, protocol=4)
        fh.flush(); os.fsync(fh.fileno())
    os.replace(tmp, path)


def run_pass(src_iter_factory, total_in, stage, writer_path, channels_out, ckpt_path=None, ckpt_every=16,
             block_frames=1 << 16, meter_sr=None, kill_after_blocks=None):
    """One streaming pass: read blocks, push through `stage`, write output, meter the output.
    With ckpt_path the full state (stage, meter, positions) is saved atomically every `ckpt_every` blocks and a
    previous checkpoint is resumed.  ``kill_after_blocks`` simulates an interruption (tests)."""
    state = None
    if ckpt_path and os.path.exists(ckpt_path):
        with open(ckpt_path, "rb") as fh:
            state = pickle.load(fh)
    if state is None:
        state = {"stage": stage, "in_pos": 0, "out_frames": 0,
                 "meter": TpMeter(meter_sr, channels_out) if meter_sr else None, "blocks": 0, "resumed": 0}
    else:
        state["resumed"] += 1
    w = RawWriter(writer_path, channels_out, state["out_frames"])
    n_blocks = 0
    for xb in src_iter_factory(state["in_pos"]):
        y = state["stage"].process(xb)
        if y is not None and len(y):
            w.write(y)
            if state["meter"]:
                state["meter"].push(y)
        state["in_pos"] += len(xb)
        state["blocks"] += 1
        n_blocks += 1
        state["out_frames"] = w.frames
        if ckpt_path and state["blocks"] % ckpt_every == 0:
            w.flush()
            _atomic_pickle(state, ckpt_path)
            if kill_after_blocks is not None and n_blocks >= kill_after_blocks:
                w.close()
                raise KeyboardInterrupt("simulated interruption after %d blocks" % n_blocks)
    y = state["stage"].finish()
    if y is not None and len(y):
        w.write(y)
        if state["meter"]:
            state["meter"].push(y)
    w.flush(); w.close()
    res = {"frames_out": w.frames, "blocks": state["blocks"], "resumed": state["resumed"]}
    if state["meter"]:
        res["meter"] = state["meter"].result()
    if ckpt_path and os.path.exists(ckpt_path):
        os.remove(ckpt_path)
    return res


# ------------------------------------------------------------------------------------------------ two-pass stages

class ResonanceAnalysis:
    """Pass 1 of RESONANCE: the whole-file long-term spectrum and per-bin persistence of the channel mean."""

    def __init__(self, sr, total, n_fft=8192, thresh_db=9.0):
        self.fr = _Framer(n_fft, n_fft // 2, total)
        self.sum = None; self.cnt = None; self.n = 0
        self.thresh_db = thresh_db
        self.k = 31
        self.kern = np.ones(self.k) / self.k
        self.sr, self.n_fft = sr, n_fft

    def push(self, x):
        self._frames(self.fr.push(np.mean(np.asarray(x, float), 1)))

    def _frames(self, segs):
        k = self.k
        for s in segs:
            S = np.abs(np.fft.rfft(s)) ** 2
            Lt = 10 * np.log10(S + 1e-20)
            sm = np.convolve(np.pad(Lt, (k // 2, k // 2), mode="edge"), self.kern, "valid")
            ind = (Lt - sm) > self.thresh_db / 2
            if self.sum is None:
                self.sum = np.zeros_like(S); self.cnt = np.zeros(len(S))
            self.sum += S; self.cnt += ind; self.n += 1

    def bands(self, exclude_f0=None, max_cuts=4, persistence=0.9, max_cut_db=6.0):
        self._frames(self.fr.push(np.zeros(0), final=True))
        sr, n_fft, k, thresh_db = self.sr, self.n_fft, self.k, self.thresh_db
        L = 10 * np.log10(self.sum / self.n + 1e-20)
        f = np.fft.rfftfreq(n_fft, 1 / sr)
        smooth = np.convolve(np.pad(L, (k // 2, k // 2), mode="edge"), self.kern, "valid")
        ex = L - smooth
        pers = self.cnt / self.n

        def harmonic(fr):
            if not exclude_f0:
                return False
            h = max(1, round(fr / exclude_f0))
            return abs(fr - h * exclude_f0) <= 0.03 * h * exclude_f0
        cand = [i for i in range(2, len(L) - 2) if ex[i] > thresh_db and ex[i] == ex[i - 2:i + 3].max() and 40 < f[i] < sr * 0.45
                and pers[i] >= persistence and not harmonic(f[i])]
        cand = sorted(cand, key=lambda i: -ex[i])[:max_cuts]
        return [("peak", float(f[i]), 8.0, -float(min(ex[i] - thresh_db / 2, max_cut_db))) for i in cand]


class DenoiseAnalysis:
    """Pass 1 of DENOISE: the power spectrogram of each channel goes to a disk memmap; the noise PSD is the
    whole-file per-bin percentile, computed a few bins at a time (bounded memory)."""

    def __init__(self, path, total, channels, n_fft=2048):
        self.n_fft, self.hop = n_fft, n_fft // 4
        self.fr = [_Framer(n_fft, self.hop, total) for _ in range(channels)]
        self.n_frames = self.fr[0].n_frames
        self.bins = n_fft // 2 + 1
        self.path = path
        self.mm = np.lib.format.open_memmap(path, mode="w+", dtype="<f8", shape=(channels, self.n_frames, self.bins))
        self.k = [0] * channels

    def push(self, x, final=False):
        for c in range(len(self.fr)):
            for s in self.fr[c].push(np.asarray(x, float)[:, c], final):
                self.mm[c, self.k[c]] = np.abs(np.fft.rfft(s)) ** 2
                self.k[c] += 1

    def noise(self, q=10, width=65, chunk=32):
        self.push(np.zeros((0, len(self.fr))), final=True)
        self.mm.flush()
        out = []
        corr = -np.log(1 - q / 100.0)
        for c in range(len(self.fr)):
            qt = np.empty(self.bins)
            for b0 in range(0, self.bins, chunk):
                qt[b0:b0 + chunk] = np.percentile(np.asarray(self.mm[c, :, b0:b0 + chunk]), q, axis=0) / corr
            if self.bins > width:
                qp = np.pad(qt, (width // 2, width // 2), mode="edge")
                qf = np.percentile(np.lib.stride_tricks.sliding_window_view(qp, width), 20, axis=1)
                qt = np.minimum(qt, qf)
            out.append(qt)
        return out

    def close(self):
        del self.mm
        try:
            os.remove(self.path)
        except OSError:
            pass


class DenoiseMono:
    def __init__(self, noise, total, strength=1.0, n_fft=2048, floor_db=-25.0):
        self.fr = _Framer(n_fft, n_fft // 4, total)
        self.nz = noise + 1e-20
        self.gmin = 10 ** (floor_db / 20)
        self.strength = strength
        self.prev = np.zeros(n_fft // 2 + 1)
        self.n_fft = n_fft
        self.w = ks.hann(n_fft)
        self.ola = _Ola(n_fft, n_fft // 4, n_fft // 2, total, 1e-10)

    def _frame(self, seg):
        S = np.fft.rfft(seg)
        P = np.abs(S) ** 2
        gamma = P / self.nz
        xi = 0.98 * self.prev / self.nz + 0.02 * np.maximum(gamma - 1.0, 0.0)
        xi = np.maximum(xi / max(self.strength, 1e-9), 10 ** (-25 / 10)) if self.strength != 1.0 else np.maximum(xi, 10 ** (-25 / 10))
        gi = np.maximum(xi / (1.0 + xi), self.gmin)
        self.prev = (gi ** 2) * P
        return np.fft.irfft(S * gi, n=self.n_fft) * self.w

    def process(self, x, final=False):
        return self.ola.add([self._frame(s) for s in self.fr.push(x, final)])

    def finish(self):
        y = self.process(np.zeros(0), final=True)
        return np.r_[y, self.ola.finish()]


class Denoise(_PerChannel):
    def __init__(self, noises, total, strength=1.0):
        it = iter(noises)
        super().__init__(lambda: DenoiseMono(next(it), total, strength), len(noises))


class LimiterPass(Stage):
    """One iteration of k_process.limiter on a stream: per-sample oversampled peak (zero edges like
    k_loud.oversample), look-ahead minimum over la+1 samples, release recursion from 1.0, applied gain."""

    def __init__(self, sr, channels, total, ceiling_dbtp=-1.0, lookahead_ms=5.0, release_ms=80.0):
        self.ceil = 10 ** (ceiling_dbtp / 20)
        self.L = 4 if sr < 96000 else (2 if sr < 192000 else 1)
        self.la = max(1, int(lookahead_ms * sr / 1000))
        self.r = math.exp(-1.0 / (sr * release_ms / 1000))
        taps = 32 * self.L + 1
        t = (np.arange(taps) - (taps - 1) / 2) / self.L
        self.h = np.sinc(t) * np.kaiser(taps, 8.0)
        self.half = (taps - 1) // 2            # in oversampled samples
        self.H = int(math.ceil(self.half / self.L)) + 1   # input samples of history needed on each side
        self.total = total
        self.x = np.zeros((0, channels)); self.x0 = 0      # buffered input, absolute index of x[0]
        self.need = np.zeros(0); self.need0 = 0            # buffered need values
        self.v = 1.0
        self.out_n = 0
        self.ch = channels

    def _ov(self, lo, hi, final):
        """Per-sample max over channels of the oversampled magnitude for samples lo..hi-1 (absolute)."""
        L = self.L
        a = lo - self.H; b = hi + self.H
        seg = np.zeros((b - a, self.ch))
        s0, s1 = max(a, self.x0, 0), min(b, self.x0 + len(self.x))
        if s1 > s0:
            seg[s0 - a:s1 - a] = self.x[s0 - self.x0:s1 - self.x0]
        ov = np.zeros(hi - lo)
        for c in range(self.ch):
            if L > 1:
                up = np.zeros(len(seg) * L); up[::L] = seg[:, c]
                y = np.convolve(up, self.h)
                y = y[self.half: self.half + len(up)]
                m = np.abs(y).reshape(-1, L).max(1)[self.H: self.H + hi - lo]
            else:
                m = np.abs(seg[self.H: self.H + hi - lo, c])
            ov = np.maximum(ov, m) if c else m
        return np.maximum(ov, np.max(np.abs(seg[self.H:self.H + hi - lo]), 1))

    def _run(self, final):
        have = self.x0 + len(self.x)
        upto = self.total if final else have - self.H     # samples whose oversampled peak is final
        lo = self.need0 + len(self.need)
        if upto > lo:
            ov = self._ov(lo, upto, final)
            nd = np.minimum(1.0, self.ceil * 0.999 / np.maximum(ov, 1e-12))
            self.need = np.r_[self.need, nd]
        # gains for samples whose look-ahead window [n, n+la] is known (padded with 1.0 past the end)
        known = self.need0 + len(self.need)
        lim = self.total if final else known - self.la
        n0 = self.out_n
        if lim <= n0:
            return np.zeros((0, self.ch))
        pad = np.r_[self.need[n0 - self.need0:], np.ones(self.la)] if final else self.need[n0 - self.need0:]
        win = np.lib.stride_tricks.sliding_window_view(pad, self.la + 1).min(1)[: lim - n0]
        if _use_native():
            g, _v = _native.release_from(win, self.r, self.v)
        else:
            g = np.empty_like(win); v = self.v
            for i, w in enumerate(win.tolist()):
                v = w if w < v else self.r * v + (1 - self.r) * w
                g[i] = v
        if len(g):
            self.v = float(g[-1])
        y = self.x[n0 - self.x0: lim - self.x0] * g[:, None]
        self.out_n = lim
        keep_x = min(self.out_n, max(0, (self.need0 + len(self.need)) - self.H)) - self.H
        if keep_x > self.x0:
            self.x = self.x[keep_x - self.x0:]; self.x0 = keep_x
        if self.out_n > self.need0:
            self.need = self.need[self.out_n - self.need0:]; self.need0 = self.out_n
        return y

    def process(self, xb):
        self.x = np.r_[self.x, np.asarray(xb, float)]
        return self._run(False)

    def finish(self):
        return self._run(True)


class _EnvelopeIterCounter:
    """Pass-1 helper for the true envelope: for every frame, the first iteration at which it meets the stop rule of
    k_process.true_envelope.  The whole-file loop stops at the first iteration where *all* frames meet it."""

    def __init__(self, n_cep, iters=100, tol_db=1.0, floor_db=80.0):
        self.n_cep, self.iters = n_cep, iters
        self.tol = tol_db / 20 * np.log(10); self.fl = floor_db / 20 * np.log(10)
        self.first = []

    def push(self, L):
        if not len(L):
            return
        L = np.asarray(L)
        N = 2 * (L.shape[-1] - 1)
        A0 = np.maximum(L, L.max(-1, keepdims=True) - self.fl)
        A = A0.copy()
        first = np.full(len(L), -1)
        for k in range(self.iters):
            c = np.fft.irfft(A, n=N, axis=-1)
            c[..., self.n_cep + 1: N - self.n_cep] = 0.0
            env = np.fft.rfft(c, axis=-1).real
            ok = np.max(A0 - env, -1) <= self.tol
            first[(first < 0) & ok] = k
            if np.all(first >= 0):
                break
            A = np.maximum(A, env)
        first[first < 0] = self.iters   # never met: the whole-file loop runs all iterations
        self.first.extend(first.tolist())

    def K(self):
        return max(self.first) if self.first else 0


def _envelope_fixed(L, n_cep, K, iters=100, tol_db=1.0, floor_db=80.0):
    """k_process.true_envelope for a block of frames with the stop iteration fixed to the global K; also returns
    whether every frame meets the stop rule at K (the monotonicity the two-pass form relies on)."""
    L = np.asarray(L)
    N = 2 * (L.shape[-1] - 1)
    fl = floor_db / 20 * np.log(10); tol = tol_db / 20 * np.log(10)
    A0 = np.maximum(L, L.max(-1, keepdims=True) - fl)
    A = A0.copy()
    env = None
    last = min(K, iters - 1)
    for k in range(last + 1):
        c = np.fft.irfft(A, n=N, axis=-1)
        c[..., n_cep + 1: N - n_cep] = 0.0
        env = np.fft.rfft(c, axis=-1).real
        if k == last:
            break
        A = np.maximum(A, env)
    ok = bool(np.all(np.max(A0 - env, -1) <= tol)) if K < iters else True
    return env, ok


class FormantPitchMono:
    """Two-pass stream form of k_process.pitch_shift(preserve_formants=True) for one channel.

    pass 1 (``analyse``): x -> pitch-shifted y (written by the caller), the YIN f0 of the first 10 s of x, and the
    per-frame stop iterations of both true envelopes; pass 2 (``Pass2``): envelopes with the global stop
    iterations, gains, inverse STFT."""

    def __init__(self, semitones, n_in, sr, n_fft=2048, hop=256, cep_factor=0.5, max_gain_db=30.0):
        self.r = 2 ** (semitones / 12)
        self.ps = _PitchMono(semitones, n_in)
        self.sr, self.n, self.n_fft, self.hop = sr, n_in, n_fft, hop
        self.cep_factor, self.max_gain_db = cep_factor, max_gain_db
        self.head = np.zeros(0)
        self.f0 = None
        self.fx = _Framer(n_fft, hop, n_in); self.fy = _Framer(n_fft, hop, n_in)
        self.pend_x = []; self.pend_y = []
        self.cx = self.cy = None

    def _order(self, f):
        return int(max(8, min(self.n_fft // 4, self.cep_factor * self.sr / f)))

    def _fill(self, L, f):
        k0 = int(round(f * self.n_fft / self.sr))
        if k0 < 2:
            return L
        lo, hi = max(1, int(0.7 * k0)), min(L.shape[1], int(1.3 * k0) + 1)
        L = L.copy()
        L[:, :k0] = L[:, lo:hi].max(1, keepdims=True)
        return L

    def _need_f0(self):
        from . import k_pitch as kpi
        tr = kpi.yin(self.head[: self.sr * 10], self.sr)
        self.f0 = float(np.median(tr["f0"][tr["voiced"]])) if np.any(tr["voiced"]) else 220.0
        self.cx = _EnvelopeIterCounter(self._order(self.f0))
        self.cy = _EnvelopeIterCounter(self._order(self.f0 * self.r))

    def _logmag(self, segs):
        if not segs:
            return np.zeros((0, self.n_fft // 2 + 1))
        return np.log(np.abs(np.fft.rfft(np.array(segs), axis=1)) + 1e-9)

    def _count(self, final=False):
        if self.f0 is None:
            if len(self.head) < self.sr * 10 and not final:
                return
            self._need_f0()
        if self.pend_x:
            self.cx.push(self._fill(self._logmag(self.pend_x), self.f0)); self.pend_x = []
        if self.pend_y:
            self.cy.push(self._fill(self._logmag(self.pend_y), self.f0 * self.r)); self.pend_y = []

    def analyse(self, x):
        """Pass 1 on one block: returns the pitch-shifted samples to store."""
        if len(self.head) < self.sr * 10:
            self.head = np.r_[self.head, x[: self.sr * 10 - len(self.head)]]
        y = self.ps.process(x)
        self.pend_x += self.fx.push(x); self.pend_y += self.fy.push(y)
        self._count()
        return y

    def analyse_finish(self):
        y = self.ps.finish()
        self.pend_x += self.fx.push(np.zeros(0), final=True)
        self.pend_y += self.fy.push(y, final=True)
        self._count(final=True)
        return y


class FormantPass2Mono:
    def __init__(self, a):
        """`a`: the FormantPitchMono after pass 1."""
        self.f0, self.r, self.sr, self.n_fft, self.hop = a.f0, a.r, a.sr, a.n_fft, a.hop
        self.nx, self.ny = a._order(a.f0), a._order(a.f0 * a.r)
        self.Kx, self.Ky = a.cx.K(), a.cy.K()
        self._fill = a._fill
        self.fx = _Framer(a.n_fft, a.hop, a.n); self.fy = _Framer(a.n_fft, a.hop, a.n)
        self.qx = []; self.qy = []
        self.lim = a.max_gain_db / 20 * np.log(10)
        self.w = ks.hann(a.n_fft)
        self.ola = _Ola(a.n_fft, a.hop, a.n_fft // 2, a.n, 1e-10)
        self.monotone = True

    def _frames(self):
        k = min(len(self.qx), len(self.qy))
        if not k:
            return []
        X = np.fft.rfft(np.array(self.qx[:k]), axis=1); Y = np.fft.rfft(np.array(self.qy[:k]), axis=1)
        self.qx, self.qy = self.qx[k:], self.qy[k:]
        lx = np.log(np.abs(X) + 1e-9); ly = np.log(np.abs(Y) + 1e-9)
        ex, okx = _envelope_fixed(self._fill(lx, self.f0), self.nx, self.Kx)
        ey, oky = _envelope_fixed(self._fill(ly, self.f0 * self.r), self.ny, self.Ky)
        self.monotone &= okx and oky
        g = np.exp(np.clip(ex - ey, -self.lim, self.lim))
        fr = np.fft.irfft(Y * g, n=self.n_fft, axis=1) * self.w[None, :]
        return list(fr)

    def process(self, xb, yb, final=False):
        self.qx += self.fx.push(xb, final); self.qy += self.fy.push(yb, final)
        return self.ola.add(self._frames())

    def finish(self):
        y = self.process(np.zeros(0), np.zeros(0), final=True)
        return np.r_[y, self.ola.finish()]


# ------------------------------------------------------------------------------------------------ verification

def offline(tid, x, sr, params):
    """The whole-file implementation, called the way the engine calls it ([n, ch] in, [n', ch] out)."""
    from . import k_process as P
    if tid in ("U213.XFORM.TIME_STRETCH", "U213.XFORM.PITCH_SHIFT"):
        fn = P.time_stretch if tid == "U213.XFORM.TIME_STRETCH" else P.pitch_shift
        return np.stack([fn(x[:, c], sr, **params)[0] for c in range(x.shape[1])], 1)
    if tid == "U213.XFORM.ALIGN" and params["delay_samples"] != int(params["delay_samples"]):
        # streamed fractional delays use the FIR form; compare against the whole-file FIR (and report the FFT form)
        return np.stack([kt.frac_delay_fir(x[:, c], params["delay_samples"]) for c in range(x.shape[1])], 1)
    fn = {"U213.XFORM.GAIN": P.gain, "U213.XFORM.POLARITY": P.polarity_flip, "U213.XFORM.WIDTH": P.width,
          "U213.XFORM.PEQ": P.peq, "U213.XFORM.COMPRESSOR": P.compressor, "U213.XFORM.DITHER": P.dither,
          "U213.XFORM.RESONANCE": P.resonance_suppress, "U213.XFORM.DENOISE": P.denoise,
          "U213.XFORM.LIMITER": P.limiter, "U213.XFORM.ALIGN": P.align}[tid]
    y, _ = fn(x, sr, **params)
    return np.asarray(y, float).reshape(len(y), -1)


def streamed(tid, x, sr, params, block_frames=4096, tmp_dir=None):
    """Run the streaming form of `tid` over x in blocks (through raw files for the multi-pass stages)."""
    n, ch = x.shape

    def blocks(arr):
        for i in range(0, len(arr), block_frames):
            yield arr[i:i + block_frames]

    def run(stage, arr):
        out = []
        for b in blocks(arr):
            y = stage.process(b)
            if y is not None and len(y):
                out.append(y)
        y = stage.finish()
        if y is not None and len(y):
            out.append(y)
        return np.concatenate(out, 0) if out else np.zeros((0, ch))

    if tid == "U213.XFORM.GAIN":
        return run(Gain(params["db"]), x)
    if tid == "U213.XFORM.POLARITY":
        return run(Polarity(params.get("channels", ())), x)
    if tid == "U213.XFORM.WIDTH":
        return run(Width(params["side_gain"]), x)
    if tid == "U213.XFORM.PEQ":
        return run(Peq(params.get("bands", ()), sr, ch), x)
    if tid == "U213.XFORM.COMPRESSOR":
        return run(Compressor(sr, **params), x)
    if tid == "U213.XFORM.DITHER":
        return run(Dither(params.get("bits", 16), params.get("seed", 0), n, ch), x)
    if tid == "U213.XFORM.TIME_STRETCH":
        return run(TimeStretch(params["rate"], n, ch), x)
    if tid == "U213.XFORM.PITCH_SHIFT":
        if params.get("preserve_formants"):
            outs, mono_ok = [], True
            for c in range(ch):
                a = FormantPitchMono(params["semitones"], n, sr)
                ys = [a.analyse(b) for b in blocks(x[:, c])] + [a.analyse_finish()]
                y = np.concatenate(ys)
                p2 = FormantPass2Mono(a)
                out = [p2.process(x[i:i + block_frames, c], y[i:i + block_frames]) for i in range(0, n, block_frames)]
                out.append(p2.finish())
                outs.append(np.concatenate(out)); mono_ok &= p2.monotone
            if not mono_ok:
                raise RuntimeError("true-envelope stop rule not monotone on this input: two-pass form not exact")
            return np.stack(outs, 1)
        return run(PitchShift(params["semitones"], n, ch), x)
    if tid == "U213.XFORM.RESONANCE":
        an = ResonanceAnalysis(sr, n)
        for b in blocks(x):
            an.push(b)
        bands = an.bands(exclude_f0=params.get("exclude_f0"))
        if not bands:
            return x.copy()
        return run(Peq(bands, sr, ch), x)
    if tid == "U213.XFORM.DENOISE":
        import tempfile
        d = tmp_dir or tempfile.mkdtemp()
        an = DenoiseAnalysis(os.path.join(d, "spec.npy"), n, ch)
        for b in blocks(x):
            an.push(b)
        nz = an.noise()
        an.close()
        return run(Denoise(nz, n, params.get("strength", 1.0)), x)
    if tid == "U213.XFORM.LIMITER":
        y = x
        tp, _ = kl.true_peak(x, sr)
        ceil = 10 ** (params.get("ceiling_dbtp", -1.0) / 20)
        if tp <= ceil:
            return x.copy()
        for _ in range(params.get("max_iter", 4)):
            y = run(LimiterPass(sr, ch, n, params.get("ceiling_dbtp", -1.0)), y)
            if kl.true_peak(y, sr)[0] <= ceil:
                break
        return y
    if tid == "U213.XFORM.ALIGN":
        d = params["delay_samples"]
        if d == int(d):
            return run(AlignInt(d, ch, n), x)[:n]
        return run(AlignFrac(d, ch, n), x)[:n]
    raise KeyError(tid)


def verify(tid, x, sr, params, block_frames=4096):
    """Whole-file vs streamed output of one transform: exact equality or the measured maximum difference."""
    x = np.asarray(x, float)
    if x.ndim == 1:
        x = x[:, None]
    t0 = time.perf_counter()
    a = offline(tid, x, sr, params)
    t1 = time.perf_counter()
    b = streamed(tid, x, sr, params, block_frames)
    t2 = time.perf_counter()
    same_shape = a.shape == b.shape
    diff = float(np.max(np.abs(a - b))) if same_shape and a.size else (0.0 if same_shape else None)
    return {"technology_id": tid, "params": params, "block_frames": block_frames, "shape": [list(a.shape), list(b.shape)],
            "bit_exact": bool(same_shape and np.array_equal(a, b)), "max_abs_diff": diff,
            "offline_s": round(t1 - t0, 3), "stream_s": round(t2 - t1, 3)}

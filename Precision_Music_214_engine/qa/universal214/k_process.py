"""Signal-transforming techniques (candidates).  Every transform returns (y, info) and never
writes to the input array.  Each is registered with its destructive effects and an identity
setting (the parameter value at which y == x exactly).

  K-PR-GAIN    y = g x,  g = 10^(dB/20)                              identity: 0 dB
  K-PR-PEQ     cascade of RBJ biquads (stateful across blocks)        identity: all gains 0 dB
  K-PR-DEQ     dynamic EQ: band envelope -> time-varying peak gain     identity: ratio 1
  K-PR-COMP    feed-forward compressor, soft knee, RMS detector        identity: ratio 1
  K-PR-LIM     look-ahead limiter, true-peak aware (4x oversampled check)  identity: ceiling >= TP
  K-PR-DENOISE STFT Wiener gain with noise PSD from quietest frames    identity: strength 0
  K-PR-HPSS    median-filter harmonic/percussive split (Fitzgerald 2010), exact sum
  K-PR-TSTR    phase-vocoder time stretch with identity phase locking  identity: ratio 1
  K-PR-RESAMP  windowed-sinc rational resampler
  K-PR-PSHIFT  pitch shift = stretch(r) then resample(1/r), r = 2^(s/12) identity: 0 st
  K-PR-RES     resonance suppression: narrow peaks > smoothed spectrum + thr -> notch cuts
  K-PR-ALIGN   fractional-delay alignment (FFT phase ramp)             identity: delay 0
  K-PR-WIDTH   side gain in M/S                                        identity: 1
  K-PR-POL     polarity inversion                                      identity: off
  K-PR-DITHER  TPDF dither + quantisation (k_loud.quantize)
"""
from __future__ import annotations

import math
from fractions import Fraction
import numpy as np

from universal214 import k_spectral as ks
from universal214 import k_loud as kl
from universal214 import k_time as kt

try:
    from universal214 import native as _native
except Exception:
    _native = None


def _chan(x):
    x = np.asarray(x, float)
    if not np.all(np.isfinite(x)):
        raise ValueError("input contains NaN or Inf; transforms refuse non-finite audio")
    return (x[:, None], True) if x.ndim == 1 else (x, False)


def _ret(y, mono):
    return y[:, 0] if mono else y


def gain(x, sr, db=0.0):
    return np.asarray(x, float) * 10 ** (db / 20), {"gain_db": db}


def peq(x, sr, bands=(), state=None):
    """bands: [(kind, f0, q, gain_db)]."""
    X, mono = _chan(x)
    if not bands:
        return _ret(X.copy(), mono), {"bands": 0, "state": state}
    sos = [ks.biquad(k, f, sr, q, g) for k, f, q, g in bands]
    Y = np.empty_like(X)
    new_state = []
    for c in range(X.shape[1]):
        zi = state[c] if state else None
        if _native is not None and _native.available():
            Y[:, c], z = _native.sos(sos, X[:, c], zi)
        else:
            Y[:, c], z = ks.sosfilt(sos, X[:, c], zi)
        new_state.append(z)
    return _ret(Y, mono), {"bands": len(sos), "state": new_state}


def _env(det, sr, att_ms, rel_ms):
    if _native is not None and _native.available():
        return _native.envelope(det, sr, att_ms, rel_ms)
    return kl.envelope(det, sr, att_ms, rel_ms)


def compressor(x, sr, threshold_db=-20.0, ratio=2.0, knee_db=6.0, attack_ms=10.0, release_ms=120.0, makeup_db=0.0):
    X, mono = _chan(x)
    if ratio == 1.0 and makeup_db == 0.0:
        return _ret(X.copy(), mono), {"identity": True}
    det = np.sqrt(np.mean(X ** 2, 1))
    env = _env(det, sr, attack_ms, release_ms)
    lev = 20 * np.log10(env + 1e-12)
    over = lev - threshold_db
    gr = np.where(over <= -knee_db / 2, 0.0,
                  np.where(over >= knee_db / 2, over * (1 - 1 / ratio),
                           (1 - 1 / ratio) * (over + knee_db / 2) ** 2 / (2 * knee_db)))
    g = 10 ** ((makeup_db - gr) / 20)
    return _ret(X * g[:, None], mono), {"max_gain_reduction_db": float(gr.max()), "identity": False}


def limiter(x, sr, ceiling_dbtp=-1.0, lookahead_ms=5.0, release_ms=80.0, max_iter=4):
    X, mono = _chan(x)
    ceil = 10 ** (ceiling_dbtp / 20)
    tp, L = kl.true_peak(X, sr)
    if tp <= ceil:
        return _ret(X.copy(), mono), {"identity": True, "true_peak_in": tp}
    Y = X.copy()
    la = max(1, int(lookahead_ms * sr / 1000))
    for it in range(max_iter):
        ov = np.max(np.abs(np.stack([np.abs(kl.oversample(Y[:, c], L)).reshape(-1, L).max(1) if L > 1 else np.abs(Y[:, c])
                                     for c in range(Y.shape[1])], 1)), 1)
        ov = np.maximum(ov, np.max(np.abs(Y), 1))
        need = np.minimum(1.0, ceil * 0.999 / np.maximum(ov, 1e-12))
        # minimum over the look-ahead window (forward), then release smoothing
        pad = np.r_[need, np.ones(la)]
        win = np.lib.stride_tricks.sliding_window_view(pad, la + 1).min(1)[: len(need)]
        r = math.exp(-1.0 / (sr * release_ms / 1000))
        if _native is not None and _native.available():
            g = _native.release_smooth(win, r)
        else:
            g = np.empty_like(win); v = 1.0
            for i, w in enumerate(win.tolist()):
                v = w if w < v else r * v + (1 - r) * w
                g[i] = v
        Y = Y * g[:, None]
        tp2, _ = kl.true_peak(Y, sr)
        if tp2 <= ceil:
            break
    return _ret(Y, mono), {"identity": False, "true_peak_in": tp, "true_peak_out": float(kl.true_peak(Y, sr)[0]),
                           "iterations": it + 1, "oversampling": L}


def hpss(x, sr, n_fft=2048, kh=17, kp=17):
    def medfilt(a, k, axis):
        pad = [(0, 0), (0, 0)]; pad[axis] = (k // 2, k // 2)
        ap = np.pad(a, pad, mode="edge")
        v = np.lib.stride_tricks.sliding_window_view(ap, k, axis=axis)
        return np.median(v, axis=-1)
    S = ks.stft(x, n_fft, n_fft // 4)
    M = np.abs(S)
    H = medfilt(M, kh, 0); P = medfilt(M, kp, 1)
    mh = H ** 2 / (H ** 2 + P ** 2 + 1e-20)
    h = ks.istft(S * mh, n_fft, n_fft // 4, length=len(x))
    p = np.asarray(x, float) - h  # exact decomposition: h + p == x
    return h, p


def noise_psd(P, q=10, width=65):
    """Stationary-noise PSD from a power spectrogram P[frames, bins]: minimum statistics over time
    (q-th percentile, bias-corrected for an exponential variable) limited by a cross-frequency percentile
    so that sustained narrowband partials are not taken for noise."""
    corr = -np.log(1 - q / 100.0)
    qt = np.percentile(P, q, axis=0) / corr
    if P.shape[1] > width:
        qp = np.pad(qt, (width // 2, width // 2), mode="edge")
        qf = np.percentile(np.lib.stride_tricks.sliding_window_view(qp, width), 20, axis=1)
        qt = np.minimum(qt, qf)
    return qt


def denoise(x, sr, strength=1.0, n_fft=2048, floor_db=-25.0):
    X, mono = _chan(x)
    if strength <= 0:
        return _ret(X.copy(), mono), {"identity": True}
    Y = np.empty_like(X); est = []
    for c in range(X.shape[1]):
        S = ks.stft(X[:, c], n_fft, n_fft // 4)
        P = np.abs(S) ** 2
        noise = noise_psd(P)
        gmin = 10 ** (floor_db / 20)
        # decision-directed a-priori SNR (Ephraim & Malah 1984) with Wiener gain
        g = np.empty_like(P); prev = np.zeros(P.shape[1])
        nz = noise + 1e-20
        for i in range(len(P)):
            gamma = P[i] / nz
            xi = 0.98 * prev / nz + 0.02 * np.maximum(gamma - 1.0, 0.0)
            xi = np.maximum(xi / max(strength, 1e-9), 10 ** (-25 / 10)) if strength != 1.0 else np.maximum(xi, 10 ** (-25 / 10))
            gi = np.maximum(xi / (1.0 + xi), gmin)
            g[i] = gi
            prev = (gi ** 2) * P[i]
        Y[:, c] = ks.istft(S * g, n_fft, n_fft // 4, length=len(X))
        est.append(float(10 * np.log10(noise.sum() + 1e-30)))
    return _ret(Y, mono), {"identity": False, "noise_psd_db": est}


def time_stretch(x, sr, rate, n_fft=2048, hop=None):
    """rate > 1 lengthens (output duration = input * rate)."""
    x = np.asarray(x, float)
    if rate == 1.0:
        return x.copy(), {"identity": True}
    ha = hop or n_fft // 4
    hs = int(round(ha * rate))
    S = ks.stft(x, n_fft, ha)
    n_fr = len(S)
    omega = 2 * np.pi * np.arange(S.shape[1]) * ha / n_fft
    phase = np.angle(S[0]).copy()
    out = np.zeros_like(S)
    mag = np.abs(S)
    for i in range(n_fr):
        if i > 0:
            dphi = np.angle(S[i]) - np.angle(S[i - 1]) - omega
            dphi = dphi - 2 * np.pi * np.round(dphi / (2 * np.pi))
            inst = (omega + dphi) / ha
            # identity phase locking: bins follow their nearest peak's phase advance
            m = mag[i]
            pk = np.r_[False, (m[1:-1] > m[:-2]) & (m[1:-1] >= m[2:]), False]
            idx = np.flatnonzero(pk)
            adv = inst * hs
            if len(idx):
                near = idx[np.clip(np.searchsorted((idx[1:] + idx[:-1]) / 2, np.arange(len(m))), 0, len(idx) - 1)]
                ph_new = phase[near] + adv[near] + (np.angle(S[i]) - np.angle(S[i][near]))
                phase = ph_new
            else:
                phase = phase + adv
        out[i] = mag[i] * np.exp(1j * phase)
    w = ks.hann(n_fft)
    frames = np.fft.irfft(out, n=n_fft, axis=1) * w[None, :]
    n = n_fft + hs * (n_fr - 1)
    y = np.zeros(n); ws = np.zeros(n)
    for i, f in enumerate(frames):
        y[i * hs:i * hs + n_fft] += f; ws[i * hs:i * hs + n_fft] += w * w
    nz = ws > 1e-8
    y[nz] /= ws[nz]
    y = y[n_fft // 2:]
    target = int(round(len(x) * rate))
    y = y[:target] if len(y) >= target else np.pad(y, (0, target - len(y)))
    return y, {"identity": False, "rate": rate, "synthesis_hop": hs, "analysis_hop": ha}


def resample(x, sr_in, sr_out):
    """Band-limited resampling by the exact rate ratio sr_out/sr_in (windowed sinc, 32 taps/side)."""
    if sr_in == sr_out:
        return np.asarray(x, float).copy()
    return _resample_ratio(x, sr_out / sr_in)


def pitch_shift(x, sr, semitones, preserve_formants=False, **kw):
    """Stretch by r = 2^(s/12), then resample by 1/r. With preserve_formants the spectral envelope of
    the input is put back on the shifted signal (envelope_transfer), so vowel formants stay where they
    were while the harmonics move."""
    if semitones == 0:
        return np.asarray(x, float).copy(), {"identity": True}
    r = 2 ** (semitones / 12)
    st, _ = time_stretch(x, sr, r)
    # resample so duration returns to original and pitch scales by r
    y = _resample_ratio(st, 1 / r)
    n = len(x)
    y = y[:n] if len(y) >= n else np.pad(y, (0, n - len(y)))
    if not preserve_formants:
        return y, {"identity": False, "ratio": r, "formant_preserved": False}
    y, info = envelope_transfer(x, y, sr, r, **kw)
    return y, {"identity": False, "ratio": r, "formant_preserved": True, **info}


def true_envelope(logmag, n_cep, iters=100, tol_db=1.0, floor_db=80.0):
    """Cepstral 'true envelope' (Roebel & Rodet 2005): A_0 = log|X| (floored floor_db below each
    frame's maximum), V_i = cepstral smoothing (order n_cep) of A_i, A_{i+1} = max(A_i, V_i); stops when
    no bin of A_0 is more than tol_db above V_i, so the envelope rests on the harmonic peaks."""
    N = 2 * (logmag.shape[-1] - 1)
    fl = floor_db / 20 * np.log(10)
    A0 = np.maximum(logmag, logmag.max(-1, keepdims=True) - fl)
    A = A0.copy()
    tol = tol_db / 20 * np.log(10)
    env = None
    for _ in range(iters):
        c = np.fft.irfft(A, n=N, axis=-1)
        c[..., n_cep + 1: N - n_cep] = 0.0
        env = np.fft.rfft(c, axis=-1).real
        if np.max(A0 - env) <= tol:
            break
        A = np.maximum(A, env)
    return env


def envelope_transfer(x, y, sr, ratio, n_fft=2048, hop=256, max_gain_db=30.0, f0_hint=None, cep_factor=0.5, separate_orders=True):
    """Replace the spectral envelope of y (pitch-shifted by `ratio`) with that of x, frame by frame:
    Y'(k) = Y(k) * E_x(k) / E_y(k), E = true envelope with cepstral order n_c = 0.5 sr / f0_hi, where
    f0_hi is the higher of the two fundamentals (YIN median of x, or 220 Hz when unvoiced) so the
    envelope never resolves individual harmonics. Gains are limited to +-max_gain_db."""
    from universal214 import k_pitch as kp
    x = np.asarray(x, float); y = np.asarray(y, float)
    f0 = f0_hint
    if f0 is None:
        tr = kp.yin(x[: sr * 10], sr)
        f0 = float(np.median(tr["f0"][tr["voiced"]])) if np.any(tr["voiced"]) else 220.0
    order = lambda f: int(max(8, min(n_fft // 4, cep_factor * sr / f)))
    n_cep_x, n_cep_y = order(f0), order(f0 * ratio)
    n_cep = min(n_cep_x, n_cep_y)
    X = ks.stft(x, n_fft, hop); Y = ks.stft(y, n_fft, hop)
    T = min(len(X), len(Y)); X, Y = X[:T], Y[:T]
    lx = np.log(np.abs(X) + 1e-9); ly = np.log(np.abs(Y) + 1e-9)

    def fill_below_f0(L, f):
        # nothing lies below the first harmonic: hold the first harmonic's level down to DC so the
        # envelope does not roll off into the empty region and bias the fundamental's gain
        k0 = int(round(f * n_fft / sr))
        if k0 < 2:
            return L
        lo, hi = max(1, int(0.7 * k0)), min(L.shape[1], int(1.3 * k0) + 1)
        L = L.copy()
        L[:, :k0] = L[:, lo:hi].max(1, keepdims=True)
        return L
    ex = true_envelope(fill_below_f0(lx, f0), n_cep_x if separate_orders else n_cep)
    ey = true_envelope(fill_below_f0(ly, f0 * ratio), n_cep_y if separate_orders else n_cep)
    lim = max_gain_db / 20 * np.log(10)
    g = np.exp(np.clip(ex - ey, -lim, lim))
    out = ks.istft(Y * g, n_fft, hop, length=len(y))
    return out[: len(y)], {"cepstral_order": [n_cep_x, n_cep_y] if separate_orders else n_cep, "f0_used_hz": round(f0, 2), "max_gain_db": max_gain_db}


def _resample_ratio(x, ratio, taps_per_side=32, beta=8.6):
    n_out = int(math.floor(len(x) * ratio))
    cutoff = min(1.0, ratio) * 0.95
    t = np.arange(n_out) / ratio
    base = np.floor(t).astype(int); frac = t - base
    xp = np.pad(np.asarray(x, float), (taps_per_side + 1, taps_per_side + 2))
    win = np.kaiser(2 * taps_per_side + 1, beta)
    y = np.zeros(n_out)
    for k in range(-taps_per_side + 1, taps_per_side + 1):
        d = k - frac
        y += cutoff * np.sinc(cutoff * d) * win[k + taps_per_side] * xp[base + k + taps_per_side + 1]
    return y


def resonance_suppress(x, sr, thresh_db=9.0, max_cuts=4, n_fft=8192, persistence=0.9, exclude_f0=None, max_cut_db=6.0):
    """Cut narrow peaks that stand thresh_db above the local spectral median in at least `persistence` of the frames
    (a fixed resonance, not a moving musical partial). Harmonics of exclude_f0 (within 3%) are musical content and kept."""
    X, mono = _chan(x)
    m = np.mean(X, 1)
    S = np.abs(ks.stft(m, n_fft, n_fft // 2)) ** 2
    L = 10 * np.log10(np.mean(S, 0) + 1e-20)
    f = np.fft.rfftfreq(n_fft, 1 / sr)
    k = 31
    kern = np.ones(k) / k
    smooth = np.convolve(np.pad(L, (k // 2, k // 2), mode="edge"), kern, "valid")
    ex = L - smooth
    Lt = 10 * np.log10(S + 1e-20)
    sm_t = np.apply_along_axis(lambda r: np.convolve(np.pad(r, (k // 2, k // 2), mode="edge"), kern, "valid"), 1, Lt)
    pers = np.mean((Lt - sm_t) > thresh_db / 2, 0)
    def harmonic(fr):
        if not exclude_f0:
            return False
        h = max(1, round(fr / exclude_f0))
        return abs(fr - h * exclude_f0) <= 0.03 * h * exclude_f0
    cand = [i for i in range(2, len(L) - 2) if ex[i] > thresh_db and ex[i] == ex[i - 2:i + 3].max() and 40 < f[i] < sr * 0.45
            and pers[i] >= persistence and not harmonic(f[i])]
    cand = sorted(cand, key=lambda i: -ex[i])[:max_cuts]
    if not cand:
        return _ret(X.copy(), mono), {"identity": True, "cuts": []}
    bands = [("peak", float(f[i]), 8.0, -float(min(ex[i] - thresh_db / 2, max_cut_db))) for i in cand]
    y, info = peq(X, sr, bands)
    return _ret(y, mono), {"identity": False, "cuts": bands, "persistence": [float(pers[i]) for i in cand]}


def align(x, sr, delay_samples):
    X, mono = _chan(x)
    if delay_samples == 0:
        return _ret(X.copy(), mono), {"identity": True}
    Y = np.stack([kt.frac_delay_fft(X[:, c], delay_samples) for c in range(X.shape[1])], 1)
    return _ret(Y, mono), {"identity": False, "delay_samples": delay_samples}


def width(x, sr, side_gain=1.0):
    X = np.asarray(x, float)
    if X.ndim != 2 or X.shape[1] != 2:
        raise ValueError("width requires stereo")
    if side_gain == 1.0:
        return X.copy(), {"identity": True}
    m = (X[:, 0] + X[:, 1]) / 2; s = (X[:, 0] - X[:, 1]) / 2 * side_gain
    return np.stack([m + s, m - s], 1), {"identity": False, "side_gain": side_gain}


def polarity_flip(x, sr, channels=()):
    X, mono = _chan(x)
    Y = X.copy()
    for c in channels:
        Y[:, c] = -Y[:, c]
    return _ret(Y, mono), {"identity": not channels, "channels": list(channels)}


def dither(x, sr, bits=16, seed=0):
    return kl.quantize(x, bits, "tpdf", seed), {"bits": bits, "seed": seed}


def gain_automation(x, sr, points=()):
    """Time-varying gain: piecewise-linear dB envelope through (time_s, dB) points, held flat outside.
    Identity: no points (or all 0 dB) returns an exact copy."""
    X, mono = _chan(x)
    if not points or all(abs(p[1]) == 0 for p in points):
        return _ret(X.copy(), mono), {"identity": True}
    pts = sorted(points)
    t = np.arange(len(X)) / sr
    g_db = np.interp(t, [p[0] for p in pts], [p[1] for p in pts])
    return _ret(X * (10 ** (g_db / 20))[:, None], mono), {"identity": False, "points": pts}


def _guard(fn):
    import functools

    @functools.wraps(fn)
    def g(x, *a, **k):
        if not np.all(np.isfinite(np.asarray(x, float))):
            raise ValueError("input contains NaN or Inf; transforms refuse non-finite audio")
        return fn(x, *a, **k)
    g.__wrapped__ = fn
    return g


for _n in ("gain", "time_stretch", "pitch_shift", "resample", "align", "width", "polarity_flip", "dither",
           "gain_automation", "limiter", "compressor", "denoise", "resonance_suppress", "hpss", "peq"):
    globals()[_n] = _guard(globals()[_n])

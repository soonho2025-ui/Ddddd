"""Loudness and dynamics kernel.

  K-LD-PEAK   sample peak  max|x|  (dBFS = 20 log10)
  K-LD-TP     true peak, ITU-R BS.1770-4 Annex 2 method (>=4x oversampling, windowed-sinc
              polyphase interpolator here: 4x below 96 kHz, 2x below 192 kHz, 1x above) dBTP
  K-LD-RMS    sqrt(mean(x^2))
  K-LD-KW     K-weighting: stage-1 shelf (f0=1681.97 Hz, G=+3.9998 dB, Q=0.70718) and
              stage-2 RLB high-pass (f0=38.135 Hz, Q=0.50033), bilinear at the real rate
  K-LD-LUFS   L_K = -0.691 + 10 log10( sum_i G_i z_i ), 400 ms blocks, 75 % overlap,
              absolute gate -70 LUFS, relative gate -10 LU   (BS.1770-4)
  K-LD-MS     momentary (400 ms) / short-term (3 s) loudness
  K-LD-LRA    EBU Tech 3342: P95 - P10 of short-term loudness gated at -70 LUFS / -20 LU
  K-LD-CREST  crest factor = peak / RMS  (dB)
  K-LD-ENV    attack/release envelope follower
  K-LD-CLIP   runs of >=3 consecutive samples at |x| >= 0.999 FS
  K-LD-THD    THD and THD+N of a stationary sine (Blackman-Harris, harmonic bins)
  K-LD-DITHER TPDF dither (±1 LSB) and mid-tread quantisation to b bits
"""
from __future__ import annotations

import math
import numpy as np

from universal214 import k_spectral as ks

try:
    from universal214 import native as _native
except Exception:  # native accelerator optional
    _native = None

EPS = 1e-30


def db(x):
    return 20 * math.log10(max(float(x), 1e-300))


def peak(x):
    return float(np.max(np.abs(x))) if np.size(x) else 0.0


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if np.size(x) else 0.0


def crest_db(x):
    r = rms(x)
    return db(peak(x)) - db(r) if r > 0 else float("nan")


# ------------------------------------------------------------------ true peak

def oversample(x, L):
    if L == 1:
        return np.asarray(x, float)
    taps = 32 * L + 1  # odd length: oversampled grid contains the original sample instants
    t = (np.arange(taps) - (taps - 1) / 2) / L
    h = np.sinc(t) * np.kaiser(taps, 8.0)
    up = np.zeros(len(x) * L)
    up[::L] = x
    y = np.convolve(up, h)
    d = (taps - 1) // 2
    return y[d: d + len(up)]


def true_peak(x, sr):
    x = np.atleast_2d(np.asarray(x, float).T).T if np.ndim(x) == 1 else np.asarray(x, float)
    L = 4 if sr < 96000 else (2 if sr < 192000 else 1)
    tp = 0.0
    for c in range(x.shape[1]):
        tp = max(tp, float(np.max(np.abs(oversample(x[:, c], L)))), float(np.max(np.abs(x[:, c]))))
    return tp, L


def _sinc_eval(x, t, half=256, beta=12.0):
    """Band-limited reconstruction of x at fractional sample positions t (Kaiser-windowed sinc,
    2*half+1 taps around each point, window evaluated analytically)."""
    t = np.atleast_1d(np.asarray(t, float))
    n0 = np.floor(t).astype(int)
    k = np.arange(-half, half + 1)
    idx = n0[:, None] + k[None, :]
    d = t[:, None] - idx
    r = np.clip(d / (half + 1), -1.0, 1.0)
    win = np.i0(beta * np.sqrt(1.0 - r * r)) / np.i0(beta)
    xs = np.where((idx >= 0) & (idx < len(x)), np.asarray(x, float)[np.clip(idx, 0, len(x) - 1)], 0.0)
    return np.sum(xs * np.sinc(d) * win, 1)


def true_peak_precise(x, sr, refine=64, top=32):
    """Inter-sample peak located beyond the 4x grid: the BS.1770 4x oversampled signal gives the
    candidate regions (the `top` largest local maxima per channel), then the band-limited signal is
    evaluated on a 1/refine-sample grid within +-1 sample of each, followed by a parabolic
    refinement. Returns (peak, info). The 4x value can under-read by up to ~0.7 dB for content near
    Nyquist; this one is limited by the 513-tap reconstruction instead."""
    x = np.atleast_2d(np.asarray(x, float).T).T if np.ndim(x) == 1 else np.asarray(x, float)
    tp4, L = true_peak(x, sr)
    L = max(L, 4)
    best = 0.0
    for c in range(x.shape[1]):
        xc = x[:, c]
        if not len(xc):
            continue
        y = np.abs(oversample(xc, L))
        loc = np.flatnonzero((y[1:-1] >= y[:-2]) & (y[1:-1] >= y[2:])) + 1 if len(y) > 2 else np.array([int(np.argmax(y))])
        if not len(loc):
            loc = np.array([int(np.argmax(y))])
        loc = loc[np.argsort(y[loc])[::-1][:top]]
        for i in loc:
            t0 = i / L
            grid = t0 + np.arange(-refine, refine + 1) / refine
            v = np.abs(_sinc_eval(xc, grid))
            j = int(np.argmax(v))
            pk = float(v[j])
            if 0 < j < len(v) - 1:
                a_, b_, c_ = v[j - 1], v[j], v[j + 1]
                den = a_ - 2 * b_ + c_
                if abs(den) > 1e-15:
                    off = 0.5 * (a_ - c_) / den
                    pk = max(pk, float(np.abs(_sinc_eval(xc, [grid[j] + off / refine]))[0]))
            best = max(best, pk, float(np.max(np.abs(xc))))
    return best, {"bs1770_4x": tp4, "oversampling": L, "refine": refine, "difference_db": float(db(best) - db(tp4)) if tp4 > 0 else 0.0}


# ------------------------------------------------------------------ K-weighting

def kweight_coeffs(sr):
    """Exact parametric re-derivation of BS.1770 K-weighting for any sample rate."""
    f0, G, Q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    K = math.tan(math.pi * f0 / sr)
    Vh = 10 ** (G / 20)
    Vb = Vh ** 0.4996667741545416
    a0 = 1 + K / Q + K * K
    b1 = np.array([(Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0])
    a1 = np.array([1.0, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0])
    f0, Q = 38.13547087602444, 0.5003270373238773
    K = math.tan(math.pi * f0 / sr)
    d = 1 + K / Q + K * K
    b2 = np.array([1.0, -2.0, 1.0])
    a2 = np.array([1.0, 2 * (K * K - 1) / d, (1 - K / Q + K * K) / d])
    return [(b1, a1), (b2, a2)]


def kweight(x, sr, zi=None):
    sos = kweight_coeffs(sr)
    if _native is not None and _native.available():
        return _native.sos(sos, x, zi)
    return ks.sosfilt(sos, x, zi)


CHANNEL_WEIGHTS = {1: [1.0], 2: [1.0, 1.0], 3: [1.0, 1.0, 1.0], 4: [1.0, 1.0, 1.41, 1.41],
                   5: [1.0, 1.0, 1.0, 1.41, 1.41], 6: [1.0, 1.0, 1.0, 0.0, 1.41, 1.41],
                   # ITU-R BS.1770-4 Table 3: G = 1.41 for |elevation| < 30 deg and 60 <= |azimuth| <= 120 deg,
                   # 1.0 otherwise, LFE excluded. 7.1 (BS.2051 System I): SL/SR at +-90 -> 1.41, BL/BR at +-135..150 -> 1.0.
                   # 7.1.4 (System J): heights at elevation 30..45 deg -> 1.0.
                   8: [1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.41, 1.41],
                   12: [1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.41, 1.41, 1.0, 1.0, 1.0, 1.0]}
_NAMED_G = {"LFE": 0.0, "SL": 1.41, "SR": 1.41}


def channel_weights_named(names):
    """BS.1770-4 weights from speaker names (k_spatial.layout). In a 5.1 file the BL/BR bits carry the
    +-110 deg surrounds (1.41); when side channels are also present BL/BR are rear (1.0)."""
    has_side = "SL" in names or "SR" in names
    return [1.41 if (n in ("BL", "BR") and not has_side) else _NAMED_G.get(n, 1.0) for n in names]


LAYOUT_OVERRIDE = None   # weights for the file being processed, set by the engine from its channel mask


def channel_weights(n):
    if LAYOUT_OVERRIDE is not None and len(LAYOUT_OVERRIDE) == n:
        return list(LAYOUT_OVERRIDE)
    return CHANNEL_WEIGHTS.get(n, [1.0] * n)


def _block_ms(y, sr, block_s, hop_s):
    nb, nh = int(round(block_s * sr)), int(round(hop_s * sr))
    if len(y) < nb:
        return np.zeros(0)
    c = np.r_[0.0, np.cumsum(y * y)]
    starts = np.arange(0, len(y) - nb + 1, nh)
    return (c[starts + nb] - c[starts]) / nb


def loudness_blocks(x, sr, block_s=0.4, hop_s=0.1):
    x = np.asarray(x, float)
    if x.ndim == 1:
        x = x[:, None]
    w = channel_weights(x.shape[1])
    tot = None
    for c in range(x.shape[1]):
        if w[c] == 0:
            continue
        y, _ = kweight(x[:, c], sr)
        z = _block_ms(y, sr, block_s, hop_s) * w[c]
        tot = z if tot is None else tot + z
    return np.zeros(0) if tot is None else tot


def lufs_from_power(z):
    return -0.691 + 10 * np.log10(np.maximum(z, EPS))


def integrated_from_blocks(z):
    if len(z) == 0:
        return float("-inf"), {"blocks": 0}
    l = lufs_from_power(z)
    g1 = z[l > -70]
    if len(g1) == 0:
        return float("-inf"), {"blocks": len(z), "abs_gated": 0}
    rel = lufs_from_power(np.mean(g1)) - 10
    g2 = z[(l > -70) & (l > rel)]
    return float(lufs_from_power(np.mean(g2))), {"blocks": int(len(z)), "abs_gated": int(len(g1)),
                                                  "rel_gate_lufs": float(rel), "rel_gated": int(len(g2))}


def integrated_lufs(x, sr):
    return integrated_from_blocks(loudness_blocks(x, sr))


def momentary(x, sr):
    return lufs_from_power(loudness_blocks(x, sr, 0.4, 0.1))


def short_term(x, sr, hop_s=0.1):
    return lufs_from_power(loudness_blocks(x, sr, 3.0, hop_s))


def lra_from_short_term(st):
    st = np.asarray(st)
    g1 = st[st > -70]
    if len(g1) < 2:
        return float("nan"), {"short_term_blocks": int(len(st))}
    rel = 10 * np.log10(np.mean(10 ** (g1 / 10))) - 20
    g2 = np.sort(g1[g1 > rel])
    if len(g2) < 2:
        return float("nan"), {"short_term_blocks": int(len(st))}
    lo = g2[int(round((len(g2) - 1) * 0.10))]
    hi = g2[int(round((len(g2) - 1) * 0.95))]
    return float(hi - lo), {"p10": float(lo), "p95": float(hi), "blocks": int(len(g2)), "rel_gate": float(rel)}


def lra(x, sr):
    return lra_from_short_term(short_term(x, sr))


# ------------------------------------------------------------------ envelope / clipping

def envelope(x, sr, attack_ms=5.0, release_ms=50.0):
    a = math.exp(-1.0 / (sr * attack_ms / 1000)); r = math.exp(-1.0 / (sr * release_ms / 1000))
    e = np.empty(len(x)); v = 0.0
    for i, s in enumerate(np.abs(np.asarray(x, float)).tolist()):
        v = a * v + (1 - a) * s if s > v else r * v + (1 - r) * s
        e[i] = v
    return e


def clipping_runs(x, thresh=0.999, min_run=3):
    m = np.abs(np.asarray(x, float).ravel()) >= thresh
    runs, start = [], None
    for i, v in enumerate(np.r_[m, False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= min_run:
                runs.append((start, i - start))
            start = None
    return runs


# ------------------------------------------------------------------ THD

def thd(x, sr, f0=None, n_harm=8):
    x = np.asarray(x, float)
    n = len(x)
    w = ks.blackman_harris(n)
    X = np.abs(np.fft.rfft(x * w)) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    if f0 is None:
        f0 = f[np.argmax(X[1:]) + 1]
    bw = 4 * sr / n
    def band(fc):
        m = (f > fc - bw) & (f < fc + bw)
        return X[m].sum()
    p1 = band(f0)
    ph = sum(band(f0 * k) for k in range(2, n_harm + 1) if f0 * k < sr / 2 - bw)
    m1 = (f > f0 - bw) & (f < f0 + bw)
    dc = f < 20
    pn = X[~m1 & ~dc].sum()
    return {"f0_hz": float(f0), "thd": float(math.sqrt(ph / max(p1, EPS))),
            "thd_db": 10 * math.log10(max(ph, EPS) / max(p1, EPS)),
            "thd_n_db": 10 * math.log10(max(pn, EPS) / max(p1, EPS))}


# ------------------------------------------------------------------ dither / quantisation

def quantize(x, bits, dither="tpdf", seed=0):
    q = 2.0 ** (1 - bits)
    rng = np.random.default_rng(seed)
    x = np.asarray(x, float)
    d = (rng.random(x.shape) - rng.random(x.shape)) * q if dither == "tpdf" else 0.0
    y = np.round((x + d) / q) * q
    lim = 1.0 - q
    return np.clip(y, -1.0, lim)

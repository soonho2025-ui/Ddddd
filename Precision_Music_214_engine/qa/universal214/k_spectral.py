"""Common spectral kernel (numpy only).  Every routine works at the real sample
rate it is given; window/hop are chosen from the analysis purpose.

Formula IDs (registered in registry.py):
  K-SP-FFT   X[k] = sum_n x[n] e^{-j2pi kn/N}
  K-SP-STFT  X[m,k] = sum_n x[n+mH] w[n] e^{-j2pi kn/N};  WOLA inverse
  K-SP-MRES  multi-resolution STFT (N in {256..8192})
  K-SP-DWT   orthogonal wavelet analysis/synthesis (Haar, Daubechies-4)
  K-SP-CQT   X^cq[k] = (1/N_k) sum_n x[n] w_k[n] e^{-j2pi Q n / N_k},  f_k = fmin 2^{k/B}
  K-SP-FB    mel / octave / Bark filter banks
  K-SP-FEAT  centroid, flatness (geo/arith mean), flux (half-wave L2), rolloff, bandwidth
  K-SP-HARM  harmonic-to-noise via harmonic comb energy ratio
  K-SP-BIQ   RBJ biquads; H(e^{jw}); phase; group delay tau = -d phi/d w
  K-SP-MASK  Schroeder spreading function, masking threshold, SMR
"""
from __future__ import annotations

import math
import numpy as np

EPS = 1e-20


# ------------------------------------------------------------------ windows / FFT

def hann(n: int, periodic: bool = True) -> np.ndarray:
    if n <= 1:
        return np.ones(max(n, 0))
    m = n if periodic else n - 1
    return 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / m)


def blackman_harris(n: int) -> np.ndarray:
    a = (0.35875, 0.48829, 0.14128, 0.01168)
    k = 2 * np.pi * np.arange(n) / n
    return a[0] - a[1] * np.cos(k) + a[2] * np.cos(2 * k) - a[3] * np.cos(3 * k)


def fft(x, n=None):
    return np.fft.rfft(np.asarray(x, float), n=n)


def ifft(X, n):
    return np.fft.irfft(X, n=n)


def choose_resolution(sr: int, purpose: str):
    """Window/hop from purpose and real sample rate (≈ milliseconds, rounded to pow2)."""
    ms = {"transient": 11.6, "onset": 23.2, "pitch": 46.4, "harmony": 92.9, "bass": 185.8, "general": 46.4}[purpose]
    n = 1 << max(6, int(round(math.log2(sr * ms / 1000.0))))
    hop = n // 4
    return n, hop


# ------------------------------------------------------------------ STFT

def stft(x, n_fft=2048, hop=512, window=None, center=True):
    x = np.asarray(x, float)
    w = hann(n_fft) if window is None else window
    if center:
        x = np.pad(x, (n_fft // 2, n_fft // 2))
    if len(x) < n_fft:
        x = np.pad(x, (0, n_fft - len(x)))
    n_frames = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n_frames)[:, None]
    return np.fft.rfft(x[idx] * w[None, :], axis=1)


def istft(X, n_fft=2048, hop=512, window=None, length=None, center=True):
    """Weighted overlap-add inverse; exact for any window with nonzero sum of w^2."""
    w = hann(n_fft) if window is None else window
    frames = np.fft.irfft(X, n=n_fft, axis=1) * w[None, :]
    n = n_fft + hop * (len(X) - 1)
    y = np.zeros(n)
    wsum = np.zeros(n)
    for i, f in enumerate(frames):
        y[i * hop: i * hop + n_fft] += f
        wsum[i * hop: i * hop + n_fft] += w * w
    nz = wsum > 1e-10
    y[nz] /= wsum[nz]
    if center:
        y = y[n_fft // 2:]
    if length is not None:
        y = y[:length] if len(y) >= length else np.pad(y, (0, length - len(y)))
    return y


def multires_stft(x, sr, sizes=(256, 1024, 4096)):
    out = {}
    for n in sizes:
        if n <= max(len(x), 1) * 2:
            out[n] = np.abs(stft(x, n, n // 4))
    return out


# ------------------------------------------------------------------ wavelets

_DB4 = np.array([(1 + math.sqrt(3)), (3 + math.sqrt(3)), (3 - math.sqrt(3)), (1 - math.sqrt(3))]) / (4 * math.sqrt(2))
_HAAR = np.array([1.0, 1.0]) / math.sqrt(2)


def _qmf(h):
    g = h[::-1].copy()
    g[1::2] *= -1
    return g


def dwt(x, levels=3, wavelet="db4"):
    """Periodised orthogonal DWT. Returns [cA_L, cD_L, ..., cD_1] and the padded length."""
    h = _DB4 if wavelet == "db4" else _HAAR
    g = _qmf(h)
    x = np.asarray(x, float)
    n0 = len(x)
    pad = (-n0) % (1 << levels)
    a = np.pad(x, (0, pad))
    coeffs = []
    for _ in range(levels):
        n = len(a)
        lo = np.zeros(n // 2)
        hi = np.zeros(n // 2)
        for k in range(len(h)):
            idx = (2 * np.arange(n // 2) + k) % n
            lo += h[k] * a[idx]
            hi += g[k] * a[idx]
        coeffs.append(hi)
        a = lo
    return [a] + coeffs[::-1], n0


def idwt(coeffs, n0, wavelet="db4"):
    h = _DB4 if wavelet == "db4" else _HAAR
    g = _qmf(h)
    a = coeffs[0]
    for d in coeffs[1:]:
        n = 2 * len(a)
        y = np.zeros(n)
        for k in range(len(h)):
            idx = (2 * np.arange(len(a)) + k) % n
            np.add.at(y, idx, h[k] * a + g[k] * d)
        a = y
    return a[:n0]


# ------------------------------------------------------------------ CQT (direct, Brown 1991)

def cqt(x, sr, fmin=32.703195662574764, bins_per_octave=12, n_bins=84, hop=None, max_frames=400):
    x = np.asarray(x, float)
    Q = 1.0 / (2 ** (1.0 / bins_per_octave) - 1)
    freqs = fmin * 2.0 ** (np.arange(n_bins) / bins_per_octave)
    keep = freqs < sr / 2 * 0.95
    freqs = freqs[keep]
    hop = hop or max(1, int(sr * 0.0116 * 2))
    centers = np.arange(0, len(x), hop)
    if len(centers) > max_frames:
        centers = centers[np.linspace(0, len(centers) - 1, max_frames).astype(int)]
    out = np.zeros((len(freqs), len(centers)), complex)
    for k, f in enumerate(freqs):
        nk = int(min(math.ceil(Q * sr / f), len(x) if len(x) > 8 else 8))
        nk = max(nk, 8)
        w = hann(nk, periodic=False)
        ker = w * np.exp(-2j * np.pi * f * (np.arange(nk) - nk // 2) / sr) / w.sum()
        xp = np.pad(x, (nk // 2, nk))
        for j, c in enumerate(centers):
            seg = xp[c: c + nk]
            out[k, j] = np.dot(seg[: len(ker)], ker[: len(seg)])
    return out, freqs, centers / sr


# ------------------------------------------------------------------ filter banks

def hz_to_mel(f):
    return 2595.0 * np.log10(1.0 + np.asarray(f) / 700.0)


def mel_to_hz(m):
    return 700.0 * (10 ** (np.asarray(m) / 2595.0) - 1.0)


def hz_to_bark(f):
    f = np.asarray(f, float)
    return 13 * np.arctan(0.00076 * f) + 3.5 * np.arctan((f / 7500.0) ** 2)


def mel_filterbank(sr, n_fft, n_mels=40, fmin=0.0, fmax=None):
    fmax = fmax or sr / 2
    pts = mel_to_hz(np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), n_mels + 2))
    bins = np.fft.rfftfreq(n_fft, 1 / sr)
    fb = np.zeros((n_mels, len(bins)))
    for i in range(n_mels):
        lo, c, hi = pts[i], pts[i + 1], pts[i + 2]
        up = (bins - lo) / max(c - lo, EPS)
        dn = (hi - bins) / max(hi - c, EPS)
        fb[i] = np.maximum(0, np.minimum(up, dn))
    return fb


def octave_bands(sr, fraction=1, f_ref=1000.0):
    """IEC 61260 base-2 band centre/edge frequencies below Nyquist."""
    out = []
    for i in range(-30 * fraction, 30 * fraction):
        fc = f_ref * 2 ** (i / fraction)
        lo, hi = fc * 2 ** (-1 / (2 * fraction)), fc * 2 ** (1 / (2 * fraction))
        if lo >= 15 and hi < sr / 2:
            out.append((lo, fc, hi))
    return out


def band_energies(x, sr, bands=None):
    bands = bands or octave_bands(sr)
    X = np.abs(np.fft.rfft(np.asarray(x, float))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / sr)
    tot = X.sum() + EPS
    return [{"lo": lo, "fc": fc, "hi": hi, "energy": float(X[(f >= lo) & (f < hi)].sum()),
             "fraction": float(X[(f >= lo) & (f < hi)].sum() / tot)} for lo, fc, hi in bands]


# ------------------------------------------------------------------ spectral descriptors

def spectral_features(mag, sr, n_fft):
    """mag: frames x bins magnitude.  Returns per-frame descriptors."""
    f = np.fft.rfftfreq(n_fft, 1 / sr)
    p = mag ** 2
    s = p.sum(1) + EPS
    centroid = (p * f).sum(1) / s
    bandwidth = np.sqrt((p * (f[None, :] - centroid[:, None]) ** 2).sum(1) / s)
    flat = np.exp(np.mean(np.log(p + EPS), 1)) / (np.mean(p, 1) + EPS)
    c = np.cumsum(p, 1)
    rolloff = f[np.minimum((c < 0.85 * c[:, -1:]).sum(1), len(f) - 1)]
    lm = np.log(mag + 1e-10)
    flux = np.r_[0.0, np.sqrt((np.maximum(np.diff(lm, axis=0), 0) ** 2).sum(1))]
    return {"centroid_hz": centroid, "bandwidth_hz": bandwidth, "flatness": flat, "rolloff_hz": rolloff, "flux": flux}


def spectral_difference(a, b, sr, n_fft=2048):
    """Log-spectral distance (dB RMS) between two equal-rate signals."""
    n = min(len(a), len(b))
    A = np.abs(stft(a[:n], n_fft, n_fft // 4)) + 1e-9
    B = np.abs(stft(b[:n], n_fft, n_fft // 4)) + 1e-9
    d = 20 * np.log10(A / B)
    return float(np.sqrt(np.mean(d ** 2)))


def harmonic_ratio(x, sr, f0, n_harm=10):
    """Fraction of energy within ±1/4 semitone of harmonics of f0."""
    X = np.abs(np.fft.rfft(np.asarray(x, float) * hann(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / sr)
    m = np.zeros_like(f, bool)
    for h in range(1, n_harm + 1):
        fh = f0 * h
        if fh >= sr / 2:
            break
        m |= (f > fh * 2 ** (-1 / 48)) & (f < fh * 2 ** (1 / 48))
    return float(X[m].sum() / (X.sum() + EPS))


# ------------------------------------------------------------------ biquads

def biquad(kind, f0, sr, q=0.7071, gain_db=0.0):
    """RBJ cookbook.  Returns (b, a) normalised with a[0]=1."""
    A = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * f0 / sr
    al = np.sin(w0) / (2 * q)
    c = np.cos(w0)
    if kind == "lowpass":
        b = [(1 - c) / 2, 1 - c, (1 - c) / 2]; a = [1 + al, -2 * c, 1 - al]
    elif kind == "highpass":
        b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]; a = [1 + al, -2 * c, 1 - al]
    elif kind == "bandpass":
        b = [al, 0, -al]; a = [1 + al, -2 * c, 1 - al]
    elif kind == "notch":
        b = [1, -2 * c, 1]; a = [1 + al, -2 * c, 1 - al]
    elif kind == "peak":
        b = [1 + al * A, -2 * c, 1 - al * A]; a = [1 + al / A, -2 * c, 1 - al / A]
    elif kind == "lowshelf":
        sa = 2 * np.sqrt(A) * al
        b = [A * ((A + 1) - (A - 1) * c + sa), 2 * A * ((A - 1) - (A + 1) * c), A * ((A + 1) - (A - 1) * c - sa)]
        a = [(A + 1) + (A - 1) * c + sa, -2 * ((A - 1) + (A + 1) * c), (A + 1) + (A - 1) * c - sa]
    elif kind == "highshelf":
        sa = 2 * np.sqrt(A) * al
        b = [A * ((A + 1) + (A - 1) * c + sa), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - sa)]
        a = [(A + 1) - (A - 1) * c + sa, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - sa]
    else:
        raise ValueError(kind)
    b = np.array(b, float); a = np.array(a, float)
    return b / a[0], a / a[0]


def freq_response(b, a, freqs, sr):
    z = np.exp(-1j * 2 * np.pi * np.asarray(freqs, float) / sr)
    num = sum(bk * z ** k for k, bk in enumerate(b))
    den = sum(ak * z ** k for k, ak in enumerate(a))
    return num / den


def group_delay(b, a, freqs, sr):
    """tau(w) = Re{ (sum k b_k z^-k)/B - (sum k a_k z^-k)/A } in samples (analytic, no differencing)."""
    z = np.exp(-1j * 2 * np.pi * np.asarray(freqs, float) / sr)
    B = sum(bk * z ** k for k, bk in enumerate(b)); Bd = sum(k * bk * z ** k for k, bk in enumerate(b))
    A = sum(ak * z ** k for k, ak in enumerate(a)); Ad = sum(k * ak * z ** k for k, ak in enumerate(a))
    return np.real(Bd / B - Ad / A)


def lfilter(b, a, x, zi=None):
    """Direct-form II transposed IIR; returns (y, zf).  State carries across blocks."""
    b = np.asarray(b, float); a = np.asarray(a, float)
    x = np.asarray(x, float)
    n = max(len(a), len(b))
    b = np.pad(b, (0, n - len(b))); a = np.pad(a, (0, n - len(a)))
    z = np.zeros(n - 1) if zi is None else np.array(zi, float)
    y = np.empty_like(x)
    if n == 3:  # fast path for biquads
        b0, b1, b2 = b; _, a1, a2 = a
        z0, z1 = z
        for i, xi in enumerate(x.tolist()):
            yi = b0 * xi + z0
            z0 = b1 * xi - a1 * yi + z1
            z1 = b2 * xi - a2 * yi
            y[i] = yi
        return y, np.array([z0, z1])
    for i, xi in enumerate(x):
        yi = b[0] * xi + z[0]
        for k in range(1, n - 1):
            z[k - 1] = b[k] * xi - a[k] * yi + z[k]
        z[n - 2] = b[n - 1] * xi - a[n - 1] * yi
        y[i] = yi
    return y, z


def sosfilt(sos, x, zi=None):
    zs = [] if zi is None else list(zi)
    y = np.asarray(x, float)
    out_z = []
    for i, (b, a) in enumerate(sos):
        y, z = lfilter(b, a, y, zs[i] if i < len(zs) else None)
        out_z.append(z)
    return y, out_z


# ------------------------------------------------------------------ masking (Schroeder)

def spreading_db(dz):
    dz = np.asarray(dz, float)
    return 15.81 + 7.5 * (dz + 0.474) - 17.5 * np.sqrt(1 + (dz + 0.474) ** 2)


def masking_threshold(x, sr, n_fft=2048, offset_db=14.5):
    """Per-Bark-band masking threshold (dB) from a signal's average spectrum."""
    X = np.mean(np.abs(stft(x, n_fft, n_fft // 2)) ** 2, axis=0)
    f = np.fft.rfftfreq(n_fft, 1 / sr)
    z = hz_to_bark(f)
    nb = int(np.ceil(z.max())) + 1
    band = np.array([X[(z >= i) & (z < i + 1)].sum() for i in range(nb)]) + EPS
    bdb = 10 * np.log10(band)
    thr = np.full(nb, -np.inf)
    for i in range(nb):
        thr = np.maximum(thr, bdb[i] + spreading_db(np.arange(nb) - i) - offset_db)
    return bdb, thr


def ath_db_spl(f):
    """Absolute threshold of hearing in quiet (Terhardt 1979), dB SPL."""
    f = np.maximum(np.asarray(f, float), 20.0) / 1000.0
    return 3.64 * f ** -0.8 - 6.5 * np.exp(-0.6 * (f - 3.3) ** 2) + 1e-3 * f ** 4


def masking_frames(x, sr, n_fft=2048, hop=None, spl_at_full_scale=96.0):
    """Time-varying, tonality-dependent masking threshold (Johnston 1988 model).

    Per STFT frame and Bark band: band energy B_i; spread energy C = S * B with the Schroeder
    spreading function applied as a POWER SUM (not a max); tonality alpha = min(SFM_dB / -60, 1)
    from the frame's spectral flatness; offset O_i = alpha (14.5 + i) + (1 - alpha) 5.5 dB;
    threshold T_i = max(C_i - O_i, ATH_i) with ATH from Terhardt's formula. Levels are mapped to dB SPL
    by the assumption that a full-scale sine is `spl_at_full_scale` dB SPL (no playback calibration
    is known; the assumption is returned). Returns (band_db [T, nb], thr_db [T, nb], info)."""
    x = np.asarray(x, float)
    hop = hop or n_fft // 2
    X = np.abs(stft(x, n_fft, hop)) ** 2
    w = hann(n_fft)
    X = X * (4.0 / (np.sum(w) ** 2))                     # full-scale sine -> power 1 (0 dB) in its bin
    f = np.fft.rfftfreq(n_fft, 1 / sr)
    z = hz_to_bark(f)
    nb = int(np.ceil(z.max())) + 1
    idx = [np.flatnonzero((z >= i) & (z < i + 1)) for i in range(nb)]
    B = np.stack([X[:, ix].sum(1) if len(ix) else np.zeros(len(X)) for ix in idx], 1) + EPS
    S = 10 ** (spreading_db(np.arange(nb)[None, :] - np.arange(nb)[:, None]) / 10)   # S[masker, maskee]
    C = B @ S
    gm = np.exp(np.mean(np.log(X + EPS), 1)); am = np.mean(X, 1) + EPS
    sfm_db = 10 * np.log10(gm / am)
    alpha = np.minimum(sfm_db / -60.0, 1.0)[:, None]
    offs = alpha * (14.5 + np.arange(nb))[None, :] + (1 - alpha) * 5.5
    off_spl = spl_at_full_scale
    thr = 10 * np.log10(C) - offs + off_spl
    fc = np.array([np.median(f[ix]) if len(ix) else 0.0 for ix in idx])
    ath = ath_db_spl(np.maximum(fc, 20.0))
    thr = np.maximum(thr, ath[None, :])
    bdb = 10 * np.log10(B) + off_spl
    return bdb, thr, {"frames": int(len(B)), "hop_s": hop / sr, "bands": nb, "alpha_median": float(np.median(alpha)),
                      "assumed_spl_of_full_scale_sine_db": spl_at_full_scale, "band_centres_hz": fc.round(1).tolist()}


def masking_ratio_frames(target, masker, sr, n_fft=2048):
    """Frame-aligned signal-to-mask ratio of `target` against `masker`'s time-varying threshold.
    Returns per-band median SMR (dB), the fraction of (frame, band) cells where the target is masked
    (SMR < 0) among cells where the target is above the threshold in quiet, and the info."""
    tb, tthr, info = masking_frames(target, sr, n_fft)
    _, mthr, _ = masking_frames(masker, sr, n_fft)
    T = min(len(tb), len(mthr))
    smr = tb[:T] - mthr[:T]
    ath = ath_db_spl(np.maximum(np.asarray(info["band_centres_hz"]), 20.0))[None, :]
    audible_alone = tb[:T] > ath
    frac = float(np.mean(smr[audible_alone] < 0)) if np.any(audible_alone) else 0.0
    return np.median(smr, 0), frac, info


def masking_ratio(target, masker, sr, n_fft=2048):
    """Signal-to-mask ratio per Bark band of `target` against `masker`'s threshold (dB)."""
    t_db, _ = masking_threshold(target, sr, n_fft)
    _, m_thr = masking_threshold(masker, sr, n_fft)
    n = min(len(t_db), len(m_thr))
    smr = t_db[:n] - m_thr[:n]
    return smr, float(np.mean(smr < 0))

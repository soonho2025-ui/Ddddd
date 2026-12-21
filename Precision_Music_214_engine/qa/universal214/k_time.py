"""Time, tempo and rhythm kernel.

  K-TM-MAP    T(tau) = t0 + (tau - tau0) * r   (exact Fraction arithmetic; piecewise-linear,
              strictly increasing warp maps; inverse; order preservation check)   [cf. U001]
  K-TM-GRID   beat/bar/phase <-> seconds <-> samples with rational tempo, multiple grids
  K-TM-SAMP   sample alignment: round-half-even of t*sr, residual sub-sample error
  K-TM-FRAC   fractional delay: windowed-sinc FIR and exact FFT phase shift e^{-j w d}
  K-TM-ONSET  spectral-flux onset strength, adaptive peak picking (transients)
  K-TM-TEMPO  tempo by autocorrelation of onset strength + comb octave check;
              uncertainty from peak half-width and segment bootstrap
  K-TM-BEAT   dynamic-programming beat tracker (Ellis 2007)
  K-TM-DOWN   downbeat / meter inference from low-band onset energy by bar phase
  K-TM-SWING  swing ratio = (t_mid - t_beat) / (t_next - t_mid)
  K-TM-RUBATO local tempo deviation of beat intervals (CV, max deviation)
  K-TM-MIDI   tick <-> second conversion with tempo map (Fraction-exact)
  K-TM-GCC    GCC-PHAT relative delay with parabolic sub-sample refinement
"""
from __future__ import annotations

import math
from fractions import Fraction as F
import numpy as np

from universal214 import k_spectral as ks


# ------------------------------------------------------------------ rational time maps

class WarpMap:
    """Piecewise-linear, strictly increasing map tau -> t with exact Fractions."""

    def __init__(self, anchors):
        pts = [(F(a), F(b)) for a, b in anchors]
        if len(pts) < 2:
            raise ValueError("need >= 2 anchors")
        for (a0, b0), (a1, b1) in zip(pts, pts[1:]):
            if not (a1 > a0 and b1 > b0):
                raise ValueError("map must be strictly increasing (positive slope)")
        self.pts = pts

    @classmethod
    def constant_tempo(cls, src_bpm, dst_bpm, t0=0, tau0=0, span=3600):
        r = F(src_bpm) / F(dst_bpm)
        return cls([(tau0, t0), (F(tau0) + span, F(t0) + F(span) * r)])

    def __call__(self, tau):
        tau = F(tau)
        p = self.pts
        for (a0, b0), (a1, b1) in zip(p, p[1:]):
            if tau <= a1 or (a1, b1) == p[-1]:
                return b0 + (tau - a0) * (b1 - b0) / (a1 - a0)
        raise AssertionError

    def inverse(self, t):
        return WarpMap([(b, a) for a, b in self.pts])(t)

    def preserves_order(self, events):
        ev = sorted(F(e) for e in events)
        m = [self(e) for e in ev]
        return all(m1 > m0 for m0, m1 in zip(m, m[1:]))


def beat_to_seconds(beat, bpm, offset=0):
    return F(offset) + F(beat) * 60 / F(bpm)


def seconds_to_beat(t, bpm, offset=0):
    return (F(t) - F(offset)) * F(bpm) / 60


def bar_phase(beat, beats_per_bar=4):
    b = F(beat)
    bar = math.floor(b / beats_per_bar)
    return bar, b - bar * beats_per_bar


def to_sample(t, sr):
    """Round-half-even sample index and exact residual (in samples)."""
    exact = F(t) * sr
    n = round(exact)  # Python rounds Fractions half-to-even
    return int(n), exact - n


def multi_grid(duration_s, bpm, subdivisions=(1, 2, 3, 4, 6, 8), offset=0):
    out = {}
    for s in subdivisions:
        step = F(60) / F(bpm) / s
        n = int(F(duration_s) / step) + 1
        out[s] = [F(offset) + i * step for i in range(n)]
    return out


# ------------------------------------------------------------------ fractional delay

def frac_delay_fft(x, d):
    """Exact band-limited circular delay by d samples (phase ramp)."""
    n = len(x)
    N = 1 << int(math.ceil(math.log2(max(2 * n, 2))))
    X = np.fft.rfft(np.pad(np.asarray(x, float), (0, N - n)))
    w = 2 * np.pi * np.fft.rfftfreq(N)
    y = np.fft.irfft(X * np.exp(-1j * w * d), N)
    return y[:n]


def frac_delay_fir(x, d, taps=64, beta=8.0):
    """Windowed-sinc FIR fractional delay (linear convolution; latency compensated)."""
    i = int(math.floor(d)); fr = d - i
    n = np.arange(taps) - (taps // 2 - 1) - fr
    h = np.sinc(n) * np.kaiser(taps, beta)
    h /= h.sum()
    y = np.convolve(np.asarray(x, float), h)
    lat = taps // 2 - 1
    y = y[lat: lat + len(x)]
    if i > 0:
        y = np.r_[np.zeros(i), y[:-i]]
    elif i < 0:
        y = np.r_[y[-i:], np.zeros(-i)]
    return y


# ------------------------------------------------------------------ onsets / transients

def onset_strength(x, sr, n_fft=None, hop=None):
    nf, h = ks.choose_resolution(sr, "onset")
    n_fft = n_fft or nf
    hop = hop or h
    S = np.abs(ks.stft(x, n_fft, hop))
    L = np.log1p(1000 * S)
    flux = np.r_[0.0, np.maximum(np.diff(L, axis=0), 0).sum(1)]
    flux = flux - np.convolve(flux, np.ones(9) / 9, "same")
    flux = np.maximum(flux, 0)
    return flux, sr / hop


def pick_onsets(env, rate, delta=None, wait_s=0.03):
    if len(env) < 3 or np.max(env) <= 0:
        return np.zeros(0)
    delta = delta if delta is not None else 0.1 * np.max(env) + np.median(env)
    wait = max(1, int(wait_s * rate))
    peaks, last = [], -10 ** 9
    for i in range(1, len(env) - 1):
        if env[i] >= env[i - 1] and env[i] > env[i + 1] and env[i] > delta and i - last >= wait:
            peaks.append(i); last = i
    return np.array(peaks) / rate


# ------------------------------------------------------------------ tempo

def tempo(env, rate, bpm_range=(40.0, 240.0), min_strength=0.1):
    """Returns dict(bpm, strength, uncertainty_bpm, candidates) or bpm=None when not defined."""
    e = env - env.mean()
    if len(e) < rate * 2 or np.allclose(e, 0):
        return {"bpm": None, "strength": 0.0, "reason": "too short or no onsets"}
    n = len(e)
    N = 1 << int(math.ceil(math.log2(2 * n)))
    ac = np.fft.irfft(np.abs(np.fft.rfft(e, N)) ** 2)[:n]
    ac /= ac[0] + 1e-12
    lags = np.arange(n)
    lo = int(rate * 60 / bpm_range[1]); hi = min(int(rate * 60 / bpm_range[0]), n - 2)
    if hi <= lo + 2:
        return {"bpm": None, "strength": 0.0, "reason": "range"}
    # comb score: sum of autocorrelation at multiples of the lag (resolves octave errors)
    score = np.zeros(hi + 1)
    for L in range(lo, hi + 1):
        k = np.arange(1, 5) * L
        k = k[k < n]
        score[L] = np.sum(ac[k] * np.array([1.0, 0.5, 0.33, 0.25])[: len(k)])
    # tempo prior (Ellis 2007): log-Gaussian over the beat period centred at 0.5 s (120 BPM), 1.4 octaves wide;
    # it only breaks near-ties between metric levels, it does not move a clear periodicity
    per = np.arange(hi + 1) / rate
    prior = np.exp(-0.5 * (np.log2(np.maximum(per, 1e-9) / 0.5) / 1.4) ** 2)
    L = int(np.argmax((score * prior)[lo:hi + 1]) + lo)
    # metric-level rule: prefer the fastest periodicity that is itself strongly supported
    # (pulses every L/2 with ac[L/2] >= 0.7 ac[L] mean the beat is L/2). Octave ambiguity
    # remains inherent; all levels are reported in "candidates".
    octave_note = None
    for div in (2, 3):
        Ls = int(round(L / div))
        # only move to a faster level that is still a plausible beat rate (<= 200 BPM); faster pulses
        # (e.g. eighth-note hi-hats) are subdivisions, reported in "candidates" but not chosen as the beat
        if Ls >= lo and 60 * rate / Ls <= 200.0:
            j = Ls - 1 + int(np.argmax(ac[Ls - 1:Ls + 2]))
            if ac[j] >= 0.7 * ac[L]:
                octave_note = "chose L/%d over L (ac %.2f vs %.2f)" % (div, ac[j], ac[L])
                L = j
                break
    if 1 <= L < n - 1:
        y0, y1, y2 = ac[L - 1], ac[L], ac[L + 1]
        den = y0 - 2 * y1 + y2
        off = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
    else:
        off = 0.0
    lag = L + off
    bpm = 60 * rate / lag
    strength = float(ac[L])
    half = ac[L] / 2
    l, r = L, L
    while l > lo and ac[l] > half:
        l -= 1
    while r < hi and ac[r] > half:
        r += 1
    unc = abs(60 * rate / max(l, 1) - 60 * rate / max(r, 1)) / 2 / max(1, (n / L) ** 0.5)
    order = np.argsort(score[lo:hi + 1])[::-1][:5] + lo
    cands = [float(60 * rate / c) for c in order]
    if strength < min_strength:
        # weak periodicity: a tempo would be invented, not measured
        return {"bpm": None, "strength": strength, "reason": "periodicity %.3f below %.2f: no tempo defined" % (strength, min_strength),
                "best_guess_bpm": float(bpm), "candidates": cands}
    return {"bpm": float(bpm), "strength": strength, "uncertainty_bpm": float(unc),
            "candidates": cands, "octave_rule": octave_note}


def _acf_norm(e):
    e = np.asarray(e, float) - np.mean(e)
    n = len(e)
    N = 1 << int(math.ceil(math.log2(2 * max(n, 1))))
    ac = np.fft.irfft(np.abs(np.fft.rfft(e, N)) ** 2)[:n]
    return ac / (ac[0] + 1e-12)


def metric_level(x, sr, t, rate, cutoff_hz=400.0, min_low=0.05, keep_frac=0.4):
    """Resolve the beat (tactus) level of a tempo estimate t (from tempo()).

    The full-band periodicity often locks onto a subdivision (hi-hat eighths) or a 3:2 relative.
    Strong rhythmic events (kick, snare body, bass) live below ~400 Hz, so the onset envelope of
    the <cutoff band is autocorrelated at the related levels {L, 2L, L/2, 3L/2, 2L/3} (40..200 BPM).
    When that band is periodic at all (max >= min_low), levels where it has no support
    (< keep_frac x max) are discarded and the fastest supported level is the beat. Otherwise the
    full-band choice is kept. Every level's support is returned, so the choice can be audited."""
    if not t.get("bpm"):
        return t
    L = 60.0 * rate / t["bpm"]
    y = np.asarray(x, float)
    b, a = ks.biquad("lowpass", cutoff_hz, sr, 0.7071)
    y, _ = ks.lfilter(b, a, y); y, _ = ks.lfilter(b, a, y)
    el, rl = onset_strength(y, sr)
    acl = _acf_norm(el)

    def pk(c):
        c = int(round(c * rl / rate))
        return float(acl[c - 1:c + 2].max()) if 2 <= c < len(acl) - 2 else 0.0
    levels = {"x1": L, "x0.5 (slower)": 2 * L, "x2 (faster)": L / 2, "x2/3": 1.5 * L, "x3/2": L / 1.5}
    levels = {k: v for k, v in levels.items() if 40.0 <= 60.0 * rate / v <= 200.0}
    sup = {k: pk(v) for k, v in levels.items()}
    out = dict(t, metric_level={"band_hz": cutoff_hz, "support": {k: round(v, 4) for k, v in sup.items()}})
    m = max(sup.values()) if sup else 0.0
    if m < min_low:
        out["metric_level"]["rule"] = "low band not periodic (max %.3f < %.2f): full-band level kept" % (m, min_low)
        return out
    keep = [k for k in sup if sup[k] >= keep_frac * m]
    k = min(keep, key=lambda q: levels[q])
    out["metric_level"]["rule"] = "fastest level with >= %.0f%% of the best low-band support: %s" % (100 * keep_frac, k)
    out["metric_level"]["alternatives_bpm"] = sorted(round(60.0 * rate / levels[q], 2) for q in keep if q != k)
    if k != "x1":
        out["bpm"] = float(60.0 * rate / levels[k])
        out["uncertainty_bpm"] = float(t.get("uncertainty_bpm", 0.0) * L / levels[k])
        out["full_band_bpm"] = t["bpm"]
    return out


def tempo_at(env, rate, bpm_expected, tol=0.08, min_strength=0.1):
    """Periodicity of env near an expected tempo (same metric level as a reference reading).

    Used to verify a tempo change: the input was read at some metric level (beat, or its double/half,
    which free estimation cannot always tell apart); the output is checked at the level the change
    should have produced. Returns bpm=None unless there is a true local autocorrelation peak inside
    +-tol of the expected lag (a peak on the window edge means the periodicity is elsewhere)."""
    e = env - env.mean()
    n = len(e)
    if n < rate * 2 or np.allclose(e, 0):
        return {"bpm": None, "reason": "too short or no onsets"}
    N = 1 << int(math.ceil(math.log2(2 * n)))
    ac = np.fft.irfft(np.abs(np.fft.rfft(e, N)) ** 2)[:n]
    ac /= ac[0] + 1e-12
    L0 = 60.0 * rate / bpm_expected
    a, b = int(math.floor(L0 * (1 - tol))), int(math.ceil(L0 * (1 + tol)))
    if a < 2 or b >= n - 1:
        return {"bpm": None, "reason": "expected period outside the analysable range"}
    L = a + int(np.argmax(ac[a:b + 1]))
    if L in (a, b) or ac[L] < ac[L - 1] or ac[L] < ac[L + 1]:
        return {"bpm": None, "strength": float(ac[L]), "reason": "no autocorrelation peak within %.0f%% of the expected period" % (tol * 100)}
    if ac[L] < min_strength:
        return {"bpm": None, "strength": float(ac[L]), "reason": "periodicity below %.2f" % min_strength}
    y0, y1, y2 = ac[L - 1], ac[L], ac[L + 1]
    den = y0 - 2 * y1 + y2
    off = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
    return {"bpm": float(60.0 * rate / (L + off)), "strength": float(ac[L])}


def beat_track(env, rate, bpm, tightness=100.0):
    """Dynamic-programming beat tracker (Ellis 2007). As in the reference algorithm the onset envelope is
    divided by its standard deviation and smoothed by a Gaussian of width period/32 (the local score) before
    the search. Without that normalisation the tempo-consistency penalty (tightness * log(ratio)^2, about 10
    for a 0.72 interval ratio) is negligible against raw flux peaks of several hundred and the path follows
    every drum onset: measured on Groove MIDI recordings (214 real-audio validation), median beat intervals
    of 0.5-0.7 of the estimated period and bar folding that no longer repeats."""
    period = 60.0 * rate / bpm
    env = np.asarray(env, float)
    n = len(env)
    sd = float(env.std(ddof=1)) if n > 1 else 0.0
    e = env / sd if sd > 0 else env.copy()
    hw = max(1, int(round(period)))
    win = np.exp(-0.5 * (np.arange(-hw, hw + 1) * 32.0 / period) ** 2)
    env = np.convolve(e, win, "same")
    score = env.copy()
    back = -np.ones(n, int)
    lo, hi = int(round(period / 2)), int(round(2 * period))
    for i in range(n):
        if i < lo:
            continue
        prev = np.arange(max(0, i - hi), i - lo + 1)
        if len(prev) == 0:
            continue
        pen = -tightness * (np.log((i - prev) / period)) ** 2
        cand = score[prev] + pen
        j = int(np.argmax(cand))
        score[i] = env[i] + cand[j]
        back[i] = prev[j]
    tail = max(0, n - int(period))
    i = int(np.argmax(score[tail:]) + tail)
    beats = [i]
    while back[beats[-1]] >= 0:
        beats.append(back[beats[-1]])
    return np.array(beats[::-1]) / rate


def _beat_lowband(x, sr, beats):
    b, a = ks.biquad("lowpass", 200.0, sr, 0.7071)
    lowx, _ = ks.lfilter(b, a, np.asarray(x, float))
    c = np.r_[0.0, np.cumsum(lowx * lowx)]
    w = int(0.08 * sr)
    i0 = np.clip((np.asarray(beats) * sr - 0.01 * sr).astype(int), 0, len(lowx))
    i1 = np.clip(i0 + w, 0, len(lowx))
    return (c[i1] - c[i0]) / np.maximum(i1 - i0, 1) + 1e-12


def meter_scores(v, meters=(3, 4, 5, 7), min_bars=3):
    """For each meter m: fold the per-beat accent v (log energy) into m bar positions and score the
    repeating bar profile by omega^2 = (SS_b - (m-1) MS_w) / (SS_t + MS_w) (effect size of bar
    position, corrected for the extra parameters of longer bars). Meters with fewer than
    min_bars complete bars are not scored."""
    v = np.log(np.asarray(v, float))
    out = {}
    for m in meters:
        nb = len(v) // m
        if nb < min_bars:
            continue
        best = None
        for p in range(m):                      # phase = which beat opens the first full bar
            u = v[p: p + (len(v) - p) // m * m]
            if len(u) < min_bars * m:
                continue
            g = u.reshape(-1, m)
            mu = g.mean(0)
            sst = float(((u - u.mean()) ** 2).sum())
            ssb = float(g.shape[0] * ((mu - u.mean()) ** 2).sum())
            dfw = len(u) - m
            msw = (sst - ssb) / dfw if dfw > 0 else 0.0
            om = (ssb - (m - 1) * msw) / (sst + msw) if sst + msw > 0 else 0.0
            down = int(np.argmax(mu))           # loudest bar position = downbeat
            cand = {"meter": m, "phase": int((p + down) % m), "omega2": float(om)}
            if best is None or om > best["omega2"]:
                best = cand
        if best:
            out[m] = best
    return out


def downbeat(x, sr, beats, meters=(3, 4, 5, 7)):
    """Meter and bar phase from low-band (<200 Hz) energy at the beats: the meter whose repeating bar
    profile explains most variance (omega^2) wins; meters scoring within 0.05 of it are reported as
    alternatives and the result is not confident. 'phase' is the index of a downbeat in beats."""
    if len(beats) < 8:
        return {"meter": None, "phase": None, "reason": "fewer than 8 beats"}
    v = _beat_lowband(x, sr, beats)
    sc = meter_scores(v, meters)
    if not sc:
        return {"meter": None, "phase": None, "reason": "too few bars for every candidate meter"}
    top = max(sc.values(), key=lambda d: d["omega2"])
    m, p = top["meter"], top["phase"]
    sel = v[p::m]
    other = np.delete(v, np.arange(p, len(v), m))
    contrast = float(sel.mean() / (other.mean() + 1e-12)) if len(other) else 0.0
    alts = sorted([k for k, d in sc.items() if k != m and d["omega2"] >= top["omega2"] - 0.05])
    return {"meter": m, "phase": p, "contrast": contrast, "omega2": top["omega2"],
            "scores": {str(k): round(d["omega2"], 4) for k, d in sc.items()}, "alternatives": alts,
            "confident": bool(contrast > 1.3 and top["omega2"] > 0.3 and not alts)}


def swing_ratio(onsets, beats):
    rs = []
    for b0, b1 in zip(beats, beats[1:]):
        mid = [o for o in onsets if b0 + 0.2 * (b1 - b0) < o < b0 + 0.85 * (b1 - b0)]
        if len(mid) == 1:
            r = (mid[0] - b0) / (b1 - b0)
            rs.append(r / (1 - r))
    if not rs:
        return {"swing_ratio": None, "n": 0}
    return {"swing_ratio": float(np.median(rs)), "n": len(rs), "iqr": float(np.subtract(*np.percentile(rs, [75, 25])))}


def rubato(beats):
    ibi = np.diff(beats)
    if len(ibi) < 3:
        return {"cv": None}
    return {"cv": float(np.std(ibi) / np.mean(ibi)), "max_dev_pct": float(100 * np.max(np.abs(ibi / np.median(ibi) - 1)))}


# ------------------------------------------------------------------ MIDI timing

def midi_tick_to_seconds(tick, ppq, tempo_map):
    """tempo_map: sorted [(tick, microseconds_per_quarter)]; exact Fraction seconds."""
    t = F(0); last_tick, us = 0, F(tempo_map[0][1])
    for tk, u in tempo_map[1:]:
        if tk >= tick:
            break
        t += F(tk - last_tick) * us / (ppq * 1_000_000)
        last_tick, us = tk, F(u)
    return t + F(tick - last_tick) * us / (ppq * 1_000_000)


def seconds_to_midi_tick(sec, ppq, tempo_map):
    sec = F(sec)
    t = F(0); last_tick, us = 0, F(tempo_map[0][1])
    for tk, u in tempo_map[1:]:
        seg = F(tk - last_tick) * us / (ppq * 1_000_000)
        if t + seg > sec:
            break
        t += seg; last_tick, us = tk, F(u)
    return last_tick + (sec - t) * ppq * 1_000_000 / us


# ------------------------------------------------------------------ relative delay

def _cc_grid(wR, N, grid, sign):
    """The band-limited correlation on an evenly spaced lag grid by the chirp-z transform (Bluestein, O(N log N)):
    sum_f wR_f exp(2 pi i f t_j / N) / N with t_j = grid[0] + j * step.  None without scipy.signal.czt."""
    try:
        from scipy.signal import czt
    except Exception:
        return None
    d = float(grid[1] - grid[0])
    z = czt(wR, m=len(grid), w=np.exp(2j * np.pi * d / N), a=np.exp(-2j * np.pi * float(grid[0]) / N))
    return sign * np.real(z) / N


def gcc_phat(a, b, sr, max_delay_s=0.1):
    """Delay of b relative to a (positive: b lags a), sub-sample by parabolic peak."""
    a = np.asarray(a, float); b = np.asarray(b, float)
    n = len(a) + len(b)
    N = 1 << int(math.ceil(math.log2(n)))
    A = np.fft.rfft(a, N); B = np.fft.rfft(b, N)
    R = B * np.conj(A)
    R /= np.abs(R) + 1e-12
    cc = np.fft.irfft(R, N)
    m = int(min(max_delay_s * sr, N // 2 - 1))
    cc = np.r_[cc[-m:], cc[: m + 1]]
    k = int(np.argmax(np.abs(cc)))
    sign = 1.0 if cc[k] >= 0 else -1.0
    # sub-sample refinement: evaluate the band-limited correlation exactly on a fine grid
    # (direct inverse DFT at fractional lags), then parabolic on the fine grid
    f = np.arange(len(R))
    wgt = np.full(len(R), 2.0); wgt[0] = 1.0
    if N % 2 == 0:
        wgt[-1] = 1.0
    wR = wgt * R

    def cc_at(tau):
        # direct inverse DFT at fractional lags, a few lags at a time (memory O(N), not O(N x lags))
        tau = np.atleast_1d(np.asarray(tau, float))
        rows = max(1, int(2 ** 27 // (16 * len(f))))
        out = np.empty(len(tau))
        for i in range(0, len(tau), rows):
            out[i:i + rows] = np.real(np.exp(2j * np.pi * np.outer(tau[i:i + rows], f) / N) @ wR) / N
        return sign * out
    grid = (k - m) + np.linspace(-1.0, 1.0, 129)
    v = _cc_grid(wR, N, grid, sign)
    if v is None:
        v = cc_at(grid)
    j = int(np.argmax(v))
    lag = float(grid[j])
    if 0 < j < len(v) - 1:
        y0, y1, y2 = v[j - 1], v[j], v[j + 1]
        den = y0 - 2 * y1 + y2
        if abs(den) > 1e-15:
            lag += 0.5 * (y0 - y2) / den * (grid[1] - grid[0])
    peak = float(cc_at(np.array([lag]))[0])
    return {"delay_samples": lag, "delay_s": lag / sr, "peak": peak, "inverted": sign < 0,
            "confidence": float(abs(cc[k]) / (np.mean(np.abs(cc)) + 1e-12))}

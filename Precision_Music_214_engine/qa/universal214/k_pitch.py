"""Pitch, harmony and note kernel.

  K-PH-YIN    YIN f0: d(t)=sum (x_j - x_{j+t})^2, CMNDF d'(t)=d(t) t / sum_{j<=t} d(j),
              absolute threshold, parabolic refinement; voicing from aperiodicity
  K-PH-POLY   polyphonic pitch: harmonic-sum salience on log spectrum with iterative
              harmonic cancellation (Klapuri-style), up to max_voices
  K-PH-NOTE   note events from a voiced f0 track (median-filtered MIDI, min duration)
  K-PH-PNOTE  polyphonic note tracking: long-window harmonic salience with spectral-smoothness
              cancellation, per-pitch linking, short-window onset refinement and re-attacks
  K-PH-PART   partial (sinusoidal peak) extraction with parabolic frequency/amplitude
  K-PH-CENT   cents = 1200 log2(f2/f1); MIDI m = 69 + 12 log2(f/440)
  K-PH-CHROMA pitch-class profile from log-frequency mapped spectrum
  K-PH-CHORD  template matching (24 major/minor triads + N, cosine similarity)
  K-PH-XCHORD extended chords (dim aug sus2 sus4 6 m6 7 maj7 m7 m7b5 dim7 9 maj9 m9 add9) from a
              detected pitch set: exact interval-set match per candidate root, bass gives the
              inversion (/bass) and resolves same-set names (C6 vs Am7); chroma fallback uses
              harmonic-weighted templates
  K-PH-KEY    Krumhansl–Kessler key profiles, Pearson correlation
  K-PH-PHRASE phrase boundaries from energy dips / unvoiced gaps
  K-PH-FORM   formants: LPC (autocorrelation, Levinson–Durbin) root angles/bandwidths
  K-PH-CLASH  sensory roughness (Plomp–Levelt / Sethares) between partial sets
"""
from __future__ import annotations

import math
import numpy as np

from universal214 import k_spectral as ks

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def cents(f2, f1):
    return 1200.0 * math.log2(f2 / f1)


def hz_to_midi(f):
    return 69 + 12 * np.log2(np.asarray(f, float) / 440.0)


def midi_to_hz(m):
    return 440.0 * 2 ** ((np.asarray(m, float) - 69) / 12)


# ------------------------------------------------------------------ YIN

def yin(x, sr, fmin=50.0, fmax=1000.0, frame=None, hop=None, threshold=0.12):
    x = np.asarray(x, float)
    tmax = int(sr / fmin); tmin = max(2, int(sr / fmax))
    frame = frame or 1 << int(math.ceil(math.log2(2 * tmax)))
    hop = hop or frame // 4
    if len(x) < frame + tmax:
        x = np.pad(x, (0, frame + tmax - len(x)))
    n_fr = 1 + (len(x) - frame - tmax) // hop
    f0 = np.zeros(n_fr); ap = np.ones(n_fr); rmsv = np.zeros(n_fr)
    N = 1 << int(math.ceil(math.log2(frame + tmax)))
    for i in range(n_fr):
        seg = x[i * hop: i * hop + frame + tmax]
        w = seg[:frame]
        rmsv[i] = np.sqrt(np.mean(w * w))
        # difference function via FFT: d(t) = r_x(0)+r_shift(0) - 2 r(t)
        Xs = np.fft.rfft(seg, N); Xw = np.fft.rfft(w, N)
        r = np.fft.irfft(Xs * np.conj(Xw), N)[: tmax + 1]
        c = np.r_[0.0, np.cumsum(seg * seg)]
        e0 = c[frame]
        et = c[np.arange(tmax + 1) + frame] - c[np.arange(tmax + 1)]
        d = e0 + et - 2 * r
        d[0] = 0
        cm = np.ones_like(d)
        cs = np.cumsum(d[1:])
        cm[1:] = d[1:] * np.arange(1, tmax + 1) / np.maximum(cs, 1e-20)
        t = None
        for k in range(tmin, tmax):
            if cm[k] < threshold:
                while k + 1 < tmax and cm[k + 1] < cm[k]:
                    k += 1
                t = k
                break
        if t is None:
            t = int(np.argmin(cm[tmin:tmax]) + tmin)
        a = cm[t]
        if 1 <= t < tmax:
            y0, y1, y2 = cm[t - 1], cm[t], cm[t + 1]
            den = y0 - 2 * y1 + y2
            tt = t + (0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0)
        else:
            tt = t
        f0[i] = sr / tt; ap[i] = a
    times = (np.arange(n_fr) * hop + frame / 2) / sr
    voiced = (ap < 0.25) & (rmsv > 1e-4)
    return {"times": times, "f0": f0, "aperiodicity": ap, "voiced": voiced, "rms": rmsv}


# ------------------------------------------------------------------ partials / polyphony

def partials(x, sr, n_fft=8192, max_peaks=40, floor_db=-60):
    w = ks.hann(n_fft)
    seg = np.asarray(x, float)[:n_fft]
    seg = np.pad(seg, (0, n_fft - len(seg)))
    X = np.abs(np.fft.rfft(seg * w))
    L = 20 * np.log10(X + 1e-12)
    top = L.max()
    pk = [k for k in range(1, len(L) - 1) if L[k] > L[k - 1] and L[k] >= L[k + 1] and L[k] > top + floor_db]
    out = []
    for k in pk:
        y0, y1, y2 = L[k - 1], L[k], L[k + 1]
        den = y0 - 2 * y1 + y2
        d = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
        out.append((float((k + d) * sr / n_fft), float(y1 - 0.25 * (y0 - y2) * d)))
    out.sort(key=lambda p: -p[1])
    return out[:max_peaks]


def poly_pitch(x, sr, max_voices=6, fmin=55.0, fmax=1760.0, n_fft=8192, n_harm=8, rel_thresh=0.15):
    seg = np.asarray(x, float)[:n_fft]
    seg = np.pad(seg, (0, n_fft - len(seg)))
    X = np.abs(np.fft.rfft(seg * ks.hann(n_fft)))
    f = np.fft.rfftfreq(n_fft, 1 / sr)
    S = X.copy()
    cands = midi_to_hz(np.arange(hz_to_midi(fmin), hz_to_midi(fmax), 0.1))
    found = []
    first = None
    for _ in range(max_voices):
        sal = np.zeros(len(cands))
        for i, f0 in enumerate(cands):
            for h in range(1, n_harm + 1):
                fh = f0 * h
                if fh >= sr / 2:
                    break
                k = int(round(fh * n_fft / sr))
                lo, hi = max(k - 2, 0), min(k + 3, len(S))
                sal[i] += S[lo:hi].max() / h ** 0.6
        j = int(np.argmax(sal))
        if first is None:
            first = sal[j]
        if sal[j] < rel_thresh * first or sal[j] <= 0:
            break
        f0 = cands[j]
        found.append({"hz": float(f0), "midi": float(hz_to_midi(f0)), "salience": float(sal[j] / first)})
        for h in range(1, n_harm + 1):
            k = int(round(f0 * h * n_fft / sr))
            S[max(k - 3, 0): k + 4] = 0
    return found


def _salience_frame(X, sr, n_fft, cands, n_harm=10, max_voices=6, rel_thresh=0.3, tol=1):
    """Harmonic-sum salience (weights h^-0.6, peak within +-tol bins) with iterative cancellation by
    spectral smoothness (Klapuri 2003): each found voice removes min(actual, 3-point smoothed) amplitude
    at its harmonics, so a partial shared with another voice keeps the other voice's share."""
    S = X.copy()
    H = np.arange(1, n_harm + 1)
    fh = cands[:, None] * H[None, :]
    ok = fh < sr / 2 * 0.95
    k = np.clip(np.round(fh * n_fft / sr).astype(int), 0, len(S) - 1)
    w = ok / H[None, :] ** 0.6
    found, first = [], None
    for _ in range(max_voices):
        Sm = np.maximum.reduce([np.roll(S, d) for d in range(-tol, tol + 1)])
        sal = (Sm[k] * w).sum(1)
        j = int(np.argmax(sal))
        if first is None:
            first = sal[j]
        if sal[j] <= rel_thresh * first or sal[j] <= 0:
            break
        f0 = cands[j]
        found.append((float(f0), float(sal[j] / first)))
        kk = [int(round(f0 * h * n_fft / sr)) for h in H if f0 * h < sr / 2 * 0.95]
        amps = np.array([S[max(q - tol, 0): q + tol + 1].max() for q in kk])
        sub = np.minimum(amps, np.convolve(np.r_[amps[0], amps, amps[-1]], np.ones(3) / 3, "valid")) if len(amps) >= 3 else amps
        for q, a_, sb in zip(kk, amps, sub):
            sl = slice(max(q - tol - 1, 0), q + tol + 2)
            if a_ > 0:
                S[sl] = np.maximum(S[sl] - sb * (S[sl] / a_), 0)
    return found


def poly_notes(x, sr, fmin=55.0, fmax=1760.0, n_long=8192, n_short=1024, hop=256, rel_thresh=0.3, floor_db=-50.0,
               min_dur_s=0.08, max_gap_frames=2, reonset_db=7.0, max_voices=6):
    """Polyphonic note events (multi-resolution).
    Pitch: per frame of a long window (n_long, fine frequency resolution) the voices from
    _salience_frame, rounded to MIDI; frames more than floor_db below the loudest are skipped.
    Linking: each MIDI pitch's activations are joined over gaps of <= max_gap_frames.
    Timing: a short window (n_short) gives each pitch's harmonic-band energy E(t); the onset is the
    largest rise E(t) - min(E(t-1), E(t-2)) within the long window's reach of the first activation;
    re-attacks of a held pitch are local rise maxima above reonset_db in the harmonic band and in the
    fundamental band alone. Parameters were fixed on
    pieces with seeds 0-7 and checked on held-out seeds (QA: test_poly_notes_random_pieces).
    Returns (notes [{onset_s, offset_s, midi, name, salience}], info)."""
    x = np.asarray(x, float)
    if x.ndim == 2:
        x = x.mean(1)
    XL = np.abs(ks.stft(x, n_long, hop)); XS = np.abs(ks.stft(x, n_short, hop))
    T = min(len(XL), len(XS)); XL, XS = XL[:T], XS[:T]
    cands = midi_to_hz(np.arange(math.ceil(hz_to_midi(fmin)), math.floor(hz_to_midi(fmax)) + 0.01, 0.2))
    lvl = 20 * np.log10(np.sqrt((XS ** 2).sum(1)) + 1e-20)
    gate = lvl.max() + floor_db
    frames = []
    for t in range(T):
        d = {}
        if lvl[t] >= gate:
            for f0, sal in _salience_frame(XL[t], sr, n_long, cands, rel_thresh=rel_thresh, max_voices=max_voices):
                m = int(round(hz_to_midi(f0)))
                d[m] = max(d.get(m, 0.0), sal)
        frames.append(d)
    dt = hop / sr
    halfL = int(n_long / 2 / hop)
    step = max(1, int(min_dur_s / dt))

    def env(m, harmonics=(1, 2, 3, 4)):
        f0 = midi_to_hz(m); e = np.zeros(T)
        for h in harmonics:
            q = int(round(f0 * h * n_short / sr))
            if q < XS.shape[1]:
                e += XS[:, max(q - 1, 0): q + 2].max(1) ** 2
        return 10 * np.log10(e + 1e-20)

    def rise(E):
        return np.r_[0.0, 0.0, E[2:] - np.minimum(E[:-2], E[1:-1])]

    notes = []
    for m in sorted({m for d in frames for m in d}):
        act = np.array([m in d for d in frames])
        flux = rise(env(m))
        flux1 = rise(env(m, (1,)))           # fundamental alone: rarely shared, guards re-attacks
        i = 0
        while i < T:
            if not act[i]:
                i += 1; continue
            j, gap, k = i, 0, i + 1
            while k < T:
                if act[k]:
                    j, gap = k, 0
                else:
                    gap += 1
                    if gap > max_gap_frames:
                        break
                k += 1
            lo, hi = max(i - halfL, 0), min(i + halfL // 2 + 1, T)
            on = lo + int(np.argmax(flux[lo:hi]))
            off = max(on + 1, j - halfL // 2)
            cuts, q = [on], on + step
            while q < off - step:
                if flux[q] > reonset_db and flux1[max(q - 1, 0): q + 2].max() > reonset_db and flux[q] == flux[max(q - 3, 0): q + 4].max():
                    cuts.append(q); q += step
                else:
                    q += 1
            cuts.append(off)
            for a_, b_ in zip(cuts[:-1], cuts[1:]):
                if (b_ - a_) * dt >= min_dur_s:
                    sal = max([frames[z].get(m, 0.0) for z in range(a_, min(b_, T))] or [0.0])
                    notes.append({"onset_s": float(a_ * dt), "offset_s": float(b_ * dt), "midi": int(m),
                                  "name": NOTE_NAMES[m % 12] + str(m // 12 - 1), "salience": float(sal)})
            i = j + 1
    notes.sort(key=lambda n: (n["onset_s"], n["midi"]))
    return notes, {"hop_s": dt, "frames": T, "n_long": n_long, "n_short": n_short}


def note_f_measure(ref, est, onset_tol=0.05, pitch_tol_semitones=0.5):
    """Note-level precision/recall/F (onset within tolerance, pitch within tolerance, one-to-one)."""
    used = set(); hit = 0
    for r in ref:
        best = None
        for i, e in enumerate(est):
            if i in used:
                continue
            if abs(e["midi"] - r["midi"]) <= pitch_tol_semitones and abs(e["onset_s"] - r["onset_s"]) <= onset_tol:
                if best is None or abs(e["onset_s"] - r["onset_s"]) < abs(est[best]["onset_s"] - r["onset_s"]):
                    best = i
        if best is not None:
            used.add(best); hit += 1
    p = hit / len(est) if est else 0.0
    r_ = hit / len(ref) if ref else 0.0
    return {"precision": p, "recall": r_, "f": 2 * p * r_ / (p + r_) if p + r_ else 0.0, "matched": hit}


def notes_from_f0(track, min_dur_s=0.06):
    t, f0, v = track["times"], track["f0"], track["voiced"]
    if len(t) < 2:
        return []
    dt = t[1] - t[0]
    m = np.where(v, np.round(hz_to_midi(np.maximum(f0, 1.0))), -1)
    notes, i = [], 0
    while i < len(m):
        if m[i] < 0:
            i += 1; continue
        j = i
        while j + 1 < len(m) and abs(m[j + 1] - m[i]) <= 0.5:
            j += 1
        dur = (j - i + 1) * dt
        if dur >= min_dur_s:
            notes.append({"onset_s": float(t[i] - dt / 2), "duration_s": float(dur), "midi": int(m[i]),
                          "name": NOTE_NAMES[int(m[i]) % 12] + str(int(m[i]) // 12 - 1),
                          "mean_hz": float(np.median(f0[i:j + 1]))})
        i = j + 1
    return notes


# ------------------------------------------------------------------ chroma / chords / key

def chroma(x, sr, n_fft=8192, hop=None, fmin=55.0, fmax=5000.0):
    hop = hop or n_fft // 2
    S = np.abs(ks.stft(x, n_fft, hop)) ** 2
    f = np.fft.rfftfreq(n_fft, 1 / sr)
    m = (f >= fmin) & (f <= min(fmax, sr / 2))
    pc = np.mod(np.round(hz_to_midi(f[m])), 12).astype(int)
    C = np.zeros((len(S), 12))
    for k in range(12):
        C[:, k] = S[:, m][:, pc == k].sum(1)
    C /= C.sum(1, keepdims=True) + 1e-20
    return C, hop / sr


def _triads():
    T, names = [], []
    for r in range(12):
        for q, iv in (("maj", (0, 4, 7)), ("min", (0, 3, 7))):
            v = np.zeros(12)
            v[[(r + i) % 12 for i in iv]] = 1
            T.append(v / np.linalg.norm(v)); names.append(f"{NOTE_NAMES[r]}:{q}")
    return np.array(T), names


def chords(C, min_sim=0.6):
    T, names = _triads()
    out = []
    for c in C:
        n = np.linalg.norm(c)
        if n < 1e-12:
            out.append(("N", 0.0)); continue
        s = T @ (c / n)
        j = int(np.argmax(s))
        out.append((names[j], float(s[j])) if s[j] >= min_sim else ("N", float(s[j])))
    return out


CHORD_QUALITIES = {
    "maj": (0, 4, 7), "min": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8), "sus2": (0, 2, 7), "sus4": (0, 5, 7),
    "6": (0, 4, 7, 9), "m6": (0, 3, 7, 9), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10),
    "m7b5": (0, 3, 6, 10), "dim7": (0, 3, 6, 9), "add9": (0, 2, 4, 7), "9": (0, 2, 4, 7, 10),
    "maj9": (0, 2, 4, 7, 11), "m9": (0, 2, 3, 7, 10), "7sus4": (0, 5, 7, 10),
}
# preference among names of the same pitch-class set when the bass does not decide (common usage)
_Q_RANK = {q: i for i, q in enumerate(["maj", "min", "7", "m7", "maj7", "dim", "sus4", "sus2", "6", "m6", "m7b5",
                                        "9", "add9", "maj9", "m9", "7sus4", "aug", "dim7"])}


def chord_from_pitches(midis):
    """Name a chord from a set of sounding MIDI pitches. Every root r gives an interval set
    {(p - r) mod 12}; exact matches with CHORD_QUALITIES are kept, with the root = bass pitch class
    preferred (root position), then the common-name rank. If no exact match exists, the best Jaccard
    match (>= 0.6) is returned with exact=False. The bass (lowest pitch) adds "/bass" for inversions.
    Symmetric sets (aug, dim7) are reported with their alternatives."""
    ms = sorted({int(round(m)) for m in midis})
    if len(ms) < 2:
        return {"label": "N", "reason": "fewer than two pitches", "pitch_classes": [m % 12 for m in ms]}
    pcs = {m % 12 for m in ms}
    bass = ms[0] % 12
    if len(pcs) < 3:
        return {"label": "N", "reason": "fewer than three pitch classes", "pitch_classes": sorted(pcs)}
    cands = []
    for r in range(12):
        iv = frozenset((p - r) % 12 for p in pcs)
        for q, tpl in CHORD_QUALITIES.items():
            t = frozenset(tpl)
            jac = len(iv & t) / len(iv | t)
            if jac >= 0.6:
                cands.append((jac == 1.0, jac, r == bass, -_Q_RANK[q], r, q))
    if not cands:
        return {"label": "N", "reason": "no chord template within Jaccard 0.6", "pitch_classes": sorted(pcs)}
    cands.sort(reverse=True)
    exact, jac, rootbass, _, r, q = cands[0]
    lab = NOTE_NAMES[r] + ":" + q + ("" if bass == r else "/" + NOTE_NAMES[bass])
    alts = [NOTE_NAMES[c[4]] + ":" + c[5] for c in cands[1:] if c[0] == exact and c[1] == jac][:4]
    return {"label": lab, "root": NOTE_NAMES[r], "quality": q, "bass": NOTE_NAMES[bass], "exact": bool(exact),
            "jaccard": float(jac), "alternatives": alts, "pitch_classes": sorted(pcs)}


def chords_extended(x, sr, seg_s=0.5, **kw):
    """Extended chord labels over time: poly_notes gives the sounding pitches; each segment of seg_s
    is named by chord_from_pitches on the notes overlapping at least 30 % of it."""
    notes, info = poly_notes(x, sr, **kw)
    return chord_segments(notes, len(x) / sr, seg_s), notes


def chord_segments(notes, dur, seg_s=0.5, min_overlap=0.3):
    """Label consecutive segments of seg_s with chord_from_pitches over the notes sounding for at
    least min_overlap of the segment (0.3 chosen on progressions with seeds 0-9: 93-94 % exact labels)."""
    out = []
    t = 0.0
    while t < dur - 1e-9:
        a, b = t, min(t + seg_s, dur)
        ms = [n["midi"] for n in notes if min(b, n["offset_s"]) - max(a, n["onset_s"]) >= min_overlap * (b - a)]
        r = chord_from_pitches(ms)
        out.append({"start_s": a, "end_s": b, **r})
        t += seg_s
    return out


KK_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def key(chroma_sum):
    v = np.asarray(chroma_sum, float)
    if np.allclose(v, v.mean()):
        return {"key": None, "r": 0.0, "reason": "flat pitch-class profile"}
    best = []
    for r in range(12):
        for mode, prof in (("major", KK_MAJ), ("minor", KK_MIN)):
            p = np.roll(prof, r)
            best.append((float(np.corrcoef(v, p)[0, 1]), f"{NOTE_NAMES[r]} {mode}"))
    best.sort(reverse=True)
    return {"key": best[0][1], "r": best[0][0], "runner_up": best[1][1], "margin": best[0][0] - best[1][0]}


# ------------------------------------------------------------------ phrasing

def phrases(x, sr, frame_s=0.05, gap_db=-35.0, min_gap_s=0.25):
    n = max(1, int(frame_s * sr))
    fr = np.asarray(x, float)[: len(x) // n * n].reshape(-1, n)
    lev = 20 * np.log10(np.sqrt(np.mean(fr ** 2, 1)) + 1e-12)
    ref = np.percentile(lev, 95)
    quiet = lev < ref + gap_db
    out, start, i = [], None, 0
    for i, q in enumerate(quiet):
        if not q and start is None:
            start = i
        if q and start is not None:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            if (j - i) * frame_s >= min_gap_s or j == len(quiet):
                out.append((start * frame_s, i * frame_s)); start = None
    if start is not None:
        out.append((start * frame_s, len(quiet) * frame_s))
    return out


# ------------------------------------------------------------------ formants (LPC)

def lpc(x, order):
    x = np.asarray(x, float)
    r = np.array([np.dot(x[: len(x) - k], x[k:]) for k in range(order + 1)])
    if r[0] <= 0:
        return np.r_[1.0, np.zeros(order)], 0.0
    a = np.zeros(order + 1); a[0] = 1.0; e = r[0]
    for i in range(1, order + 1):
        k = -(r[i] + np.dot(a[1:i], r[i - 1:0:-1])) / e
        a[1:i + 1] = a[1:i + 1] + k * a[i - 1::-1][: i]
        e *= 1 - k * k
    return a, e


def formants(x, sr, n_formants=4):
    target = 10000 if sr > 10000 else sr
    step = max(1, int(round(sr / target)))
    y = np.asarray(x, float)
    if step > 1:
        b, a = ks.biquad("lowpass", 0.45 * sr / step, sr, 0.7071)
        y, _ = ks.lfilter(b, a, y); y, _ = ks.lfilter(b, a, y)
        y = y[::step]
    fs = sr / step
    y = np.append(y[0], y[1:] - 0.63 * y[:-1]) * np.hamming(len(y))
    order = int(2 + fs / 1000)
    a, _ = lpc(y, order)
    roots = np.roots(a)
    roots = roots[np.imag(roots) > 0]
    fr = np.angle(roots) * fs / (2 * np.pi)
    bw = -fs / np.pi * np.log(np.abs(roots))
    sel = sorted([(f, b) for f, b in zip(fr, bw) if 90 < f < fs / 2 - 50 and b < 400])
    return [{"hz": float(f), "bandwidth_hz": float(b)} for f, b in sel[:n_formants]]


# ------------------------------------------------------------------ harmonic clash

def roughness(partials_a, partials_b=None):
    """Sethares (1993) dissonance between partial sets [(hz, amp_lin), ...]."""
    P = list(partials_a) + (list(partials_b) if partials_b else [])
    d = 0.0
    for i in range(len(P)):
        for j in range(i + 1, len(P)):
            f1, a1 = P[i]; f2, a2 = P[j]
            fmin = min(f1, f2)
            s = 0.24 / (0.0207 * fmin + 18.96)
            df = abs(f2 - f1)
            d += min(a1, a2) * (math.exp(-3.5 * s * df) - math.exp(-5.75 * s * df))
    return d

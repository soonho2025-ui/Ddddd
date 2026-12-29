"""Detectors for technical damage: clipping, clicks, hum, hiss, lossy coding.

Each detector reports what it measured and how sure it is. A detector that
cannot separate damage from music must say so (low confidence) because the
planner refuses to repair anything it is not confident about.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from ..core.audio import AudioStore
from ..core.jit import jit
from ..core.job import Progress
from ..dsp.stft import rate_factor
from .loudness import k_weighting_sos
from .spectral import SpectralFeatures

# --- clipping --------------------------------------------------------------


@dataclass
class ClippingResult:
    runs: int = 0
    samples: int = 0
    longest_run: int = 0
    clipped_ratio: float = 0.0
    # Per channel (positive, negative) flat-top level; 0 where none was found.
    levels: list[tuple[float, float]] = field(default_factory=list)
    density: np.ndarray = field(default_factory=lambda: np.zeros(0))  # runs per second


@jit
def _scan_flat_tops(x, floor, tol, min_run, sign):
    """Find runs of ``min_run``+ equal samples with an abrupt edge on both sides.

    The crest of a loud low-frequency wave also holds several nearly equal
    samples, but it enters them gradually. A clipped wave hits the ceiling at
    full slope, so the step just outside the plateau is far larger than ``tol``.
    """
    n = x.shape[0]
    starts, lengths, levels = [], [], []
    i = 2
    while i < n - 2:
        v = x[i] * sign
        if v < floor:
            i += 1
            continue
        j = i
        while j + 1 < n and abs(x[j + 1] - x[i]) <= tol:
            j += 1
        run = j - i + 1
        if run >= min_run and j < n - 2:
            before = v - x[i - 2] * sign
            after = v - x[j + 2] * sign
            if before > 12 * tol and after > 12 * tol:
                starts.append(i)
                lengths.append(run)
                levels.append(v)
        i = j + 1
    return starts, lengths, levels


def detect_clipping(store: AudioStore, progress: Progress | None = None) -> ClippingResult:
    progress = progress or Progress()
    res = ClippingResult()
    seconds = max(1, int(np.ceil(store.duration)))
    density = np.zeros(seconds)
    size = 1 << 20
    for c in range(store.channels):
        pair = []
        for sign in (1.0, -1.0):
            peak = 0.0
            for a in range(0, store.frames, size):
                peak = max(peak, float((store.data[a : a + size, c] * sign).max()))
            if peak < 0.05:
                pair.append(0.0)
                continue
            # 16-bit rounding moves samples by one step; allow that and no more.
            tol = max(1.5 / 32768, 2e-4 * peak)
            levels: list[float] = []
            for a in range(0, store.frames, size):
                x = np.asarray(store.data[max(0, a - 4) : a + size + 64, c], dtype=np.float64)
                s, ln, lv = _scan_flat_tops(x, 0.85 * peak, tol, 3, sign)
                for st, l_, v in zip(s, ln, lv, strict=True):
                    if st >= size + (4 if a else 0):
                        continue
                    levels.append(v)
                    res.runs += 1
                    res.samples += l_
                    res.longest_run = max(res.longest_run, l_)
                    density[min(seconds - 1, int((max(0, a - 4) + st) / store.sr))] += 1
            # Genuine clipping piles up at one ceiling; scattered plateaus do not.
            if levels:
                top = float(np.median(levels))
                near = np.mean(np.abs(np.asarray(levels) - top) < 0.01 * top)
                pair.append(top if near > 0.6 else 0.0)
            else:
                pair.append(0.0)
        res.levels.append((pair[0], pair[1]))
        progress.report((c + 1) / store.channels)
    res.clipped_ratio = res.samples / max(1, store.frames * store.channels)
    res.density = density
    return res


# --- clicks and pops -------------------------------------------------------


@dataclass
class ClickResult:
    # (channel, first sample, length, strength); strength = excitation peak / robust sigma
    events: list[tuple[int, int, int, float]] = field(default_factory=list)
    per_minute: float = 0.0
    rhythmic: bool = False  # events sit on a beat grid: percussion, not damage


def _on_beat_grid(times: np.ndarray) -> bool:
    """True when event times share a common period, as programmed percussion does.

    A scratch on a record also repeats, but once per revolution, so the three
    turntable periods are excluded.
    """
    if times.size < 5:
        return False
    periods = np.geomspace(0.09, 1.2, 6000)
    phase = np.exp(2j * np.pi * times[None, :] / periods[:, None])
    strength = np.abs(phase.mean(axis=1))
    # Expected maximum for random times grows with the search size.
    limit = min(0.97, np.sqrt(1.6 * np.log(periods.size) / times.size))
    if strength.max() < max(0.8, limit):
        return False
    for rev in (1.8, 60 / 45, 60 / 78):
        if np.abs(np.exp(2j * np.pi * times / rev).mean()) > 0.9:
            return False
    return True


@jit
def _lpc(x, order):
    n = x.shape[0]
    r = np.zeros(order + 1)
    for k in range(order + 1):
        s = 0.0
        for i in range(k, n):
            s += x[i] * x[i - k]
        r[k] = s
    a = np.zeros(order + 1)
    a[0] = 1.0
    err = r[0] * (1 + 1e-9) + 1e-12
    for i in range(1, order + 1):
        acc = r[i]
        for j in range(1, i):
            acc += a[j] * r[i - j]
        k = -acc / err
        tmp = a.copy()
        for j in range(1, i):
            a[j] = tmp[j] + k * tmp[i - j]
        a[i] = k
        err *= 1 - k * k
        if err <= 0:
            break
    return a


@jit
def _excitation_scan(x, block, order, k_sigma, min_abs):
    """AR prediction error per block; return samples whose error is an outlier."""
    n = x.shape[0]
    pos, strength = [], []
    exc = np.zeros(n)
    sig = np.zeros(n // block + 1)
    win = np.hanning(2 * block)
    for bi in range(n // block + 1):
        a0 = bi * block
        if a0 >= n:
            break
        b0 = min(n, a0 + block)
        s = max(0, a0 - block // 2)
        e = min(n, s + 2 * block)
        seg = x[s:e] * win[: e - s]
        if np.max(np.abs(seg)) < 1e-7:
            sig[bi] = 1e-9
            continue
        a = _lpc(seg, order)
        for i in range(a0, b0):
            v = x[i]
            for j in range(1, order + 1):
                if i - j >= 0:
                    v += a[j] * x[i - j]
            exc[i] = v
        sig[bi] = np.median(np.abs(exc[a0:b0])) / 0.6745 + 1e-9
    for i in range(n):
        s = sig[i // block]
        if abs(exc[i]) > k_sigma * s and abs(exc[i]) > min_abs:
            pos.append(i)
            strength.append(abs(exc[i]) / s)
    return exc, sig, pos, strength


@jit
def _verify_clicks(exc, sig, block, pos, strength, max_len, guard, side):
    """Group outliers and keep isolated bursts.

    A click is over within a millisecond and the excitation around it is normal.
    A drum hit keeps exciting the signal for many milliseconds afterwards.
    """
    out_s, out_l, out_k = [], [], []
    i, n = 0, exc.shape[0]
    m = len(pos)
    while i < m:
        j = i
        peak = strength[i]
        while j + 1 < m and pos[j + 1] - pos[j] <= guard:
            j += 1
            peak = max(peak, strength[j])
        a, b = pos[i], pos[j] + 1
        i = j + 1
        if b - a > max_len or a < side + guard or b > n - side - guard:
            continue
        s = sig[a // block]
        before = after = 0.0
        for t in range(a - guard - side, a - guard):
            before = max(before, abs(exc[t]))
        for t in range(b + guard, b + guard + side):
            after = max(after, abs(exc[t]))
        limit = 0.22 * peak * s
        if before < limit and after < limit:
            out_s.append(a)
            out_l.append(b - a)
            out_k.append(peak)
    return out_s, out_l, out_k


def detect_clicks(store: AudioStore, progress: Progress | None = None, k_sigma: float = 14.0) -> ClickResult:
    progress = progress or Progress()
    r = max(1, int(round(store.sr / 44100)))
    block = 2048 * r
    size = block * 256
    pad = block * 2
    jobs = [(c, a) for c in range(store.channels) for a in range(0, store.frames, size)]

    def work(job):
        c, a = job
        progress.cancel.check()
        x = store.read(a - pad, min(store.frames, a + size) + pad)[c]
        exc, sig, pos, st = _excitation_scan(x, block, 24, k_sigma, 1e-4)
        if not pos:
            return []
        s, ln, k = _verify_clicks(
            exc, sig, block, np.asarray(pos, np.int64), np.asarray(st, np.float64), 60 * r, 10 * r, 170 * r
        )
        keep = min(store.frames, a + size) - a
        return [(c, int(q) + a - pad, int(w), float(z)) for q, w, z in zip(s, ln, k, strict=True) if pad <= q < pad + keep]

    events: list[tuple[int, int, int, float]] = []
    with ThreadPoolExecutor(4) as pool:
        for i, ev in enumerate(pool.map(work, jobs)):
            events.extend(ev)
            progress.report((i + 1) / len(jobs))
    edge = int(0.01 * store.sr)  # a file cut mid-waveform is not a click
    events = [e for e in events if edge < e[1] < store.frames - edge]
    events.sort(key=lambda e: (e[1], e[0]))
    times = np.unique(np.round([e[1] / store.sr for e in events], 3))
    return ClickResult(events, len(events) * 60.0 / max(store.duration, 1.0), _on_beat_grid(times))


# --- mains hum -------------------------------------------------------------


@dataclass
class HumResult:
    base_hz: float = 0.0  # 0 when no hum was found
    # (frequency, prominence dB over surroundings, level dBFS)
    harmonics: list[tuple[float, float, float]] = field(default_factory=list)
    level_dbfs: float = -200.0


def detect_hum(store: AudioStore, progress: Progress | None = None) -> HumResult:
    """Look for lines at multiples of 50/60 Hz that never go away.

    Bass notes are louder than hum but they stop. A low percentile over time
    keeps only what is present in nearly every frame.
    """
    progress = progress or Progress()
    r = rate_factor(store.sr)
    n = 65536 * r
    if store.frames < n * 3:
        return HumResult()
    hop = max(n // 2, int(np.ceil((store.frames - n) / 600 / (n // 2))) * (n // 2))
    df = store.sr / n
    keep = int(1300 / df) + 1
    win = np.hanning(n)
    scale = 2.0 / (n * (win**2).sum())
    rows = []
    starts = range(0, store.frames - n + 1, hop)
    for i, a in enumerate(starts):
        x = store.read(a, a + n)
        p = (np.abs(np.fft.rfft(x * win, axis=-1)[:, :keep]) ** 2).mean(axis=0) * scale
        rows.append(p)
        progress.report((i + 1) / len(starts))
    mat = np.asarray(rows)
    active = mat.sum(axis=1) > 1e-12
    if active.sum() < 3:
        return HumResult()
    # The 20th percentile proves the line is always there; the 4th also reveals
    # hum that is only uncovered during pauses.
    best = HumResult()
    for q in (20, 4):
        cand = _hum_lines(np.percentile(mat[active], q, axis=0), df, keep)
        if len(cand.harmonics) > len(best.harmonics):
            best = cand
    return best if best.level_dbfs > -90 else HumResult()


def _hum_lines(low: np.ndarray, df: float, keep: int) -> HumResult:
    log = 10 * np.log10(low + 1e-20)
    best = HumResult()
    for base in (50.0, 60.0):
        found = []
        for k in range(1, 21):
            f = base * k
            c = f / df
            w = max(2, int(np.ceil(0.004 * f / df)))
            lo, hi = int(round(c)) - w, int(round(c)) + w + 1
            if hi + int(14 / df) >= keep:
                break
            i = lo + int(np.argmax(log[lo:hi]))
            near = np.r_[log[i - int(12 / df) : i - int(4 / df)], log[i + int(4 / df) : i + int(12 / df)]]
            prominence = log[i] - np.percentile(near, 75)
            if log[i] < log[i - 1] or log[i] < log[i + 1]:
                continue
            d = 0.5 * (log[i - 1] - log[i + 1]) / (log[i - 1] - 2 * log[i] + log[i + 1] - 1e-12)
            f_est = (i + d) * df
            if abs(f_est - f) > 0.25 + 0.003 * f or prominence < 8:
                continue
            level = 10 * np.log10(low[i - 2 : i + 3].sum() + 1e-20)
            found.append((float(f_est), float(prominence), float(level)))
        # One line may be a drone or a synth note. Hum shows several exact multiples,
        # including the fundamental or the rectifier's second harmonic.
        strong = [h for h in found if h[1] >= 10]
        has_root = any(abs(h[0] - m * base) < 1.5 for h in strong for m in (1, 2))
        if len(strong) >= 3 and has_root:
            total = 10 * np.log10(sum(10 ** (h[2] / 10) for h in found))
            if total > best.level_dbfs:
                best = HumResult(base, found, float(total))
    return best


# --- stationary broadband noise -------------------------------------------


@dataclass
class NoiseResult:
    psd: np.ndarray  # (channels, bins) mean noise power per analysis bin
    trust: np.ndarray  # per bin 0..1: is this really a noise floor?
    level_dbfs: float = -200.0  # trusted part only
    level_lufs: float = -200.0  # K-weighted, comparable with programme loudness
    confidence: float = 0.0  # 0..1
    digital_silence: bool = False


def _k_response(freqs: np.ndarray, sr: int) -> np.ndarray:
    from scipy.signal import freqz_sos

    _, h = freqz_sos(k_weighting_sos(sr), worN=2 * np.pi * np.minimum(freqs, sr / 2 * 0.999) / sr)
    return np.abs(h) ** 2


def estimate_noise(feat: SpectralFeatures) -> NoiseResult:
    """Noise floor per frequency band, together with proof that it is one.

    The quietest moments of a band only show the noise floor if the music
    actually got out of the way. Two signs tell the cases apart:

    * A floor is a hard stop. Many quiet blocks pile up within a decibel or two.
      Music keeps getting quieter instead, so its low percentiles spread out.
    * Averaged noise has a random, flat fine structure; residual music has partials.

    Bands without both signs get no trust and are never treated as noise. This
    matters: reverberant strings look a lot like hiss to a naive estimator.
    """
    blocks = feat.blocks
    ch, _, bins = blocks.shape
    mean = blocks.mean(axis=0)
    silent = mean.sum(axis=1) < 1e-11  # below -110 dBFS: digital black, not a floor
    live = blocks[:, ~silent]
    res = NoiseResult(np.zeros((ch, bins)), np.zeros(bins), digital_silence=bool(silent.any()))
    n = live.shape[1]
    if n < 24:
        return res
    kernel = np.ones(5) / 5
    smooth = np.apply_along_axis(lambda v: np.convolve(v, kernel, "same"), -1, live)
    psd = np.percentile(smooth, 4, axis=1) * 1.15

    f = feat.freqs
    mono = live.mean(axis=0)
    programme = 10 * np.log10(np.percentile(mono.max(axis=1), 75) + 1e-20)
    centres, trust = [], []
    c = 80.0
    while c < min(16000.0, feat.sr * 0.45):
        sel = np.flatnonzero((f >= c * 2 ** (-1 / 4)) & (f < c * 2 ** (1 / 4)))
        if sel.size >= 8:
            level = 10 * np.log10(smooth[:, :, sel].mean(axis=0) + 1e-20)
            q = np.percentile(level, [1, 3, 4, 10], axis=0)
            spread = min(np.median(q[2] - q[0]), np.median(q[3] - q[1]))
            order = np.argsort(mono[:, sel].sum(axis=1))[: max(4, n // 25)]
            m = sel.size // 8 * 8
            g = mono[order][:, sel[:m]].reshape(order.size, -1, 8) + 1e-20
            flat = float(np.median(np.exp(np.log(g).mean(axis=-1)) / g.mean(axis=-1)))
            lift = float(np.percentile(level.mean(axis=1), 80) - np.median(q[1]))
            # Short excerpts have few pauses, so percentiles prove less there.
            strict = 2.6 if n >= 200 else 1.9
            t = np.clip((strict - spread) / 1.0, 0, 1) * np.clip((flat - 0.89) / 0.04, 0, 1)
            # Music must rise above it, unless the band is constant from start to end.
            constant = np.percentile(level.mean(axis=1), 95) - np.percentile(level.mean(axis=1), 5)
            quiet_enough = np.median(q[1]) < programme - 38  # a constant band of music is louder
            t *= max(np.clip((lift - 6.0) / 6.0, 0, 1), quiet_enough * np.clip((2.4 - constant) / 0.8, 0, 1))
            centres.append(c)
            trust.append(float(t))
        c *= 2 ** (1 / 2)
    if not trust or max(trust) < 0.15:
        return res
    centres, trust = np.array(centres), np.array(trust)
    x = np.log2(np.maximum(f, 1.0))
    res.trust = np.interp(x, np.log2(centres), trust)
    # Where music hides the floor, assume the nearest proven level (or less).
    good = np.flatnonzero(res.trust > 0.3)
    if good.size == 0:
        return res
    nearest = good[np.clip(np.searchsorted(good, np.arange(bins)), 0, good.size - 1)]
    local = np.apply_along_axis(lambda v: np.convolve(v, np.ones(31) / 31, "same"), -1, psd)
    assumed = np.minimum(psd, local[:, nearest])
    res.psd = np.where(res.trust > 0.3, psd, assumed)
    k = _k_response(f, feat.sr)
    w = np.where(res.trust > 0.3, 1.0, 0.0)
    res.level_dbfs = float(10 * np.log10((res.psd.mean(axis=0) * w).sum() + 1e-20))
    res.level_lufs = float(-0.691 + 10 * np.log10((res.psd * k * w).sum() + 1e-20))
    hiss = (centres >= 1400) & (centres <= 12500)
    res.confidence = float(np.clip(trust[hiss].mean() / 0.45, 0, 1)) if hiss.any() else 0.0
    return res


# --- lossy coding ----------------------------------------------------------


@dataclass
class LossyResult:
    cutoff_hz: float = 0.0  # 0 when the spectrum reaches the natural band edge
    drop_db: float = 0.0
    suspected: bool = False
    confidence: float = 0.0
    codec_known: bool = False
    hole_ratio: float = 0.0  # share of high-frequency cells that switch off abruptly
    upsampled: bool = False  # high-rate file without content above an older Nyquist limit


def detect_lossy(feat: SpectralFeatures, codec_is_lossy: bool) -> LossyResult:
    """Find the brick-wall low-pass of a perceptual encoder.

    Natural spectra roll off by a few dB per kHz. Encoders remove everything
    above a fixed frequency, tens of dB within a few hundred hertz.
    """
    res = LossyResult(codec_known=codec_is_lossy, confidence=1.0 if codec_is_lossy else 0.0)
    f = feat.freqs
    p = 10 * np.log10(feat.ltas + 1e-20)
    step = 100.0
    grid = np.arange(8000.0, feat.sr / 2 - 300, step)
    if grid.size < 20:
        return res
    idx = np.searchsorted(f, grid)
    width = max(2, int(200 / (f[1] - f[0])))
    s = np.array([p[max(0, i - width) : i + width].mean() for i in idx])
    span = 6  # compare 600 Hz below with 600 Hz above, skipping 200 Hz of transition
    drops = np.full(grid.size, -np.inf)
    for i in range(span + 1, grid.size - 3):
        lo = s[i - span - 1 : i - 1].mean()
        hi = s[i + 2 : i + 2 + span].mean()
        drops[i] = lo - hi
    i = int(np.argmax(drops))
    drop = float(drops[i])
    below = s[max(0, i - 8) : i].mean()
    if drop >= 16 and below > -118:
        res.cutoff_hz, res.drop_db = float(grid[i]), drop
        if feat.sr >= 50000 and grid[i] > 20000:
            res.upsampled = True
        elif grid[i] < 19800:
            conf = np.clip((drop - 14) / 16, 0, 1)
            res.suspected = True
            res.confidence = max(res.confidence, float(conf))
    elif feat.sr >= 80000:
        hi = p[(f > 23000) & (f < 40000)].mean()
        ref = p[(f > 14000) & (f < 19000)].mean()
        res.upsampled = bool(hi < -135 or ref - hi > 60)

    top = res.cutoff_hz or 16000.0
    sel = (feat.centres > 7000) & (feat.centres < top * 0.93)
    if sel.sum() >= 2:
        b = feat.band_avg[:, sel]
        loud = b.mean(axis=1) > 1e-9
        if loud.sum() > 20:
            log = 10 * np.log10(b + 1e-13)
            around = np.maximum(np.roll(log, 2, axis=0), np.roll(log, -2, axis=0))
            res.hole_ratio = float(((around - log) > 25)[loud].mean())
    return res

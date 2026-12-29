"""Detectors for technical damage: clipping, clicks, hum, hiss, lossy coding.

Each detector reports what it measured and how sure it is. A detector that
cannot separate damage from music must say so (low confidence) because the
planner refuses to repair anything it is not confident about.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
from scipy import signal
from scipy.ndimage import gaussian_filter1d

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
            # Treble riding on the wave may touch the ceiling again right next to the run.
            before = max(v - x[i - 1] * sign, v - x[i - 2] * sign)
            after = max(v - x[j + 1] * sign, v - x[j + 2] * sign)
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
    percussive: int = 0  # look-alikes that sat on a beat grid and were discarded

    @property
    def certain(self) -> list[tuple[int, int, int, float]]:
        """Events far outside anything music does. Weaker ones only count next to these."""
        return [e for e in self.events if e[3] >= 30]

    @property
    def count(self) -> int:
        """Certain clicks as heard: both channels at once are one click."""
        n, last = 0, -1000
        for _, at, _, _ in self.certain:
            n += at - last > 400
            last = at
        return n

    @property
    def convincing(self) -> bool:
        """Enough to repair without being asked. Next to a beat, a few strays may be missed drum hits."""
        if self.percussive:
            return self.count >= max(4, 0.05 * self.percussive)
        return self.count >= 2 or any(e[3] > 80 for e in self.events)


def _on_beat_grid(times: np.ndarray) -> bool:
    """True when event times share a common period, as programmed percussion does.

    A scratch on a record also repeats; ``_scratch`` recognises that case first.
    """
    if times.size < 5:
        return False
    # Few events fit some grid by chance, so they must fit a coarse one very well.
    few = times.size < 8
    periods = np.geomspace(0.18 if few else 0.09, 1.2, 6000)
    phase = np.exp(2j * np.pi * times[None, :] / periods[:, None])
    strength = np.abs(phase.mean(axis=1))
    # Expected maximum for random times grows with the search size.
    limit = min(0.97, np.sqrt(1.6 * np.log(periods.size) / times.size))
    if strength.max() < ((0.996 if times.size == 5 else 0.985) if few else max(0.8, limit)):
        return False
    return True


def _exact_grid(times: np.ndarray) -> bool:
    """A handful of events whose distances are whole multiples of one beat, to a fraction of a millisecond.

    Four accidents fall on such a grid by chance in 0.2 % of all cases (three
    would in 35 %); a sequencer always places its glitch sounds there.
    """
    t = times - times[0]
    if not 4 <= t.size <= 12:
        return False
    d = np.diff(t).min()
    for k in range(1, int(d / 0.15) + 1):
        n = np.round(t * k / d)
        beat = (n @ t) / (n @ n)
        if np.abs(t - n * beat).max() < 0.0003:
            return True
    return False


REVOLUTIONS = (1.8, 60 / 45, 60 / 78)  # seconds per turn at 33, 45 and 78 rpm


def _share(times: np.ndarray, lag: float, tol: float = 0.012) -> float:
    """Share of events that are followed by another one after ``lag`` seconds."""
    want = times[times <= times[-1] - lag] + lag
    if want.size < 5:
        return 0.0
    i = np.clip(np.searchsorted(times, want), 1, times.size - 1)
    return float(np.mean(np.minimum(np.abs(times[i] - want), np.abs(times[i - 1] - want)) <= tol))


def _scratch(times: np.ndarray) -> bool:
    """One click per turn of a record: repeats at the revolution, not at its fractions."""
    if times.size < 6:
        return times.size >= 3 and any(np.abs(np.diff(times) - r).max() < 0.01 for r in REVOLUTIONS)
    return any(_share(times, r) >= 0.5 and max(_share(times, r / 2), _share(times, r / 4)) < 0.25 for r in REVOLUTIONS)


def _repeats(times: np.ndarray) -> bool:
    """True when a large part of the events returns after one common delay.

    Drum patterns and rolls repeat bar by bar; accidents do not.
    """
    n = times.size
    if n < 8:
        return False
    span = times[-1] - times[0]
    tol = 0.012
    lags = np.arange(0.2, min(17.0, span * 0.6), 0.01)
    if lags.size == 0:
        return False

    best = max(_share(times, v, tol) for v in lags)
    chance = 2 * tol * n / max(span, 1e-3)
    if best < max(0.45, 4 * chance + 0.2):
        return False
    return True


def _pattern(times: np.ndarray) -> np.ndarray:
    """Marks the events of a repeating pattern when accidents are mixed in.

    The spacing of all pairs is collected. A spacing that occurs far more often
    than random times would produce belongs to a rhythm, and only the events
    that take part in it are marked. Spacings of record revolutions are left out.
    """
    mark = np.zeros(times.size, bool)
    step, tol = 0.002, 0.004
    lags: list[float] = []
    for _ in range(24):
        left = np.flatnonzero(~mark)
        t = times[left]
        if t.size < 6:
            break
        span = max(t[-1] - t[0], 1.0)
        i, j = np.triu_indices(t.size, 1)
        gap = t[j] - t[i]
        near = (gap > 0.09) & (gap < min(17.0, 0.7 * span))
        i, j, gap = i[near], j[near], gap[near]
        if gap.size < 6:
            break
        counts = np.bincount((gap / step).astype(int))
        c = np.convolve(counts, np.ones(4), "same")
        lag = (np.arange(c.size) + 0.5) * step
        expected = t.size**2 / span * np.clip(1 - lag / span, 0.05, 1) * 4 * step
        for r in REVOLUTIONS:
            c[np.abs(lag - r * np.maximum(1, np.round(lag / r))) < 0.012] = 0
        c[c < np.maximum(6, expected + 6 * np.sqrt(expected) + 1)] = 0
        if not c.any():
            break
        best = lag[np.argmax((c - expected) / np.sqrt(expected + 1))]
        best = np.median(gap[np.abs(gap - best) < 2 * tol])
        part = np.abs(gap - best) < tol
        mark[left[i[part]]] = mark[left[j[part]]] = True
        lags.append(float(best))
    # A hit whose partner went undetected still falls on a known place in the bar or beat.
    sure = mark.copy()
    enough = max(2, round(0.04 * sure.sum()))
    for period in {v / k for v in lags for k in (1, 2, 4, 8) if v / k > 0.3}:
        phase = np.mod(times, period)
        d = np.abs(phase[:, None] - phase[None, sure])
        mark |= (np.minimum(d, period - d) < tol).sum(axis=1) >= enough
    return mark


def _percussion(times: np.ndarray) -> np.ndarray:
    """Marks events that share a beat with their neighbours; tempo may change in a song."""
    mark = np.zeros(times.size, bool)
    if _scratch(times):
        return mark
    if _exact_grid(times) or (5 <= times.size <= 12 and any(_exact_grid(np.delete(times, i)) for i in range(times.size))):
        return ~mark  # one odd event among sequenced ones does not change the verdict
    start = 0
    while start < times.size:
        stop = min(int(np.searchsorted(times, times[start] + 60.0)), start + 1500)
        mark[start:stop] |= _pattern(times[start:stop])
        start = max(start + 1, start + (stop - start) // 2) if stop < times.size else times.size
    # Loosely played percussion shows no exact spacing. Then the events are judged as a group.
    left = np.flatnonzero(~mark) if mark.mean() > 0.3 else np.arange(times.size)
    t = times[left]
    for window in (np.inf, 40.0):
        start = 0
        while start < t.size:
            stop = int(np.searchsorted(t, t[start] + window))
            if _on_beat_grid(t[start:stop]) or _repeats(t[start:stop]):
                mark[left[start:stop]] = True
            start = max(start + 1, start + (stop - start) // 2) if stop < t.size else t.size
    return mark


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
        side, gap = 240 * r, 12 * r
        found = []
        for q, w, z in zip(s, ln, k, strict=True):
            if not pad <= q < pad + keep:
                continue
            ahead = np.mean(x[max(0, q - gap - side) : q - gap] ** 2)
            after = np.mean(x[q + w + gap : q + w + gap + side] ** 2)
            if after > 4.0 * ahead + 1e-10:  # the attack of a sound, not an accident
                continue
            found.append((c, int(q) + a - pad, int(w), float(z)))
        return found

    events: list[tuple[int, int, int, float]] = []
    with ThreadPoolExecutor(4) as pool:
        for i, ev in enumerate(pool.map(work, jobs)):
            events.extend(ev)
            progress.report((i + 1) / len(jobs))
    edge = int(0.01 * store.sr)  # a file cut mid-waveform is not a click
    events = [e for e in events if edge < e[1] < store.frames - edge]
    events.sort(key=lambda e: (e[1], e[0]))
    exact = np.array([e[1] / store.sr for e in events])
    _, first, index = np.unique(np.round(exact, 2), return_index=True, return_inverse=True)
    times = exact[first]
    beat = _percussion(times)[index] if times.size else np.zeros(0, bool)
    kept = [e for e, b in zip(events, beat, strict=True) if not b]
    return ClickResult(kept, len(kept) * 60.0 / max(store.duration, 1.0), int(beat.sum()))


# --- mains hum -------------------------------------------------------------


@dataclass
class HumResult:
    base_hz: float = 0.0  # 0 when no hum was found
    # (frequency, prominence dB over surroundings, level dBFS)
    harmonics: list[tuple[float, float, float]] = field(default_factory=list)
    level_dbfs: float = -200.0
    track: HumTrack | None = None


@dataclass
class HumTrack:
    """Slowly varying amplitude and phase of each hum line.

    The hum itself is ``sum(2 * Re(z[t] * exp(2j * pi * f * t)))``. Subtracting
    this estimate leaves bass notes on the same frequency alone, which a notch
    filter cannot do.
    """

    freqs: np.ndarray  # (lines,)
    rate: float  # estimates per second
    z: np.ndarray  # (channels, lines, points) complex; point i sits at i / rate seconds


def detect_hum(store: AudioStore, progress: Progress | None = None) -> HumResult:
    """Look for lines at multiples of 50/60 Hz that never go away.

    Bass notes are louder than hum but they stop. A low percentile over time
    keeps only what is present in nearly every frame.
    """
    progress = progress or Progress()
    r = rate_factor(store.sr)
    best = HumResult()
    # Long windows separate hum from bass notes. Half as long ones fit into the
    # pauses between phrases, where otherwise covered hum is exposed.
    for i, (n, q) in enumerate(((65536 * r, 20), (65536 * r, 4), (32768 * r, 3))):
        if store.frames < n * 3:
            continue
        if q != 4:
            mat = _low_spectra(store, n, progress.sub(i / 3, (i + 2 - i // 2) / 3))
            mat = mat[mat.sum(axis=1) > 1e-12]
        if len(mat) < 3:
            continue
        cand = _hum_lines(np.percentile(mat, q, axis=0), store.sr / n, mat.shape[1])
        if len(cand.harmonics) > len(best.harmonics):
            best = cand
    if best.level_dbfs <= -90:
        return HumResult()
    best.track = track_hum(store, best.base_hz, [h[0] for h in best.harmonics], progress.cancel)
    return best


@jit
def _demodulate(x, w, start, block, hop, first, z):
    """Correlate ``x`` with ``exp(-jwt)`` in Hann windows centred on multiples of ``hop``.

    ``start`` is the absolute index of ``x[0]``; rows of ``z`` start at point ``first``.
    """
    n = x.shape[0]
    half = block // 2
    for i in range(z.shape[1]):
        a = (first + i) * hop - half - start
        for k in range(w.shape[0]):
            wr, wi = np.cos(w[k]), -np.sin(w[k])
            ph = np.mod(w[k] * (a + start), 2 * np.pi)
            cr, ci = np.cos(ph), -np.sin(ph)
            re = im = 0.0
            for j in range(block):
                t = a + j
                if 0 <= t < n:
                    v = x[t] * (0.5 - 0.5 * np.cos(2 * np.pi * (j + 0.5) / block))
                    re += v * cr
                    im += v * ci
                cr, ci = cr * wr - ci * wi, cr * wi + ci * wr
            z[k, i] = complex(re, im) * 2.0 / block


def track_hum(store: AudioStore, base: float, lines: list[float], cancel=None) -> HumTrack:
    """Follow each line through the song, trusting quiet moments the most.

    Where bass covers a line, its neighbourhood (5.5 Hz to either side) is loud
    as well. Those moments get little weight, and the estimate is carried over
    from the moments before and after. Disagreeing measurements average out, so
    an unreliable track shrinks towards zero instead of adding a wrong tone.

    All lines are exact multiples of one mains frequency. Estimating that single
    frequency from all of them together is far more robust than line by line.
    """
    orders = np.array([round(f / base) for f in lines])
    f0 = base + float(np.clip(np.median(np.array(lines) / orders - base), -0.1, 0.1))
    freqs = orders * f0
    sr = store.sr
    dec = max(1, sr // 6000)  # all lines lie below 1.3 kHz
    low = signal.firwin(16 * dec + 1, min(0.9 / dec, 0.99)) if dec > 1 else np.ones(1)
    fs = sr / dec
    hop, block = int(round(fs * 0.25)), int(round(fs * 0.5))
    points = int(np.ceil(store.frames / dec / hop)) + 1
    side = 5.5
    w = 2 * np.pi * np.concatenate([freqs, freqs - side, freqs + side]) / fs
    raw = np.zeros((store.channels, w.size, points), np.complex128)
    batch = 64
    for first in range(0, points, batch):
        if cancel is not None:
            cancel.check()
        count = min(batch, points - first)
        a = first * hop - block  # decimated index
        m = count * hop + 2 * block
        pad = low.size // 2
        x = store.read(a * dec - pad, (a + m) * dec + pad)
        for c in range(store.channels):
            y = signal.upfirdn(low, x[c], 1, dec)[2 * pad // dec :][:m] if dec > 1 else x[c]
            _demodulate(y, w, a, block, hop, first, raw[c, :, first : first + count])
    k = freqs.size
    # The anti-alias filter is flat to 0.01 dB below 1.3 kHz; no correction needed.
    z, around = raw[:, :k], 0.5 * (np.abs(raw[:, k : 2 * k]) ** 2 + np.abs(raw[:, 2 * k :]) ** 2)
    rate = fs / hop
    t = np.arange(points) / rate
    # Limit the weight of the clearest moments to 20 dB above the line itself.
    level = np.abs(z) ** 2
    order = np.argsort(around, axis=-1)[..., : max(4, points // 5)]
    floor = 0.01 * np.median(np.take_along_axis(level, order, axis=-1), axis=-1) + 1e-14
    around = around + floor[..., None]
    cycles = _mains_phase(z, 1.0 / around, orders, rate)
    mean = float((cycles * (t - t.mean())).sum() / max(((t - t.mean()) ** 2).sum(), 1e-9))
    out = np.zeros_like(z)
    for i, m in enumerate(orders):
        spin = np.exp(2j * np.pi * m * cycles)
        for c in range(store.channels):
            steady = _smooth_phasor(z[c, i] / spin, around[c, i], rate)
            out[c, i] = steady * spin * np.exp(-2j * np.pi * m * mean * t)
    return HumTrack(freqs + orders * mean, rate, out)


def _mains_phase(z: np.ndarray, w: np.ndarray, orders: np.ndarray, rate: float) -> np.ndarray:
    """Most likely slow phase course of the fundamental, in cycles, per point.

    Starts from the best constant frequency. Then the frequency at knots ten
    seconds apart is refined, one after the other, as long as the lines of all
    harmonics fit better. Mains frequency moves by about a millihertz per
    second, so larger steps between knots are penalised.
    """
    t = np.arange(z.shape[-1]) / rate
    zw = z * w

    def evidence(cycles: np.ndarray, a: int, b: int) -> float:
        rot = np.exp(-2j * np.pi * orders[:, None] * cycles[a:b])
        hit = np.abs((zw[:, :, a:b] * rot).sum(axis=-1)) ** 2 / w[:, :, a:b].sum(axis=-1)
        return float((2000 * hit / (2000 + hit)).sum())  # bounded: no single line decides alone

    size = max(8, int(20 * rate))
    spans = [(a, min(t.size, a + size)) for a in range(0, max(1, t.size - size // 2), size // 2)]

    def total(cycles: np.ndarray, which=None) -> float:
        return sum(evidence(cycles, *spans[i]) for i in (which if which is not None else range(len(spans))))

    some = range(0, len(spans), max(1, len(spans) // 24))
    grid = np.linspace(-0.15, 0.15, 241)
    flat = grid[int(np.argmax([total(g * t, some) for g in grid]))]
    fine = flat + np.linspace(-0.0015, 0.0015, 25)
    flat = fine[int(np.argmax([total(g * t, some) for g in fine]))]

    gap = 10.0
    knots = np.arange(0.0, t[-1] + gap, gap)
    f = np.full(knots.size, flat)

    def course(f: np.ndarray, a: int, b: int) -> np.ndarray:
        v = np.interp(t[a:b], knots, f)
        return np.concatenate([[0.0], np.cumsum(0.5 * (v[1:] + v[:-1]))]) / rate

    def local(j: int) -> float:
        lo, hi = knots[j] - gap, knots[j] + gap
        e = 0.0
        for a, b in spans:
            if t[a] < hi and t[b - 1] > lo:
                full = np.zeros(t.size)
                full[a:b] = course(f, a, b)
                e += evidence(full, a, b)
        d = np.diff(f[max(0, j - 1) : j + 2])
        return e - 2.0 * float(((d / 0.008) ** 2).sum())

    for step in (0.008, 0.004, 0.004, 0.002, 0.002, 0.001, 0.001, 0.0005):
        for j in range(knots.size):
            base, now = f[j], local(j)
            for v in (base - step, base + step):
                f[j] = v
                e = local(j)
                if e > now:
                    base, now = v, e
            f[j] = base
    drift = course(f, 0, t.size)
    return drift if total(drift) > 1.03 * total(flat * t) else flat * t


def _smooth_phasor(z: np.ndarray, around: np.ndarray, rate: float) -> np.ndarray:
    def smooth(v: np.ndarray) -> np.ndarray:
        near = gaussian_filter1d(v, 3.0 * rate, mode="constant")
        far = gaussian_filter1d(v, 12.0 * rate, mode="constant")
        return near + 0.02 * far

    base = 1.0 / (around + 1e-14)
    w = base
    for _ in range(6):
        est = (smooth(z.real * w) + 1j * smooth(z.imag * w)) / smooth(w)
        w = 1.0 / (around + np.abs(z - est) ** 2 + 1e-14)
    # Louder than anything seen in the clear moments would be music, not hum.
    clear = around <= np.percentile(around, 20)
    cap = 1.25 * np.median(np.abs(z[clear])) + 1e-12
    mag = np.abs(est)
    return est * np.minimum(1.0, cap / np.maximum(mag, 1e-12))


def _low_spectra(store: AudioStore, n: int, progress: Progress) -> np.ndarray:
    """Power below 1.3 kHz in overlapping windows (at most about 1200)."""
    hop = max(n // 2, int(np.ceil((store.frames - n) / 1200 / (n // 2))) * (n // 2))
    keep = int(1300 * n / store.sr) + 1
    win = np.hanning(n)
    scale = 2.0 / (n * (win**2).sum())
    rows = []
    starts = range(0, store.frames - n + 1, hop)
    for i, a in enumerate(starts):
        x = store.read(a, a + n)
        rows.append((np.abs(np.fft.rfft(x * win, axis=-1)[:, :keep]) ** 2).mean(axis=0) * scale)
        progress.report((i + 1) / len(starts))
    return np.asarray(rows)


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
    # Hiss that the music never uncovers cannot be proven, and nobody hears it either.
    total = 10 * np.log10((live.sum(axis=0) * k).sum(axis=1) + 1e-20) - 0.691
    exposed = float(np.percentile(total, 3)) - res.level_lufs
    res.confidence *= float(np.clip((11.0 - exposed) / 5.0, 0, 1))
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

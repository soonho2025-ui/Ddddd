"""Restoration modules. Each one repairs a measured defect and nothing else.

Principle, expected side effect and the counter-measure are documented per
class; ``docs/ALGORITHMS.md`` has the longer discussion and measurements.
"""

from __future__ import annotations

import numpy as np
from scipy import fft as sfft
from scipy.ndimage import median_filter, uniform_filter1d

from ..core.jit import jit
from .base import DspModule, ParamSpec
from .filters import highpass0
from .stft import Stft, rate_factor


class DcRemoval(DspModule):
    """Subtract the constant offset measured over the whole file.

    A constant per channel cannot change anything audible except the click at
    start and stop, so there is no side effect to guard against.
    """

    key = "dc"
    group = "restore"

    def process(self, x, ctx, cfg):
        return x - np.asarray(cfg.data["offset"], dtype=np.float64)[: x.shape[0], None]


# --- de-clipping -----------------------------------------------------------


class Declip(DspModule):
    """Consistent sparse reconstruction (A-SPADE, Kitic et al. 2015).

    Music is sparse in a Gabor frame, clipping spreads energy over all bins.
    The solver looks for the sparsest signal that (a) equals the input at every
    undamaged sample and (b) lies beyond the clipping level at clipped ones.

    Side effects: overshoot that never existed, and altering good samples.
    Counter-measures: undamaged samples are copied back bit for bit, and
    reconstructed peaks are limited to ``max_overshoot`` dB above the ceiling.
    """

    key = "declip"
    group = "restore"
    specs = (
        ParamSpec("max_overshoot", 6.0, 1.0, 12.0, 0.5, "dB"),
        ParamSpec("iterations", 120, 30, 300, 10, ""),
    )

    def process(self, x, ctx, cfg):
        levels = cfg.data.get("levels") or []
        out = x
        r = rate_factor(ctx.sr)
        over = 10 ** (self.p(cfg, "max_overshoot") / 20)
        for c in range(x.shape[0]):
            if c >= len(levels):
                continue
            pos, neg = levels[c]
            tol = 1.5 / 32768  # one 16-bit step
            m_pos = x[c] >= pos - max(tol, 1e-4 * pos) if pos > 0 else np.zeros(x.shape[1], bool)
            m_neg = x[c] <= -neg + max(tol, 1e-4 * neg) if neg > 0 else np.zeros(x.shape[1], bool)
            if not (m_pos.any() or m_neg.any()):
                continue
            y = _aspade(x[c], m_pos, m_neg, 1024 * r, int(self.p(cfg, "iterations")), ctx.start)
            # Soft ceiling: reconstruction above `over` times the level is implausible.
            for mask, lv, sign in ((m_pos, pos, 1.0), (m_neg, neg, -1.0)):
                if mask.any():
                    v = np.maximum(y[mask] * sign, lv)
                    room = lv * (over - 1.0)
                    y[mask] = sign * (lv + room * np.tanh((v - lv) / room))
            if out is x:
                out = x.copy()
            hit = m_pos | m_neg
            out[c, hit] = y[hit]
        return out


def _aspade(x, m_pos, m_neg, n, iterations, start):
    """Batched A-SPADE on all frames that contain clipped samples."""
    hop = n // 4
    lead = n - hop
    frames = (x.size + lead + hop - 1) // hop
    size = lead + frames * hop + lead
    buf = np.zeros(size, np.float32)
    buf[lead : lead + x.size] = x
    mp, mn = np.zeros(size, bool), np.zeros(size, bool)
    mp[lead : lead + x.size], mn[lead : lead + x.size] = m_pos, m_neg
    view = lambda a: np.lib.stride_tricks.sliding_window_view(a, n)[::hop][:frames]  # noqa: E731
    vp, vn = view(mp), view(mn)
    idx = np.flatnonzero(vp.any(axis=1) | vn.any(axis=1))
    win = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * (np.arange(n) + 0.5) / n)).astype(np.float32)
    acc = np.zeros(size)
    wsum = np.zeros(size)
    if idx.size == 0:
        return x.copy()
    batch = 256
    for b in range(0, idx.size, batch):
        sel = idx[b : b + batch]
        y = _aspade_frames(view(buf)[sel] * win, vp[sel], vn[sel], iterations)
        for row, i in zip(y, sel, strict=True):
            acc[i * hop : i * hop + n] += row * win
            wsum[i * hop : i * hop + n] += win * win
    out = np.where(wsum > 1e-3, acc / np.maximum(wsum, 1e-3), buf)
    return out[lead : lead + x.size].astype(np.float64)


def _aspade_frames(y, mp, mn, iterations):
    m, n = y.shape
    nfft = 2 * n  # twice redundant frame resolves partials between bins
    scale = np.float32(1.0 / np.sqrt(nfft))
    bins = nfft // 2 + 1
    rel = ~(mp | mn)
    x = y.copy()
    u = np.zeros((m, bins), np.complex64)
    k = 4  # sparsity budget, relaxed as the iteration proceeds
    active = np.arange(m)
    norm = np.sqrt((y**2).sum(axis=1)) + 1e-9
    result = y.copy()
    Xf = sfft.rfft(x, nfft, axis=1, workers=1) * scale
    for it in range(iterations):
        v = Xf + u
        mag = v.real**2 + v.imag**2
        if k < bins:
            thr = np.partition(mag, bins - k, axis=1)[:, bins - k][:, None]
            z = np.where(mag >= thr, v, 0)
        else:
            z = v
        t = sfft.irfft((z - u) / scale, nfft, axis=1, workers=1)[:, :n]
        x = np.where(rel[active], y[active], t)
        x = np.where(mp[active], np.maximum(t, y[active]), x)
        x = np.where(mn[active], np.minimum(t, y[active]), x).astype(np.float32)
        Xf = sfft.rfft(x, nfft, axis=1, workers=1) * scale
        d = Xf - z
        err = np.sqrt(2 * (d.real**2 + d.imag**2).sum(axis=1)) / norm[active]
        result[active] = x
        going = err > 0.03
        if not going.any():
            break
        if not going.all():
            active, Xf, u, d = active[going], Xf[going], u[going], d[going]
        u = u + d
        k += 2 if it < 20 else 4
    return result


# --- click repair ----------------------------------------------------------


class Declick(DspModule):
    """Least-squares autoregressive interpolation (Janssen/Godsill).

    A click destroys a few samples. The surrounding waveform defines an AR
    model, and the gap is filled with the samples that model finds most likely.

    Side effect: a drum attack mistaken for a click would be softened. The
    detector therefore requires the excitation to be normal again within a
    millisecond, and ``sensitivity`` only accepts events stronger than a
    threshold learned from click-free music.
    """

    key = "declick"
    group = "restore"
    specs = (ParamSpec("threshold", 30.0, 14.0, 80.0, 1.0, "σ"),)

    def process(self, x, ctx, cfg):
        events = cfg.data.get("events") or []
        if not len(events):
            return x
        thr = self.p(cfg, "threshold")
        n = x.shape[1]
        r = max(1, int(round(ctx.sr / 44100)))
        out = None
        for ch, pos, length, strength in events:
            a = int(pos) - ctx.start - 2 * r
            b = a + int(length) + 4 * r
            if strength < thr or ch >= x.shape[0] or a < 64 or b > n - 64:
                continue
            if out is None:
                out = x.copy()
            lo, hi = max(0, a - 700 * r), min(n, b + 700 * r)
            out[int(ch), lo:hi] = _ar_interpolate(out[int(ch), lo:hi], a - lo, b - lo, min(40 * r, 80))
        return x if out is None else out


def _ar_interpolate(seg, a, b, order):
    x = seg.copy()
    x[a:b] = np.interp(np.arange(a, b), [a - 1, b], [x[a - 1], x[b]])
    m = b - a
    for _ in range(3):
        w = x - x.mean()
        ac = np.correlate(w, w, "full")[w.size - 1 : w.size + order]
        ac[0] = ac[0] * (1 + 1e-7) + 1e-12
        from scipy.linalg import solve_toeplitz

        try:
            coef = solve_toeplitz(ac[:order], -ac[1 : order + 1])
        except np.linalg.LinAlgError:
            return seg
        poly = np.concatenate([[1.0], coef])
        # Minimise the prediction error over every equation that touches the gap.
        rows = m + order
        mat = np.zeros((rows, m))
        rhs = np.zeros(rows)
        known = w.copy()
        known[a:b] = 0.0
        for i in range(rows):
            t = a + i
            if t >= x.size:
                break
            lags = np.arange(order + 1)
            rhs[i] = -np.dot(poly, known[t - lags])
            j = t - lags - a
            ok = (j >= 0) & (j < m)
            mat[i, j[ok]] = poly[ok]
        sol, *_ = np.linalg.lstsq(mat, rhs, rcond=None)
        new = sol + x.mean()
        if not np.isfinite(new).all():
            return seg
        x[a:b] = new
    near = np.abs(np.r_[seg[max(0, a - 200) : a - 4], seg[b + 4 : b + 200]]).max() * 1.5
    x[a:b] = np.clip(x[a:b], -near, near)
    return x


# --- hum -------------------------------------------------------------------


class Dehum(DspModule):
    """Subtracts an estimate of the hum instead of notching its frequencies.

    The analysis follows amplitude and phase of every mains harmonic through
    the song, mostly from quiet moments. Subtracting those slow sinusoids
    removes the hum but keeps a bass note that shares its frequency.

    Side effects: a notch would hollow out bass notes and ring; subtraction
    does neither. A wrong estimate could *add* a tone, therefore the estimate
    shrinks when its phase is inconsistent and never exceeds the level
    measured in quiet moments.
    """

    key = "dehum"
    group = "restore"
    specs = (ParamSpec("lines", 20.0, 1.0, 20.0, 1.0, ""),)

    def process(self, x, ctx, cfg):
        track = cfg.data.get("track")
        if track is None:
            return x
        return x - _hum_wave(
            track.z[: x.shape[0], : int(self.p(cfg, "lines"))], 2 * np.pi * track.freqs / ctx.sr,
            track.rate / ctx.sr, ctx.start, x.shape[1],
        )  # fmt: skip


@jit
def _hum_wave(z, w, step, start, n):
    """``2 Re(z(t) exp(jwt))`` summed over lines, ``z`` interpolated linearly."""
    ch, lines, points = z.shape
    out = np.zeros((ch, n))
    span = 256
    for a in range(0, n, span):
        b = min(n, a + span)
        for k in range(min(lines, w.shape[0])):
            ph = np.mod(w[k] * (start + a), 2 * np.pi)
            wr, wi = np.cos(w[k]), np.sin(w[k])
            for c in range(ch):
                cr, ci = np.cos(ph), np.sin(ph)
                for i in range(a, b):
                    pos = min(max((start + i) * step, 0.0), points - 1.0)
                    j = min(int(pos), max(points - 2, 0))
                    q = z[c, k, j] + (pos - j) * (z[c, k, min(j + 1, points - 1)] - z[c, k, j])
                    out[c, i] += 2 * (q.real * cr - q.imag * ci)
                    cr, ci = cr * wr - ci * wi, cr * wi + ci * wr
    return out


# --- broadband noise -------------------------------------------------------


@jit
def _noise_gain(gamma, smooth_gamma, trust_floor, alpha):
    """Decision-directed a-priori SNR with a log-spectral amplitude gain.

    ``gamma``: a-posteriori SNR ``|X|^2 / N``. The recursion follows the signal
    instantly when it rises and averages when only noise is present, which is
    what prevents isolated random peaks ("musical noise").
    """
    frames, bins = gamma.shape
    g_out = np.empty((frames, bins), np.float32)
    for k in range(bins):
        floor = trust_floor[k]
        prev = 1.0
        g_prev = 1.0
        for t in range(frames):
            gam = min(gamma[t, k], 1e6)
            inst = max(smooth_gamma[t, k] - 1.0, 0.0)
            xi = alpha * g_prev * g_prev * prev + (1.0 - alpha) * inst
            xi = max(xi, 0.0032)
            v = xi / (1.0 + xi) * gam
            # exp(0.5 * E1(v)) with a series below 1 and a rational fit above.
            if v < 1e-8:
                v = 1e-8
            if v < 1.0:
                e1 = -np.log(v) - 0.57721566 + v * (0.99999193 - v * (0.24991055 - v * (0.05519968 - v * (0.00976004 - v * 0.00107857))))
            else:
                num = v * v + 2.334733 * v + 0.250621
                den = v * v + 3.330657 * v + 1.681534
                e1 = np.exp(-v) / v * num / den
            g = xi / (1.0 + xi) * np.exp(0.5 * e1)
            if g > 1.0:
                g = 1.0
            prev, g_prev = gam, g
            g_out[t, k] = max(g, floor)
    return g_out


class Denoise(DspModule):
    """Spectral noise reduction driven by the measured noise profile.

    Side effects and counter-measures:

    * Musical noise: decision-directed smoothing, gain smoothing across
      frequency, and a gain floor that leaves a natural residue instead of
      digital black.
    * Dulling of quiet detail: bins are only reduced where the analysis proved
      a noise floor (``trust``); reverb tails above it pass.
    * Image shifts: both channels share one gain.
    """

    key = "denoise"
    group = "restore"
    specs = (
        ParamSpec("reduction", 9.0, 2.0, 20.0, 0.5, "dB"),
        ParamSpec("sensitivity", 1.0, 0.5, 2.0, 0.05, "x"),
    )

    def process(self, x, ctx, cfg):
        psd = cfg.data.get("psd")
        if psd is None:
            return x
        r = rate_factor(ctx.sr)
        st = Stft(2048 * r)
        f = st.freqs(ctx.sr)
        src = np.asarray(cfg.data["freqs"])
        ch = x.shape[0]
        # The profile is power per analysis bin; convert to this window's |X|^2.
        df = src[1] - src[0]
        noise = np.stack([np.interp(f, src, psd[min(c, len(psd) - 1)]) for c in range(ch)])
        unit = ctx.sr / 2 * float((st.win.astype(np.float64) ** 2).sum()) / df
        noise = noise * unit * self.p(cfg, "sensitivity")
        trust = np.interp(f, src, cfg.data["trust"])
        spec = st.analyze(x)
        p = spec.real**2 + spec.imag**2
        gamma = (p.sum(axis=0) / np.maximum(noise.sum(axis=0), 1e-20)).astype(np.float32)
        smooth = uniform_filter1d(gamma, 3, axis=1)
        depth = self.p(cfg, "reduction") * np.clip(trust, 0.0, 1.0)
        floor = (10 ** (-depth / 20)).astype(np.float32)
        g = _noise_gain(gamma, smooth, floor, 0.98)
        # Never pull a bin down while its neighbourhood carries clear signal.
        wide = uniform_filter1d(gamma, 9, axis=1)
        protect = np.clip((wide - 4.0) / 12.0, 0, 1)
        g = g + (1.0 - g) * protect
        lg = uniform_filter1d(np.log(np.maximum(g, 1e-4)), 5, axis=1)
        return st.apply_gain(x, spec, np.exp(lg)[None])


# --- lossy artefacts -------------------------------------------------------


class ArtifactReduction(DspModule):
    """Repairs two measurable MP3/AAC artefacts above 3 kHz.

    * Spectral holes: at low bit rates the encoder zeroes whole bands in some
      frames. The on/off switching is heard as watery, metallic treble. Holes
      are filled with noise ``fill`` dB below the surrounding level, the same
      idea as the noise-filling tool standardised in USAC/xHE-AAC.
    * Pre-echo: quantisation noise spread ahead of an attack. In the 25 ms
      before a strong onset the high band is lowered to the level it had just
      before, leaving the last 1.5 ms alone.

    Side effects: the fill is *generated* sound, so it is metered like the
    bandwidth extension and kept well below its surroundings. Musical silence
    is not a hole: cells are filled only when neighbours in time *and*
    frequency are both clearly louder.
    """

    key = "artifacts"
    group = "restore"
    specs = (
        ParamSpec("fill", -10.0, -20.0, -6.0, 0.5, "dB"),
        ParamSpec("pre_echo", 10.0, 0.0, 18.0, 0.5, "dB"),
    )

    def process(self, x, ctx, cfg):
        y = self._fill_holes(x, ctx, cfg)
        depth = self.p(cfg, "pre_echo")
        return self._pre_echo(y, ctx, depth) if depth > 0 else y

    def _fill_holes(self, x, ctx, cfg):
        r = rate_factor(ctx.sr)
        st = Stft(2048 * r)
        f = st.freqs(ctx.sr)
        top = min(cfg.data.get("top_hz", 16000.0) - 300.0, ctx.sr * 0.47)
        width = 8  # bins per cell, about 170 Hz
        lo = int(np.searchsorted(f, 3000.0))
        cells = (int(np.searchsorted(f, top)) - lo) // width
        if cells < 12:
            return x
        hi = lo + cells * width
        spec = st.analyze(x)
        part = spec[:, :, lo:hi]
        ch, frames = part.shape[:2]
        p = (part.real**2 + part.imag**2).reshape(ch, frames, cells, width).mean(axis=3)
        log = 10 * np.log10(p + 1e-10)
        in_time = np.stack([median_filter(v, size=(15, 1), mode="nearest") for v in log])
        in_freq = np.stack([median_filter(v, size=(1, 9), mode="nearest") for v in log])
        ref = np.minimum(in_time, in_freq)
        hole = np.clip((ref - log - 9.0) / 6.0, 0, 1) * (ref > -25.0 + 10 * np.log10(r))
        if not hole.any():
            return x
        amp = np.sqrt(10 ** ((ref + self.p(cfg, "fill")) / 10)) * hole
        # Pseudo-random phases indexed by absolute frame number: repeatable.
        rng = np.random.default_rng(20)
        table = np.exp(2j * np.pi * rng.random((2, 509, width * cells))).astype(np.complex64)
        idx = (np.arange(frames) + ctx.start // st.hop) % 509
        add = np.zeros_like(spec)
        add[:, :, lo:hi] = np.repeat(amp, width, axis=2).astype(np.float32) * table[:ch][:, idx]
        gen = st.synthesize(add, x.shape[1])
        ctx.add_meter("artifacts.generated", (gen[:, ctx.core] ** 2).sum())
        ctx.add_meter("artifacts.reference", (x[:, ctx.core] ** 2).sum())
        return x + gen

    def _pre_echo(self, x, ctx, depth):
        sr = ctx.sr
        r = max(1, int(round(sr / 44100)))
        hop = 32 * r  # 0.73 ms
        high = highpass0(x, 3000.0, sr)
        n = x.shape[1] // hop
        e = (high[:, : n * hop] ** 2).sum(axis=0).reshape(n, hop).mean(axis=1)
        gain_db = _pre_echo_gain(10 * np.log10(e + 1e-12), sr / hop, depth)
        if not gain_db.any():
            return x
        t = np.arange(x.shape[1])
        g = 10 ** (np.interp(t, np.arange(n) * hop + hop / 2, gain_db) / 20)
        return x + high * (g - 1.0)


@jit
def _pre_echo_gain(e, rate, depth):
    n = e.shape[0]
    out = np.zeros(n)
    pre = int(0.025 * rate)
    ref = int(0.060 * rate)
    safe = max(2, int(0.0015 * rate) + 1)
    look = max(2, int(0.003 * rate))
    i = pre + ref
    while i < n - look:
        peak = e[i]
        for j in range(1, look):
            peak = max(peak, e[i + j])
        # An attack: 18 dB rise within 3 ms over the average of the last 25 ms.
        s = 0.0
        for j in range(1, pre + 1):
            s += e[i - j]
        before = s / pre
        later = peak
        for j in range(look, min(pre, n - i)):
            later = max(later, e[i + j])
        # The pre-echo itself also starts abruptly; the attack is what follows it.
        if later > peak + 9.0:
            i += 1
            continue
        if peak - before > 18.0 and peak > -60.0 and e[i] - e[i - 1] > 6.0:
            q = 0.0
            for j in range(pre, pre + ref):
                q += e[i - 1 - j]
            base = q / ref
            for j in range(safe, pre + 1):
                over = e[i - j] - (base + 2.0)
                # Real pre-echo is quieter than the attack but above the background.
                if over > 0 and e[i - j] < peak - 12.0:
                    cut = min(over, depth)
                    fade = min(1.0, (pre + 1 - j) / 4.0)
                    out[i - j] = min(out[i - j], -cut * fade)
            i += pre
        else:
            i += 1
    # Light smoothing: no gain step faster than about 1.5 ms.
    y = out.copy()
    for t in range(1, n - 1):
        y[t] = 0.25 * out[t - 1] + 0.5 * out[t] + 0.25 * out[t + 1]
    return y


class BandwidthExtension(DspModule):
    """Estimates content above an encoder's low-pass (spectral band replication).

    What the encoder discarded cannot be recovered. This module *synthesises* a
    plausible substitute: the octave below the cutoff is shifted up, and its
    level follows the slope measured in that same frame, minus a margin. The
    result is marked as generated: its energy is metered and shown in the
    report, and the module never touches anything below the cutoff.

    Side effects: fizzy or metallic treble. Counter-measures: at least 6 dB per
    octave of extra roll-off, an extra 4 dB margin, no extension beyond 19 kHz,
    and it only runs when a brick-wall cutoff was actually measured.
    """

    key = "extension"
    group = "restore"
    specs = (
        ParamSpec("level", -4.0, -15.0, 3.0, 0.5, "dB"),
        ParamSpec("top", 19000.0, 14000.0, 20000.0, 100.0, "Hz"),
    )

    def process(self, x, ctx, cfg):
        cutoff = float(cfg.data.get("cutoff_hz", 0.0))
        top = min(self.p(cfg, "top"), ctx.sr * 0.48)
        if cutoff <= 0 or top - cutoff < 500:
            return x
        r = rate_factor(ctx.sr)
        st = Stft(2048 * r)
        f = st.freqs(ctx.sr)
        df = f[1]
        k_cut = int((cutoff - 250) / df)
        k_top = int(top / df)
        width = k_top - k_cut
        lift = max(width, int(2500 / df))  # shift distance in bins
        lift += lift % 2
        if k_cut - lift < int(3000 / df):
            lift = k_cut - int(3000 / df)
            width = min(width, lift)
        if width < 8:
            return x
        spec = st.analyze(x)
        frames = spec.shape[1]
        p = spec.real**2 + spec.imag**2
        # Per-frame slope between two bands under the cutoff, shared by channels.
        b1 = slice(int(cutoff * 0.42 / df), int(cutoff * 0.6 / df))
        b2 = slice(int(cutoff * 0.72 / df), int((cutoff - 500) / df))
        l1 = 10 * np.log10(p[:, :, b1].mean(axis=2) + 1e-12)
        l2 = 10 * np.log10(p[:, :, b2].mean(axis=2) + 1e-12)
        oct_ = np.log2((b2.start + b2.stop) / (b1.start + b1.stop))
        slope = np.minimum((l2 - l1) / oct_, -6.0) - 6.0
        slope = np.maximum(slope, -60.0)
        src = spec[:, :, k_cut - lift : k_cut - lift + width]
        env_src = uniform_filter1d(p[:, :, k_cut - lift : k_cut - lift + width], 31, axis=2) + 1e-12
        k = np.arange(k_cut, k_cut + width)
        dist = np.log2(k / ((b2.start + b2.stop) / 2))
        target = l2[:, :, None] + slope[:, :, None] * dist + self.p(cfg, "level")
        g = np.sqrt(10 ** (target / 10) / env_src)
        g = np.minimum(g, 1.0)  # replicated content is never louder than its source
        fade = np.clip((k * df - (cutoff - 250)) / 500, 0, 1) * np.clip((top - k * df) / 1500, 0, 1)
        # Shifting by `lift` bins advances the phase by 2*pi*lift*hop/n per frame.
        # Absolute frame numbers keep the phase identical in preview and export.
        idx = np.arange(frames) + ctx.start // st.hop
        rot = np.exp(2j * np.pi * ((lift * st.hop * idx) % st.n) / st.n).astype(np.complex64)
        add = np.zeros_like(spec)
        add[:, :, k_cut : k_cut + width] = src * g * fade * rot[None, :, None]
        gen = st.synthesize(add, x.shape[1])
        ctx.add_meter("extension.generated", (gen[:, ctx.core] ** 2).sum())
        ctx.add_meter("extension.reference", (x[:, ctx.core] ** 2).sum())
        return x + gen


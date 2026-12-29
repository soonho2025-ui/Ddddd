"""Enhancement modules.

Every gain below is bounded in dB, thresholds come from the song's own
statistics, and stereo channels always share one gain.
"""

from __future__ import annotations

import numpy as np
from scipy import signal
from scipy.ndimage import gaussian_filter1d

from .bands import bump, interp_gain, log_bands
from .base import DspModule, ParamSpec
from .envelope import block_power, follow_db, gain_to_samples, smooth_gain
from .filters import apply_curve, bandpass0, lowpass0, smooth_bands, split_bands, time_coef
from .stft import Stft, rate_factor


def to_ms(x: np.ndarray) -> np.ndarray:
    return np.stack([0.5 * (x[0] + x[1]), 0.5 * (x[0] - x[1])])


def from_ms(y: np.ndarray) -> np.ndarray:
    return np.stack([y[0] + y[1], y[0] - y[1]])


def _band_db(spec: np.ndarray, sel: np.ndarray, r: int) -> np.ndarray:
    """Power in a set of bins per frame, dB, comparable across sample rates."""
    p = (spec[..., sel].real ** 2 + spec[..., sel].imag ** 2).sum(axis=-1)
    if p.ndim == 2:
        p = p.sum(axis=0)
    return 10 * np.log10(p / r**2 + 1e-9)


class DynamicEq(DspModule):
    """Broad corrective curve plus level-dependent control of narrow build-ups.

    A resonance is a band that rises further above its neighbours than it does
    in the rest of the song. Only that excess is reduced, so the average tone
    stays where the mix engineer put it.

    Side effect: thinning out sustained notes. Counter-measures: the threshold
    is the song's own 90th percentile, cuts are limited, and bands under
    180 Hz are left to the bass module, where the transform cannot resolve them.
    """

    key = "dynamic_eq"
    specs = (
        ParamSpec("correction", 1.0, 0.0, 1.5, 0.05, "x"),
        ParamSpec("resonance_cut", 4.0, 0.0, 9.0, 0.5, "dB"),
        ParamSpec("attack", 10.0, 2.0, 80.0, 1.0, "ms"),
        ParamSpec("release", 90.0, 20.0, 400.0, 5.0, "ms"),
    )

    def process(self, x, ctx, cfg):
        y = x
        curve = cfg.data.get("curve_db")
        amount = self.p(cfg, "correction")
        if curve is not None and amount > 0 and np.abs(curve).max() * amount > 0.05:
            y = apply_curve(y, cfg.data["curve_freqs"], np.asarray(curve) * amount, ctx.sr)
        max_cut = self.p(cfg, "resonance_cut")
        limit = cfg.data.get("limit_db")
        if limit is None or max_cut <= 0:
            return y
        r = rate_factor(ctx.sr)
        st = Stft(2048 * r)
        f = st.freqs(ctx.sr)
        centres, weights = log_bands(ctx.sr, st.n, 6, 25.0, 20000.0)
        spec = st.analyze(y)
        p = (spec.real**2 + spec.imag**2).sum(axis=0)
        level = 10 * np.log10(p @ weights.T / r**2 + 1e-9)
        excess = level - self._surround(centres, level)
        lim = np.interp(np.log2(centres), np.log2(cfg.data["limit_freqs"]), limit)
        over = np.maximum(excess - lim, 0.0)
        over *= (centres > 180) & (centres < 14000)
        over *= np.clip((level + 10.0) / 10.0, 0, 1)  # inaudible bands are left alone
        cut = np.minimum(over * 0.65, max_cut)
        if not cut.any():
            return y
        rate = ctx.sr / st.hop
        cut = smooth_bands(cut, time_coef(self.p(cfg, "attack"), rate), time_coef(self.p(cfg, "release"), rate))
        g = 10 ** (-interp_gain(centres, cut, f) / 20)
        return st.apply_gain(y, spec, g[None])

    @staticmethod
    def _surround(centres, level):
        from .bands import smooth_octaves

        return smooth_octaves(centres, level, 1.6, exclude=0.25)


class BassEngine(DspModule):
    """Low-end clean-up, tightening and, only if the song lacks it, depth.

    * ``subsonic``: zero-phase high-pass; inaudible rumble costs headroom.
    * ``mono``: removes out-of-phase energy under ~100 Hz, which cancels on
      mono systems and wastes amplifier power.
    * ``mud``: dynamic cut of the measured boom band when it swells.
    * ``punch`` / ``tighten``: raise the first milliseconds of a hit and shorten
      the hang-over between hits, which also separates kick from sustained bass.
    * ``depth``: gentle zero-phase shelf, set from the measured deficit.
    * ``harmonics``: 2nd/3rd harmonics so small speakers hint at missing lows.

    Side effects: over-boost and phase smear. All filters are zero-phase, and
    total boost is limited by ``max_boost`` whatever the individual settings.
    """

    key = "bass"
    specs = (
        ParamSpec("subsonic_hz", 0.0, 0.0, 40.0, 1.0, "Hz"),
        ParamSpec("mono", 0.0, 0.0, 1.0, 0.05, "x"),
        ParamSpec("mud", 0.0, 0.0, 6.0, 0.25, "dB"),
        ParamSpec("depth", 0.0, -4.0, 4.0, 0.25, "dB"),
        ParamSpec("punch", 0.0, 0.0, 4.0, 0.25, "dB"),
        ParamSpec("tighten", 0.0, 0.0, 4.0, 0.25, "dB"),
        ParamSpec("harmonics", 0.0, 0.0, 1.0, 0.05, "x"),
        ParamSpec("max_boost", 4.0, 0.0, 6.0, 0.25, "dB"),
    )

    def process(self, x, ctx, cfg):
        sr, n = ctx.sr, x.shape[1]
        y = x
        fc = self.p(cfg, "subsonic_hz")
        if fc >= 5:
            y = y - lowpass0(y, fc, sr)
        mono = self.p(cfg, "mono")
        if mono > 0 and x.shape[0] == 2:
            side = 0.5 * (y[0] - y[1])
            low = lowpass0(side, 110.0, sr) * mono
            y = np.stack([y[0] - low, y[1] + low])

        hop = 32 * rate_factor(sr)
        rate = sr / hop
        mud = self.p(cfg, "mud")
        if mud > 0:
            f0 = float(cfg.data.get("mud_hz", 200.0))
            band = bandpass0(y, f0 / 1.45, f0 * 1.45, sr)
            level = follow_db(block_power(band, hop), rate, 12, 140)
            ref = follow_db(block_power(y, hop), rate, 30, 300)
            over = level - ref - float(cfg.data.get("mud_limit", -6.0))
            g = smooth_gain(-np.clip(over * 0.6, 0, mud), rate, 15, 120)
            if g.any():
                y = y + band * (gain_to_samples(g, hop, n) - 1.0)

        punch, tighten, depth = self.p(cfg, "punch"), self.p(cfg, "tighten"), self.p(cfg, "depth")
        if punch > 0 or tighten > 0 or abs(depth) > 0.05:
            low = lowpass0(y, 130.0, sr)
            g = np.zeros(-(-n // hop))
            if punch > 0 or tighten > 0:
                p = block_power(low, hop)
                fast = follow_db(p, rate, 4, 45)
                slow = follow_db(p, rate, 45, 160)
                d = fast - slow
                active = np.clip((slow + 55) / 15, 0, 1)
                g = np.clip((d - 1.0) * 0.5, 0, punch) * active - np.clip((-d - 1.0) * 0.4, 0, tighten) * active
                g = gaussian_filter1d(g, 2.5)
            g = np.minimum(g + depth, self.p(cfg, "max_boost"))
            y = y + low * (gain_to_samples(g, hop, n) - 1.0)

        h = self.p(cfg, "harmonics")
        if h > 0:
            band = bandpass0(y, 38.0, 105.0, sr, order=2)
            env = 10 ** (follow_db(block_power(band, hop), rate, 5, 60) / 20) * np.sqrt(2.0)
            e = np.interp(np.arange(n), np.arange(env.size) * hop + hop / 2, env) + 1e-6
            u = np.clip(band / e, -1.5, 1.5)
            gen = e * (0.7 * (u * u - 0.5) + 0.3 * (4 * u**3 / 3 - u))
            gen = bandpass0(gen, 75.0, 330.0, sr)
            y = y + 0.22 * h * gen
        return y


class VocalClarity(DspModule):
    """De-essing and small level-dependent unmasking of the centre image.

    * Sibilance is a ratio (5-10 kHz over 0.8-3.5 kHz). The song's own ratio
      statistics define what counts as too much, so quiet and loud passages are
      treated alike and breaths, which are not louder than vowels, pass.
    * ``presence`` lifts 1.8-4.5 kHz of the centre by at most 2 dB while a
      centred source is active; ``unmask`` lowers the sides there instead.

    Without stems this acts on the *centre image*, which usually holds the
    voice but also snare and bass. The interface says so.
    """

    key = "vocal"
    specs = (
        ParamSpec("deess", 0.0, 0.0, 9.0, 0.5, "dB"),
        ParamSpec("presence", 0.0, 0.0, 2.5, 0.1, "dB"),
        ParamSpec("unmask", 0.0, 0.0, 2.5, 0.1, "dB"),
    )

    def process(self, x, ctx, cfg):
        stereo = x.shape[0] == 2
        y = to_ms(x) if stereo else x.copy()
        before = y.copy()
        r = rate_factor(ctx.sr)
        presence, unmask = self.p(cfg, "presence"), self.p(cfg, "unmask") if stereo else 0.0
        if presence > 0 or unmask > 0:
            st = Stft(2048 * r)
            f = st.freqs(ctx.sr)
            spec = st.analyze(y)
            voice = _band_db(spec[0], (f > 300) & (f < 3400), r)
            active = np.clip((voice - float(cfg.data.get("voice_db", 20.0)) + 10.0) / 8.0, 0, 1)
            harsh = _band_db(spec[0], (f > 2500) & (f < 6500), r) - _band_db(spec[0], (f > 300) & (f < 2000), r)
            calm = np.clip((float(cfg.data.get("harsh_limit", 0.0)) - harsh) / 4.0, 0, 1)
            rate = ctx.sr / st.hop
            c_a, c_r = time_coef(40, rate), time_coef(200, rate)
            active = smooth_bands(active[:, None], c_a, c_r)
            calm = smooth_bands(calm[:, None], c_r, c_a)
            shape = bump(f, 1800, 4500, 0.7)[None, :]
            g = np.stack([10 ** (presence * active * calm * shape / 20),
                          10 ** (-unmask * active * bump(f, 1200, 4000, 0.7)[None, :] / 20)])  # fmt: skip
            y = st.apply_gain(y, spec, g[: y.shape[0]])
        deess = self.p(cfg, "deess")
        if deess > 0:
            st = Stft(1024 * r)
            f = st.freqs(ctx.sr)
            spec = st.analyze(y[:1])
            sib = _band_db(spec, (f > 5000) & (f < 10000), r)
            body = _band_db(spec, (f > 800) & (f < 3500), r)
            over = sib - body - float(cfg.data.get("sib_limit", 0.0))
            loud = np.clip((sib - float(cfg.data.get("sib_floor", -5.0))) / 6.0, 0, 1)
            cut = np.clip(over * 0.7, 0, deess) * loud
            rate = ctx.sr / st.hop
            cut = smooth_bands(cut[:, None], time_coef(3, rate), time_coef(45, rate))
            fc = float(cfg.data.get("sib_freq", 7000.0))
            shape = bump(f, max(4300, fc / 1.45), min(12000, fc * 1.5), 0.3)[None, :]
            if cut.any():
                y[:1] = st.apply_gain(y[:1], spec, (10 ** (-cut * shape / 20))[None])
        if np.array_equal(y, before):
            return x
        if not stereo:
            return y
        # Add only the change, so untouched samples survive the M/S round trip.
        return x + from_ms(y - before)


class HighRefinement(DspModule):
    """Tames harsh passages and, if the recording supports it, opens the top.

    ``smooth`` reacts to the ratio of 2.5-7 kHz to the midrange and only acts
    beyond the song's usual value. ``air`` is a soft shelf above 10 kHz that is
    active only while there is real treble to lift; it never raises hiss or
    the empty region above an encoder cutoff.
    """

    key = "high"
    specs = (
        ParamSpec("smooth", 0.0, 0.0, 6.0, 0.25, "dB"),
        ParamSpec("air", 0.0, 0.0, 3.0, 0.1, "dB"),
    )

    def process(self, x, ctx, cfg):
        r = rate_factor(ctx.sr)
        st = Stft(2048 * r)
        f = st.freqs(ctx.sr)
        spec = st.analyze(x)
        rate = ctx.sr / st.hop
        g_db = np.zeros((spec.shape[1], f.size))
        smooth, air = self.p(cfg, "smooth"), self.p(cfg, "air")
        if smooth > 0:
            hi = _band_db(spec, (f > 2500) & (f < 7000), r)
            lo = _band_db(spec, (f > 300) & (f < 2000), r)
            over = hi - lo - float(cfg.data.get("harsh_limit", 0.0))
            cut = np.clip(over * 0.6, 0, smooth) * np.clip((hi - 5.0) / 10.0, 0, 1)
            cut = smooth_bands(cut[:, None], time_coef(12, rate), time_coef(140, rate))
            g_db -= cut * bump(f, 2800, 7000, 0.6)[None, :]
        if air > 0:
            top = _band_db(spec, (f > 9000) & (f < 16000), r)
            real = np.clip((top - float(cfg.data.get("air_floor_db", 0.0))) / 8.0, 0, 1)
            real = smooth_bands(real[:, None], time_coef(25, rate), time_coef(120, rate))
            shelf = np.clip(np.log2(np.maximum(f, 1.0) / 8000.0) / 0.8, 0, 1)
            shelf = 0.5 - 0.5 * np.cos(np.pi * shelf)
            limit = float(cfg.data.get("top_hz", 22000.0))
            shelf = shelf * np.clip((limit * 0.98 - f) / (limit * 0.08), 0, 1)
            g_db += air * real * shelf[None, :]
        if not g_db.any():
            return x
        return st.apply_gain(x, spec, (10 ** (g_db / 20))[None])


class TransientDesigner(DspModule):
    """Restores attack contrast lost to over-compression.

    Three zero-phase bands. In each, a fast and a slow envelope part ways only
    at onsets; the difference beyond a dead zone becomes a short, limited boost.

    Side effect: clicky, fatiguing attacks. Counter-measures: 2.5 dB dead zone,
    per-band maximum, and a planner that leaves music with healthy attacks alone.
    """

    key = "transient"
    specs = (
        ParamSpec("low", 1.0, 0.0, 4.0, 0.25, "dB"),
        ParamSpec("mid", 1.5, 0.0, 4.0, 0.25, "dB"),
        ParamSpec("high", 1.0, 0.0, 4.0, 0.25, "dB"),
    )

    def process(self, x, ctx, cfg):
        sr, n = ctx.sr, x.shape[1]
        hop = 16 * rate_factor(sr)
        rate = sr / hop
        y = x
        for band, key, ms in zip(split_bands(x, [160.0, 3500.0], sr), ("low", "mid", "high"), (4.0, 1.0, 0.5), strict=True):
            top = self.p(cfg, key)
            if top <= 0:
                continue
            p = block_power(band, hop)
            fast = follow_db(p, rate, ms, 60)
            slow = follow_db(p, rate, 22, 90)
            g = np.clip((fast - slow - 2.5) * 0.45, 0, top) * np.clip((fast + 60) / 15, 0, 1)
            if not g.any():
                continue
            g = gaussian_filter1d(g, 1.2 if key != "low" else 4.0)
            y = y + band * (gain_to_samples(g, hop, n) - 1.0)
        return y


class MultibandDynamics(DspModule):
    """Four-band, low-ratio compressor with optional upward compression.

    Thresholds are percentiles of each band's own level over the song, so only
    its loudest moments are touched. ``lift`` (upward) raises quiet passages for
    listening at low volume.

    Side effects: pumping and lost micro-dynamics. Counter-measures: soft knee,
    release no faster than 120 ms, gain reduction limited by ``max_gr``, and a
    noise-floor gate for the upward part.
    """

    key = "dynamics"
    CROSSOVERS = (120.0, 900.0, 5000.0)
    specs = (
        ParamSpec("ratio", 1.5, 1.0, 4.0, 0.05, ":1"),
        ParamSpec("max_gr", 3.0, 0.0, 10.0, 0.5, "dB"),
        ParamSpec("attack", 18.0, 3.0, 80.0, 1.0, "ms"),
        ParamSpec("release", 180.0, 120.0, 600.0, 10.0, "ms"),
        ParamSpec("lift", 0.0, 0.0, 12.0, 0.5, "dB"),
    )

    @staticmethod
    def levels(x: np.ndarray, sr: int) -> list[np.ndarray]:
        """Band envelopes exactly as :meth:`process` sees them (for calibration)."""
        hop = 32 * rate_factor(sr)
        bands = split_bands(x, list(MultibandDynamics.CROSSOVERS), sr)
        return [follow_db(block_power(b, hop), sr / hop, 10, 60) for b in bands]

    def gain_curve(self, level, thr, floor, cfg):
        ratio, max_gr, lift = self.p(cfg, "ratio"), self.p(cfg, "max_gr"), self.p(cfg, "lift")
        knee = 8.0
        d = level - thr
        soft = np.where(d <= -knee / 2, 0.0, np.where(d >= knee / 2, d, (d + knee / 2) ** 2 / (2 * knee)))
        g = -np.minimum(soft * (1 - 1 / ratio), max_gr)
        if lift > 0:
            below = np.clip(thr - knee / 2 - level, 0, None)
            up = np.minimum(below * 0.45, lift)
            g = g + up * np.clip((level - floor) / 10.0, 0, 1)
        return g

    def process(self, x, ctx, cfg):
        thr = cfg.data.get("thresholds")
        if thr is None:
            return x
        sr, n = ctx.sr, x.shape[1]
        hop = 32 * rate_factor(sr)
        rate = sr / hop
        floors = cfg.data.get("floors", [-70.0] * 4)
        makeup = cfg.data.get("makeup", [0.0] * 4)
        y = x.copy()
        for i, band in enumerate(split_bands(x, list(self.CROSSOVERS), sr)):
            level = follow_db(block_power(band, hop), rate, 10, 60)
            g = self.gain_curve(level, float(thr[i]), float(floors[i]), cfg)
            g = smooth_gain(g, rate, self.p(cfg, "attack"), self.p(cfg, "release")) + float(makeup[i])
            if np.abs(g).max() > 1e-4:
                y += band * (gain_to_samples(g, hop, n) - 1.0)
        return y


class Warmth(DspModule):
    """Low-order harmonic saturation, computed at four times the sample rate.

    A slightly asymmetric tanh adds mostly 2nd and 3rd harmonics. ``drive`` is
    relative to the song's loudness, so quiet and loud masters get the same
    colour. Oversampling keeps the new harmonics from folding back as
    inharmonic aliasing.
    """

    key = "warmth"
    specs = (
        ParamSpec("drive", 0.0, 0.0, 6.0, 0.25, "dB"),
        ParamSpec("even", 0.35, 0.0, 1.0, 0.05, "x"),
    )

    def process(self, x, ctx, cfg):
        drive = self.p(cfg, "drive")
        if drive <= 0:
            return x
        # Reference: at 0 dB drive a full mix sits about 20 dB below saturation.
        pre = 10 ** ((-20.0 + drive - float(cfg.data.get("rms_db", -18.0))) / 20)
        up = 4 if ctx.sr <= 50000 else 2
        bias = 0.35 * self.p(cfg, "even")
        u = signal.resample_poly(x * pre, up, 1, axis=-1)
        slope = 1.0 - np.tanh(bias) ** 2
        d = (np.tanh(u + bias) - np.tanh(bias)) / slope - u
        d = signal.resample_poly(d, 1, up, axis=-1)[:, : x.shape[1]] / pre
        # The even-order part carries a small offset that moves with the level.
        d = d - lowpass0(d, 12.0, ctx.sr, 1)
        return x + d


class Spatial(DspModule):
    """Balance, frequency-dependent width and ambience, with a mono safety net.

    ``width_*`` scale the side signal per range. ``depth`` raises only what is
    incoherent between channels, i.e. room and reverb. ``guard`` watches the
    side-to-mid ratio and withdraws added width before the image collapses in
    mono.
    """

    key = "spatial"
    specs = (
        ParamSpec("balance", 0.0, -3.0, 3.0, 0.05, "dB"),
        ParamSpec("width_low", 0.0, -6.0, 3.0, 0.25, "dB"),
        ParamSpec("width_mid", 0.0, -6.0, 4.0, 0.25, "dB"),
        ParamSpec("width_high", 0.0, -6.0, 4.0, 0.25, "dB"),
        ParamSpec("depth", 0.0, -3.0, 3.0, 0.25, "dB"),
        ParamSpec("guard", 1.0, 0.0, 1.0, 1.0, "", "bool"),
    )

    def process(self, x, ctx, cfg):
        if x.shape[0] != 2:
            return x
        y = x
        bal = self.p(cfg, "balance")
        if abs(bal) > 0.01:
            y = np.stack([y[0] * 10 ** (bal / 40), y[1] * 10 ** (-bal / 40)])
        lo, mi, hi = (self.p(cfg, k) for k in ("width_low", "width_mid", "width_high"))
        if max(abs(lo), abs(mi), abs(hi)) > 0.05:
            side = 0.5 * (y[0] - y[1])
            freqs = np.array([20, 120, 250, 600, 3000, 6000, 22000], float)
            wide = apply_curve(side[None], freqs, np.array([lo, lo, mi, mi, mi, hi, hi], float), ctx.sr)[0]
            delta = wide - side
            if self.p(cfg, "guard") > 0:
                hop = 256 * rate_factor(ctx.sr)
                rate = ctx.sr / hop
                mid = 0.5 * (y[0] + y[1])
                ratio = follow_db(block_power(wide[None], hop), rate, 20, 200) - follow_db(
                    block_power(mid[None], hop), rate, 20, 200
                )
                keep = np.clip((-1.0 - ratio) / 4.0, 0, 1)
                added = np.maximum(max(lo, mi, hi), 0) > 0
                if added:
                    delta = delta * np.interp(np.arange(delta.size), np.arange(keep.size) * hop + hop / 2, keep)
            y = np.stack([y[0] + delta, y[1] - delta])
        depth = self.p(cfg, "depth")
        if abs(depth) > 0.05:
            y = self._ambience(y, ctx, depth)
        return y

    @staticmethod
    def _ambience(y, ctx, depth):
        r = rate_factor(ctx.sr)
        st = Stft(2048 * r)
        f = st.freqs(ctx.sr)
        spec = st.analyze(y)
        centres, w = log_bands(ctx.sr, st.n, 4, 200.0, 12000.0)
        c = 0.85
        ll = (np.abs(spec[0]) ** 2) @ w.T
        rr = (np.abs(spec[1]) ** 2) @ w.T
        x_re = (spec[0] * np.conj(spec[1])).real @ w.T
        x_im = (spec[0] * np.conj(spec[1])).imag @ w.T
        ll, rr, x_re, x_im = (smooth_bands(v, c, c) for v in (ll, rr, x_re, x_im))
        coh = np.sqrt(x_re**2 + x_im**2) / np.sqrt(np.maximum(ll * rr, 1e-12))
        diffuse = np.clip(1.0 - coh, 0, 1) ** 1.5
        g_db = depth * interp_gain(centres, diffuse, f) * bump(f, 250, 9000, 0.5)[None, :]
        return st.apply_gain(y, spec, (10 ** (g_db / 20))[None])

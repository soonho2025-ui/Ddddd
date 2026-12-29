"""Unmasking with separated stems.

The mix is never rebuilt from stems, because separation always leaves
artefacts. The module applies a small gain change to individual stems and adds
only the *difference* to the original mix: ``y = x + sum(g_i * s_i - s_i)``.
Where no change is needed the output is the original recording, and separation
errors are scaled down by the few decibels of gain applied.
"""

from __future__ import annotations

import numpy as np

from .bands import bump
from .base import DspModule, ParamSpec
from .envelope import block_power, follow_db, gain_to_samples, smooth_gain
from .filters import lowpass0, smooth_bands, time_coef
from .stft import Stft, rate_factor

STEMS = ("drums", "bass", "other", "vocals")


class StemRemix(DspModule):
    key = "stems"
    specs = (
        ParamSpec("vocal_unmask", 2.0, 0.0, 5.0, 0.25, "dB"),
        ParamSpec("vocal_level", 0.0, -3.0, 3.0, 0.25, "dB"),
        ParamSpec("kick_bass", 2.0, 0.0, 5.0, 0.25, "dB"),
        ParamSpec("drums_level", 0.0, -3.0, 3.0, 0.25, "dB"),
        ParamSpec("bass_level", 0.0, -3.0, 3.0, 0.25, "dB"),
        ParamSpec("other_level", 0.0, -3.0, 3.0, 0.25, "dB"),
    )

    def process(self, x, ctx, cfg):
        if ctx.stems is None:
            return x
        s = {k: ctx.stems.read(k, ctx.start, ctx.start + x.shape[1]) for k in STEMS}
        y = x
        for name, key in (("vocals", "vocal_level"), ("drums", "drums_level"), ("bass", "bass_level"), ("other", "other_level")):
            g = self.p(cfg, key)
            if abs(g) > 0.01:
                y = y + s[name] * (10 ** (g / 20) - 1.0)
        unmask = self.p(cfg, "vocal_unmask")
        if unmask > 0:
            y = y + self._unmask(s["vocals"], s["other"], ctx, unmask)
        duck = self.p(cfg, "kick_bass")
        if duck > 0:
            y = y + self._duck(s["drums"], s["bass"], ctx, duck)
        return y

    @staticmethod
    def _unmask(vocals, other, ctx, depth):
        """Lower the accompaniment where, and only while, it covers the voice."""
        r = rate_factor(ctx.sr)
        st = Stft(2048 * r)
        f = st.freqs(ctx.sr)
        v, o = st.analyze(vocals), st.analyze(other)
        from .bands import interp_gain, log_bands

        centres, w = log_bands(ctx.sr, st.n, 3, 300.0, 8000.0)
        pv = 10 * np.log10((v.real**2 + v.imag**2).sum(axis=0) @ w.T / r**2 + 1e-9)
        po = 10 * np.log10((o.real**2 + o.imag**2).sum(axis=0) @ w.T / r**2 + 1e-9)
        cut = np.clip((po - pv + 3.0) * 0.4, 0, depth) * np.clip((pv - 5.0) / 10.0, 0, 1)
        rate = ctx.sr / st.hop
        cut = smooth_bands(cut, time_coef(25, rate), time_coef(180, rate))
        g = 10 ** (-interp_gain(centres, cut, f) * bump(f, 600, 5000, 0.8) / 20) - 1.0
        return st.synthesize(o * g[None].astype(np.float32), other.shape[1])

    @staticmethod
    def _duck(drums, bass, ctx, depth):
        """Make 60 ms of room for the kick in the bass stem."""
        hop = 32 * rate_factor(ctx.sr)
        rate = ctx.sr / hop
        kick = lowpass0(drums, 130.0, ctx.sr)
        k = follow_db(block_power(kick, hop), rate, 2, 60)
        b = follow_db(block_power(bass, hop), rate, 15, 120)
        g = -np.clip((k - b + 6.0) * 0.3, 0, depth) * np.clip((k + 50) / 12, 0, 1)
        g = smooth_gain(g, rate, 4, 70)
        return bass * (gain_to_samples(g, hop, bass.shape[1]) - 1.0)

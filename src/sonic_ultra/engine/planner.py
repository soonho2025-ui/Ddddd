"""From measurements to a conservative processing plan.

For every module the planner answers three questions, in this order: Was a
problem measured (or does the preset ask for a character)? Is the evidence
reliable? How much room does the song leave? Every decision, including the
decision *not* to act, is stored with the numbers it was based on.
"""

from __future__ import annotations

import numpy as np

from ..analysis.analyzer import Analysis
from ..dsp.base import ModuleConfig
from ..dsp.enhance import MultibandDynamics
from .pipeline import ORDER, Plan
from .presets import PRESETS, Preset
from .tonal import TonalView, tonal_view

SHORTEST = 6.0  # seconds
GRID_FREQS = np.geomspace(20, 22000, 360)


def _ramp(v: float, a: float, b: float) -> float:
    """0 at ``a``, 1 at ``b`` (either direction), linear between."""
    return float(np.clip((v - a) / (b - a), 0.0, 1.0))


class _Builder:
    def __init__(self, a: Analysis, preset: Preset, stems=None) -> None:
        self.a, self.pre, self.sources = a, preset, stems
        self.view: TonalView = tonal_view(a)
        self.mods = {k: ModuleConfig(k) for k in ORDER}
        self.is_stereo = a.stereo.is_stereo and not a.stereo.dual_mono
        self.voice = self._voice()

    def _voice(self) -> float:
        """How surely somebody sings, 0..1. A separated vocal beats the estimate from the mix."""
        q = getattr(self.sources, "quality", None)
        if q is None or not q.usable:
            return self.a.vocal
        if not q.has("vocals"):
            return 0.0
        return max(self.a.vocal, _ramp(q.presence_db["vocals"], -24.0, -12.0))

    def on(self, key: str, strength: float, reason: str, **values) -> ModuleConfig:
        m = self.mods[key]
        m.enabled = True
        m.strength = float(np.clip(max(m.strength, strength), 0, 1))
        m.reasons.append((reason, values))
        return m

    def off(self, key: str, reason: str, **values) -> None:
        if not self.mods[key].enabled:
            self.mods[key].disabled_reason = (reason, values)

    def style(self, name: str) -> float:
        return self.pre.style.get(name, 0.0)

    # --- restoration -------------------------------------------------------

    def repairs(self) -> None:
        """Damage that is visible in the waveform itself, whatever the music."""
        a, w = self.a, self.pre.repair
        dc = float(np.abs(a.time.dc).max())
        if dc > 1e-3:
            self.on("dc", 1.0, "why.dc", level=20 * np.log10(dc)).data["offset"] = a.time.dc.tolist()
        else:
            self.off("dc", "skip.dc")

        c = a.clipping
        per_min = c.runs * 60 / max(a.duration, 1)
        if any(p or n for p, n in c.levels) and ((c.runs >= 6 and per_min >= 2) or c.longest_run >= 6):
            self.on("declip", w, "why.declip", runs=c.runs, longest=c.longest_run).data["levels"] = c.levels
        else:
            self.off("declip", "skip.declip")

        if a.clicks.convincing:
            self.on("declick", w, "why.declick", count=a.clicks.count).data["events"] = a.clicks.events
        elif a.clicks.percussive:
            self.off("declick", "skip.declick_rhythmic", count=a.clicks.percussive)
        else:
            self.off("declick", "skip.declick")

    def restoration(self) -> None:
        a, w = self.a, self.pre.repair
        if a.hum.base_hz:
            top = max(h[1] for h in a.hum.harmonics)
            m = self.on("dehum", w, "why.dehum", base=a.hum.base_hz, lines=len(a.hum.harmonics), prominence=top)
            m.data["track"] = a.hum.track
        else:
            self.off("dehum", "skip.dehum")

        self._noise(w)
        self._lossy(w)

    def _noise(self, w: float) -> None:
        a, n = self.a, self.a.noise
        gap = a.loudness.integrated - n.level_lufs
        if n.confidence < 0.35:
            self.off("denoise", "skip.denoise_unsure" if n.confidence > 0.05 else "skip.denoise")
            return
        if n.level_lufs < -74 or gap > 62:
            self.off("denoise", "skip.denoise_low", level=n.level_lufs)
            return
        if gap < 26:  # that loud it is part of the sound, or the estimate is wrong
            self.off("denoise", "skip.denoise_unsure")
            return
        depth = float(np.clip((64 - gap) * 0.55, 3.0, 12.0))
        m = self.on("denoise", w * min(1.0, 0.5 + 0.5 * n.confidence), "why.denoise", level=n.level_lufs, gap=gap)
        m.params["reduction"] = round(depth * 2) / 2
        m.data.update(psd=n.psd, trust=n.trust, freqs=a.spectral.freqs)

    def _lossy(self, w: float) -> None:
        a, lossy = self.a, self.a.lossy
        rate = a.info.bitrate_bps / 1000 if a.info else 0
        # Bit rate below which each codec is usually distinguishable from the source.
        limit = {"mp3": 170, "aac": 140, "vorbis": 120, "opus": 80}.get(a.info.codec if a.info else "", 0)
        low_rate = lossy.codec_known and 0 < rate <= limit
        if low_rate or (lossy.suspected and lossy.confidence > 0.6 and lossy.cutoff_hz < 17500):
            s = w * (0.8 if low_rate and rate <= 0.75 * limit else 0.55)
            m = self.on("artifacts", s, "why.artifacts", rate=rate, cutoff=lossy.cutoff_hz)
            m.data["top_hz"] = lossy.cutoff_hz or 16000.0
        else:
            self.off("artifacts", "skip.artifacts")
        gen = self.pre.generate
        if lossy.suspected and lossy.drop_db >= 20 and 9500 <= lossy.cutoff_hz <= 17900:
            fall = self._treble_fall(lossy.cutoff_hz)
            if fall > 9.5:
                # The music fades out before the cutoff. In the songs measured for
                # docs/ALGORITHMS.md, inventing treble here made them brighter than the original.
                self.off("extension", "skip.extension_steep", cutoff=lossy.cutoff_hz, fall=fall)
            elif gen > 0:
                m = self.on("extension", gen, "why.extension", cutoff=lossy.cutoff_hz, drop=lossy.drop_db)
                m.data["cutoff_hz"] = lossy.cutoff_hz
            else:
                self.off("extension", "skip.extension_pref", cutoff=lossy.cutoff_hz)
        else:
            self.off("extension", "skip.extension")

    def _treble_fall(self, cutoff: float) -> float:
        """How much the last part below the cutoff is weaker than the part before it, in dB."""
        s = self.a.spectral
        psd = s.ltas

        def level(lo: float, hi: float) -> float:
            sel = (s.freqs > lo) & (s.freqs < hi)
            return float(10 * np.log10(psd[sel].mean() + 1e-12)) if sel.any() else -120.0

        return level(0.72 * cutoff, 0.84 * cutoff) - level(0.84 * cutoff, cutoff - 500)

    # --- tone --------------------------------------------------------------

    def tone(self) -> None:
        a, v, t = self.a, self.view, self.a.tone
        lossy_top = a.lossy.cutoff_hz or 20000.0
        # Bands within 6 dB of a proven noise floor must not be raised.
        noisy = np.zeros(v.freqs.size, bool)
        if a.noise.confidence > 0.2:
            from ..analysis.spectral import third_octave

            _, nz = third_octave(a.spectral.freqs, a.noise.psd.mean(axis=0) * (a.noise.trust > 0.3))
            noisy = nz > t.third_db - 6
        modern = a.profile.label in ("electronic", "band", "vocal", "balanced")
        if not modern:  # acoustic music has no standard balance; widen the corridor
            v.tolerance = v.tolerance + 3.0
        curve = v.correction(self.pre.correct, lossy_top, modern, noisy)
        tone_curve = np.interp(np.log2(GRID_FREQS), np.log2(v.freqs), curve)
        peak = float(np.abs(tone_curve).max())
        if peak >= 0.7:
            i = int(np.argmax(np.abs(tone_curve)))
            self.on("dynamic_eq", 0.8, "why.tone", freq=GRID_FREQS[i], gain=tone_curve[i])
        else:
            tone_curve[:] = 0.0
            self.off("dynamic_eq", "skip.dynamic_eq")

        # Character curves, scaled by the room the song leaves.
        def bell(f0: float, width: float) -> np.ndarray:
            return np.exp(-0.5 * (np.log2(GRID_FREQS / f0) / width) ** 2)

        if self.style("body"):
            g = self.style("body") * _ramp(v.mean(125, 315), 4, -3)
            if g > 0.2:
                tone_curve += g * bell(200, 0.7)
                self.on("dynamic_eq", 0.7, "want.body", gain=g)
        if self.style("soften"):
            g = self.style("soften") * _ramp(v.mean(6000, 12000), -7, 1)
            if g > 0.2:
                tone_curve -= g * np.clip(np.log2(GRID_FREQS / 4500) / 1.5, 0, 1)
                self.on("dynamic_eq", 0.7, "want.soften", gain=-g)

        # Level-dependent control works only where a resonance was found, unless the
        # preset asks for it everywhere (live recordings, room modes).
        everywhere = self.style("resonance") > 0
        usual = np.maximum(t.band_p90 + 1.0, 4.0)
        limit = np.minimum(usual, 6.5) if everywhere else np.full(usual.size, 60.0)
        found = [(f0, ex, min(4.0, (ex - 6.5) * 0.55 * (0.5 + self.pre.correct / 2))) for f0, ex, *_ in t.resonances]
        found = [q for q in found if q[2] >= 0.4]
        for f0, _, cut in found:
            tone_curve -= cut * bell(f0, 1 / 14)
            near = np.abs(np.log2(a.spectral.centres / f0)) < 1 / 8
            limit[near] = np.minimum(limit[near], usual[near])
        if found:
            self.on("dynamic_eq", 0.8, "why.resonance", freq=found[0][0], excess=found[0][1], count=len(found))
        elif everywhere and not self.mods["dynamic_eq"].enabled:
            self.on("dynamic_eq", 0.6, "want.resonance")
        m = self.mods["dynamic_eq"]
        m.data.update(curve_freqs=GRID_FREQS, curve_db=tone_curve, limit_freqs=a.spectral.centres, limit_db=limit, usual_db=usual)
        m.params["resonance_cut"] = 4.0 if everywhere else 2.0 if found else 0.0

    # --- bass --------------------------------------------------------------

    def bass(self) -> None:
        a, v, t = self.a, self.view, self.a.tone
        p = self.mods["bass"].params
        if t.subsonic_db > -20:
            p["subsonic_hz"] = 15.0
            self.on("bass", 1.0, "why.subsonic", level=t.subsonic_db)
        # Wide lows are normal in orchestral and live recordings. Only energy that
        # cancels in mono is a defect; bass-focused presets are stricter.
        edge = 0.6 if self.style("depth") else 0.0
        if self.is_stereo and a.stereo.low_correlation < edge:
            p["mono"] = round(0.4 + 0.5 * _ramp(a.stereo.low_correlation, edge, -0.5), 2)
            self.on("bass", 0.9, "why.low_phase", corr=a.stereo.low_correlation)
        mud = min(2.5, max(0.0, (t.boom_excess_db - 6.0) * 0.5)) * (0.6 + 0.4 * self.pre.correct)
        if a.profile.label in ("acoustic", "orchestral"):  # a cello may live there
            mud *= 0.6
        want = self.style("unmud") * _ramp(v.mean(160, 400), -2, 4)
        if mud > 0.3:
            self.on("bass", 0.8, "why.boom", freq=t.boom_freq, excess=t.boom_excess_db)
        elif want > 0.3:
            self.on("bass", 0.7, "want.unmud", gain=-want)
        if mud > 0.3 or want > 0.3:
            p["mud"] = round(min(4.0, max(mud, want)) * 4) / 4
            f0 = t.boom_freq if mud > 0.3 else 250.0
            self.mods["bass"].data.update(mud_hz=f0, mud_limit=self._band_ratio_limit(f0))

        # Room for low end: full when the song is lean, none when already heavy.
        low = v.mean(40, 100)
        room = _ramp(low, 5.0, -4.0)
        depth = self.style("depth") * room
        percussive = a.profile.percussive
        if depth > 0.25:
            p["depth"] = round(depth * 4) / 4
            self.on("bass", 0.8, "want.depth", gain=p["depth"], balance=low)
        elif self.style("depth"):
            self.mods["bass"].reasons.append(("limit.depth", {"balance": low}))
        kick = a.masking.get("kick_over_bass_db", 0.0)
        punch = self.style("punch") * _ramp(percussive, 0.05, 0.35)
        if kick and kick < 4 and percussive > 0.25 and self.pre.correct > 0.4:
            punch = max(punch, 1.0)
            self.on("bass", 0.7, "why.kick", ratio=kick)
        if punch > 0.25:
            p["punch"] = round(punch * 4) / 4
            if not any(r[0] == "why.kick" for r in self.mods["bass"].reasons):
                self.on("bass", 0.8, "want.punch", gain=p["punch"])
        tighten = self.style("tighten") * _ramp(low, -3, 4)
        if tighten > 0.25:
            p["tighten"] = round(tighten * 4) / 4
            self.on("bass", 0.8, "want.tighten", gain=-p["tighten"])
        if self.style("harmonics") and self.mods["bass"].enabled | (self.pre.key == "night_mode"):
            p["harmonics"] = round(self.style("harmonics") * _ramp(low, -8, 0), 2)
            if p["harmonics"] > 0.05:
                self.on("bass", 0.7, "want.harmonics")
        self.off("bass", "skip.bass")

    def _band_ratio_limit(self, f0: float) -> float:
        """Usual level of the boom band relative to the mix (dB), 60th percentile."""
        s = self.a.spectral
        sel = (s.centres > f0 / 1.45) & (s.centres < f0 * 1.45)
        e = s.band_avg.sum(axis=1)
        loud = e > 0.05 * np.percentile(e, 95)
        ratio = 10 * np.log10(s.band_avg[loud][:, sel].sum(axis=1) / e[loud] + 1e-12)
        return float(np.percentile(ratio, 60)) - 1.5 if ratio.size else -6.0

    # --- voice, treble -----------------------------------------------------

    def _frames_db(self, band: np.ndarray, lo: float, hi: float) -> np.ndarray:
        s = self.a.spectral
        return 10 * np.log10(band[:, (s.centres >= lo) & (s.centres < hi)].sum(axis=1) + 1e-12)

    def _stft_units(self, db_fs: float) -> float:
        """dBFS mean square of a band to the level the STFT modules compute."""
        # sqrt-Hann, 2048 points: |X|^2 summed over bins = ms * n * sum(w^2) / 2.
        return db_fs + 10 * np.log10(2048 * 1024 / 2)

    def vocal(self) -> None:
        a, t = self.a, self.a.tone
        s = a.spectral
        p, d = self.mods["vocal"].params, self.mods["vocal"].data
        spread = t.sibilance_p99 - t.sibilance_p75
        limit = max(t.sibilance_p75 + 6.0, -3.0)
        # A click looks like a very short "s"; those are the business of the declicker.
        rate = t.sibilance_events_per_min - (a.clicks.count / max(a.duration / 60, 0.1) if self.mods["declick"].enabled else 0.0)
        strong = self.voice > 0.3 and t.sibilance_p99 > limit + 2.0 and rate > 4
        if strong:
            p["deess"] = round(float(np.clip((t.sibilance_p99 - limit) * 0.6, 1.0, 5.0)) * 2) / 2
            self.on("vocal", 0.8, "why.sibilance", freq=t.sibilance_freq, rate=rate, excess=spread)
        elif self.style("deess") and self.voice > 0.15:
            p["deess"] = self.style("deess")
            self.on("vocal", 0.7, "want.deess")
        mid = s.band_mid if self.is_stereo else s.band_avg
        voice = self._frames_db(mid, 300, 3400)
        d.update(
            sib_limit=limit,
            sib_freq=t.sibilance_freq,
            sib_floor=self._stft_units(a.loudness.integrated - 45) - 6.0,
            voice_db=self._stft_units(float(np.percentile(voice, 70))),
            harsh_limit=t.harshness_p90 + 1.0,
        )
        masked = a.masking.get("center_masked_pct", 0.0)
        ratio = a.masking.get("center_to_side_db", 20.0)
        sure = _ramp(self.voice, 0.15, 0.45)
        calm = _ramp(t.harshness_p90, 0.0, -6.0)
        if self.is_stereo and masked > 45 and sure > 0.3 and self.pre.correct >= 0.5:
            p["unmask"] = 1.0
            self.on("vocal", 0.7, "why.masked", pct=masked, ratio=ratio)
        presence = self.style("presence") * calm * max(sure, 0.35)
        unmask = self.style("unmask") * _ramp(ratio, 14, 4) * max(sure, 0.35)
        if presence > 0.2:
            p["presence"] = round(presence, 1)
            self.on("vocal", 0.8, "want.presence", gain=presence)
        if unmask > 0.2:
            p["unmask"] = round(max(p.get("unmask", 0.0), unmask), 1)
            self.on("vocal", 0.8, "want.unmask", gain=-unmask)
        self.off("vocal", "skip.vocal")

    def high(self) -> None:
        a, v, t = self.a, self.view, self.a.tone
        p, d = self.mods["high"].params, self.mods["high"].data
        d.update(harsh_limit=t.harshness_p90 - 0.5, top_hz=a.lossy.cutoff_hz or 22000.0)
        presence = v.mean(2500, 6300)
        if t.harshness_p90 > -2.5 and presence > 3.0:
            p["smooth"] = round(float(np.clip((t.harshness_p90 + 4.0) * 0.5, 1.0, 4.0)) * 4) / 4
            d["harsh_limit"] = min(d["harsh_limit"], t.harshness_p50 + 2.0)
            self.on("high", 0.8, "why.harsh", p90=t.harshness_p90, balance=presence)
        else:
            g = self.style("smooth") * _ramp(t.harshness_p90, -10, -3)
            if g > 0.3:
                p["smooth"] = round(g * 4) / 4
                self.on("high", 0.7, "want.smooth", gain=-g)
        air = self.style("air") * _ramp(v.mean(8000, 14000), 4, -4) * _ramp(t.harshness_p90, 1, -5)
        hiss = a.noise.confidence > 0.35 and a.loudness.integrated - a.noise.level_lufs < 50
        if self.style("air") and hiss:
            self.mods["high"].reasons.append(("limit.air_noise", {}))
        elif air > 0.2 and (a.lossy.cutoff_hz == 0 or a.lossy.cutoff_hz > 15000):
            p["air"] = round(air, 1)
            top = self._frames_db(a.spectral.band_avg, 9000, 16000)
            d["air_floor_db"] = self._stft_units(max(float(np.percentile(top, 25)), -95.0))
            self.on("high", 0.8, "want.air", gain=air)
        self.off("high", "skip.high")

    # --- dynamics, colour, space -------------------------------------------

    def dynamics(self) -> None:
        a = self.a
        dyn = a.dynamics
        p = self.mods["transient"].params
        if dyn.over_compressed and dyn.onset_rate > 0.8:
            amount = 1.0 + 1.5 * _ramp(dyn.plr, 9, 6)
            p.update(low=amount * 0.7, mid=amount, high=amount * 0.6)
            self.on("transient", 0.7, "why.squashed", plr=dyn.plr, dr=dyn.dr)
        elif self.style("attack") and dyn.onset_rate > 0.5:
            room = _ramp(dyn.attack_contrast_db, 11, 5)
            if room > 0.25:
                g = 1.6 * self.style("attack") * room
                p.update(low=g * 0.6, mid=g, high=g * 0.6)
                self.on("transient", 0.7, "want.attack", contrast=dyn.attack_contrast_db)
        self.off("transient", "skip.transient", contrast=dyn.attack_contrast_db)

        m = self.mods["dynamics"]
        night, glue = self.style("night"), self.style("glue")
        room = _ramp(dyn.plr, 9.5, 15.0)
        if night:
            m.params.update(ratio=2.2, max_gr=7.0, attack=15.0, release=280.0,
                            lift=round(2 + 6 * _ramp(a.loudness.lra, 3, 14), 1))  # fmt: skip
            self.on("dynamics", 0.9, "want.night", lra=a.loudness.lra)
            self._thresholds(m, 55)
        elif glue and room > 0.15:
            m.params.update(ratio=round(1.0 + 0.6 * glue * room + 0.15, 2), max_gr=round(1 + 2 * room, 1), release=200.0)
            self.on("dynamics", 0.8, "want.glue", plr=dyn.plr)
            self._thresholds(m, 78)
        else:
            self.off("dynamics", "skip.dynamics", plr=dyn.plr)

        if self.style("drive"):
            m = self.on("warmth", 0.8, "want.warmth")
            m.params["drive"] = self.style("drive")
            m.data["rms_db"] = a.loudness.integrated + 0.7
        else:
            self.off("warmth", "skip.warmth")

    def _thresholds(self, m: ModuleConfig, pct: float) -> None:
        """Per-band thresholds from the song's own band levels.

        ``band_avg`` is per-channel power; the compressor sums channels.
        """
        s = self.a.spectral
        edges = (20.0, *MultibandDynamics.CROSSOVERS, 20001.0)
        thr, floors, makeup = [], [], []
        ch = 10 * np.log10(self.a.channels)
        for lo, hi in zip(edges[:-1], edges[1:], strict=True):
            lv = self._frames_db(s.band_avg, lo, hi) + ch
            act = lv[lv > np.percentile(lv, 95) - 40]
            if act.size < 8:
                thr.append(0.0), floors.append(-70.0), makeup.append(0.0)
                continue
            t = float(np.percentile(act, pct))
            thr.append(t)
            floors.append(max(float(np.percentile(lv, 5)) - 3, self.a.loudness.integrated - 50))
            # Expected mean reduction, energy weighted: keeps the tonal balance.
            g = MultibandDynamics().gain_curve(act, t, floors[-1], m)
            w = 10 ** (act / 10)
            makeup.append(float(-10 * np.log10(np.sum(w * 10 ** (g / 10)) / np.sum(w))))
        base = float(np.mean(makeup))
        m.data.update(thresholds=thr, floors=floors, makeup=[x - base for x in makeup])

    def spatial(self) -> None:
        st = self.a.stereo
        if not self.is_stereo:
            self.off("spatial", "skip.spatial_mono")
            return
        p = self.mods["spatial"].params
        off = st.center_offset_db
        # A channel fault shifts the centre and the whole song alike. A centre that
        # is off while the song as a whole is level is the choice of the mixer.
        whole = st.balance_db * np.sign(off)
        if st.center_confidence > 0.4 and 0.4 < abs(off) < 4 and whole > 0.5 * abs(off):
            p["balance"] = round(float(np.sign(off) * min(abs(off), whole + 0.5, 2.5)), 2)
            self.on("spatial", 1.0, "why.balance", offset=off)
        if st.correlation_low5 < -0.35 or st.mono_loss_db < -3.6:
            cut = 1.5 + 2.0 * _ramp(st.mono_loss_db, -3.4, -8)
            p.update(width_mid=-round(cut, 2), width_high=-round(cut, 2))
            self.on("spatial", 0.9, "why.phase", corr=st.correlation_low5, loss=st.mono_loss_db)
        else:
            # Widening only where correlation shows headroom.
            room = _ramp(st.correlation, 0.35, 0.8) * _ramp(st.mono_loss_db, -2.8, -1.0)
            w = self.style("width") * room
            if w > 0.2:
                p.update(width_mid=round(w, 2), width_high=round(w * 1.3, 2))
                self.on("spatial", 0.8, "want.width", gain=w, corr=st.correlation)
            amb = self.style("ambience") * _ramp(st.correlation_low5, -0.2, 0.3)
            if amb > 0.25:
                p["depth"] = round(amb * 4) / 4
                self.on("spatial", 0.8, "want.ambience", gain=amb)
        self.off("spatial", "skip.spatial")

    def stems(self) -> None:
        q = getattr(self.sources, "quality", None)
        if q is None:
            self.off("stems", "skip.stems")
            return
        if not q.usable:
            self.off("stems", "skip.stems_quality", residual=q.residual_db)
            return
        p = self.mods["stems"].params
        focus = self.style("vocal_stem")
        voice, kick = q.has("vocals") and q.has("other"), q.has("drums") and q.has("bass")
        p.update(
            vocal_unmask=2.0 + focus if voice else 0.0,
            vocal_level=0.75 * focus if voice else 0.0,
            kick_bass=2.0 if kick else 0.0,
        )
        if voice or kick:
            self.on("stems", 0.8, "want.stems", residual=q.residual_db)
        else:
            self.off("stems", "skip.stems_empty")

    def mastering(self) -> None:
        a = self.a
        busy = any(m.enabled for k, m in self.mods.items() if k != "mastering")
        # Hot modern masters often pass 0 dBTP by a hair; that alone is no reason to touch them.
        over = a.true_peak_max > 0.5
        if self.pre.target_lufs is not None:
            m = self.on("mastering", 1.0, "want.master", target=self.pre.target_lufs)
        elif busy or over:
            m = self.on("mastering", 1.0, "why.true_peak" if over else "why.ceiling", peak=a.true_peak_max)
        else:
            self.off("mastering", "skip.mastering", peak=a.true_peak_max)
            return
        m.params["max_gr"] = self.pre.max_gr


def section_automation(a: Analysis, plan: Plan) -> list[tuple[float, float, dict[str, float]]]:
    """Scale a few modules per section when the sections really differ."""
    if len(a.sections) < 2:
        return []
    dur = np.array([s.end - s.start for s in a.sections])
    loud = np.array([s.loudness for s in a.sections])
    ref = float(np.average(loud, weights=dur))
    harsh = float(np.average([s.harshness for s in a.sections], weights=dur))
    low = float(np.average([s.low_ratio for s in a.sections], weights=dur))
    out = []
    for s in a.sections:
        f: dict[str, float] = {}
        if plan.modules["high"].enabled:
            f["high"] = float(np.clip(1 + (s.harshness - harsh) / 8, 0.6, 1.3))
        if plan.modules["denoise"].enabled:  # loud music masks noise; spare its detail
            f["denoise"] = float(np.clip(1 - (s.loudness - ref) / 16, 0.6, 1.2))
        if plan.modules["bass"].enabled and plan.modules["bass"].params.get("mud"):
            f["bass"] = float(np.clip(1 + (s.low_ratio - low) / 14, 0.75, 1.2))
        if plan.modules["transient"].enabled:  # quiet sections keep their softness
            f["transient"] = float(np.clip(1 + (s.loudness - ref) / 14, 0.5, 1.1))
        out.append((s.start, s.end, {k: round(v, 3) for k, v in f.items()}))
    varied = {k for _, _, f in out for k in f if max(q[2][k] for q in out) - min(q[2][k] for q in out) > 0.1}
    return [(s, e, {k: v for k, v in f.items() if k in varied}) for s, e, f in out] if varied else []


def build_plan(a: Analysis, preset: str = "auto", intensity: float = 0.5, stems=None) -> Plan:
    pre = PRESETS[preset]
    if a.silent:
        plan = Plan(preset, intensity, modules={k: ModuleConfig(k) for k in ORDER})
        plan.notes.append(("note.silent", {}))
        return plan
    b = _Builder(a, pre, stems)
    if a.duration < SHORTEST:  # too little music to judge its tone or dynamics
        b.repairs()
        b.mastering()
        plan = Plan(preset, intensity, modules=b.mods, target_lufs=pre.target_lufs)
        plan.notes.append(("note.short", {"seconds": SHORTEST}))
        return plan
    b.repairs()
    b.restoration()
    b.stems()
    b.tone()
    b.bass()
    b.vocal()
    b.high()
    b.dynamics()
    b.spatial()
    b.mastering()
    plan = Plan(preset, intensity, modules=b.mods, target_lufs=pre.target_lufs)
    plan.automation = section_automation(a, plan)
    return plan


# Modules whose controls all rest at zero would do nothing when switched on by hand.
# They start gently instead; every value stays visible and adjustable, and the guard still applies.
STARTING_POINT = {
    "bass": {"mud": 1.0, "punch": 1.0},
    "vocal": {"presence": 1.0, "deess": 2.0},
    "high": {"smooth": 1.0, "air": 0.8},
    "spatial": {"width_mid": 1.0, "width_high": 1.0},
}


def prepare_manual(plan: Plan, a: Analysis, key: str) -> None:
    """Fill in song-specific data when an expert switches on a module the planner skipped."""
    m = plan.modules[key]
    d, p = m.data, m.params
    start = STARTING_POINT.get(key, {})
    if not any(p.get(k) for k in start):
        p.update(start)
    if key == "dc":
        d.setdefault("offset", a.time.dc.tolist())
    elif key == "declip":
        peak = [(10 ** (v / 20) * 0.999,) * 2 for v in a.sample_peak]
        found = any(q or r for q, r in a.clipping.levels)
        d.setdefault("levels", a.clipping.levels if found else peak)
    elif key == "declick":
        d.setdefault("events", a.clicks.events)
    elif key == "dehum":
        d.setdefault("track", a.hum.track)
    elif key == "denoise":
        d.setdefault("psd", a.noise.psd)
        d.setdefault("trust", a.noise.trust)
        d.setdefault("freqs", a.spectral.freqs)
    elif key == "artifacts":
        d.setdefault("top_hz", a.lossy.cutoff_hz or 16000.0)
    elif key == "extension":
        d.setdefault("cutoff_hz", a.lossy.cutoff_hz)
    elif key == "warmth":
        d.setdefault("rms_db", a.loudness.integrated + 0.7)
        p.setdefault("drive", 2.0)
    elif key == "dynamics" and "thresholds" not in d:
        _Builder(a, PRESETS[plan.preset])._thresholds(m, 75)
    elif key == "dynamic_eq":
        # Switched on by hand: also correct what lies inside the tolerance of the automatic mode.
        v = tonal_view(a)
        v.tolerance = v.tolerance * 0.3
        curve = v.correction(0.5, a.lossy.cutoff_hz or 20000.0, False, np.zeros(v.freqs.size, bool))
        d["curve_db"] = np.interp(np.log2(GRID_FREQS), np.log2(v.freqs), curve)
        d["limit_db"] = d.get("usual_db", d.get("limit_db"))
        p["resonance_cut"] = 2.0
    elif key == "vocal":
        d["sib_limit"] = a.tone.sibilance_p75 + 3.0
    elif key == "high":
        top = a.spectral.band_avg[:, (a.spectral.centres > 9000) & (a.spectral.centres < 16000)].sum(axis=1)
        d.setdefault("air_floor_db", 60.2 + float(np.percentile(10 * np.log10(top + 1e-12), 25)))

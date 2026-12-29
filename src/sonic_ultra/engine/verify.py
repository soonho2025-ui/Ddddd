"""Checks on the finished render. A failed check names the modules to back off."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..analysis.analyzer import Analysis
from ..core.audio import AudioStore
from ..core.job import Progress
from .pipeline import MODULES, ORDER, Plan, render
from .presets import PRESETS
from .quality import Reference, alignment


@dataclass
class Check:
    key: str
    passed: bool
    value: float
    limit: float
    unit: str = ""
    blame: tuple[str, ...] = ()


@dataclass
class Verification:
    checks: list[Check]
    lag: int
    delta_gain: float  # least-squares gain for the difference monitor
    band_freqs: np.ndarray
    band_change: np.ndarray

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    def failed(self) -> list[Check]:
        return [c for c in self.checks if not c.passed]


def _sample(store: AudioStore, seconds: float = 40.0) -> list[tuple[int, int]]:
    """Up to four evenly spread windows; the whole file when it is short."""
    n = int(seconds * store.sr / 4)
    if store.frames <= 4 * n:
        return [(0, store.frames)]
    starts = np.linspace(0.05, 0.9, 4) * (store.frames - n)
    return [(int(s), int(s) + n) for s in starts]


def verify(source: AudioStore, output: AudioStore, before: Analysis, after: Analysis, plan: Plan,
           progress: Progress | None = None) -> Verification:  # fmt: skip
    progress = progress or Progress()
    pre = PRESETS.get(plan.preset, PRESETS["auto"])
    ceiling = plan.modules["mastering"].params.get("ceiling", -1.0)
    checks: list[Check] = []

    finite = all(np.isfinite(output.data[a : a + (1 << 20)]).all() for a in range(0, output.frames, 1 << 20))
    checks.append(Check("finite", finite, 0.0 if finite else 1.0, 0.0))
    same = output.frames == source.frames and output.channels == source.channels and output.sr == source.sr
    checks.append(Check("format", same, float(output.frames - source.frames), 0.0, "samples"))
    if not finite or not same:
        return Verification(checks, 0, 1.0, np.zeros(0), np.zeros(0))

    if plan.modules["mastering"].enabled:
        checks.append(Check("true_peak", after.true_peak_max <= ceiling + 0.05, after.true_peak_max, ceiling, "dBTP", ("mastering",)))
    new_clip = after.clipping.runs - before.clipping.runs
    chance = 2.0 + source.duration / 60  # a few equal neighbouring samples occur in any music
    checks.append(Check("clipping", new_clip <= chance, float(max(0, new_clip)), chance, "", ("mastering",)))

    # Removed hiss, hum and clicks also lower a band. The tone of the music is
    # therefore judged against the repaired signal, not against the damage.
    repair = [k for k in ORDER if MODULES[k].group == "restore" and k != "extension" and plan.effective(k) > 0]
    comps, tones = [], []
    for i, (s, e) in enumerate(_sample(source)):
        ref = Reference(source.read(s, e), source.sr)
        if ref.loud > -60:
            y = output.read(s, e)
            comps.append(ref.compare(y))
            if repair:
                with_repair = render(source, plan, repair, s, e, progress=Progress(cancel=progress.cancel))
                tones.append(Reference(with_repair.read(0, e - s), source.sr).compare(y))
                with_repair.close()
            else:
                tones.append(comps[-1])
        progress.report((i + 1) / 5)
    bands = np.mean([c.band_change for c in comps], axis=0) if comps else np.zeros(1)
    freqs = comps[0].band_freqs if comps else np.zeros(1)
    generated = plan.effective("extension") > 0
    cutoff = before.lossy.cutoff_hz if generated else 1e9
    zone = (freqs >= 40) & (freqs <= min(16000.0, cutoff * 0.9))
    if comps and zone.any():
        tone = np.mean([c.band_change for c in tones], axis=0)
        peak = float(np.abs(tone[zone]).max())
        low = float(tone[(freqs >= 40) & (freqs <= 160)].max(initial=0.0))
        tone_mods = ("dynamic_eq", "bass", "high", "vocal", "dynamics")
        checks.append(Check("balance", peak <= pre.max_band_change, peak, pre.max_band_change, "dB", tone_mods))
        checks.append(Check("bass_boost", low <= 4.0, low, 4.0, "dB", ("bass", "dynamic_eq", "dynamics")))
        added = float(max(c.added_db for c in tones))
        checks.append(Check("distortion", added <= -22.0, added, -22.0, "dB", ("warmth", "bass", "dynamics", "transient", "extension")))

    loss = before.dynamics.plr - after.dynamics.plr
    # Lowering an over-the-top true peak to the ceiling costs PLR without touching the music.
    allowed = pre.max_crest_loss + pre.max_gr + max(0.0, before.true_peak_max - ceiling) * 0.5
    if plan.effective("declick") > 0:  # the removed clicks were the peaks
        allowed += 15.0
    checks.append(Check("dynamics", loss <= allowed, loss, allowed, "dB", ("dynamics", "warmth", "mastering")))
    if source.channels == 2:
        mono = before.stereo.mono_loss_db - after.stereo.mono_loss_db
        checks.append(Check("mono", mono <= 1.0, mono, 1.0, "dB", ("spatial", "vocal")))
        corr = before.stereo.correlation_low5 - after.stereo.correlation_low5
        checks.append(Check("phase", corr <= 0.25, corr, 0.25, "", ("spatial", "vocal")))
    if before.noise.confidence > 0.35 and after.noise.confidence > 0.35:
        rel = (after.noise.level_lufs - after.loudness.integrated) - (before.noise.level_lufs - before.loudness.integrated)
        checks.append(Check("noise", rel <= 2.0, rel, 2.0, "dB", ("high", "dynamics", "dynamic_eq")))

    s = max(0, source.frames // 2 - source.sr * 5)
    lag, _ = alignment(source.read(s, s + source.sr * 10), output.read(s, s + source.sr * 10))
    checks.append(Check("alignment", lag == 0, float(lag), 0.0, "samples"))
    num = den = 0.0
    for a in range(0, source.frames, 1 << 19):
        x = np.asarray(source.data[a : a + (1 << 19)], np.float64)
        y = np.asarray(output.data[a : a + (1 << 19)], np.float64)
        num += float((x * y).sum())
        den += float((x * x).sum())
    progress.report(1.0)
    return Verification(checks, lag, num / den if den else 1.0, freqs, bands)

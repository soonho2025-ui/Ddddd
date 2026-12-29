"""Finds how far each module may go on *this* song.

Representative excerpts are pushed through the chain module by module. Each
module is rendered at full strength and blended back in steps; the largest
blend whose measured side effects stay inside the limits becomes ``safe_max``.
The strength slider ends there, so "100 %" means "as much as this recording
tolerates", never "everything at maximum".
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from ..analysis.analyzer import Analysis
from ..core.audio import AudioStore
from ..core.job import Progress
from ..dsp.base import ChunkContext
from ..dsp.stft import rate_factor
from .pipeline import GRID, MODULES, ORDER, ChunkLayout, Plan
from .presets import PRESETS
from .quality import Comparison, Reference, loudness_of, musical_noise_ratio

STEPS = (1.0, 0.85, 0.7, 0.55, 0.4, 0.28, 0.18)


@dataclass(frozen=True)
class Limits:
    """Per-module side-effect limits (dB unless noted), loudness matched."""

    boost_low: float = 3.0  # below 160 Hz
    boost_mid: float = 2.0
    boost_high: float = 2.0  # above 6 kHz
    cut: float = 3.5
    crest_loss: float = 0.8
    crest_gain: float = 3.0
    mono: float = 0.6
    corr: float = 0.12
    added: float = -34.0
    detail: float = -1.5


LIMITS: dict[str, Limits] = {
    "dc": Limits(added=0),
    # A repaired peak is new information by definition; crest must rise, not fall.
    "declip": Limits(added=-14, crest_gain=7.0, crest_loss=0.2),
    "declick": Limits(added=-12, crest_loss=12.0),
    "dehum": Limits(cut=20.0, added=-20),
    "denoise": Limits(cut=2.0, added=-36, detail=-3.5, corr=0.2),
    "artifacts": Limits(added=-36, cut=1.0),
    "extension": Limits(added=-30, boost_high=30.0),
    "stems": Limits(added=-24),
    "dynamic_eq": Limits(cut=4.0),
    "bass": Limits(added=-26, boost_low=3.0, cut=30.0, corr=0.4, mono=0.6),
    "vocal": Limits(added=-32),
    "high": Limits(added=-34, boost_high=2.2),
    "transient": Limits(added=-28, crest_gain=2.5),
    "dynamics": Limits(added=-26, crest_loss=2.5),
    "warmth": Limits(added=-36, crest_loss=1.2),
    "spatial": Limits(mono=0.8, corr=0.15),
}


@dataclass
class GuardFinding:
    module: str
    safe_max: float
    limiting: str | None  # which limit stopped it, None at full range
    value: float = 0.0
    limit: float = 0.0


def violations(c: Comparison, lim: Limits) -> list[tuple[str, float, float]]:
    out = []

    def check(name, value, limit, high=True):
        if (value > limit) if high else (value < limit):
            out.append((name, float(value), float(limit)))

    check("boost_low", c.band_max(30, 160), lim.boost_low)
    check("boost_mid", c.band_max(161, 5999), lim.boost_mid)
    check("boost_high", c.band_max(6000, 20000), lim.boost_high)
    check("cut", -c.band_min(40, 16000), lim.cut)
    check("crest_loss", -c.crest_change, lim.crest_loss)
    check("crest_gain", c.crest_change, lim.crest_gain)
    check("mono", -c.mono_loss_change, lim.mono)
    check("corr", -c.correlation_change, lim.corr)
    check("added", c.added_db, lim.added)
    check("detail", c.detail_loss_db, lim.detail, high=False)
    return out


def pick_excerpts(a: Analysis, frames: int, sr: int, seconds: float = 7.0) -> list[tuple[int, int]]:
    """Loudest, median and quiet-but-active passages, on the render grid."""
    grid = GRID * rate_factor(sr)
    length = max(grid, int(round(seconds * sr / grid)) * grid)
    if frames <= length * 3:
        return [(0, frames)]
    st = a.loudness.short_term
    active = np.flatnonzero(st > a.loudness.integrated - 20)
    if active.size == 0:
        return [(0, min(frames, length))]
    order = active[np.argsort(st[active])]
    picks: list[tuple[int, int]] = []
    clip_at = [int(np.argmax(a.clipping.density)) * 10] if a.clipping.runs else []
    for i in [*clip_at, int(order[-1]), int(order[order.size // 2]), int(order[order.size // 12])]:
        s = int(i * sr / 10) // grid * grid
        s = max(0, min(s, (frames - length) // grid * grid))
        if all(abs(s - q[0]) >= length for q in picks):
            picks.append((s, min(frames, s + length)))
    return picks[:3]


def calibrate(
    source: AudioStore, a: Analysis, plan: Plan, stems=None, progress: Progress | None = None
) -> list[GuardFinding]:
    """Set ``safe_max`` on every enabled module and lower or disable where needed."""
    progress = progress or Progress()
    sr = source.sr
    lay = ChunkLayout.for_rate(sr)
    ranges = pick_excerpts(a, source.frames, sr)
    state = []
    for s, e in ranges:
        lo, hi = max(0, s - lay.pre), min(source.frames, e + lay.post)
        ctx = ChunkContext(sr, lo, source.frames, {}, stems, slice(s - lo, e - lo))
        state.append((source.read(lo, hi), ctx))
    findings = []
    keys = [k for k in ORDER if k != "mastering" and plan.modules[k].enabled]
    preset = PRESETS.get(plan.preset)
    with ThreadPoolExecutor(max(1, len(state))) as pool:
        for n, key in enumerate(keys):
            progress.report(n / max(1, len(keys)))
            cfg, mod = plan.modules[key], MODULES[key]
            wet = list(pool.map(lambda q: mod.process(q[0], q[1], cfg), state))  # noqa: B023
            if all(w is q[0] for w, q in zip(wet, state, strict=True)):
                continue
            lim = _limits_for(key, preset)
            refs = list(pool.map(lambda q: Reference(q[0][:, q[1].core], sr), state))
            finding = GuardFinding(key, 0.0, None)
            first: tuple[str, float, float] | None = None
            for step in STEPS:
                def bad(i, step=step, refs=refs, wet=wet, key=key, lim=lim):
                    x, ctx = state[i]
                    y = x + step * (wet[i] - x)
                    v = violations(refs[i].compare(y[:, ctx.core]), lim)
                    if key == "denoise":
                        r = musical_noise_ratio(x[:, ctx.core], y[:, ctx.core], sr)
                        if r > 1.8:
                            v.append(("musical_noise", r, 1.8))
                    return v

                worst = [v for vs in pool.map(bad, range(len(state))) for v in vs]
                if not worst:
                    finding.safe_max = step
                    break
                first = first or max(worst, key=lambda v: abs(v[1] - v[2]) / (abs(v[2]) + 1))
            if first:
                finding.limiting, finding.value, finding.limit = first
            cfg.safe_max = finding.safe_max
            if finding.safe_max == 0.0:
                cfg.enabled = False
                cfg.disabled_reason = ("guard.disabled", {"what": finding.limiting, "value": finding.value, "limit": finding.limit})
            findings.append(finding)
            eff = min(cfg.strength, cfg.safe_max) if cfg.enabled else 0.0
            if eff > 0:
                state = [(x + eff * (w - x), c) for (x, c), w in zip(state, wet, strict=True)]
    progress.report(1.0)
    return findings


def _limits_for(key: str, preset) -> Limits:
    lim = LIMITS[key]
    if preset is not None and key == "dynamics" and preset.max_crest_loss > lim.crest_loss:
        return Limits(**{**lim.__dict__, "crest_loss": preset.max_crest_loss, "boost_low": 5.0, "boost_mid": 4.0,
                         "boost_high": 5.0, "cut": 6.0, "detail": -6.0})  # fmt: skip
    return lim


def estimate_loudness(source: AudioStore, start: int, stop: int) -> float:
    return loudness_of(source.read(start, stop), source.sr)

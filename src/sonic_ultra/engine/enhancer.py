"""The ten-step automatic workflow, from analysis to a verified master."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..analysis import loudness
from ..analysis.analyzer import Analysis, analyze
from ..core.audio import AudioStore
from ..core.job import Progress
from . import guard, planner, verify
from .pipeline import MODULES, ORDER, Plan, render
from .reference import ReferenceProfile, apply_reference

MAX_READJUST = 2


@dataclass
class ModuleOverride:
    enabled: bool | None = None
    strength: float | None = None
    params: dict[str, float] = field(default_factory=dict)


@dataclass
class EnhanceOptions:
    preset: str = "auto"
    intensity: float = 0.5
    ceiling_dbtp: float = -1.0
    target_lufs: float | None = None  # overrides the preset
    max_gr: float | None = None
    use_stems: bool = False
    unlock_safety: bool = False
    reference: ReferenceProfile | None = None
    reference_amount: float = 0.5
    overrides: dict[str, ModuleOverride] = field(default_factory=dict)


@dataclass
class EnhanceResult:
    plan: Plan
    output: AudioStore
    before: Analysis
    after: Analysis
    no_action: bool = False
    verification: verify.Verification | None = None
    findings: list[guard.GuardFinding] = field(default_factory=list)
    adjustments: list[tuple[str, float, str]] = field(default_factory=list)  # module, new strength, check
    meters: dict[str, float] = field(default_factory=dict)
    gain_original: float = 0.0  # dB, playback gains that equalise loudness
    gain_enhanced: float = 0.0

    @property
    def generated_db(self) -> float | None:
        """Synthesised content relative to the whole signal, or None when there is none."""
        gen = sum(v * self.plan.effective(k.split(".")[0]) ** 2 for k, v in self.meters.items() if k.endswith(".generated"))
        ref = max((v for k, v in self.meters.items() if k.endswith(".reference")), default=0.0)
        return float(10 * np.log10(gen / ref)) if gen > 0 and ref > 0 else None


def matched_gains(before: float, after: float) -> tuple[float, float]:
    """Attenuate the louder version. Boosting the quieter one could clip."""
    d = after - before
    return (0.0, -d) if d > 0 else (d, 0.0)


def make_plan(
    source: AudioStore,
    a: Analysis,
    opt: EnhanceOptions,
    stems=None,
    progress: Progress | None = None,
    calibrate: bool = True,
) -> tuple[Plan, list[guard.GuardFinding]]:
    """Steps 2-5: find causes, choose modules, set conservative and safe amounts."""
    progress = progress or Progress()
    plan = planner.build_plan(a, opt.preset, opt.intensity, stems)
    plan.unlock_safety = opt.unlock_safety
    if opt.reference is not None and not a.silent:
        apply_reference(plan, a, opt.reference, opt.reference_amount)
    for key, o in opt.overrides.items():
        m = plan.modules[key]
        if o.enabled and not m.enabled:
            planner.prepare_manual(plan, a, key)
        m.params.update(o.params)
        if o.strength is not None:
            m.strength = float(np.clip(o.strength, 0, 1))
        if o.enabled is not None:
            if o.enabled and not m.enabled:
                if o.strength is None:
                    m.strength = 0.7
                m.reasons.append(("why.manual", {}))
            m.enabled = o.enabled
            if not o.enabled:
                m.disabled_reason = ("skip.manual", {})
    busy = any(plan.modules[k].enabled for k in ORDER if k != "mastering")
    master = plan.modules["mastering"]
    manual = opt.overrides.get("mastering")
    if (busy or opt.target_lufs is not None) and not master.enabled and not (manual and manual.enabled is False):
        master.enabled, master.strength = True, 1.0
        master.reasons.append(("why.ceiling", {"peak": a.true_peak_max}))
    master.params["ceiling"] = opt.ceiling_dbtp
    if opt.max_gr is not None:
        master.params["max_gr"] = opt.max_gr
    if opt.target_lufs is not None:
        plan.target_lufs = opt.target_lufs
    findings = guard.calibrate(source, a, plan, stems, progress) if calibrate and busy else []
    return plan, findings


def render_master(
    source: AudioStore, a: Analysis, plan: Plan, stems=None, progress: Progress | None = None, meters: dict | None = None
) -> AudioStore:
    """Render every module, then set the gain from the measured loudness and limit."""
    progress = progress or Progress()
    chain = [k for k in ORDER if k != "mastering"]
    mid = render(source, plan, chain, stems=stems, progress=progress.sub(0, 0.7), meters=meters)
    m = plan.modules["mastering"]
    if not m.enabled:
        return mid
    ceiling = m.params.get("ceiling", -1.0)
    max_gr = m.params.get("max_gr", 3.0)
    explicit = m.params.get("target_lufs", 0.0)
    target = explicit if explicit < 0 else plan.target_lufs if plan.target_lufs is not None else a.loudness.integrated
    level = loudness.measure(mid, progress=progress.sub(0.7, 0.76)).integrated
    peak = float(loudness.true_peak(mid).max())
    gain = target - level
    gain -= max(0.0, peak + gain - ceiling - max_gr)
    out = None
    try:
        for attempt in range(2):
            m.data["gain_db"] = float(gain)
            out = render(mid, plan, ["mastering"], progress=progress.sub(0.76 + 0.12 * attempt, 0.88 + 0.12 * attempt), meters=meters)
            error = target - loudness.measure(out).integrated
            room = ceiling + max_gr - (peak + gain)
            step = min(error, room)
            if abs(step) < 0.1:
                break
            if attempt == 0:
                gain += step
                out.close()
    finally:
        mid.close()
    progress.report(1.0)
    return out


def enhance(
    source: AudioStore,
    a: Analysis,
    opt: EnhanceOptions,
    stems=None,
    progress: Progress | None = None,
    plan: Plan | None = None,
    findings: list[guard.GuardFinding] | None = None,
) -> EnhanceResult:
    """Steps 2-10. Pass an existing ``plan`` to re-render after moving a control."""
    progress = progress or Progress()
    if plan is None:
        plan, findings = make_plan(source, a, opt, stems, progress.sub(0, 0.2, "step.plan"))
    if plan.is_bypass() or a.silent:
        return EnhanceResult(plan, source, a, a, no_action=True, findings=findings or [])

    adjustments: list[tuple[str, float, str]] = []
    for attempt in range(MAX_READJUST + 1):
        meters: dict[str, float] = {}
        out = render_master(source, a, plan, stems, progress.sub(0.2, 0.72, "step.render"), meters)
        try:
            after = analyze(out, None, progress.sub(0.72, 0.92, "step.compare"))
            after.lossy.codec_known = a.lossy.codec_known
            result = verify.verify(source, out, a, after, plan, progress.sub(0.92, 1.0, "step.verify"))
        except BaseException:
            out.close()
            raise
        failed = [c for c in result.failed() if c.blame]
        if not failed or attempt == MAX_READJUST or plan.unlock_safety:
            break
        changed = False
        for c in failed:
            for key in c.blame:
                m = plan.modules[key]
                if key == "mastering" or plan.effective(key) <= 0:
                    continue
                m.strength *= 0.6
                m.safe_max *= 0.6
                if m.strength < 0.1:
                    m.enabled = False
                    m.disabled_reason = ("guard.disabled", {"what": c.key, "value": c.value, "limit": c.limit})
                adjustments.append((key, m.strength if m.enabled else 0.0, c.key))
                changed = True
        if not changed:
            break
        out.close()
        progress.cancel.check()

    for key, m in plan.modules.items():
        m.idle = key != "mastering" and plan.effective(key) > 0 and not meters.get(f"{key}.touched")
    g_o, g_e = matched_gains(a.loudness.integrated, after.loudness.integrated)
    progress.report(1.0)
    return EnhanceResult(plan, out, a, after, False, result, findings or [], adjustments, meters, g_o, g_e)


__all__ = ["MODULES", "EnhanceOptions", "EnhanceResult", "ModuleOverride", "enhance", "make_plan", "matched_gains", "render_master"]

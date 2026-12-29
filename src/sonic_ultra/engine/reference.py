"""Reference mastering: borrow the balance of another record, not its identity.

Only slow, broad properties are compared: third-octave balance, width per
range and dynamics. Differences are smoothed over an octave, applied in part,
and capped, so the song moves toward the reference without imitating it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..analysis.analyzer import Analysis
from ..dsp.bands import smooth_octaves
from .pipeline import Plan


@dataclass
class ReferenceProfile:
    name: str
    freqs: np.ndarray
    level: np.ndarray  # third-octave dB
    integrated: float
    plr: float
    lra: float
    side_by_zone: dict[str, float] = field(default_factory=dict)
    stereo: bool = True
    top_hz: float = 20000.0

    @classmethod
    def from_analysis(cls, a: Analysis, name: str) -> ReferenceProfile:
        return cls(
            name, a.tone.third_freqs.copy(), a.tone.third_db.copy(), a.loudness.integrated, a.dynamics.plr,
            a.loudness.lra, dict(a.stereo.side_by_zone), a.stereo.is_stereo and not a.stereo.dual_mono,
            a.lossy.cutoff_hz or 20000.0,
        )  # fmt: skip


def reference_curve(a: Analysis, ref: ReferenceProfile, amount: float, max_db: float = 4.0) -> tuple[np.ndarray, np.ndarray]:
    """Correction (third-octave centres, dB) that moves the song toward ``ref``."""
    f = a.tone.third_freqs
    target = np.interp(np.log2(f), np.log2(ref.freqs), ref.level)
    diff = target - a.tone.third_db
    core = (f >= 160) & (f <= 5000)
    diff -= np.median(diff[core])
    diff = smooth_octaves(f, diff, 1.0)
    curve = np.clip(diff * amount, -max_db, max_db)
    top = min(ref.top_hz, a.lossy.cutoff_hz or 20000.0) * 0.9
    curve = np.where((f < 35) | (f > min(top, 16000)), 0.0, curve)
    # Do not lift bands that are practically empty in the song.
    empty = a.tone.third_db < a.tone.third_db.max() - 60
    curve = np.where(empty & (curve > 0), 0.0, curve)
    return f, smooth_octaves(f, curve, 0.7)


def apply_reference(plan: Plan, a: Analysis, ref: ReferenceProfile, amount: float) -> None:
    amount = float(np.clip(amount, 0.0, 1.0))
    if amount <= 0:
        return
    f, curve = reference_curve(a, ref, amount)
    m = plan.modules["dynamic_eq"]
    grid = m.data["curve_freqs"]
    # The reference replaces the generic tonal corridor as the target.
    m.data["curve_db"] = np.interp(np.log2(grid), np.log2(f), curve)
    i = int(np.argmax(np.abs(curve)))
    if abs(curve[i]) > 0.3:
        m.enabled, m.strength = True, 0.9
        m.disabled_reason = None
        m.reasons.append(("why.reference", {"freq": float(f[i]), "gain": float(curve[i])}))

    if ref.stereo and a.stereo.is_stereo and not a.stereo.dual_mono:
        s = plan.modules["spatial"]
        d = {}
        for zone, key in (("mid", "width_mid"), ("brilliance", "width_high")):
            if zone in ref.side_by_zone and zone in a.stereo.side_by_zone and a.stereo.side_by_zone[zone] > -40:
                d[key] = round(float(np.clip((ref.side_by_zone[zone] - a.stereo.side_by_zone[zone]) * 0.4 * amount, -2.0, 2.0)), 2)
        if any(abs(v) > 0.3 for v in d.values()):
            s.params.update(d)
            s.enabled, s.strength = True, max(s.strength, 0.8)
            s.disabled_reason = None
            s.reasons.append(("why.reference_width", {"gain": max(d.values(), key=abs)}))

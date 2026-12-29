"""Long-term tonal balance: where is the song, relative to where songs live?

The reference curve follows the average third-octave balance reported for
commercial recordings (about -2 dB/octave from 100 Hz to 4 kHz in constant-
percentage bands, steeper above). It is an engineering heuristic, not a goal:
the corridor around it is wide, only the part of a deviation that leaves the
corridor counts, and only a share of that is corrected.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..analysis.analyzer import Analysis
from ..dsp.bands import smooth_octaves

_REF = {
    25: -8.0, 32: -3.0, 40: 2.0, 50: 5.5, 63: 7.5, 80: 8.0, 100: 7.5, 125: 6.8, 160: 6.0, 200: 5.2, 250: 4.5,
    315: 3.8, 400: 3.0, 500: 2.2, 630: 1.4, 800: 0.6, 1000: 0.0, 1250: -0.8, 1600: -1.6, 2000: -2.4, 2500: -3.4,
    3150: -4.4, 4000: -5.6, 5000: -7.2, 6300: -9.0, 8000: -11.0, 10000: -13.2, 12500: -16.0, 16000: -21.0, 20000: -30.0,
}  # fmt: skip
_TOL = {25: 14.0, 50: 10.0, 80: 7.0, 160: 6.0, 1000: 5.0, 4000: 6.0, 10000: 8.0, 16000: 11.0, 20000: 20.0}


def _curve(table: dict, freqs: np.ndarray) -> np.ndarray:
    return np.interp(np.log2(freqs), np.log2(np.array(list(table), float)), list(table.values()))


@dataclass
class TonalView:
    freqs: np.ndarray  # third-octave centres
    level: np.ndarray  # song, aligned to the reference
    reference: np.ndarray
    tolerance: np.ndarray
    deviation: np.ndarray  # level - reference

    def mean(self, lo: float, hi: float) -> float:
        sel = (self.freqs >= lo) & (self.freqs <= hi)
        return float(self.deviation[sel].mean()) if sel.any() else 0.0

    def correction(self, share: float, lossy_top: float, allow_bass_lift: bool, floor_db: np.ndarray) -> np.ndarray:
        """Broad correction in dB for the part outside the corridor."""
        dev = smooth_octaves(self.freqs, self.deviation, 1.0)
        out = np.where(dev > self.tolerance, dev - self.tolerance, np.where(dev < -self.tolerance, dev + self.tolerance, 0))
        curve = np.clip(-out * share, -3.0, 2.0)
        curve = np.where((self.freqs < 120) & (curve > 0) & (not allow_bass_lift), 0.0, curve)
        # Never lift bands that hold noise or that an encoder emptied.
        curve = np.where((self.freqs > lossy_top * 0.9) & (curve > 0), 0.0, curve)
        curve = np.where(floor_db & (curve > 0), 0.0, curve)
        curve = np.where((self.freqs < 35) | (self.freqs > 17000), 0.0, curve)
        return smooth_octaves(self.freqs, curve, 0.8)


def tonal_view(a: Analysis) -> TonalView:
    f, lv = a.tone.third_freqs, a.tone.third_db
    ref, tol = _curve(_REF, f), _curve(_TOL, f)
    core = (f >= 200) & (f <= 4000)
    offset = np.median((lv - ref)[core])
    level = lv - offset
    return TonalView(f, level, ref, tol, level - ref)

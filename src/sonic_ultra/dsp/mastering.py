"""Final stage: static gain and a true-peak limiter."""

from __future__ import annotations

import numpy as np
from scipy import signal
from scipy.ndimage import minimum_filter1d

from ..analysis.loudness import _tp_filter, oversampling_factor
from ..core.jit import jit
from .base import DspModule, ParamSpec


@jit
def _release(need, fast, slow):
    """Program-dependent release on the gain reduction (positive dB).

    Short peaks recover quickly. Sustained reduction charges a slow follower,
    so dense passages do not pump.
    """
    n = need.shape[0]
    out = np.empty(n)
    a = 0.0
    b = 0.0
    for i in range(n):
        v = need[i]
        a = v if v > a else a * fast
        target = 0.75 * a
        b = b + (target - b) * (1.0 - slow) if target > b else b * slow
        r = a if a > b else b
        out[i] = r if r > v else v
    return out


def limiter_gain(x: np.ndarray, sr: int, ceiling: float, lookahead_ms: float, release_ms: float) -> np.ndarray | None:
    """Per-sample gain that keeps the oversampled waveform under ``ceiling``.

    The required gain is held over the look-ahead window and then averaged with
    a window of the same length. Every averaged value is a mean of values that
    are each low enough for the peak, so the result can never exceed it.
    """
    up = oversampling_factor(sr)  # same grid as the meter that checks the result
    if np.abs(x).max() * 2.0 < ceiling:
        return None
    h = _tp_filter(up)
    os = np.abs(signal.upfirdn(h, x, up=up, axis=-1))
    half = (h.size - 1) // 2
    n = x.shape[1]
    os = os[:, half : half + n * up].max(axis=0)
    if os.size < n * up:
        os = np.pad(os, (0, n * up - os.size))
    pk = os.reshape(n, up).max(axis=1)
    pk = np.maximum(pk, np.abs(x).max(axis=0))
    pk[1:] = np.maximum(pk[1:], pk[:-1])  # inter-sample peak belongs to both neighbours
    if pk.max() <= ceiling:
        return None
    need = 20 * np.log10(np.maximum(pk / ceiling, 1.0))
    size = 2 * max(8, int(lookahead_ms * 1e-3 * sr)) + 1
    held = -minimum_filter1d(-need, size, mode="nearest")
    rel = _release(held, float(np.exp(-1 / (0.35 * release_ms * 1e-3 * sr))), float(np.exp(-1 / (2.5 * release_ms * 1e-3 * sr))))
    w = np.hanning(size + 2)[1:-1]
    w /= w.sum()
    g = signal.oaconvolve(np.pad(10 ** (-rel / 20), size // 2, mode="edge"), w, mode="valid")
    return np.minimum(g, 1.0)


class Mastering(DspModule):
    """Loudness gain and limiting. Not blended: it is the last safety stage.

    ``data["gain_db"]`` is computed from the measured loudness of the processed
    song. By default the target is the loudness of the *original*: the module
    does not make things louder to impress.
    """

    key = "mastering"
    group = "master"
    specs = (
        ParamSpec("target_lufs", 0.0, -30.0, 0.0, 0.5, "LUFS"),  # 0 = keep original loudness
        ParamSpec("ceiling", -1.0, -6.0, 0.0, 0.1, "dBTP"),
        ParamSpec("max_gr", 3.0, 0.0, 8.0, 0.5, "dB"),
        ParamSpec("lookahead", 3.0, 1.0, 8.0, 0.5, "ms"),
        ParamSpec("release", 120.0, 40.0, 500.0, 10.0, "ms"),
    )

    def process(self, x, ctx, cfg):
        gain = float(cfg.data.get("gain_db", 0.0))
        y = x * 10 ** (gain / 20) if gain else x
        # 0.05 dB guard band covers what the estimate can miss.
        ceiling = 10 ** ((self.p(cfg, "ceiling") - 0.05) / 20)
        ahead, release = self.p(cfg, "lookahead"), self.p(cfg, "release")
        g = limiter_gain(y, ctx.sr, ceiling, ahead, release)
        if g is None:
            return y
        # The moving gain shifts inter-sample peaks a little; a second look catches them.
        rest = limiter_gain(y * g, ctx.sr, ceiling, ahead, release)
        if rest is not None:
            g = g * rest
        kept = g[ctx.core]
        ctx.meters["limiter.max_gr"] = max(ctx.meters.get("limiter.max_gr", 0.0), float(-20 * np.log10(kept.min())))
        ctx.add_meter("limiter.active_samples", (kept < 0.989).sum())
        return y * g

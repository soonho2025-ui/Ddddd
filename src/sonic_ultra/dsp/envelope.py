"""Block-rate envelopes. Gains change at control rate and are interpolated."""

from __future__ import annotations

import numpy as np

from ..core.jit import jit
from .filters import time_coef


@jit
def _follow(p, attack, release, init):
    y = np.empty_like(p)
    s = init
    for i in range(p.shape[0]):
        c = attack if p[i] > s else release
        s = c * s + (1.0 - c) * p[i]
        y[i] = s
    return y


def block_power(x: np.ndarray, hop: int) -> np.ndarray:
    """Channel-summed mean power per ``hop`` samples (last block zero-padded)."""
    n = x.shape[-1]
    m = -(-n // hop)
    p = np.einsum("ij,ij->j", x, x)
    if m * hop != n:
        p = np.concatenate([p, np.zeros(m * hop - n)])
    return p.reshape(m, hop).mean(axis=1)


def follow_db(power: np.ndarray, rate: float, attack_ms: float, release_ms: float) -> np.ndarray:
    """Attack/release envelope of a power signal, returned in dB."""
    init = float(power[: max(1, int(0.05 * rate))].mean())
    env = _follow(power, time_coef(attack_ms, rate), time_coef(release_ms, rate), init)
    return 10 * np.log10(np.maximum(env, 1e-14))


def smooth_gain(gain_db: np.ndarray, rate: float, attack_ms: float, release_ms: float) -> np.ndarray:
    """Smooth a gain curve; "attack" is the direction away from 0 dB for cuts."""
    return -_follow(-gain_db, time_coef(attack_ms, rate), time_coef(release_ms, rate), float(-gain_db[0]))


def gain_to_samples(gain_db: np.ndarray, hop: int, n: int) -> np.ndarray:
    """Linear gain per sample; each block value sits at the centre of its block."""
    t = (np.arange(n) - (hop - 1) / 2) / hop
    return 10 ** (np.interp(t, np.arange(gain_db.size), gain_db) / 20)

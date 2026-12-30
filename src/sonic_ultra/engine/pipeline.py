"""Chunked rendering.

One renderer serves previews, playback and export, so what is heard is what is
written. The song is cut into cores on a fixed 65536-sample grid. Each core is
processed with enough context on both sides for every recursive filter to
settle, then the context is thrown away and neighbouring cores are joined with
a short crossfade. Chunks are independent, hence they run in parallel and
memory use does not grow with the length of the file.
"""

from __future__ import annotations

import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from ..core.audio import AudioStore
from ..core.errors import ProcessingError
from ..core.job import Progress
from ..dsp.base import ChunkContext, DspModule, ModuleConfig
from ..dsp.enhance import (
    BassEngine,
    DynamicEq,
    HighRefinement,
    MultibandDynamics,
    Spatial,
    TransientDesigner,
    VocalClarity,
    Warmth,
)
from ..dsp.mastering import Mastering
from ..dsp.restoration import (
    ArtifactReduction,
    BandwidthExtension,
    DcRemoval,
    Declick,
    Declip,
    Dehum,
    Denoise,
)
from ..dsp.stems import StemRemix
from ..dsp.stft import rate_factor

GRID = 1 << 16

# Order matters. Waveform repairs need the untouched waveform, spectral repairs
# must precede anything level-dependent, and the limiter is always last.
MODULE_CLASSES: tuple[type[DspModule], ...] = (
    DcRemoval, Declip, Declick, Dehum, Denoise, ArtifactReduction, BandwidthExtension,
    StemRemix, DynamicEq, BassEngine, VocalClarity, HighRefinement, TransientDesigner,
    MultibandDynamics, Warmth, Spatial, Mastering,
)  # fmt: skip
MODULES: dict[str, DspModule] = {cls.key: cls() for cls in MODULE_CLASSES}
ORDER: tuple[str, ...] = tuple(MODULES)


@dataclass
class Plan:
    """A complete, frozen recipe. Rendering the same plan twice gives the same samples."""

    preset: str = "auto"
    intensity: float = 0.5  # user slider 0..1; 0.5 = recommended, 1 = measured safe limit
    unlock_safety: bool = False  # expert override of ``safe_max``
    modules: dict[str, ModuleConfig] = field(default_factory=dict)
    # Per-section multipliers: (start s, end s, {module: factor}).
    automation: list[tuple[float, float, dict[str, float]]] = field(default_factory=list)
    target_lufs: float | None = None
    notes: list[tuple[str, dict]] = field(default_factory=list)

    def limit(self, key: str) -> float:
        return 1.0 if self.unlock_safety else self.modules[key].safe_max

    def effective(self, key: str) -> float:
        """Blend actually applied to a module, 0..1.

        The slider moves from nothing over the recommendation to the safe limit
        that was measured for this song. It cannot go further.
        """
        m = self.modules.get(key)
        if m is None or not m.enabled:
            return 0.0
        if key == "mastering":
            return 1.0
        limit = self.limit(key)
        base = min(m.strength, limit)
        i = min(1.0, max(0.0, self.intensity))
        value = base * i / 0.5 if i <= 0.5 else base + (limit - base) * (i - 0.5) / 0.5
        return float(min(limit, max(0.0, value)))

    def active(self) -> list[str]:
        return [k for k in ORDER if self.effective(k) > 0]

    def audible(self) -> list[str]:
        """Active modules that changed something, once a full render has shown it."""
        return [k for k in self.active() if not self.modules[k].idle]

    def is_bypass(self) -> bool:
        return not self.active()


def _automation_curve(plan: Plan, key: str, start: int, n: int, sr: int) -> np.ndarray | None:
    """Section multipliers with 1 s crossfades, or None when constant 1."""
    if not any(key in f for _, _, f in plan.automation):
        return None
    xs, ys = [], []
    fade = 0.5
    for a, b, factors in plan.automation:
        v = factors.get(key, 1.0)
        half = min(fade, (b - a) / 2)
        xs += [a + half, max(a + half, b - half) + 1e-6]
        ys += [v, v]
    t = (start + np.arange(n)) / sr
    return np.interp(t, xs, ys)


def process_chunk(
    x: np.ndarray, plan: Plan, ctx: ChunkContext, keys: list[str], taps: dict[str, np.ndarray] | None = None
) -> np.ndarray:
    """Run modules over one chunk of ``(channels, n)`` float64 audio."""
    for key in keys:
        a = plan.effective(key)
        if a <= 0:
            continue
        cfg = plan.modules[key]
        y = MODULES[key].process(x, ctx, cfg)
        if y is not x and np.abs(y[:, ctx.core] - x[:, ctx.core]).max(initial=0.0) > 2**-24:  # one 24-bit step
            ctx.add_meter(f"{key}.touched", 1)
        if y is not x and key != "mastering":
            curve = _automation_curve(plan, key, ctx.start, x.shape[1], ctx.sr)
            if curve is not None:
                y = x + (y - x) * np.clip(a * curve, 0.0, plan.limit(key))
            elif a < 1.0:
                y = x + (y - x) * a
        if not np.isfinite(y).all():
            raise ProcessingError(f"module '{key}' produced NaN or infinite samples")
        x = y
        if taps is not None:
            taps[key] = x[:, ctx.core].copy()
    return x


@dataclass(frozen=True)
class ChunkLayout:
    core: int
    pre: int
    post: int
    fade: int

    @classmethod
    def for_rate(cls, sr: int) -> ChunkLayout:
        g = GRID * rate_factor(sr)
        return cls(core=12 * g, pre=3 * g, post=g, fade=1024 * rate_factor(sr))


def default_workers() -> int:
    return max(1, min(8, (os.cpu_count() or 2)))


def render(
    source: AudioStore,
    plan: Plan,
    keys: list[str] | None = None,
    start: int = 0,
    stop: int | None = None,
    stems=None,
    progress: Progress | None = None,
    workers: int | None = None,
    meters: dict[str, float] | None = None,
) -> AudioStore:
    """Render ``[start, stop)`` of ``source`` through the plan's modules.

    A range render returns the same samples as the matching part of a full
    render, because chunk borders and module state are tied to absolute time.
    """
    progress = progress or Progress()
    sr = source.sr
    stop = source.frames if stop is None else min(stop, source.frames)
    keys = list(ORDER) if keys is None else keys
    active = [k for k in ORDER if k in keys and plan.effective(k) > 0]
    out = AudioStore.allocate(stop - start, source.channels, sr, source.data.dtype)
    if not active:
        for a in range(start, stop, 1 << 20):
            b = min(stop, a + (1 << 20))
            out.data[a - start : b - start] = source.data[a:b]
        progress.report(1.0)
        return out

    lay = ChunkLayout.for_rate(sr)
    first, last = start // lay.core, max(start // lay.core, (stop - 1) // lay.core)
    jobs = list(range(first, last + 1))
    total = {}

    def work(i: int):
        progress.cancel.check()
        a, b = i * lay.core, (i + 1) * lay.core
        # Trim cores that are only partly requested, staying on the grid.
        grid = GRID * rate_factor(sr)
        if start > a:
            a = start // grid * grid
        lo = max(0, a - lay.pre)
        hi = min(source.frames, min(b, stop) + lay.fade + lay.post)
        x = source.read(lo, hi)
        end = min(b + lay.fade, source.frames, stop if stop < b else b + lay.fade)
        ctx = ChunkContext(sr, lo, source.frames, {}, stems, slice(a - lo, min(b, stop) - lo))
        y = process_chunk(x, plan, ctx, active)
        return a, min(b, stop), y[:, a - lo : max(a, end) - lo], ctx.meters

    n_workers = workers or default_workers()
    fade_in = np.linspace(0, 1, lay.fade, endpoint=False)
    tail = None
    done = 0
    with ThreadPoolExecutor(n_workers) as pool:
        queue: deque = deque()
        it = iter(jobs)
        try:
            for i in it:
                queue.append(pool.submit(work, i))
                if len(queue) > n_workers:
                    break
            while queue:
                a, b, y, m = queue.popleft().result()
                nxt = next(it, None)
                if nxt is not None:
                    queue.append(pool.submit(work, nxt))
                for k, v in m.items():
                    total[k] = max(total.get(k, 0.0), v) if k.endswith("max_gr") else total.get(k, 0.0) + v
                core = b - a
                seg = y[:, :core]
                if tail is not None:
                    w = min(tail.shape[1], seg.shape[1])
                    seg = seg.copy()
                    seg[:, :w] = tail[:, :w] * (1 - fade_in[:w]) + seg[:, :w] * fade_in[:w]
                tail = y[:, core : core + lay.fade]
                s, e = max(a, start), b
                out.data[s - start : e - start] = seg[:, s - a : e - a].T
                done += 1
                progress.report(done / len(jobs))
        except BaseException:
            for f in queue:
                f.cancel()
            out.close()
            raise
    if meters is not None:
        meters.update(total)
    return out

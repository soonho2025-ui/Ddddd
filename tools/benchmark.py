#!/usr/bin/env python3
"""Damage clean music on purpose, repair it with AI AUTO, compare with the clean original.

    python tools/benchmark.py clean1.wav clean2.flac ... [--seconds 30] [--jobs 4]

Because the undamaged original is known, "improvement" here means "closer to
the original", not "different" or "louder". All comparisons are gain matched.

  SDR   signal-to-distortion ratio in dB (higher is better)
  LSD   audible log-spectral distance in dB (lower is better)
  BAL   mean third-octave balance error in dB (lower is better)

The ``clean`` row is the control: an undamaged file should stay untouched.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sonic_ultra.analysis.analyzer import analyze  # noqa: E402
from sonic_ultra.analysis.spectral import third_octave  # noqa: E402
from sonic_ultra.core import AudioStore  # noqa: E402
from sonic_ultra.dsp.filters import peaking_sos  # noqa: E402
from sonic_ultra.dsp.stft import Stft, rate_factor  # noqa: E402
from sonic_ultra.engine.enhancer import EnhanceOptions, enhance  # noqa: E402
from sonic_ultra.io import ffmpeg, load  # noqa: E402


def with_pauses(x: np.ndarray, sr: int) -> np.ndarray:
    """Real recordings have pauses; short excerpts often do not. Add one per 7 s."""
    y = x.copy()
    ramp = int(0.08 * sr)
    for a in range(6 * sr, len(y) - 2 * sr, 7 * sr):
        b = a + int(0.9 * sr)
        y[a - ramp : a] *= np.linspace(1, 0, ramp)[:, None]
        y[a:b] = 0
        y[b : b + ramp] *= np.linspace(0, 1, ramp)[:, None]
    return y


def damage(kind: str, x: np.ndarray, sr: int) -> np.ndarray:
    g = np.random.default_rng(7)
    rms = np.sqrt(np.mean(x**2))
    if kind == "clip":
        th = np.abs(x).max() * 10 ** (-6 / 20)
        return np.clip(x, -th, th)
    if kind == "hiss":
        return x + rms * 10 ** (-38 / 20) * g.standard_normal(x.shape)
    if kind == "hum":
        t = np.arange(len(x)) / sr
        return x + sum(rms * 10 ** (-(22 + 4 * k) / 20) * np.sin(2 * np.pi * 50 * k * t + k) for k in (1, 2, 3, 5))[:, None]
    if kind == "clicks":
        y = x.copy()
        for p in g.integers(sr // 10, len(x) - sr // 10, int(len(x) / sr * 2)):
            n = int(g.integers(3, 25))
            w = g.uniform(2, 6) * rms * np.exp(-np.arange(n) / (n / 3)) * np.cos(np.arange(n) * g.uniform(0.3, 2))
            y[p : p + n] += w[:, None]
        return y
    if kind == "resonance":
        return signal.sosfilt(peaking_sos(2900, 10, 2900 / 10, sr), x, axis=0) * 0.7
    if kind == "harsh":
        sos = signal.butter(2, [2500, 6500], "bandpass", fs=sr, output="sos")
        return (x + 1.8 * signal.sosfiltfilt(sos, x, axis=0)) * 0.6
    if kind == "dull":
        low = signal.sosfiltfilt(signal.butter(1, 3500, fs=sr, output="sos"), x, axis=0)
        return low + 0.2 * (x - low)
    if kind == "balance":
        return x * [1.0, 0.8]
    if kind.startswith("mp3"):
        with tempfile.TemporaryDirectory() as d:
            sf.write(f"{d}/a.wav", x, sr, "FLOAT")
            cmd = [ffmpeg.require_ffmpeg(), "-v", "error", "-i", f"{d}/a.wav", "-b:a", f"{kind[3:]}k", f"{d}/a.mp3"]
            subprocess.run(cmd, check=True)
            y = load(f"{d}/a.mp3")[0].data[: len(x)].astype(float)
        return np.pad(y, ((0, len(x) - len(y)), (0, 0)))
    return x


def metrics(clean: np.ndarray, test: np.ndarray, sr: int) -> tuple[float, float, float]:
    n = min(len(clean), len(test))
    a, b = clean[:n].T, test[:n].T
    k = float((a * b).sum() / max((b * b).sum(), 1e-20))
    b = b * k
    sdr = 10 * np.log10((a**2).sum() / (((a - b) ** 2).sum() + 1e-20))
    st = Stft(2048 * rate_factor(sr))
    f = st.freqs(sr)
    pa, pb = (np.abs(st.analyze(v)) ** 2 for v in (a, b))
    sel = (f > 60) & (f < 18000)
    m = int(sel.sum()) // 4 * 4
    cell = lambda p: 10 * np.log10(p[:, :, sel][:, :, :m].reshape(*p.shape[:2], -1, 4).mean(-1) + 10**-2.5)  # noqa: E731
    lsd = float(np.sqrt(((cell(pa) - cell(pb)) ** 2).mean()))
    fa, ta = third_octave(f, pa.mean(axis=(0, 1)))
    _, tb = third_octave(f, pb.mean(axis=(0, 1)))
    use = (fa > 40) & (fa < 17000) & (ta > ta.max() - 60)
    d = (tb - ta)[use]
    return float(sdr), lsd, float(np.abs(d - np.median(d)).mean())


KINDS = ("clean", "clip", "hiss", "hum", "clicks", "resonance", "harsh", "dull", "balance", "mp396", "mp3128")


def run(job) -> tuple[str, str, tuple, tuple, list[str]]:
    path, kind, seconds, preset = job
    store, _ = load(path)
    sr = store.sr
    x = store.data[: int(seconds * sr)].astype(float)
    x = np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x
    if kind in ("hiss", "hum"):
        x = with_pauses(x, sr)
    y = damage(kind, x, sr).astype(np.float32)
    src = AudioStore(y, sr)
    a = analyze(src)
    r = enhance(src, a, EnhanceOptions(preset=preset))
    used = [k for k in r.plan.active() if k != "mastering"]
    return Path(path).stem, kind, metrics(x, y, sr), metrics(x, r.output.data, sr), used


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--kinds", default=",".join(KINDS))
    ap.add_argument("--preset", default="auto")
    o = ap.parse_args()
    jobs = [(f, k, o.seconds, o.preset) for k in o.kinds.split(",") for f in o.files]
    print(f"{'damage':10s} {'file':16s} {'SDR':>14s} {'LSD':>14s} {'BAL':>14s}  modules used")
    totals: dict[str, list] = {}
    with ProcessPoolExecutor(o.jobs) as pool:
        for name, kind, b, a, used in pool.map(run, jobs):
            totals.setdefault(kind, []).append((b, a))
            c = " ".join(f"{min(p, 99.9):6.1f}>{min(q, 99.9):6.1f} " for p, q in zip(b, a, strict=True))
            print(f"{kind:10s} {name[:16]:16s} {c} {','.join(used) or '-'}", flush=True)
    print("\nmean change (after - before)")
    for kind, rows in totals.items():
        d = np.mean([[min(q, 100) - min(p, 100) for p, q in zip(b, a, strict=True)] for b, a in rows], axis=0)
        print(f"{kind:10s} SDR {d[0]:+6.2f}  LSD {d[1]:+6.2f}  BAL {d[2]:+6.2f}")


if __name__ == "__main__":
    main()

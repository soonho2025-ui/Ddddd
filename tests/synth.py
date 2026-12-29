"""Deterministic test signals with known ground truth.

These are generated, not recorded: they verify measurements and side effects.
They do not replace listening to real music.
"""

from __future__ import annotations

import numpy as np
from scipy import signal

SR = 44100


def rng(seed: int = 1) -> np.random.Generator:
    return np.random.default_rng(seed)


def t_axis(seconds: float, sr: int = SR) -> np.ndarray:
    return np.arange(int(seconds * sr)) / sr


def sine(freq: float, seconds: float, amp: float = 0.5, sr: int = SR, phase: float = 0.0) -> np.ndarray:
    return amp * np.sin(2 * np.pi * freq * t_axis(seconds, sr) + phase)


def pink(n: int, seed: int = 1) -> np.ndarray:
    """Unit-RMS pink noise, spectrally shaped by FFT."""
    spec = np.fft.rfft(rng(seed).standard_normal(n))
    f = np.maximum(np.fft.rfftfreq(n), 1.0 / n)
    x = np.fft.irfft(spec / np.sqrt(f), n)
    return x / np.sqrt(np.mean(x**2))


def kick(sr: int = SR, seconds: float = 0.35) -> np.ndarray:
    t = t_axis(seconds, sr)
    freq = 48 + 110 * np.exp(-t * 38)
    body = np.sin(2 * np.pi * np.cumsum(freq) / sr) * np.exp(-t * 11)
    click = rng(5).standard_normal(t.size) * np.exp(-t * 900) * 0.25
    return body + click


def snare(sr: int = SR, seconds: float = 0.25, seed: int = 6) -> np.ndarray:
    t = t_axis(seconds, sr)
    noise = rng(seed).standard_normal(t.size)
    sos = signal.butter(2, [900, min(9000, sr * 0.45)], "bandpass", fs=sr, output="sos")
    return 0.8 * signal.sosfilt(sos, noise) * np.exp(-t * 22) + 0.5 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 28)


def hat(sr: int = SR, seconds: float = 0.08, seed: int = 7) -> np.ndarray:
    t = t_axis(seconds, sr)
    sos = signal.butter(3, 6500, "highpass", fs=sr, output="sos")
    return signal.sosfilt(sos, rng(seed).standard_normal(t.size)) * np.exp(-t * 60)


def pluck(freq: float, seconds: float, sr: int = SR, bright: float = 0.6, decay: float = 3.0) -> np.ndarray:
    t = t_axis(seconds, sr)
    out = np.zeros_like(t)
    for k in range(1, 40):
        fk = freq * k * np.sqrt(1 + 0.0002 * k * k)
        if fk > sr * 0.45:
            break
        out += bright ** (k - 1) / k**0.35 * np.sin(2 * np.pi * fk * t + 0.7 * k) * np.exp(-t * decay * (1 + 0.12 * k))
    out *= 1 - np.exp(-t * 700)
    return out


def _place(track: np.ndarray, sound: np.ndarray, at: float, gain: float, sr: int) -> None:
    a = int(at * sr)
    if a >= track.size:
        return
    b = min(track.size, a + sound.size)
    track[a:b] += gain * sound[: b - a]


def song(seconds: float = 20.0, sr: int = SR, bpm: float = 120.0, level: float = 0.25, seed: int = 11) -> np.ndarray:
    """Stereo ``(frames, 2)`` pop-like mix: drums, bass, wide plucks, centred lead."""
    n = int(seconds * sr)
    beat = 60 / bpm
    drums, bass, lead = np.zeros(n), np.zeros(n), np.zeros(n)
    left, right = np.zeros(n), np.zeros(n)
    g = rng(seed)
    k, s = kick(sr), snare(sr)
    roots = [110.0, 87.31, 130.81, 98.0]
    for i in range(int(seconds / beat) + 1):
        root = roots[(i // 4) % 4]
        if i % 2 == 0:
            _place(drums, k, i * beat, 0.9, sr)
        else:
            _place(drums, s, i * beat, 0.5, sr)
        for h in range(2):
            _place(drums, hat(sr, seed=int(g.integers(1 << 30))), (i + h / 2) * beat, 0.12, sr)
        _place(bass, pluck(root / 2, beat, sr, 0.35, 2.0), i * beat, 0.55, sr)
        for j, mult in enumerate((2, 2.5, 3)):
            tone = pluck(root * mult, beat * 1.5, sr, 0.62, 4.0)
            _place(left if j % 2 == 0 else right, tone, (i + 0.25 * j) * beat, 0.22, sr)
            _place(right if j % 2 == 0 else left, tone, (i + 0.25 * j) * beat + 0.011, 0.08, sr)
    t = t_axis(seconds, sr)[:n]
    note = 440 * 2 ** (np.array([0, 3, 5, 7, 5, 3, 0, -2])[(t / beat).astype(int) % 8] / 12)
    phase = 2 * np.pi * np.cumsum(note * (1 + 0.004 * np.sin(2 * np.pi * 5.3 * t))) / sr
    env = np.clip(np.sin(np.pi * ((t / beat) % 1.0)) * 1.6, 0, 1)
    for h in range(1, 9):
        lead += np.sin(h * phase) / h**1.3
    lead *= 0.16 * env
    room = signal.lfilter([1], [1, -0.4], g.standard_normal(n)) * 0.0
    mix = np.stack([drums + bass + lead + left + room, drums + bass + lead + right + room], axis=1)
    return (mix / np.abs(mix).max() * level * 2).astype(np.float64)


def quiet_gaps(x: np.ndarray, sr: int, every: float = 6.0, length: float = 1.0) -> np.ndarray:
    """Insert musical pauses, which real recordings have and noise estimation needs."""
    y = x.copy()
    ramp = int(0.05 * sr)
    for a in range(int(every * sr), len(x) - int(length * sr) - ramp, int(every * sr)):
        b = a + int(length * sr)
        y[a - ramp : a] *= np.linspace(1, 0, ramp)[:, None]
        y[a:b] = 0
        y[b : b + ramp] *= np.linspace(0, 1, ramp)[:, None]
    return y


def add_noise(x: np.ndarray, level_dbfs: float, seed: int = 3) -> np.ndarray:
    return x + 10 ** (level_dbfs / 20) * rng(seed).standard_normal(x.shape)


def db(x) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-20))


def sdr(reference: np.ndarray, estimate: np.ndarray) -> float:
    err = estimate - reference
    return float(10 * np.log10(np.sum(reference**2) / (np.sum(err**2) + 1e-30)))

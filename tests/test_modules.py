"""Every DSP module: does it do its job, and only its job?"""

import numpy as np
import pytest
import synth
from benchmark import damage
from scipy import signal

from sonic_ultra.analysis.analyzer import analyze
from sonic_ultra.core import AudioStore
from sonic_ultra.engine.enhancer import EnhanceOptions, ModuleOverride, make_plan
from sonic_ultra.engine.pipeline import MODULES, ORDER, render

SR = 44100


def only(store, key, strength=1.0, analysis=None, stems=None, **params):
    """Render with a single module switched on by hand."""
    a = analysis or analyze(store)
    over = {k: ModuleOverride(enabled=k == key, strength=strength if k == key else None, params=params if k == key else {}) for k in ORDER}
    plan, _ = make_plan(store, a, EnhanceOptions(overrides=over, unlock_safety=True), stems, calibrate=False)
    return np.asarray(render(store, plan, stems=stems).data, np.float64), plan


def store(x, sr=SR):
    return AudioStore(np.asarray(x, np.float32).reshape(len(x), -1), sr)


@pytest.fixture(scope="module")
def base(song44):
    s = store(song44[: 12 * SR])
    return s, analyze(s)


@pytest.mark.parametrize("key", [k for k in ORDER if k != "stems"])
def test_contract(base, key):
    """Finite, same shape, no delay; and bit-exact when its strength is zero."""
    s, a = base
    y, _ = only(s, key, analysis=a)
    assert y.shape == s.data.shape and np.isfinite(y).all()
    x = s.data[:, 0].astype(np.float64)
    c = signal.correlate(y[:, 0], x, "full", "fft")
    assert abs(int(np.argmax(c)) - (len(x) - 1)) == 0
    if key != "mastering":
        z, _ = only(s, key, strength=0.0, analysis=a)
        np.testing.assert_array_equal(z, s.data)


def test_declip_recovers_peaks(song44):
    x = song44[: 6 * SR]
    y = damage("clip", x, SR)
    z, _ = only(store(y), "declip")
    assert synth.sdr(x, z) > synth.sdr(x, y) + 4
    assert np.abs(z).max() > np.abs(y).max() * 1.1


def test_declick_repairs_and_leaves_rest_alone(song44):
    x = song44[: 10 * SR]
    y = damage("clicks", x, SR)
    z, _ = only(store(y), "declick")
    assert synth.sdr(x, z) > synth.sdr(x, y) + 3
    assert np.mean(np.any(z != y.astype(np.float32), axis=1)) < 0.02


def test_dehum_spares_the_bass(song44):
    x = synth.quiet_gaps(song44, SR, 3.0, 0.8)
    t = np.arange(len(x)) / SR
    hum = sum(10 ** (-(40 + 4 * k) / 20) * np.sin(2 * np.pi * 50 * k * t + k) for k in (1, 2, 3))[:, None]
    z, _ = only(store(x + hum), "dehum")
    assert synth.db(z - x) < synth.db(hum) - 12


def test_denoise_lowers_noise_and_keeps_music(song44):
    x = synth.quiet_gaps(song44, SR, 3.0, 0.8)
    y = synth.add_noise(x, -58)
    z, _ = only(store(y), "denoise")
    gap = slice(int(3.15 * SR), int(3.65 * SR))
    assert synth.db(z[gap]) < synth.db(y[gap]) - 5
    assert synth.sdr(x, z) > synth.sdr(x, y) - 1.0


def test_extension_only_adds_above_the_cutoff():
    x = synth.song(10.0) + 0.02 * synth.pink(10 * SR)[:, None]
    low = signal.sosfiltfilt(signal.cheby2(12, 70, 15000, fs=SR, output="sos"), x, axis=0)
    s = store(low)
    a = analyze(s)
    z, _ = only(s, "extension", analysis=a)
    d = z - s.data
    f, p = signal.welch(d[:, 0], SR, nperseg=4096)
    _, q = signal.welch(low[:, 0], SR, nperseg=4096)
    below = f < a.lossy.cutoff_hz - 1200
    assert p[(f > 15500) & (f < 17500)].mean() > 1e-13
    assert 10 * np.log10(p[below].sum() / q[below].sum()) < -60


def test_warmth_does_not_alias():
    t = np.arange(4 * SR) / SR
    x = 0.5 * np.sin(2 * np.pi * 9000 * t)
    z, _ = only(store(np.stack([x, x], 1)), "warmth", drive=6.0)
    y = z[SR : 3 * SR, 0]
    f, p = signal.periodogram(y, SR, "blackmanharris")
    tone = p[np.abs(f - 9000) < 30].sum()
    # Harmonics at 18 kHz are real; 44.1 - 27 = 17.1 kHz and 44.1 - 36 = 8.1 kHz would be aliases.
    for alias in (17100, 8100):
        assert 10 * np.log10(p[np.abs(f - alias) < 30].sum() / tone) < -80


@pytest.mark.parametrize("seed", range(3))
def test_limiter_holds_true_peak(seed):
    from sonic_ultra.analysis.loudness import true_peak

    x = synth.rng(seed).standard_normal((4 * SR, 2)) * 0.4
    s = store(np.clip(x, -1.4, 1.4))
    z, _ = only(s, "mastering", max_gr=12.0)
    assert true_peak(store(z)).max() <= -1.0 + 0.05


def test_smoothing_works_on_harsh_moments_only(song44):
    x = song44[: 10 * SR]
    y = damage("harsh", x, SR)
    z, _ = only(store(y), "high", smooth=6.0, air=0.0)
    band = signal.butter(4, [2500, 6500], "bandpass", fs=SR, output="sos")
    low = signal.butter(4, [100, 1500], "bandpass", fs=SR, output="sos")
    cut = synth.db(signal.sosfilt(band, z, axis=0)) - synth.db(signal.sosfilt(band, y, axis=0))
    assert -7 < cut < -0.7
    assert abs(synth.db(signal.sosfilt(low, z, axis=0)) - synth.db(signal.sosfilt(low, y, axis=0))) < 0.1


def test_bass_never_exceeds_its_cap(base):
    s, a = base
    z, _ = only(s, "bass", analysis=a, depth=6.0, punch=6.0, max_boost=3.0)
    sos = signal.butter(4, [35, 120], "bandpass", fs=SR, output="sos")
    gain = synth.db(signal.sosfilt(sos, z, axis=0)) - synth.db(signal.sosfilt(sos, s.data, axis=0))
    assert 0.3 < gain < 3.3


def test_width_is_mono_safe(base):
    s, a = base
    z, _ = only(s, "spatial", analysis=a, width_mid=3.0, width_high=3.0, balance=0.0, depth=0.0)
    np.testing.assert_allclose(z.mean(axis=1), s.data.mean(axis=1), atol=2e-3)  # the mono sum stays
    assert synth.db(z[:, 0] - z[:, 1]) > synth.db(s.data[:, 0] - s.data[:, 1])


def test_transient_module_raises_attacks(base):
    s, a = base
    z, _ = only(s, "transient", analysis=a, low=4.0, mid=4.0, high=4.0)
    b = analyze(store(z))
    assert b.dynamics.attack_contrast_db > a.dynamics.attack_contrast_db
    assert np.abs(z).max() < np.abs(s.data).max() * 10 ** (4.5 / 20)


def test_every_parameter_changes_something(song44):
    """No dead knobs."""
    from sonic_ultra.dsp.filters import peaking_sos

    x = damage("dull", song44[: 8 * SR], SR)
    s = store(signal.sosfilt(peaking_sos(2900, 12, 290, SR), x + [[0.01, -0.01]] * synth.pink(len(x))[:, None], axis=0) * 0.6)
    a = analyze(s)
    dead = []
    skip = {"stems", "mastering", "dehum", "declip", "declick", "dc", "denoise", "artifacts", "extension"}  # need their defect
    for key in ORDER:
        if key in skip:
            continue
        specs = MODULES[key].specs
        full = {q.key: q.hi if q.kind != "bool" else 1.0 for q in specs}
        ref, _ = only(s, key, analysis=a, **full)
        for q in specs:
            other = dict(full)
            other[q.key] = q.lo if q.kind != "bool" else 0.0
            y, _ = only(s, key, analysis=a, **other)
            if np.array_equal(y, ref):
                dead.append(f"{key}.{q.key}")
    assert not dead

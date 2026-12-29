"""Detectors against signals whose truth is known."""

import numpy as np
import pytest
import synth
from scipy import signal

from sonic_ultra.analysis.analyzer import analyze

SR = 44100


@pytest.fixture(scope="module")
def clean(song44):
    from sonic_ultra.core import AudioStore

    return analyze(AudioStore(song44.astype(np.float32), SR))


def run(store_of, x, sr=SR):
    return analyze(store_of(x, sr))


def test_clean_song_raises_no_alarm(clean):
    assert clean.clipping.runs == 0
    assert not clean.clicks.convincing  # snare and hi-hat are not clicks
    assert clean.hum.base_hz == 0
    assert not clean.lossy.suspected
    assert clean.noise.confidence < 0.35
    assert clean.sections[0].start == 0 and clean.sections[-1].end == pytest.approx(clean.duration, abs=0.2)
    assert all(a.end == b.start for a, b in zip(clean.sections, clean.sections[1:], strict=False))


def test_clipping(store_of, song44):
    x = np.clip(song44, -0.3, 0.3).astype(np.float32)
    a = run(store_of, x)
    runs = 0
    for c in x.T:
        for sign in (1, -1):
            at = np.concatenate([[0], c * sign >= np.float32(0.3), [0]]).astype(int)
            edges = np.diff(at)
            runs += int((np.flatnonzero(edges < 0) - np.flatnonzero(edges > 0) >= 3).sum())
    assert a.clipping.runs == pytest.approx(runs, rel=0.15)
    assert a.clipping.levels[0] == pytest.approx((0.3, 0.3), abs=1e-4)


def test_clicks_are_located(store_of, song44):
    x = song44 * 0.5
    g = synth.rng(5)  # a regular pattern or identical shapes would rightly pass as percussion
    at = np.sort(g.integers(SR, 15 * SR, 20))
    for i in at:
        n = int(g.integers(3, 20))
        x[i : i + n] += (g.uniform(0.3, 0.5) * np.exp(-np.arange(n) / 4) * np.cos(np.arange(n) * g.uniform(0.5, 2)))[:, None]
    found = np.array(sorted({e[1] for e in run(store_of, x).clicks.certain}))
    hit = [np.abs(found - i).min() < 40 for i in at]
    assert np.mean(hit) >= 0.85
    assert np.mean([np.abs(at - f).min() < 40 for f in found]) >= 0.9  # drum hits stay out of it


def test_drums_are_not_clicks(store_of):
    """Digital drums start as sharply as a click. Only the rhythm tells them apart."""
    for seconds, bpm in ((7.0, 120), (9.0, 133.33), (12.0, 97)):
        c = run(store_of, synth.song(seconds, bpm=bpm)).clicks
        assert not c.convincing, (seconds, bpm, c.count)


def test_few_sequenced_glitches_are_music():
    from sonic_ultra.analysis.defects import _percussion

    g = synth.rng(3)
    beats = np.array([0, 4, 9, 28]) * 0.375 + 0.074
    assert _percussion(beats + g.normal(0, 5e-5, 4)).all()
    wrong = [_percussion(np.sort(g.uniform(0, 30, n))).any() for n in (4, 5, 6) for _ in range(150)]
    assert np.mean(wrong) < 0.05


def test_record_scratch_is_not_a_rhythm():
    from sonic_ultra.analysis.defects import _percussion

    g = synth.rng(1)
    for turn in (1.8, 60 / 45, 60 / 78):
        ticks = np.arange(0.4, 60, turn)
        t = np.sort(np.concatenate([ticks + g.normal(0, 0.002, ticks.size), g.uniform(0, 60, 10)]))
        assert _percussion(t).mean() < 0.1
        assert not _percussion(ticks[:5]).any()


@pytest.mark.parametrize("base", [50.0, 60.0])
def test_hum(store_of, song44, base):
    t = np.arange(len(song44)) / SR
    hum = sum(10 ** (-(44 + 5 * k) / 20) * np.sin(2 * np.pi * base * k * t + k) for k in (1, 2, 3, 5))
    a = run(store_of, synth.quiet_gaps(song44, SR, 3.0, 0.8) + hum[:, None])
    assert a.hum.base_hz == pytest.approx(base, abs=0.3)


def test_noise_floor_level(store_of, song44):
    a = run(store_of, synth.add_noise(synth.quiet_gaps(song44, SR, 3.0, 0.8), -60))
    assert a.noise.confidence > 0.35
    assert a.noise.level_dbfs == pytest.approx(-60, abs=3)


def test_lossy_cutoff(store_of):
    x = synth.song(12.0) + 0.02 * synth.pink(12 * SR)[:, None]
    y = signal.sosfiltfilt(signal.cheby2(12, 70, 16000, fs=SR, output="sos"), x, axis=0)
    a = run(store_of, y)
    assert a.lossy.suspected
    assert a.lossy.cutoff_hz == pytest.approx(15600, abs=900)
    assert not run(store_of, x).lossy.suspected


def test_stereo_measures(store_of, song44):
    mid = song44.mean(axis=1)
    a = run(store_of, np.stack([mid, mid * 10 ** (-3 / 20)], 1))
    assert a.stereo.balance_db == pytest.approx(-3, abs=0.05)
    assert a.stereo.correlation == pytest.approx(1, abs=1e-3)
    b = run(store_of, np.stack([mid, -mid], 1))
    assert b.stereo.correlation == pytest.approx(-1, abs=1e-3)
    assert b.stereo.mono_loss_db < -20


def test_resonance_is_found(store_of, song44):
    from sonic_ultra.dsp.filters import peaking_sos

    x = song44 + 0.02 * synth.pink(len(song44))[:, None]
    y = signal.sosfilt(peaking_sos(2900, 12, 290, SR), x, axis=0) * 0.6
    hits = [r for r in run(store_of, y).tone.resonances if abs(np.log2(r[0] / 2900)) < 0.1]
    assert hits and hits[0][1] > 3


@pytest.mark.parametrize("n", [0, 1, 3, 500, 3000, 22050])
def test_tiny_and_silent_files(store_of, n):
    a = run(store_of, np.zeros((n, 2)))
    assert a.silent
    b = run(store_of, 0.1 * synth.rng().standard_normal((n, 1)))
    assert b.channels == 1 and np.isfinite(b.loudness.integrated)

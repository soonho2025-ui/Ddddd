"""Loudness and true peak against published conformance values and other implementations."""

import re

import numpy as np
import pytest
import soundfile as sf
import synth

from sonic_ultra.analysis import loudness
from sonic_ultra.core import AudioStore
from sonic_ultra.io import ffmpeg


@pytest.mark.parametrize("sr", [44100, 48000, 96000, 192000])
def test_ebu_tech_3341_reference_tones(store_of, sr):
    # Tech 3341 case 1/2: 1 kHz stereo sine at -23 / -33 dBFS reads -23 / -33 LUFS.
    for level in (-23.0, -33.0):
        x = synth.sine(1000, 20, 10 ** (level / 20), sr)
        r = loudness.measure(store_of(np.stack([x, x], 1), sr))
        assert r.integrated == pytest.approx(level, abs=0.1)
        assert r.max_short_term == pytest.approx(level, abs=0.1)


def test_ebu_tech_3341_relative_gate(store_of):
    # Case 3: -36 (10 s), -23 (60 s), -36 (10 s) dBFS must read -23 LUFS.
    seg = [synth.sine(1000, s, 10 ** (db / 20), 48000) for s, db in ((10, -36), (60, -23), (10, -36))]
    x = np.concatenate(seg)
    assert loudness.measure(store_of(np.stack([x, x], 1), 48000)).integrated == pytest.approx(-23, abs=0.1)


def test_ebu_tech_3342_loudness_range(store_of):
    # Case 1: 20 s at -20 then 20 s at -30 dBFS has LRA 10 LU.
    x = np.concatenate([synth.sine(1000, 20, 0.1, 48000), synth.sine(1000, 20, 10**-1.5, 48000)])
    assert loudness.measure(store_of(np.stack([x, x], 1), 48000)).lra == pytest.approx(10, abs=1.0)


def test_matches_pyloudnorm(store_of, song44):
    pyln = pytest.importorskip("pyloudnorm")
    ours = loudness.measure(store_of(song44)).integrated
    theirs = pyln.Meter(44100, filter_class="DeMan").integrated_loudness(song44)
    assert ours == pytest.approx(theirs, abs=0.1)


def test_matches_ffmpeg_ebur128(tmp_path, store_of, song44):
    if ffmpeg.find_ffmpeg() is None:
        pytest.skip("ffmpeg missing")
    p = tmp_path / "x.wav"
    sf.write(p, song44, 44100, "FLOAT")
    text = ffmpeg.run(["-i", str(p), "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr.decode()
    tail = text[text.rindex("Summary") :]
    i, lra, tp = (float(re.search(k + r":\s+(-?[\d.]+)", tail)[1]) for k in ("I", "LRA", "Peak"))
    store = store_of(song44)
    r = loudness.measure(store)
    assert r.integrated == pytest.approx(i, abs=0.15)
    assert r.lra == pytest.approx(lra, abs=0.4)
    assert loudness.true_peak(store).max() == pytest.approx(tp, abs=0.25)


def test_true_peak_finds_intersample_peak(store_of):
    # fs/4 sine sampled 45 degrees off its crest: samples read -3 dB, truth is 0 dB.
    x = synth.sine(11025, 1.0, 1.0, phase=np.pi / 4)
    s = store_of(x * np.hanning(x.size) ** 0.1)
    assert loudness.sample_peak(s).max() == pytest.approx(-3.01, abs=0.05)
    assert loudness.true_peak(s).max() == pytest.approx(0.0, abs=0.1)


def test_streaming_meter_is_block_size_independent(store_of, song44):
    whole = loudness.measure(store_of(song44)).integrated
    meter = loudness.LoudnessMeter(44100, 2)
    pos, sizes = 0, [1, 777, 4410, 10000, 333]
    x = song44.astype(np.float32).astype(np.float64)
    i = 0
    while pos < len(x):
        n = sizes[i % len(sizes)]
        meter.feed(x[pos : pos + n].T)
        pos += n
        i += 1
    assert meter.integrated() == pytest.approx(whole, abs=1e-6)


def test_silence_is_reported_not_crashed(store_of):
    r = loudness.measure(store_of(np.zeros((44100, 2))))
    assert r.integrated == loudness.SILENCE_LUFS and r.lra == 0


def test_true_peak_ignores_block_borders():
    """A long file is measured in blocks; cutting the wave must not look like a peak."""
    sr = 48000
    t = np.arange(12 * sr) / sr
    x = 0.5 * np.sin(2 * np.pi * 60 * t + 1.1) + 0.3 * np.sin(2 * np.pi * 41 * t)
    exact = 20 * np.log10(np.abs(x).max())
    got = loudness.true_peak(AudioStore(np.stack([x, -x], 1).astype(np.float32), sr))
    assert np.abs(got - exact).max() < 0.02

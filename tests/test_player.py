import time

import numpy as np
import pytest
from scipy import signal

from sonic_ultra.core import AudioStore
from sonic_ultra.engine.abx import AbxTest, PreferenceTest, binomial_tail
from sonic_ultra.playback.player import FADE_MS, Player

SR = 48000


@pytest.fixture
def pair():
    g = np.random.default_rng(0)
    x = (g.standard_normal((SR * 2, 2)) * 0.1).astype(np.float32)
    return AudioStore(x, SR), AudioStore((x * 0.5).astype(np.float32), SR)


def running(player):
    player._playing = True  # drive render_block by hand, without a device
    player.volume = player._volume = 1.0
    player.render_block(4096)
    return player


def test_switch_keeps_position_and_matches_level(pair):
    a, b = pair
    p = Player()
    p.load(a)
    p.set_enhanced(b, gain_original_db=20 * np.log10(0.5))
    running(p)
    pos = p.position
    orig = p.render_block(4096)
    np.testing.assert_allclose(orig, a.data[pos : pos + 4096] * 0.5, atol=1e-6)
    p.mode = "enhanced"
    p.render_block(4096)
    pos = p.position
    np.testing.assert_allclose(p.render_block(4096), b.data[pos : pos + 4096], atol=1e-6)
    p.matched = False
    p.mode = "original"
    p.render_block(4096)
    pos = p.position
    np.testing.assert_allclose(p.render_block(1000), a.data[pos : pos + 1000], atol=1e-6)


def test_crossfade_has_no_jump():
    t = np.arange(SR) / SR
    x = np.stack([0.5 * np.sin(2 * np.pi * 100 * t)] * 2, 1).astype(np.float32)
    p = Player()
    p.load(AudioStore(x, SR))
    p.set_enhanced(AudioStore(-x, SR))  # worst case: opposite polarity
    running(p)
    p.mode = "enhanced"
    y = p.render_block(int(SR * FADE_MS / 1000) + 2000)
    assert np.abs(np.diff(y[:, 0])).max() < 0.5 * 2 * np.pi * 100 / SR + 1.1 / (SR * FADE_MS / 1000)


def click_level(y):
    """Loudest content above 3 kHz: a cut in a low tone shows up there."""
    sos = signal.butter(6, 3000, "high", fs=SR, output="sos")
    h = signal.sosfilt(sos, y[:, 0])[SR // 25 :]  # without the start of the filter itself
    return 20 * np.log10(np.abs(h).max() + 1e-12)


@pytest.mark.parametrize("action", ["pause", "seek", "loop", "resume", "volume", "gain"])
def test_no_action_clicks(action):
    t = np.arange(SR * 4) / SR
    x = np.stack([0.5 * np.sin(2 * np.pi * 110 * t + 0.3)] * 2, 1).astype(np.float32)
    p = Player()
    p.load(AudioStore(x, SR))
    p.set_enhanced(AudioStore(x, SR), gain_original_db=-6.0)
    if action == "loop":
        p.loop = (1000, 1000 + int(0.3003 * SR))
    if action == "pause":
        p.seek(37)
    running(p)
    y = [p.render_block(417) for _ in range(9)]
    if action == "pause":
        p.pause()
    elif action == "seek":
        p.seek(100_033)
        assert p.position == 100_033  # the display follows at once
    elif action == "resume":
        p.pause()
        y += [p.render_block(417) for _ in range(5)]
        p._playing = True
    elif action == "volume":
        p.volume = 0.3
    elif action == "gain":
        p.matched = False
    y += [p.render_block(417) for _ in range(60)]
    y = np.concatenate(y)
    assert click_level(y) < -45
    if action == "pause":
        assert not y[9 * 417 + SR // 100 :].any()
        held = p.position
        p.render_block(4096)
        assert p.position == held


def test_difference_is_silent_for_pure_gain(pair):
    a, b = pair
    p = Player()
    p.load(a)
    p.set_enhanced(b, delta_gain=0.5)
    p.mode = "difference"
    p.difference_boost_db = 12
    running(p)
    assert np.abs(p.render_block(4096)).max() < 1e-6


def test_loop_and_end(pair):
    a, _ = pair
    p = Player()
    p.load(a)
    p.loop = (10000, 20000)
    p.seek(15000)
    running(p)
    for _ in range(10):
        p.render_block(4096)
        assert 10000 <= p.position <= 20000
    p.loop = None
    p.seek(a.frames - 100)
    p.render_block(4096)
    assert not p.playing


def test_mode_needs_enhanced_version_and_mono_works():
    x = np.full((SR, 1), 0.25, np.float32)
    p = Player()
    p.load(AudioStore(x, SR))
    p.mode = "enhanced"
    assert p.mode == "original"
    running(p)
    assert p.render_block(64).shape == (64, 2)
    with pytest.raises(ValueError):
        p.set_enhanced(AudioStore(x[:100], SR))


def test_silent_clock_runs_in_real_time(pair, monkeypatch):
    import sounddevice as sd

    def fail(*a, **k):
        raise sd.PortAudioError("no device")

    monkeypatch.setattr(sd, "check_output_settings", fail)
    monkeypatch.setattr(sd, "query_devices", fail)
    p = Player()
    p.load(pair[0])
    p.play()
    t = time.perf_counter()
    time.sleep(0.4)
    elapsed = time.perf_counter() - t
    pos = p.position / SR
    p.close()
    assert p.silent
    assert abs(pos - elapsed) < 0.15
    assert np.abs(p.recent(1000)).max() > 0


def test_abx_statistics():
    assert binomial_tail(9, 12) == pytest.approx(0.0730, abs=1e-3)
    assert binomial_tail(10, 12) == pytest.approx(0.0193, abs=1e-3)
    t = AbxTest(rounds=8)
    while not t.finished:
        q = t.next_trial()
        assert t.next_trial() is q  # an open trial is not replaced
        t.answer(q.x_is_enhanced)
    assert t.correct == 8 and t.p_value == pytest.approx(1 / 256)
    with pytest.raises(ValueError):
        t.next_trial()


def test_preference_votes_follow_hidden_order():
    t = PreferenceTest(rounds=10)
    while not t.finished:
        t.vote(t.next_round())  # always picks the enhanced version
    assert t.enhanced_wins == 10 and t.p_value == pytest.approx(2 / 1024)

"""Unit verification of the 213 common kernel against independent references
(analytic values, naive O(N^2) implementations, published standard tables, brute force).
Run from the package root:  python3 -I -B -m pytest -q qa/universal214
"""
import math
import sys
from fractions import Fraction as F
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from universal214 import k_spectral as ks, k_loud as kl, k_time as kt, k_pitch as kp
from universal214 import k_spatial as ksp, k_numeric as kn, k_process as kpr

RNG = np.random.default_rng(2131)


def sine(f, sr, dur, amp=1.0, ph=0.0):
    t = np.arange(int(sr * dur)) / sr
    return amp * np.sin(2 * np.pi * f * t + ph)


def faded(x, sr, fade=0.05):
    n = int(fade * sr); w = np.ones(len(x))
    w[:n] = np.sin(np.linspace(0, np.pi / 2, n)) ** 2; w[-n:] = w[:n][::-1]
    return x * w


def harmonic_tone(f0, sr, dur, n=8, amp=0.3):
    return sum(amp / h * sine(f0 * h, sr, dur) for h in range(1, n + 1) if f0 * h < sr / 2)


# ------------------------------------------------------------------ spectral

def test_fft_matches_naive_dft():
    x = RNG.standard_normal(64)
    n = np.arange(64)
    naive = np.array([np.sum(x * np.exp(-2j * np.pi * k * n / 64)) for k in range(33)])
    assert np.max(np.abs(ks.fft(x) - naive)) < 1e-10
    assert np.max(np.abs(ks.ifft(ks.fft(x), 64) - x)) < 1e-13


@pytest.mark.parametrize("n_fft,hop", [(512, 128), (2048, 512), (1024, 256), (4096, 1024)])
def test_stft_istft_perfect_reconstruction(n_fft, hop):
    x = RNG.standard_normal(10000)
    y = ks.istft(ks.stft(x, n_fft, hop), n_fft, hop, length=len(x))
    assert np.max(np.abs(x - y)) < 1e-11


@pytest.mark.parametrize("wav", ["haar", "db4"])
def test_dwt_perfect_reconstruction_and_energy(wav):
    x = RNG.standard_normal(1000)
    c, n0 = ks.dwt(x, 4, wav)
    y = ks.idwt(c, n0, wav)
    assert np.max(np.abs(x - y)) < 1e-12
    xp = np.pad(x, (0, (-len(x)) % 16))
    assert abs(sum(np.sum(v * v) for v in c) - np.sum(xp * xp)) < 1e-9  # orthogonality (Parseval)


def test_cqt_peak_at_a4():
    sr = 22050
    C, freqs, _ = ks.cqt(sine(440.0, sr, 1.0), sr, fmin=55.0, n_bins=60, max_frames=20)
    k = int(np.argmax(np.abs(C).mean(1)))
    assert abs(kp.cents(freqs[k], 440.0)) < 1.0


def test_spectral_features_known_values():
    sr, n = 16000, 2048
    mag = np.abs(ks.stft(sine(1000.0, sr, 1.0), n, n // 4))[5:-5]
    f = ks.spectral_features(mag, sr, n)
    assert np.all(np.abs(f["centroid_hz"] - 1000) < 15)
    noise = np.abs(ks.stft(RNG.standard_normal(sr), n, n // 4))
    fn = ks.spectral_features(noise, sr, n)
    assert np.median(fn["flatness"]) > 0.4 and np.median(f["flatness"]) < 0.01


def test_biquad_response_and_group_delay():
    sr = 48000
    b, a = ks.biquad("peak", 1000.0, sr, 1.0, 6.0)
    assert abs(20 * np.log10(abs(ks.freq_response(b, a, [1000.0], sr)[0])) - 6.0) < 1e-9
    b, a = ks.biquad("lowpass", 2000.0, sr, 0.7071)
    assert abs(20 * np.log10(abs(ks.freq_response(b, a, [2000.0], sr)[0])) + 3.0103) < 0.01
    f = np.array([100.0, 1000.0, 5000.0])
    w = 2 * np.pi * f / sr
    dw = 1e-6
    ph = lambda ww: np.unwrap(np.angle(ks.freq_response(b, a, ww * sr / (2 * np.pi), sr)))
    num = -(ph(w + dw) - ph(w - dw)) / (2 * dw)
    assert np.max(np.abs(num - ks.group_delay(b, a, f, sr))) < 1e-5
    # lfilter matches direct difference equation
    x = RNG.standard_normal(500)
    y, _ = ks.lfilter(b, a, x)
    ref = np.zeros_like(x)
    for i in range(len(x)):
        ref[i] = sum(b[k] * x[i - k] for k in range(3) if i - k >= 0) - sum(a[k] * ref[i - k] for k in (1, 2) if i - k >= 0)
    assert np.max(np.abs(y - ref)) < 1e-12


def test_lfilter_block_state_equals_whole():
    b, a = ks.biquad("highshelf", 3000.0, 44100, 0.7, 4.0)
    x = RNG.standard_normal(9000)
    whole, _ = ks.lfilter(b, a, x)
    z = None; parts = []
    for i in range(0, 9000, 1237):
        y, z = ks.lfilter(b, a, x[i:i + 1237], z); parts.append(y)
    assert np.max(np.abs(np.concatenate(parts) - whole)) < 1e-13


def test_masking_tone_masks_neighbours_more_than_distant():
    sr = 32000
    db, thr = ks.masking_threshold(sine(1000.0, sr, 1.0), sr)
    zb = int(ks.hz_to_bark(1000.0))
    assert thr[zb + 1] > thr[zb + 6] and thr[zb - 1] > thr[zb - 6]


def test_masking_frames_tonal_vs_noise_and_time():
    sr = 32000
    tone = sine(1000.0, sr, 2.0, 0.5)
    noise = np.random.default_rng(5).standard_normal(2 * sr) * 0.1
    bt, tt, it = ks.masking_frames(tone, sr)
    bn, tn, inn = ks.masking_frames(noise, sr)
    assert it["alpha_median"] > 0.9 and inn["alpha_median"] < 0.2          # tonality from spectral flatness
    zb = int(ks.hz_to_bark(1000.0))
    m_tone = np.median(bt[:, zb] - tt[:, zb]); m_noise = np.median(bn[:, zb] - tn[:, zb])
    assert m_tone > m_noise + 8.0                                          # tone masks weaker (offset 14.5+z vs 5.5)
    assert np.median(tt[:, zb + 1]) > np.median(tt[:, zb + 6])             # spreading still falls with distance
    gated = np.r_[tone[:sr], np.zeros(sr)]
    bg, tg, _ = ks.masking_frames(gated, sr)
    ath = ks.ath_db_spl(np.asarray(it["band_centres_hz"]).clip(20))
    assert np.median(tg[5:20, zb]) > ath[zb] + 40 and np.allclose(tg[-5:, zb], ath[zb], atol=0.01)   # follows the signal in time
    near = sine(1080.0, sr, 2.0, 0.005); far = sine(6000.0, sr, 2.0, 0.005)
    s_near, f_near, _ = ks.masking_ratio_frames(near, tone, sr)
    s_far, f_far, _ = ks.masking_ratio_frames(far, tone, sr)
    zf = int(ks.hz_to_bark(6000.0))
    assert f_near > 0.9 and f_far < f_near                                 # a close weak tone is masked
    assert s_near[zb] < 0 and s_far[zf] > 20                               # the far one stands 20 dB+ above threshold
    assert np.all(np.isfinite(tt)) and np.all(np.isfinite(tn))


# ------------------------------------------------------------------ loudness

def test_kweight_matches_bs1770_table_48k():
    (b1, a1), (b2, a2) = kl.kweight_coeffs(48000)
    assert np.allclose(b1, [1.53512485958697, -2.69169618940638, 1.19839281085285], atol=1e-12)
    assert np.allclose(a1[1:], [-1.69065929318241, 0.73248077421585], atol=1e-12)
    assert np.allclose(a2[1:], [-1.99004745483398, 0.99007225036621], atol=1e-12)


@pytest.mark.parametrize("sr", [44100, 48000, 96000])
def test_lufs_ebu3341_case1(sr):
    s = sine(1000.0, sr, 20.0, 10 ** (-23 / 20))
    L, _ = kl.integrated_lufs(np.stack([s, s], 1), sr)
    assert abs(L + 23.0) < 0.1


def test_lufs_gating_and_silence():
    sr = 48000
    s = np.r_[sine(1000, sr, 10, 10 ** (-20 / 20)), np.zeros(sr * 10), sine(1000, sr, 10, 10 ** (-20 / 20))]
    L, info = kl.integrated_lufs(np.stack([s, s], 1), sr)
    assert abs(L + 20.0) < 0.15 and info["abs_gated"] < info["blocks"]
    assert kl.integrated_lufs(np.zeros((sr * 2, 2)), sr)[0] == float("-inf")


def test_lra_tech3342_cases():
    sr = 48000
    for a, b, want in ((-20, -30, 10.0), (-20, -15, 5.0)):
        s = np.r_[sine(1000, sr, 20, 10 ** (a / 20)), sine(1000, sr, 20, 10 ** (b / 20))]
        v, _ = kl.lra(np.stack([s, s], 1), sr)
        assert abs(v - want) < 1.0


def test_true_peak_bounds():
    sr = 48000
    for f in (997.0, 5000.0, 12000.0):
        for ph in (0.0, math.pi / 4, 0.3):
            x = faded(sine(f, sr, 1.0, 1.0, ph), sr)
            tp = 20 * math.log10(kl.true_peak(x, sr)[0])
            assert -0.1 < tp < 0.05 if f <= 5000 else -0.7 < tp < 0.1
            assert tp >= 20 * math.log10(np.abs(x).max()) - 1e-9


@pytest.mark.parametrize("frac", [0.0625, 0.125, 0.25, 0.375, 0.5])
def test_true_peak_precise_beats_4x_on_fractional_pulses(frac):
    sr = 48000; n = np.arange(4000)
    x = 0.8 * np.sinc(n - 2000 - frac) * np.kaiser(len(n), 6)    # band-limited pulse, exact peak 0.8 at t0
    e4 = 20 * math.log10(kl.true_peak(x, sr)[0] / 0.8)
    pp, info = kl.true_peak_precise(x, sr)
    ep = 20 * math.log10(pp / 0.8)
    assert abs(ep) < 0.04 and abs(ep) <= abs(e4) + 1e-9
    assert pp >= info["bs1770_4x"] - 1e-12
    xs = np.stack([x, -0.5 * x], 1)                                # multichannel: max over channels
    assert abs(kl.true_peak_precise(xs, sr)[0] - pp) < 1e-9


def test_peak_rms_crest_clipping():
    x = sine(100.0, 8000, 1.0)
    assert abs(kl.rms(x) - 1 / math.sqrt(2)) < 1e-3 and abs(kl.crest_db(x) - 3.0103) < 0.01
    c = np.clip(2 * x, -1, 1)
    assert len(kl.clipping_runs(c)) > 50 and kl.clipping_runs(x * 0.5) == []


def test_thd_analytic():
    sr = 48000
    x = sine(1000.0, sr, 1.0) + 0.01 * sine(2000.0, sr, 1.0) + 0.001 * sine(3000.0, sr, 1.0)
    r = kl.thd(x, sr, 1000.0)
    assert abs(r["thd"] - math.sqrt(0.01 ** 2 + 0.001 ** 2)) < 2e-4


def test_tpdf_dither_noise_power_and_decorrelation():
    bits = 8; q = 2.0 ** (1 - bits)
    x = sine(441.0, 44100, 2.0, 0.3)
    e = kl.quantize(x, bits, "tpdf", 1) - x
    assert abs(np.var(e) / (q * q / 4) - 1) < 0.05 and abs(np.mean(e)) < q * 0.01
    e_nd = kl.quantize(x * 0.004, bits, "none") - x * 0.004
    e_d = kl.quantize(x * 0.004, bits, "tpdf") - x * 0.004
    # undithered error correlates with the signal; dithered error does not
    assert abs(np.corrcoef(e_nd, x)[0, 1]) > 0.3 and abs(np.corrcoef(e_d, x)[0, 1]) < 0.05


# ------------------------------------------------------------------ time

def test_warp_map_exact_and_order():
    m = kt.WarpMap.constant_tempo(156, 150)
    assert m(F(156, 60)) == F(156, 60) * F(156, 150)
    assert m.inverse(m(F(7, 3))) == F(7, 3)
    w = kt.WarpMap([(0, 0), (1, F(1, 2)), (3, 4)])
    assert w.preserves_order([0, F(1, 3), 1, 2, 3])
    with pytest.raises(ValueError):
        kt.WarpMap([(0, 0), (1, 1), (2, 1)])


def test_grid_and_sample_alignment():
    assert kt.beat_to_seconds(4, 120) == 2
    assert kt.seconds_to_beat(F(1, 2), 150) == F(5, 4)
    assert kt.bar_phase(F(9, 2)) == (1, F(1, 2))
    n, res = kt.to_sample(F(1, 3), 44100)
    assert n == 14700 and res == 0
    n, res = kt.to_sample(F(1, 7), 48000)
    assert abs(res) <= F(1, 2) and F(n) + res == F(48000, 7)
    g = kt.multi_grid(2, 120, (1, 3))
    assert g[3][3] == F(1, 2) and len(g[1]) == 5


def test_fractional_delay_accuracy():
    sr = 48000
    x = faded(sine(1000.0, sr, 0.5), sr)
    for d in (0.25, 3.5, 12.3):
        t = np.arange(len(x)) / sr
        n = int(0.05 * sr)
        ref = np.sin(2 * np.pi * 1000.0 * (t - d / sr))
        mid = slice(n + 100, len(x) - n - 100)
        y2 = kt.frac_delay_fir(np.sin(2 * np.pi * 1000.0 * t), d)
        assert np.max(np.abs(y2[mid] - ref[mid])) < 1e-3
        yf = kt.frac_delay_fft(x, d)
        xf = kt.frac_delay_fft(yf, -d)
        assert np.max(np.abs(xf[mid] - x[mid])) < 1e-8


def click_track(bpm, sr, dur, swing=None, accent=4):
    x = np.zeros(int(sr * dur)); beat = 60.0 / bpm
    click = np.exp(-np.arange(int(0.02 * sr)) / (0.003 * sr)) * np.sin(2 * np.pi * 2000 * np.arange(int(0.02 * sr)) / sr)
    kick = np.exp(-np.arange(int(0.08 * sr)) / (0.02 * sr)) * np.sin(2 * np.pi * 60 * np.arange(int(0.08 * sr)) / sr)
    times = []
    t = 0.0; i = 0
    while t < dur - 0.1:
        k = int(t * sr)
        x[k:k + len(click)] += 0.5 * click[: len(x) - k]
        if i % accent == 0:
            x[k:k + len(kick)] += 0.8 * kick[: len(x) - k]
        times.append(t)
        if swing:
            r = swing / (1 + swing)
            k2 = int((t + r * beat) * sr)
            if k2 < len(x):
                x[k2:k2 + len(click)] += 0.25 * click[: len(x) - k2]
        t += beat; i += 1
    return x, np.array(times)


@pytest.mark.parametrize("bpm", [87.5, 120.0, 156.0, 174.0])
def test_tempo_and_beats_on_click_tracks(bpm):
    sr = 22050
    x, truth = click_track(bpm, sr, 16.0)
    env, rate = kt.onset_strength(x, sr)
    r = kt.tempo(env, rate)
    assert abs(r["bpm"] - bpm) / bpm < 0.02, r
    beats = kt.beat_track(env, rate, r["bpm"])
    hits = sum(np.min(np.abs(truth - b)) < 0.05 for b in beats[2:-2])
    assert hits / max(1, len(beats) - 4) > 0.9


def test_tempo_at_finds_the_expected_level_and_refuses_a_missing_one():
    sr = 22050
    x, _ = click_track(100.0, sr, 16.0)
    env, rate = kt.onset_strength(x, sr)
    assert abs(kt.tempo_at(env, rate, 100.0)["bpm"] - 100.0) < 0.5
    assert abs(kt.tempo_at(env, rate, 104.0)["bpm"] - 100.0) < 0.5   # within 8%: finds the real peak
    assert kt.tempo_at(env, rate, 120.0)["bpm"] is None              # 20% away: no peak there, nothing invented


def test_tempo_not_defined_for_noise_has_low_strength():
    sr = 22050
    env, rate = kt.onset_strength(RNG.standard_normal(sr * 10) * 0.1, sr)
    r = kt.tempo(env, rate)
    x, _ = click_track(120, sr, 10.0)
    env2, rate2 = kt.onset_strength(x, sr)
    assert r["strength"] < 0.5 * kt.tempo(env2, rate2)["strength"]


def test_downbeat_and_swing():
    sr = 22050
    x, truth = click_track(100.0, sr, 20.0, accent=4)
    env, rate = kt.onset_strength(x, sr)
    beats = kt.beat_track(env, rate, kt.tempo(env, rate)["bpm"])
    d = kt.downbeat(x, sr, beats)
    bars = beats[d["phase"]::4][1:]  # the very first tracked beat sits at the file edge
    assert d["meter"] == 4 and all(np.min(np.abs(t - truth[::4])) < 0.05 for t in bars)
    xs, truth = click_track(100.0, sr, 20.0, swing=2.0)
    env, rate = kt.onset_strength(xs, sr)
    on = kt.pick_onsets(env, rate)
    s = kt.swing_ratio(on, truth)
    assert s["swing_ratio"] is not None and abs(s["swing_ratio"] - 2.0) < 0.15


@pytest.mark.parametrize("meter", [3, 4, 5, 7])
def test_meter_search_3_4_5_7(meter):
    sr = 22050
    x, truth = click_track(110.0, sr, 36.0, accent=meter)
    env, rate = kt.onset_strength(x, sr)
    beats = kt.beat_track(env, rate, kt.tempo(env, rate)["bpm"])
    d = kt.downbeat(x, sr, beats)
    assert d["meter"] == meter and d["confident"], d
    bars = [t for t in beats[d["phase"]::meter][1:] if t < truth[-1] + 0.1]   # the tracker may add a beat at the file end
    assert len(bars) >= 4 and all(np.min(np.abs(t - truth[::meter])) < 0.05 for t in bars)


@pytest.mark.parametrize("bpm,seed", [(75, 21), (104, 22), (128, 23), (151, 24), (170, 25)])
def test_metric_level_on_drummed_music(bpm, seed):
    from universal214 import synth213, cache as CA
    x, t = synth213.music(44100, float(bpm), 6, True, seed=seed)
    r = CA.FeatureCache(x, 44100).tempo()
    assert abs(r["bpm"] / bpm - 1) < 0.02, r
    assert "support" in r["metric_level"] and r["metric_level"]["rule"]


def test_metric_level_keeps_click_track_beat():
    sr = 22050
    for acc in (1, 4):
        x, _ = click_track(120.0, sr, 20.0, accent=acc)
        env, rate = kt.onset_strength(x, sr)
        r = kt.metric_level(x, sr, kt.tempo(env, rate), rate)
        assert abs(r["bpm"] - 120.0) < 1.0, r


def test_meter_unaccented_is_not_confident():
    sr = 22050
    x, truth = click_track(110.0, sr, 30.0, accent=1)     # every beat identical: no bar exists
    env, rate = kt.onset_strength(x, sr)
    beats = kt.beat_track(env, rate, kt.tempo(env, rate)["bpm"])
    assert not kt.downbeat(x, sr, beats)["confident"]


def test_midi_tempo_map_roundtrip_exact():
    tm = [(0, 500000), (960, 400000), (1920, 600000)]
    assert kt.midi_tick_to_seconds(960, 480, tm) == 1
    assert kt.midi_tick_to_seconds(1440, 480, tm) == F(1) + F(480 * 400000, 480 * 1000000)
    for tick in (0, 100, 960, 1500, 2500):
        assert kt.seconds_to_midi_tick(kt.midi_tick_to_seconds(tick, 480, tm), 480, tm) == tick


def test_gcc_phat_subsample_delay():
    sr = 48000
    x = RNG.standard_normal(sr)
    for d in (0.0, 12.3, -37.25, 101.5):
        y = kt.frac_delay_fft(x, d)
        r = kt.gcc_phat(x, y, sr)
        assert abs(r["delay_samples"] - d) < 0.1, (d, r)


# ------------------------------------------------------------------ pitch / harmony

@pytest.mark.parametrize("f0", [82.41, 220.0, 440.0, 659.26])
def test_yin_accuracy_cents(f0):
    sr = 44100
    tr = kp.yin(harmonic_tone(f0, sr, 1.0), sr)
    v = tr["f0"][tr["voiced"]][2:-2]
    assert len(v) > 10 and np.max(np.abs(1200 * np.log2(v / f0))) < 5


def test_yin_unvoiced_noise():
    tr = kp.yin(RNG.standard_normal(22050) * 0.2, 22050)
    assert tr["voiced"].mean() < 0.2


def test_polyphonic_triad():
    sr = 22050
    x = sum(harmonic_tone(f, sr, 1.0, 6, 0.2) for f in (261.63, 329.63, 392.0))
    found = sorted(round(v["midi"]) for v in kp.poly_pitch(x, sr, max_voices=3))
    assert found == [60, 64, 67]


def _piano_like(m, dur, sr, seed, amp=0.2, n=6, decay=0.8):
    rng = np.random.default_rng(seed); f = kp.midi_to_hz(m); t = np.arange(int(sr * dur)) / sr
    y = sum(amp * rng.uniform(0.4, 1) / h * np.sin(2 * np.pi * f * h * t + rng.uniform(0, 6)) for h in range(1, n + 1) if f * h < sr / 2)
    return y * np.clip(np.minimum(t / 0.01, (t[-1] - t) / 0.02), 0, 1) * np.exp(-t * decay)


def _render_notes(notes, total, sr, seed=0):
    x = np.zeros(int(sr * total)); rng = np.random.default_rng(seed)
    for on, off, m in notes:
        y = _piano_like(m, off - on, sr, int(rng.integers(1e6)), 0.2 * rng.uniform(0.6, 1)); i = int(on * sr); x[i:i + len(y)] += y
    return x


def _random_piece(seed):
    rng = np.random.default_rng(seed); notes = []; t = 0.0
    while t < 6:
        d = float(rng.choice([0.25, 0.5, 0.75, 1.0])); k = int(rng.integers(1, 5))
        for m in rng.choice(np.arange(45, 80), k, replace=False):
            notes.append((t, t + d, int(m)))
        t += d
    return notes, t + 0.2


def test_poly_notes_score():
    sr = 22050
    ref = [(0, 1, 60), (0, 1, 64), (0.5, 1.5, 67), (1.5, 2.0, 57), (1.5, 2.0, 60), (2.0, 2.5, 57)]   # last: re-attack of A3
    est, _ = kp.poly_notes(_render_notes(ref, 2.6, sr), sr)
    r = kp.note_f_measure([{"onset_s": a, "midi": m} for a, b, m in ref], est)
    assert r["f"] == 1.0, (r, [(e["midi"], round(e["onset_s"], 3)) for e in est])
    held = [e for e in est if e["midi"] == 67][0]
    assert abs(held["offset_s"] - 1.5) < 0.15


def test_poly_notes_random_pieces():
    # held-out seeds (parameters were fixed on seeds 0-7); 1-4 simultaneous notes, MIDI 45-79
    sr = 22050; F = []
    for seed in range(100, 108):
        ref, T = _random_piece(seed)
        est, _ = kp.poly_notes(_render_notes(ref, T, sr, seed), sr)
        F.append(kp.note_f_measure([{"onset_s": a, "midi": m} for a, b, m in ref], est)["f"])
    assert np.mean(F) >= 0.85 and min(F) >= 0.7, F


def test_chord_names_all_qualities():
    for q, iv in kp.CHORD_QUALITIES.items():
        for r in range(12):
            assert kp.chord_from_pitches([48 + r + i for i in iv])["label"] == kp.NOTE_NAMES[r] + ":" + q
    assert kp.chord_from_pitches([52, 55, 60])["label"] == "C:maj/E"                   # first inversion
    am7 = kp.chord_from_pitches([57, 60, 64, 67]); c6 = kp.chord_from_pitches([48, 57, 64, 67])
    assert am7["label"] == "A:m7" and "C:6" in am7["alternatives"] and c6["label"] == "C:6"   # same set, bass decides
    assert kp.chord_from_pitches([60, 64])["label"] == "N"


def test_extended_chords_from_audio():
    sr = 22050
    seq = [(48, "maj7"), (50, "m7"), (43, "7"), (48, "sus4"), (47, "m7b5"), (41, "6"), (43, "9"), (45, "min")]
    notes = [(k * 1.0, k * 1.0 + 1.0, r + i) for k, (r, q) in enumerate(seq) for i in kp.CHORD_QUALITIES[q]]
    out, _ = kp.chords_extended(_render_notes(notes, len(seq) + 0.2, sr, 3), sr, seg_s=1.0)
    assert [o["label"] for o in out][:len(seq)] == [kp.NOTE_NAMES[r % 12] + ":" + q for r, q in seq]
    ok = tot = 0
    qs = list(kp.CHORD_QUALITIES)
    for seed in range(5):
        rng = np.random.default_rng(seed); notes = []; truth = []
        for k in range(12):
            q = qs[int(rng.integers(len(qs)))]; r = int(rng.integers(43, 55))
            ms = [r + i for i in kp.CHORD_QUALITIES[q]]
            truth.append(kp.chord_from_pitches(ms)["label"]); notes += [(k, k + 1.0, m) for m in ms]
        out, _ = kp.chords_extended(_render_notes(notes, 12.1, sr, seed), sr, seg_s=1.0)
        ok += sum(a == b["label"] for a, b in zip(truth, out)); tot += len(truth)
    assert ok / tot >= 0.85, (ok, tot)


def test_notes_from_f0():
    sr = 22050
    x = np.r_[harmonic_tone(220.0, sr, 0.5), np.zeros(sr // 4), harmonic_tone(330.0, sr, 0.5)]
    notes = kp.notes_from_f0(kp.yin(x, sr))
    assert [n["midi"] for n in notes] == [57, 64]
    assert abs(notes[1]["onset_s"] - 0.75) < 0.05


def test_chords_and_key():
    sr = 22050
    def triad(r):
        return sum(harmonic_tone(kp.midi_to_hz(r + i), sr, 1.0, 4, 0.2) for i in (0, 4, 7))
    C, _ = kp.chroma(np.r_[triad(60), triad(67), triad(65), triad(60)], sr)
    labs = [c for c, s in kp.chords(C)]
    assert labs[1] == "C:maj"
    k = kp.key(C.sum(0))
    assert k["key"] == "C major"
    am = sum(harmonic_tone(kp.midi_to_hz(57 + i), sr, 1.0, 4, 0.2) for i in (0, 3, 7))
    Ca, _ = kp.chroma(am, sr)
    assert kp.chords(Ca)[1][0] == "A:min"


def test_formants_synthetic_vowel():
    sr = 16000
    n = sr
    src = np.zeros(n); src[:: sr // 120] = 1.0
    y = src
    for fc, bw in ((700, 80), (1220, 90), (2600, 120)):
        r = math.exp(-math.pi * bw / sr); th = 2 * math.pi * fc / sr
        y, _ = ks.lfilter([1.0], [1.0, -2 * r * math.cos(th), r * r], y)
    fm = kp.formants(y[2000:2000 + 800], sr)
    got = [f["hz"] for f in fm[:3]]
    for g, w in zip(got, (700, 1220, 2600)):
        assert abs(g - w) / w < 0.1, got


def test_roughness_ordering():
    def tone(f):
        return [(f * h, 1 / h) for h in range(1, 7)]
    fifth = kp.roughness(tone(261.63), tone(392.0))
    minor2 = kp.roughness(tone(261.63), tone(277.18))
    assert minor2 > fifth


def test_phrases():
    sr = 8000
    x = np.r_[sine(200, sr, 1.0), np.zeros(sr // 2), sine(200, sr, 1.0)]
    p = kp.phrases(x, sr)
    assert len(p) == 2 and abs(p[1][0] - 1.5) < 0.06


# ------------------------------------------------------------------ spatial

def test_ms_roundtrip_corr_polarity_downmix():
    x = RNG.standard_normal((5000, 2))
    assert np.max(np.abs(ksp.ms_decode(ksp.ms_encode(x)) - x)) < 1e-15
    s = RNG.standard_normal(20000)
    assert ksp.correlation(s, s) > 0.999 and ksp.correlation(s, -s) < -0.999
    p = ksp.polarity(s, -kt.frac_delay_fft(s, 5.0), 48000)
    assert p["inverted"] and abs(p["delay_samples"] - 5.0) < 0.2
    six = RNG.standard_normal((100, 6))
    dm, info = ksp.downmix_51_to_20(six)
    g = 1 / math.sqrt(2)
    assert np.allclose(dm[:, 0], six[:, 0] + g * six[:, 2] + g * six[:, 4]) and info["dropped"] == ["LFE"]
    f, c = ksp.coherence(s, kt.frac_delay_fft(s, 3.0), 48000)
    assert np.median(c[10:-10]) > 0.95


def test_bs1770_weights_71_714():
    sr = 48000
    t = np.arange(sr * 3) / sr
    sine = np.sin(2 * np.pi * 997 * t)
    for n, idx, expect in ((8, 6, -3.01 + 10 * math.log10(1.41)), (8, 4, -3.01), (12, 9, -3.01)):
        x = np.zeros((len(t), n)); x[:, idx] = sine
        L = kl.integrated_lufs(x, sr)[0]
        assert abs(L - expect) < 0.05, (n, idx, L)
    x = np.zeros((len(t), 12)); x[:, 3] = sine          # LFE alone is excluded
    assert kl.integrated_lufs(x, sr)[0] == float("-inf")
    assert kl.channel_weights_named(["FL", "FR", "FC", "LFE", "BL", "BR"]) == kl.channel_weights(6)
    assert kl.channel_weights_named(ksp.layout(12)["names"]) == kl.channel_weights(12)


def test_layout_and_multichannel_downmix(tmp_path):
    from universal214 import io213, synth213
    assert ksp.layout(8, 0x63F)["name"] == "7.1" and ksp.layout(12, 0x2D63F)["name"] == "7.1.4"
    assert ksp.layout(10, 0x2D60F)["name"] == "5.1.4(side)"
    assert not ksp.layout(10)["known"]                     # 10 channels, no mask: never guessed
    x, t = synth213.surround714()
    p = str(tmp_path / "s714.wav")
    io213.write_wav(p, x, 48000, 24)
    y, sr, info = io213.decode(p, io213.probe(p))
    assert io213.probe(p)["channel_mask"] == 0x2D63F and y.shape == (len(x), 12)
    assert np.max(np.abs(y - x)) < 2.0 ** -22                # 24-bit round trip
    names = ksp.layout(12, io213.probe(p)["channel_mask"])["names"]
    assert names == t["order"]
    g = 1 / math.sqrt(2)
    st, info = ksp.downmix(x, names, "2.0")
    L = x[:, 0] + g * x[:, 2] + g * (x[:, 4] + x[:, 6]) + g * x[:, 8] + 0.5 * x[:, 10]
    assert np.max(np.abs(st[:, 0] - L)) < 1e-12 and info["dropped"] == ["LFE"]
    five, info5 = ksp.downmix(x, names, "5.1")
    assert np.max(np.abs(five[:, 4] - (g * x[:, 4] + g * x[:, 6] + g * x[:, 10]))) < 1e-12
    assert np.max(np.abs(five[:, 3] - x[:, 3])) == 0.0      # LFE kept in 5.1
    # uncorrelated unit-power channels: each 2.0 output power equals the sum of squared gains
    w = RNG.standard_normal((400000, 12))
    o, _ = ksp.downmix(w, names, "2.0")
    M, outs, _ = ksp.downmix_matrix(names, "2.0")
    assert abs(np.var(o[:, 0]) - float((M[0] ** 2).sum())) < 0.03
    h, ih = ksp.downmix(x, names, "2.0", headroom=True)
    assert np.max(np.abs(h)) <= np.max(np.abs(x)) + 1e-12
    with pytest.raises(ValueError):
        ksp.downmix(x[:, :10], ksp.layout(10)["names"])


# ------------------------------------------------------------------ numeric / optimisation

def test_neumaier_and_condition():
    xs = [1e16, 1.0, -1e16] * 1000
    s, info = kn.neumaier_sum(xs)
    assert s == 1000.0
    assert kn.condition(np.eye(3))["kappa2"] == 1.0


def test_simplex_known_lp():
    r = kn.simplex_max([3, 5], [[1, 0], [0, 2], [3, 2]], [4, 12, 18])
    assert r["status"] == "OPTIMAL" and abs(r["objective"] - 36) < 1e-9 and np.allclose(r["x"], [2, 6])
    r = kn.simplex_max([1, 1], [[-1, -1]], [-2])  # x+y>=2 unbounded max
    assert r["status"] == "UNBOUNDED"
    r = kn.simplex_max([1], [[1], [-1]], [1, -2])  # x<=1 and x>=2
    assert r["status"] == "INFEASIBLE"


def test_milp_matches_brute_force():
    rng = np.random.default_rng(5)
    for _ in range(15):
        n = 5
        c = rng.integers(1, 20, n).astype(float)
        A = rng.integers(1, 10, (3, n)).astype(float)
        b = rng.integers(10, 25, 3).astype(float)
        r = kn.milp_max(c, A, b, list(range(n)), [(0, 1)] * n)
        best = max(c @ np.array(v) for v in np.ndindex(*(2,) * n) if np.all(A @ np.array(v) <= b))
        assert r["optimality_proven"] and abs(r["objective"] - best) < 1e-7 and r["max_constraint_violation"] <= 1e-9


def test_select_exact_pareto_robust_sensitivity_bootstrap():
    r = kn.select_exact([5, 4, 3, 7], [2, 2, 1, 3], 4, conflicts=[(0, 3)])
    assert r["objective"] == 10 and sorted(r["selected"]) == [2, 3]  # brute force: items 2+3, weight 4
    pts = [[1, 5], [2, 2], [3, 1], [3, 3], [4, 4]]
    assert kn.pareto_front(pts) == [0, 1, 2]
    rb = kn.robust_minmax([0, 1], [0, 1, 2], lambda o, s: abs(o - s))
    assert rb["choice"] == 1
    g = kn.sensitivity(lambda p: p[0] ** 2 + 3 * p[1], [2.0, 1.0])
    assert abs(g[0] - 4) < 1e-3 and abs(g[1] - 3) < 1e-6
    b1 = kn.bootstrap_ci([1, 2, 3, 4, 5], seed=3); b2 = kn.bootstrap_ci([1, 2, 3, 4, 5], seed=3)
    assert b1 == b2 and b1["ci"][0] <= 3 <= b1["ci"][1]


# ------------------------------------------------------------------ transforms

def test_identity_settings_are_exact():
    sr = 44100
    x = RNG.standard_normal((4000, 2)) * 0.1
    for fn, kw in ((kpr.gain, {"db": 0.0}), (kpr.peq, {"bands": ()}), (kpr.compressor, {"ratio": 1.0}),
                   (kpr.denoise, {"strength": 0.0}), (kpr.align, {"delay_samples": 0}), (kpr.width, {"side_gain": 1.0}),
                   (kpr.limiter, {"ceiling_dbtp": 20.0})):
        y, info = fn(x, sr, **kw)
        assert np.array_equal(y, x), fn.__name__
    assert np.array_equal(kpr.pitch_shift(x[:, 0], sr, 0)[0], x[:, 0])
    assert np.array_equal(kpr.time_stretch(x[:, 0], sr, 1.0)[0], x[:, 0])


def test_limiter_respects_true_peak_ceiling():
    sr = 48000
    x = faded(harmonic_tone(110.0, sr, 2.0, 10, 0.6), sr) * 2.5
    y, info = kpr.limiter(np.stack([x, x * 0.9], 1), sr, -1.0)
    assert 20 * math.log10(kl.true_peak(y, sr)[0]) <= -1.0 + 1e-6


def test_hpss_exact_sum_and_separation():
    sr = 22050
    x, _ = click_track(120, sr, 4.0)
    tone = harmonic_tone(220.0, sr, 4.0, 4, 0.2)
    h, p = kpr.hpss(x + tone, sr)
    assert np.max(np.abs(h + p - (x + tone))) < 1e-12
    assert ksp.correlation(h, tone) > 0.9


def test_time_stretch_and_pitch_shift_accuracy():
    sr = 22050
    x = harmonic_tone(220.0, sr, 2.0, 4, 0.3)
    y, _ = kpr.time_stretch(x, sr, 1.25)
    assert len(y) == int(round(len(x) * 1.25))
    tr = kp.yin(y, sr); v = tr["f0"][tr["voiced"]][5:-5]
    assert abs(1200 * np.log2(np.median(v) / 220.0)) < 10
    z, _ = kpr.pitch_shift(x, sr, 3)
    tr = kp.yin(z, sr); v = tr["f0"][tr["voiced"]][5:-5]
    assert len(z) == len(x) and abs(1200 * np.log2(np.median(v) / (220.0 * 2 ** 0.25))) < 10


@pytest.mark.parametrize("formants", [(700, 1220, 2600), (300, 870, 2240)])
def test_pitch_shift_preserves_formants(formants):
    from universal214 import synth213 as S
    sr = 16000
    vowel = lambda f0: S.glottal_formant(np.full(int(sr * 1.5), f0), sr, formants, (80, 90, 120))
    def env(x):   # median true envelope, same measurement for every signal
        X = ks.stft(x, 2048, 256)[4:-4]
        return np.median(kpr.true_envelope(np.log(np.abs(X) + 1e-9), 24), 0)
    f = np.fft.rfftfreq(2048, 1 / sr); band = (f > 150) & (f < 4000)
    for f0 in (110.0, 220.0):
        x = vowel(f0)
        for st in (-5, 5):
            r = 2 ** (st / 12)
            ideal = env(vowel(f0 * r))                       # same vocal tract, new pitch
            naive, _ = kpr.pitch_shift(x, sr, st)
            kept, info = kpr.pitch_shift(x, sr, st, preserve_formants=True)
            assert info["formant_preserved"] and len(kept) == len(x)
            d_naive = np.sqrt(np.mean((env(naive) - ideal)[band] ** 2)) * 20 / np.log(10)
            d_kept = np.sqrt(np.mean((env(kept) - ideal)[band] ** 2)) * 20 / np.log(10)
            assert d_kept < 6.0 and d_kept < 0.6 * d_naive, (f0, st, d_kept, d_naive)
            tr = kp.yin(kept, sr)
            assert abs(1200 * np.log2(np.median(tr["f0"][tr["voiced"]]) / (f0 * r))) < 20


def test_denoise_improves_snr_and_resonance_cut():
    sr = 22050
    clean = harmonic_tone(220.0, sr, 3.0, 5, 0.3) * np.r_[np.zeros(sr // 2), np.ones(3 * sr - sr // 2)]
    noise = RNG.standard_normal(len(clean)) * 0.03
    y, _ = kpr.denoise(clean + noise, sr)
    snr_in = 10 * np.log10(np.sum(clean ** 2) / np.sum(noise ** 2))
    snr_out = 10 * np.log10(np.sum(clean ** 2) / np.sum((y - clean) ** 2))
    assert snr_out - snr_in > 6
    x = RNG.standard_normal(sr * 2) * 0.1 + sine(3000.0, sr, 2.0, 0.5)
    y, info = kpr.resonance_suppress(x, sr)
    assert info["cuts"] and abs(info["cuts"][0][1] - 3000) < 10


def test_resample_preserves_tone():
    x = sine(1000.0, 44100, 1.0)
    y = kpr.resample(x, 44100, 48000)
    assert abs(len(y) - 48000) <= 1
    f = np.fft.rfftfreq(len(y), 1 / 48000)
    assert abs(f[np.argmax(np.abs(np.fft.rfft(y)))] - 1000) < 1.5


def test_nelder_mead_rosenbrock_and_quadratic():
    r = kn.nelder_mead(lambda p: (1 - p[0]) ** 2 + 100 * (p[1] - p[0] ** 2) ** 2, [-1.2, 1.0])
    assert r["converged"] and np.allclose(r["x"], [1, 1], atol=1e-4)
    r = kn.nelder_mead(lambda p: np.sum((p - np.array([3.0, -2.0, 0.5])) ** 2), [0, 0, 0])
    assert np.allclose(r["x"], [3, -2, 0.5], atol=1e-5)


def test_summation_error_bound_holds_against_exact_rational_sum():
    rng = np.random.default_rng(7)
    for _ in range(20):
        xs = rng.standard_normal(2000) * 10.0 ** rng.integers(-8, 8, 2000)
        exact = sum(F(float(v)) for v in xs)
        naive = 0.0
        for v in xs:
            naive += v
        comp, _ = kn.neumaier_sum(xs.tolist())
        b = kn.summation_error_bound(xs)
        assert abs(F(naive) - exact) <= F(b["recursive"])
        assert abs(F(comp) - exact) <= F(b["compensated"]) + F(abs(float(exact))) * F(2.0 ** -52)


def test_gain_automation_ramp_and_identity():
    sr = 1000
    x = np.ones(3000)
    y, info = kpr.gain_automation(x, sr, [(0.0, 0.0), (2.0, -6.0)])
    assert abs(y[0] - 1) < 1e-12 and abs(y[1000] - 10 ** (-3 / 20)) < 1e-9 and abs(y[2500] - 10 ** (-6 / 20)) < 1e-12
    assert np.array_equal(kpr.gain_automation(x, sr, [])[0], x)


def test_vibrato_rate():
    from universal214 import registry as R
    sr = 22050
    t = np.arange(sr * 2) / sr
    f = 220 * 2 ** (0.3 * np.sin(2 * np.pi * 5.5 * t) / 12)
    x = 0.3 * np.sin(2 * np.pi * np.cumsum(f) / sr) + 0.1 * np.sin(4 * np.pi * np.cumsum(f) / sr)
    v = R._vibrato(kp.yin(x, sr))
    assert abs(v["rate_hz"] - 5.5) < 0.3 and abs(v["extent_cents"] - 30) < 8


def test_edge_cases_silence_nan_short():
    sr = 48000
    z = np.zeros((sr, 2))
    assert kl.integrated_lufs(z, sr)[0] == float("-inf") and kl.true_peak(z, sr)[0] == 0.0
    assert kt.tempo(*kt.onset_strength(np.zeros(sr * 3), sr))["bpm"] is None
    assert not kp.yin(np.zeros(sr // 2), sr)["voiced"].any()
    with pytest.raises(ValueError):
        kpr.gain(np.array([np.nan, 1.0]), sr, 3.0)
    assert kl.integrated_lufs(np.ones((100, 1)) * 0.1, sr)[0] == float("-inf")  # shorter than one 400 ms block

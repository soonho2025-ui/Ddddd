"""Streaming transforms (stream214) and their building blocks: equality with the whole-file implementations."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from universal214 import stream214 as S, io213, k_loud as kl, registry as R, long214, native  # noqa: E402


def _music(sr=44100, dur=6.0, seed=3):
    rng = np.random.default_rng(seed)
    t = np.arange(int(sr * dur)) / sr
    env = 0.5 + 0.5 * np.sin(2 * np.pi * 0.7 * t) ** 2
    l = env * (0.3 * np.sin(2 * np.pi * 220 * t) + 0.15 * np.sin(2 * np.pi * 330.5 * t + 0.3)) + 0.03 * rng.standard_normal(len(t))
    r = env * (0.25 * np.sin(2 * np.pi * 277.2 * t + 1.0) + 0.1 * np.sin(2 * np.pi * 3150 * t)) + 0.03 * rng.standard_normal(len(t))
    hits = (np.arange(len(t)) % int(sr * 0.5)) < 200
    l = l + 0.6 * hits * rng.standard_normal(len(t)); r = r + 0.5 * hits * rng.standard_normal(len(t))
    return np.stack([l, r], 1), sr


CASES = [
    ("U213.XFORM.GAIN", {"db": -3.7}),
    ("U213.XFORM.POLARITY", {"channels": (1,)}),
    ("U213.XFORM.WIDTH", {"side_gain": 1.4}),
    ("U213.XFORM.PEQ", {"bands": (("peak", 1000.0, 1.0, 4.0), ("lowshelf", 120.0, 0.7, -3.0))}),
    ("U213.XFORM.COMPRESSOR", {"ratio": 4.0, "threshold_db": -24.0}),
    ("U213.XFORM.DITHER", {"bits": 16, "seed": 213}),
    ("U213.XFORM.TIME_STRETCH", {"rate": 1.25}),
    ("U213.XFORM.TIME_STRETCH", {"rate": 0.8}),
    ("U213.XFORM.PITCH_SHIFT", {"semitones": 3}),
    ("U213.XFORM.PITCH_SHIFT", {"semitones": -5}),
    ("U213.XFORM.RESONANCE", {}),
    ("U213.XFORM.DENOISE", {"strength": 1.0}),
    ("U213.XFORM.LIMITER", {"ceiling_dbtp": -1.0}),
]


@pytest.mark.parametrize("tid,params", CASES, ids=["%s-%s" % (t.split(".")[-1], i) for i, (t, _) in enumerate(CASES)])
@pytest.mark.parametrize("block", [4096, 777])
def test_streamed_transform_is_bit_exact(tid, params, block):
    x, sr = _music()
    if tid == "U213.XFORM.LIMITER":
        x = 3.0 * x
    r = S.verify(tid, x, sr, params, block_frames=block)
    assert r["bit_exact"], r


def test_integer_align_is_an_exact_shift_and_matches_the_fft_form():
    x, sr = _music(dur=3.0)
    y = S.streamed("U213.XFORM.ALIGN", x, sr, {"delay_samples": 17.0}, 1000)
    assert np.array_equal(y[17:], x[:-17]) and not np.any(y[:17])
    r = S.verify("U213.XFORM.ALIGN", x, sr, {"delay_samples": 17.0}, block_frames=1000)
    assert r["max_abs_diff"] < 1e-14, r          # whole-file form is an FFT phase ramp (rounding only)


@pytest.mark.parametrize("block", [1000, 777])
@pytest.mark.parametrize("d", [-17.0, -3.37, -0.25, 5.5])
def test_negative_and_positive_delays_stream_like_the_whole_file_fir(d, block):
    """A stem that leads the reference (negative delay) is advanced: first |d| samples dropped, zeros appended;
    same length and the same samples as k_time.frac_delay_fir on the whole file."""
    from universal214 import k_time as kt
    x, sr = _music(dur=2.0)
    n = len(x)
    st = S.AlignInt(d, x.shape[1], n) if d == int(d) else S.AlignFrac(d, x.shape[1], n)
    out = [st.process(x[i:i + block]) for i in range(0, n, block)]
    t = st.finish()
    y = np.concatenate([o for o in out + [t] if o is not None and len(o)], 0)
    ref = np.stack([kt.frac_delay_fir(x[:, c], d) for c in range(x.shape[1])], 1)
    assert y.shape == ref.shape
    assert np.max(np.abs(y - ref)) < 1e-12
    if d == int(d):                 # integer: an exact shift (the whole-file FIR adds rounding only)
        k = int(d)
        exp = np.r_[x[-k:], np.zeros((-k, x.shape[1]))] if k < 0 else np.r_[np.zeros((k, x.shape[1])), x[:n - k]]
        assert np.array_equal(y, exp)


def test_fractional_align_fir_matches_whole_file_fir_and_fft_form():
    x, sr = _music(dur=3.0)
    r = S.verify("U213.XFORM.ALIGN", x, sr, {"delay_samples": 3.37}, block_frames=1000)
    assert r["max_abs_diff"] < 1e-12, r
    from universal214 import k_process as P
    fft_form, _ = P.align(x, sr, delay_samples=3.37)
    y = S.streamed("U213.XFORM.ALIGN", x, sr, {"delay_samples": 3.37}, 1000)
    # the streamed form is a 64-tap windowed-sinc FIR, the whole-file form a circular FFT phase ramp: measured by band
    core = slice(200, len(x) - 200)
    D = np.abs(np.fft.rfft((fft_form - y)[core, 0])) ** 2
    F = np.abs(np.fft.rfft(fft_form[core, 0])) ** 2
    fr = np.fft.rfftfreq(len(D) * 2 - 2, 1 / sr)[: len(D)]
    for lo, hi, lim in ((0, 5000, -65), (5000, 15000, -50), (15000, 20000, -38)):
        m = (fr >= lo) & (fr < hi)
        assert 10 * np.log10(D[m].sum() / F[m].sum()) < lim, (lo, hi)


def test_formant_preserving_pitch_shift_two_pass_is_bit_exact():
    sr = 22050
    t = np.arange(int(sr * 12)) / sr
    f0 = 140 * (1 + 0.02 * np.sin(2 * np.pi * 5 * t))
    ph = 2 * np.pi * np.cumsum(f0) / sr
    v = sum(np.sin(k * ph) / k * np.exp(-((k * 140 - 700) / 400.0) ** 2) for k in range(1, 30))
    x = np.stack([v, 0.8 * v], 1) * 0.2
    r = S.verify("U213.XFORM.PITCH_SHIFT", x, sr, {"semitones": 4, "preserve_formants": True}, block_frames=4096)
    assert r["bit_exact"], r


def test_native_and_numpy_streams_agree_with_their_whole_file_forms():
    x, sr = _music(dur=3.0)
    for tid, p in (("U213.XFORM.COMPRESSOR", {"ratio": 3.0}), ("U213.XFORM.LIMITER", {"ceiling_dbtp": -1.0})):
        xx = 3 * x if tid == "U213.XFORM.LIMITER" else x
        assert S.verify(tid, xx, sr, p, 1500)["bit_exact"]
    assert native.available() in (True, False)


def test_wav_stream_writer_bytes_equal_write_wav(tmp_path):
    rng = np.random.default_rng(1)
    for ch in (1, 2, 6):
        x = rng.standard_normal((5001, ch)) * 0.4
        for bits, fl in ((16, False), (24, False), (32, True)):
            a = str(tmp_path / ("a%d%d%d.wav" % (ch, bits, fl)))
            b = str(tmp_path / ("s%d%d%d.wav" % (ch, bits, fl)))
            io213.write_wav(a, x, 48000, bits, fl)
            w = io213.WavStreamWriter(b, len(x), ch, 48000, bits, fl)
            for i in range(0, len(x), 999):
                w.write(x[i:i + 999])
            w.close()
            assert open(a, "rb").read() == open(b, "rb").read()


def test_rf64_header_roundtrip(tmp_path):
    x = np.random.default_rng(2).standard_normal((3000, 2)) * 0.3
    p = str(tmp_path / "rf64.wav")
    w = io213.WavStreamWriter(p, len(x), 2, 44100, 32, True, rf64=True)
    w.write(x); r = w.close()
    assert r["container"] == "RF64"
    info = io213.probe(p)
    y, sr, _ = io213.decode(p, info)
    assert sr == 44100 and np.array_equal(y, x.astype("<f4").astype(float))


def test_streamed_true_peak_and_noise_floor_equal_whole_file(tmp_path):
    x, sr = _music(dur=8.0)
    m = S.TpMeter(sr, 2)
    for i in range(0, len(x), 3333):
        m.push(x[i:i + 3333])
    r = m.result()
    assert r["true_peak_lin"] == kl.true_peak(x, sr)[0]
    assert r["integrated_lufs"] == kl.integrated_lufs(x, sr)[0]
    nf = long214.NoiseFloorAnalysis(str(tmp_path / "nf.npy"), sr, len(x))
    for i in range(0, len(x), 5000):
        nf.push(x[i:i + 5000])
    a = nf.result(); nf.close()
    b = R._noise_floor(x.mean(1), sr)
    assert a["snr_est_db"] == b["snr_est_db"] and a["floor_db"] == b["floor_db"]


def test_checkpointed_pass_resumes_to_identical_output(tmp_path):
    x, sr = _music(dur=6.0)
    raw = str(tmp_path / "in.f64")
    x.astype("<f8").tofile(raw)
    n = len(x)

    def fac(start):
        return S.raw_blocks(raw, 2, 4096, start)

    def stage():
        return long214.Chain([S.Peq((("peak", 900.0, 1.0, 5.0),), sr, 2), S.Compressor(sr, ratio=3.0), S.Gain(-2.0)], 2)
    ref = S.run_pass(fac, n, stage(), str(tmp_path / "ref.f64"), 2, meter_sr=sr)
    ck = str(tmp_path / "p.ckpt")
    with pytest.raises(KeyboardInterrupt):
        S.run_pass(fac, n, stage(), str(tmp_path / "out.f64"), 2, ckpt_path=ck, ckpt_every=8, meter_sr=sr, kill_after_blocks=24)
    assert os.path.exists(ck)
    res = S.run_pass(fac, n, None, str(tmp_path / "out.f64"), 2, ckpt_path=ck, ckpt_every=8, meter_sr=sr)
    assert res["resumed"] == 1
    assert open(str(tmp_path / "ref.f64"), "rb").read() == open(str(tmp_path / "out.f64"), "rb").read()
    assert res["meter"]["integrated_lufs"] == ref["meter"]["integrated_lufs"]
    assert res["meter"]["true_peak_lin"] == ref["meter"]["true_peak_lin"]

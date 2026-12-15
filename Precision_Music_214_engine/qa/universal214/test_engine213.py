"""Precision Music 213 — engine, codec, combination, streaming and reproducibility tests.

Every test builds its own synthetic input with known ground truth in a temporary folder.
Tests that need ffmpeg are skipped (never passed) when ffmpeg is missing.
Run:  python3 -m pytest -q qa/universal214/test_engine213.py
"""
import json
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from universal214 import (engine, io213, synth213 as S, registry as R, cache as CA, streaming, candidates as C,  # noqa: E402
                          k_time as kt, k_loud as kl, k_pitch as kp, k_process as kpr, k_spectral as ks, graph as G)

AUDIT = os.environ.get("PM214_AUDIT_DIR")  # optional: the static audit folder; tests do not need it
FFMPEG = io213.ffmpeg_path()[0]
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg not installed: codec tests cannot run (not counted as passed)")


def _wav(tmp_path, name, x, sr, bits=24, flt=False):
    p = str(tmp_path / (name + ".wav"))
    io213.write_wav(p, x, sr, bits, flt)
    return p


def _run(paths, out, **kw):
    kw.setdefault("audit_dir", AUDIT)
    return engine.run(paths, str(out), **kw)


def _by(L):
    return {r["technology_id"]: r for r in L["records"]}


def _cand(L, cid):
    return next(c for c in L["candidates"] if c["id"] == cid)


@pytest.fixture(scope="module")
def drums(tmp_path_factory):
    d = tmp_path_factory.mktemp("drums")
    x, t = S.music(44100, 120.0, 4, True)
    return _wav(d, "drums", x, 44100), t


# ------------------------------------------------------------------ registry and graph

def test_registry_integrity_is_clean():
    assert R.integrity() == []


def test_registry_entries_have_25_fields():
    for t in R.T:
        e = R.entry_dict(t)
        assert len(R.FIELDS) == 25 and all(k in e for k in R.FIELDS), t.id


# ------------------------------------------------------------------ identity, protection, approval

def test_engine_identity_and_protection(drums, tmp_path):
    path, truth = drums
    before = io213.sha256_file(path)
    L = _run([path], tmp_path / "o", goal={"target_lufs": -14.0}, protect=[(1.0, 2.0)], approve="C0_identity")
    assert io213.sha256_file(path) == before
    assert L["originals_unchanged"] == [True]
    c0 = _cand(L, "C0_identity")
    x, sr, _ = io213.decode(path)
    y, _, _ = io213.decode(c0["file"])
    # float32 output of an identity candidate equals the input up to float32 rounding
    assert np.max(np.abs(y - x.astype(np.float32).astype(np.float64))) == 0.0
    for c in L["candidates"]:
        if c["status"] == "EVALUATED" and len(c.get("chain", [])) and c["metrics"]["length_samples"] == len(x):
            assert c["metrics"]["protected_exact"] is True, c["id"]
    rec = L["selection"]["recommended"]
    assert _cand(L, rec)["metrics"]["protected_exact"] is True
    assert L["selection"]["fused_score"] is None
    assert L["selection"]["user_approval"]["approved"] == "C0_identity"
    # every technology carries one of the nine statuses and a reason when it did not run
    by = _by(L)
    assert set(by) == {t.id for t in R.T}
    for r in L["records"]:
        assert r["status"] in R.STATUSES
        if r["status"] not in ("EXECUTED", "ANALYSIS_ONLY", "IDENTITY_APPLIED"):
            assert r.get("reason") or r.get("decision"), r["technology_id"]
        assert r["status"] != "FAILED", (r["technology_id"], r.get("reason"))
    # identity transforms were really called and gave bit-identical output
    for r in L["records"]:
        if r["status"] == "IDENTITY_APPLIED":
            assert r.get("output_identical") is True, r["technology_id"]
    # the loudness target is met by the recommended candidate within 0.2 LU (protected second kept exact)
    m = _cand(L, rec)["metrics"]
    assert abs(m["lufs"] - (-14.0)) < 0.2 and m["true_peak_dbtp"] <= -1.0 + 1e-9


def test_engine_noise_floor_record(drums, tmp_path):
    L = _run([drums[0]], tmp_path / "o", goal={})
    nf = _by(L)["U213.LOUD.NOISE_FLOOR"]
    assert nf["status"] == "EXECUTED" and nf["result"]["snr_est_db"] > 30   # clean synthetic music


def test_reproducible_run(drums, tmp_path):
    goal = {"target_lufs": -16.0, "output_bits": 16}
    a = _run([drums[0]], tmp_path / "a", goal=goal)
    b = _run([drums[0]], tmp_path / "b", goal=goal)
    ha = {c["id"]: c["sha256"] for c in a["candidates"] if c.get("sha256")}
    hb = {c["id"]: c["sha256"] for c in b["candidates"] if c.get("sha256")}
    assert ha and ha == hb
    assert a["selection"]["recommended"] == b["selection"]["recommended"]
    strip = lambda L: [(r["technology_id"], r["status"], json.dumps(r.get("result"), sort_keys=True, default=str)) for r in L["records"]]
    assert strip(a) == strip(b)


def test_existing_run_directory_is_never_overwritten(drums, tmp_path):
    _run([drums[0]], tmp_path / "o", goal={})
    with pytest.raises(FileExistsError):
        _run([drums[0]], tmp_path / "o", goal={})


# ------------------------------------------------------------------ adaptive behaviour by audio type

@pytest.mark.parametrize("kind", ["vocal", "speech", "environmental", "percussion", "melody"])
def test_audio_type_and_adaptation(kind, tmp_path):
    fn = {"vocal": S.vocal, "speech": S.speech, "environmental": S.environmental, "percussion": S.percussion, "melody": S.melody}[kind]
    x, t = fn()
    sr = 16000 if kind == "speech" else 44100
    L = _run([_wav(tmp_path, kind, x, sr)], tmp_path / "o", goal={})
    want = {"vocal": "vocal", "speech": "speech", "environmental": "environmental", "percussion": "percussion",
            "melody": "monophonic_pitched"}[kind]
    assert L["context"]["audio_type"] == want, L["context"]["evidence"]
    by = _by(L)
    if kind in ("environmental", "percussion"):
        assert by["U213.PITCH.KEY"]["status"] == "NOT_APPLICABLE"          # no key invented for unpitched sound
    if kind == "environmental":
        assert by["U213.TIME.TEMPO"]["status"] == "NOT_APPLICABLE" or by["U213.TIME.TEMPO"]["result"].get("bpm") is None
    if kind == "vocal":
        v = by["U213.PITCH.VIBRATO"]["result"]
        assert abs(v["rate_hz"] - 5.5) < 0.3 and 15 < v["extent_cents"] < 45
    if kind == "percussion":
        assert abs(by["U213.TIME.TEMPO"]["result"]["bpm"] - 100.0) < 1.0
    assert not [r for r in L["records"] if r["status"] == "FAILED"]


def test_no_tempo_is_invented_for_drumless_music(tmp_path):
    x, t = S.music(44100, 120.0, 4, False)
    L = _run([_wav(tmp_path, "nodrums", x, 44100)], tmp_path / "o", goal={"target_bpm": 100})
    by = _by(L)
    assert by["U213.XFORM.TIME_STRETCH"]["status"] == "IDENTITY_APPLIED"
    assert "none invented" in L["decisions"]["U213.XFORM.TIME_STRETCH"]["why"]
    # the unmet request is stated in the selection, not silently dropped
    assert any("target_bpm cannot be applied" in u for u in L["selection"]["unmet_goals"])


def test_tempo_change_is_verified_at_the_input_metric_level(tmp_path):
    # 120 BPM with eighth-note hi-hats slowed to 100 BPM: the free estimate of the result reads the
    # 200 BPM hi-hat level, so the goal is checked at the metric level the input was read at
    x, t = S.music(44100, 120.0, 8, True)
    L = _run([_wav(tmp_path, "d", x, 44100)], tmp_path / "o", goal={"target_bpm": 100})
    rec = next(c for c in L["candidates"] if c["id"] == L["selection"]["recommended"])
    m = rec["metrics"]
    assert "TIME_STRETCH" in " ".join(rec["chain"])
    assert abs(m["tempo_bpm_measured"] - 100.0) < 0.5, m
    assert "same metric level" in m["tempo_measure_method"]
    assert L["selection"]["unmet_goals"] == []


# ------------------------------------------------------------------ combination tests (spec 11)

def test_combo_denoise_plus_pitch(tmp_path):
    x, _ = S.melody()
    rng = np.random.default_rng(11)
    noisy = x + 0.02 * rng.standard_normal(len(x))
    L = _run([_wav(tmp_path, "nm", noisy, 44100)], tmp_path / "o", goal={"denoise": True, "pitch_semitones": 3})
    # both orders are built; whichever is recommended must contain both and meet both requests
    ids = {c["id"] for c in L["candidates"]}
    assert "C_chain_canonical" in ids
    c = _cand(L, L["selection"]["recommended"])
    assert {"U213.XFORM.DENOISE", "U213.XFORM.PITCH_SHIFT"} <= set(c["chain"])
    assert abs(c["metrics"]["pitch_shift_cents_measured"] - 300) < 15
    assert c["metrics"]["snr_est_db"] > _cand(L, "C0_identity")["metrics"]["snr_est_db"] + 3
    assert "does not include requested" in " ".join(_cand(L, "C0_identity").get("rejected", []))


def test_combo_pitch_plus_time(tmp_path):
    x, _ = S.melody()
    L = _run([_wav(tmp_path, "m", x, 44100)], tmp_path / "o", goal={"pitch_semitones": -2, "time_rate": 1.25})
    c = _cand(L, "C_chain_canonical")
    assert abs(c["metrics"]["length_samples"] / len(x) - 1.25) < 0.01
    assert abs(c["metrics"]["pitch_shift_cents_measured"] + 200) < 15
    # order between the two was measured, not assumed
    pairs = [o for o in L["graph"]["6_order_sensitive"] if set(o.get("pair", [])) == {"U213.XFORM.TIME_STRETCH", "U213.XFORM.PITCH_SHIFT"}]
    assert pairs and pairs[0]["status"] in ("MEASURED", "NOT_APPLICABLE")


def test_combo_phase_align_plus_stereo(tmp_path):
    x, _ = S.music(44100, 120.0, 2, True)
    st = np.stack([x, -kt.frac_delay_fft(x, 0.0)], 1)      # right channel polarity-inverted
    L = _run([_wav(tmp_path, "inv", st, 44100)], tmp_path / "o", goal={"width": 1.3})
    by = _by(L)
    assert by["U213.SPACE.POLARITY"]["result"]["inverted"] is True
    c = _cand(L, "C_chain_canonical")
    assert c["chain"].index("U213.XFORM.POLARITY") < c["chain"].index("U213.XFORM.WIDTH")
    assert c["metrics"]["stereo_corr"] > 0.9


def test_combo_eq_plus_limit(drums, tmp_path):
    goal = {"eq_bands": [["peak", 3000.0, 1.0, 6.0]], "target_lufs": -12.0}
    L = _run([drums[0]], tmp_path / "o", goal=goal)
    c = _cand(L, L["selection"]["recommended"])
    assert "U213.XFORM.PEQ" in c["chain"] and "U213.XFORM.LIMITER" in c["chain"]
    assert c["metrics"]["true_peak_dbtp"] <= -1.0 + 1e-9 and abs(c["metrics"]["lufs"] + 12.0) < 0.2
    swap = [x for x in L["candidates"] if x["id"].startswith("C_chain_swap") and "limiter" in x["id"]]
    assert swap and any("true peak above ceiling" in " ".join(s.get("rejected", [])) for s in swap)


def test_combo_multistem_align_plus_masking(tmp_path):
    st, t = S.multistem()
    ps = [_wav(tmp_path, "stem%d" % k, s, 48000, 32, True) for k, s in enumerate(st)]
    L = _run(ps, tmp_path / "o", goal={})
    assert L["context"]["audio_type"] == "multistem"
    d = {q["stem"]: q["delay_samples"] for q in L["decisions"]["U213.XFORM.ALIGN"]["stem_delays"]}
    assert abs(d[1] - 7.25) < 0.05 and abs(d[2] + 3.5) < 0.05
    by = _by(L)
    assert by["U213.SPEC.MASKING_STEMS"]["status"] == "EXECUTED"
    al = _cand(L, "C_stem_align")
    assert max(abs(r) for r in al["metrics"]["residual_delays_samples"]) < 0.1
    assert L["selection"]["recommended"] in ("C_stem_align", "C_stem_align_trim")


def test_combo_preservation_plus_auto_optimisation(drums, tmp_path):
    L = _run([drums[0]], tmp_path / "o", goal={"target_lufs": -14.0, "denoise": True}, protect=[(0.5, 1.5), (3.0, 3.5)])
    for c in L["candidates"]:
        if c["status"] == "EVALUATED":
            assert c["metrics"]["protected_exact"] is True, c["id"]
    assert L["audit"]["metrics"]["9_preservation"]["value"] == 1.0


def test_protection_conflicts_with_length_change(drums, tmp_path):
    L = _run([drums[0]], tmp_path / "o", goal={"time_rate": 1.1}, protect=[(1.0, 2.0)])
    by = _by(L)
    assert by["U213.XFORM.TIME_STRETCH"]["status"] == "CONFLICT_RESOLVED"
    assert L["selection"]["recommended"] == "C0_identity" or "time_stretch" not in L["selection"]["recommended"]


def test_combo_multires_plus_long_streaming(tmp_path, monkeypatch):
    sr = 44100
    x, _ = S.music(sr, 120.0, 16, True)                         # 32 s
    p = _wav(tmp_path, "long", np.tile(x, 2), sr, 16)            # 64 s
    whole = CA.FeatureCache(io213.decode(p)[0], sr)
    for bf in (4096, 30000):
        s = streaming.analyze_file(p, block_frames=bf)
        assert abs(s["integrated_lufs"] - whole.integrated()[0]) < 1e-9
        assert abs(s["true_peak_dbtp"] - kl.db(whole.true_peak()[0])) < 1e-9
        assert abs(s["tempo"]["bpm"] - 120.0) < 1.0
    # the engine switches to the streaming path above its long-file threshold
    monkeypatch.setattr(engine, "LONG_FILE_S", 30.0)
    L = _run([p], tmp_path / "o", goal={})
    assert L.get("mode") == "long_streaming"
    assert L["originals_unchanged"] == [True]
    # multi-resolution STFT on the same signal: each resolution reconstructs exactly
    m = x[: sr * 4]
    for n_fft in (512, 2048, 8192):
        y = ks.istft(ks.stft(m, n_fft, n_fft // 4), n_fft, n_fft // 4, length=len(m))
        assert np.max(np.abs(y - m)) < 1e-10


# ------------------------------------------------------------------ formats

@needs_ffmpeg
@pytest.mark.parametrize("name,ext,args,lossless", [c for c in S.CODECS if c[2] is not None])
def test_codec_decode(name, ext, args, lossless, tmp_path):
    sr = 44100
    x, _ = S.music(sr, 120.0, 1, True)
    xs = np.stack([x, np.roll(x, 3) * 0.9], 1) * 0.8
    ref = np.round(xs * 32767) / 32768.0                         # 16-bit grid so lossless codecs must be exact
    p = str(tmp_path / ("c." + ext))
    io213.encode_with_ffmpeg(ref, sr, p, args + (["-sample_fmt", "s16"] if name == "flac" else []))
    info = io213.probe(p)
    assert info["status"] == "OK" and info["channels"] == 2
    y, ysr, inf = io213.decode(p, info)
    assert info["lossless"] == lossless
    if lossless:
        assert ysr == sr and y.shape == ref.shape and np.max(np.abs(y - ref)) < 1e-9
    else:
        assert inf.get("information_loss")                       # lossy decode is recorded as such
        n = min(len(y), len(ref))
        if ysr == sr:
            lag = int(round(kt.gcc_phat(ref[:n, 0], y[:n, 0], sr, 0.2)["delay_samples"]))
            a = ref[: n - abs(lag)] if lag >= 0 else ref[-lag:n]
            b = y[lag:n] if lag >= 0 else y[: n + lag]
            snr = 10 * np.log10(np.sum(a ** 2) / np.sum((a - b) ** 2))
            assert snr > 10, snr


def test_wav_formats_native(tmp_path):
    sr = 48000
    x = 0.5 * np.sin(2 * np.pi * 997 * np.arange(sr) / sr)
    for bits, flt, tol in ((8, False, 1 / 128), (16, False, 1 / 32768), (24, False, 2 ** -23), (32, False, 2 ** -31), (32, True, 1e-7), (64, True, 0)):
        p = _wav(tmp_path, "w%d%s" % (bits, flt), np.stack([x, x * 0.5, x * 0.25], 1), sr, bits, flt)
        y, ysr, _ = io213.decode(p)
        assert ysr == sr and y.shape == (sr, 3)
        assert np.max(np.abs(y[:, 0] - x)) <= tol + 1e-12
    with pytest.raises(ValueError):
        io213.write_wav(str(tmp_path / "bad.wav"), x, sr, 24, True)


def test_unsupported_file_is_reported_not_guessed(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"\x00not audio" * 100)
    info = io213.probe(str(p))
    assert info["status"] in ("UNSUPPORTED", "FAILED")


def test_mixed_sample_rates_are_resampled_with_record(tmp_path):
    a, _ = S.music(44100, 120.0, 2, True)
    b, _ = S.music(48000, 120.0, 2, True)
    L = _run([_wav(tmp_path, "a", a, 44100), _wav(tmp_path, "b", b, 48000)], tmp_path / "o", goal={})
    st = [s for s in L["stages"] if s["stage"] == "decode"]
    assert st and "resampled" in json.dumps(st[0]["output_contract"])


def test_surround_51_downmix(tmp_path):
    x, t = S.surround51()
    L = _run([_wav(tmp_path, "s", x, 48000)], tmp_path / "o", goal={})
    by = _by(L)
    assert by["U213.SPACE.DOWNMIX_51"]["status"] == "EXECUTED"
    assert by["U213.XFORM.WIDTH"]["status"] == "NOT_APPLICABLE"


def test_surround_714_layout_downmix_loudness(tmp_path):
    x, t = S.surround714()
    L = _run([_wav(tmp_path, "s714", x, 48000)], tmp_path / "o", goal={"target_lufs": -20.0}, legacy=False)
    by = _by(L)
    assert by["U213.SPACE.LAYOUT"]["result"]["name"] == "7.1.4"
    assert by["U213.SPACE.DOWNMIX_MULTI"]["status"] == "EXECUTED"
    assert by["U213.SPACE.DOWNMIX_MULTI"]["result"]["2.0"]["dropped"] == ["LFE"]
    assert by["U213.SPACE.DOWNMIX_51"]["status"] == "NOT_APPLICABLE"
    c = _cand(L, L["selection"]["recommended"])
    assert abs(c["metrics"]["lufs"] + 20.0) < 0.2
    from universal214 import k_loud as kl
    assert kl.LAYOUT_OVERRIDE is None                    # per-run weights are not left behind


def test_hires_96k_loudness_and_dither(tmp_path):
    x, _ = S.music(96000, 120.0, 2, True)
    L = _run([_wav(tmp_path, "h", x, 96000)], tmp_path / "o", goal={"output_bits": 16, "target_lufs": -14.0})
    c = _cand(L, L["selection"]["recommended"])
    assert "U213.XFORM.DITHER" in c["chain"]
    assert abs(c["metrics"]["lufs"] + 14.0) < 0.2


# ------------------------------------------------------------------ every U213 technology is invoked somewhere

def test_every_u213_technology_is_invoked(tmp_path):
    seen = {}
    jobs = [("drums", S.music(44100, 120.0, 4, True)[0], 44100, {"target_lufs": -14.0, "output_bits": 16, "eq_bands": [["peak", 2000.0, 1.0, -3.0]],
                                                              "compress_ratio": 2.0, "tone": True, "denoise": True}),
            ("vocal", S.vocal()[0], 44100, {"pitch_semitones": 1, "time_rate": 1.1}),
            ("env", S.environmental()[0], 44100, {}),
            ("tone", np.sin(2 * np.pi * 1000 * np.arange(44100 * 2) / 44100) * 0.5, 44100, {})]
    st = S.music(44100, 120.0, 2, True)[0]
    jobs.append(("stereo", np.stack([st, -st * 0.8], 1), 44100, {"width": 0.8}))
    s51 = S.surround51()[0]
    jobs.append(("s51", s51, 48000, {}))
    for name, x, sr, goal in jobs:
        L = _run([_wav(tmp_path, name, x, sr)], tmp_path / ("o_" + name), goal=goal)
        for r in L["records"]:
            seen.setdefault(r["technology_id"], set()).add(r["status"])
    stems, _ = S.multistem()
    L = _run([_wav(tmp_path, "st%d" % k, s, 48000, 32, True) for k, s in enumerate(stems)], tmp_path / "o_stems", goal={})
    for r in L["records"]:
        seen.setdefault(r["technology_id"], set()).add(r["status"])
    called = {"EXECUTED", "ANALYSIS_ONLY", "IDENTITY_APPLIED"}
    never = [t for t, s in seen.items() if not (s & called)]
    failed = [t for t, s in seen.items() if "FAILED" in s]
    assert not failed, failed
    assert not never, never
    assert set(seen) == {t.id for t in R.T}


# ------------------------------------------------------------------ graph compiler

def test_graph_compiler_outputs_and_order_measurement(drums, tmp_path):
    L = _run([drums[0]], tmp_path / "o", goal={"target_lufs": -14.0})
    g = L["graph"]
    for k in G.OUTPUT_KEYS:
        assert k in g, k
    om = [o for o in g["6_order_sensitive"] if o.get("status") == "MEASURED"]
    assert om and all("rms_difference_db_rel" in o for o in om)

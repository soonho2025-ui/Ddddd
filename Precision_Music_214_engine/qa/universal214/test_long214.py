"""214 long-file mode (long214): the streamed run reproduces the in-memory run byte for byte, an interrupted run
resumes to the same bytes, multistem and ADM inputs run in long mode, legacy techniques run per segment.

The files here are short (16 s) and the long-mode threshold is lowered so the whole long path (streamed passes,
segment workers, checkpoints, manifest) runs in a test-sized time; the 150 s and 20 min runs are recorded in
evidence/long_mode/."""
import hashlib
import json
import os
import sys
import tempfile

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "tools"))
from universal214 import engine, io213, long214, synth213  # noqa: E402

SR = 44100
GOAL = {"target_lufs": -16.0, "denoise": True, "tone": True}
OPTS = {"segment_s": 5.0, "segment_workers": 1, "block_frames": 8192, "ckpt_every": 4}


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _music16(path):
    m, _ = synth213.music(SR, 120.0, 8)
    x = np.stack([m, 0.9 * m], 1)
    t = np.arange(len(x)) / SR
    rng = np.random.default_rng(7)
    x = x * (0.6 + 0.4 * np.sin(2 * np.pi * t / 7.0))[:, None]
    x = x + 0.02 * rng.standard_normal(x.shape) + 0.05 * np.sin(2 * np.pi * 3150 * t)[:, None]
    x = 0.5 * x / np.max(np.abs(x))
    io213.write_wav(path, x, SR, 24)
    return path


@pytest.fixture(scope="module")
def work():
    with tempfile.TemporaryDirectory() as d:
        src = _music16(os.path.join(d, "in16.wav"))
        yield d, src


def _cand(led, cid):
    c = [c for c in led["candidates"] if c["id"] == cid]
    assert c, [c["id"] for c in led["candidates"]]
    return c[0]


def test_long_mode_output_equals_in_memory_engine(work):
    d, src = work
    before = _sha(src)
    norm = engine.run([src], os.path.join(d, "norm"), goal=GOAL, legacy=False)
    lng = engine.run([src], os.path.join(d, "long"), goal=GOAL, legacy=False, long_threshold_s=5.0, long_opts=OPTS)
    assert lng["mode"] == "long_streaming" and norm.get("mode") != "long_streaming"
    a = _cand(norm, "C_chain_canonical")
    b = _cand(lng, "C_long_chain_canonical")
    assert a["chain"] == b["chain"] and a["chain"]
    assert a["sha256"] == b["sha256"]
    # same decision per transform in both modes
    dn = {r["technology_id"]: r["status"] for r in norm["records"] if r["technology_id"].startswith("U213.XFORM")}
    dl = {r["technology_id"]: r["status"] for r in lng["records"] if r["technology_id"].startswith("U213.XFORM")}
    assert dn == dl
    assert len(lng["long"]["segments"]["bounds"]) >= 3
    assert _sha(src) == before and all(lng["originals_unchanged"])


def test_interrupted_long_run_resumes_to_identical_bytes(work):
    d, src = work
    ref = engine.run([src], os.path.join(d, "ref"), goal=GOAL, legacy=False, long_threshold_s=5.0, long_opts=OPTS)
    out = os.path.join(d, "res")
    with pytest.raises(KeyboardInterrupt):
        engine.run([src], out, goal=GOAL, legacy=False, long_threshold_s=5.0, long_opts=dict(OPTS, kill={"pass": 1, "after_blocks": 20}))
    with pytest.raises(KeyboardInterrupt):
        engine.run([src], out, goal=GOAL, legacy=False, long_threshold_s=5.0,
                   long_opts=dict(OPTS, kill={"pass": 2, "after_blocks": 30}), resume=True)
    with pytest.raises(KeyboardInterrupt):
        engine.run([src], out, goal=GOAL, legacy=False, long_threshold_s=5.0,
                   long_opts=dict(OPTS, kill={"pass": 2, "after_blocks": 5}), resume=True)
    led = engine.run([src], out, goal=GOAL, legacy=False, long_threshold_s=5.0, long_opts=OPTS, resume=True)
    a = _cand(ref, "C_long_chain_canonical")
    b = _cand(led, "C_long_chain_canonical")
    assert a["sha256"] == b["sha256"]
    assert led["long"]["manifest"]["resumes"] == 3
    assert any(s["stage"] == "resume" for s in led["stages"])
    # a finished run is never resumed or overwritten
    with pytest.raises(FileExistsError):
        engine.run([src], out, goal=GOAL, legacy=False, long_threshold_s=5.0, long_opts=OPTS, resume=True)


def test_multistem_long_mode_measures_delays_and_aligns():
    with tempfile.TemporaryDirectory() as d:
        stems, truth = synth213.multistem(48000)
        paths = []
        for k, s in enumerate(stems):
            p = os.path.join(d, "stem%d.wav" % k)
            io213.write_wav(p, np.tile(s, 2)[:, None], 48000, 32, float_format=True)
            paths.append(p)
        led = engine.run(paths, os.path.join(d, "out"), goal={"target_lufs": -18.0}, legacy=False, long_threshold_s=5.0,
                         long_opts={"segment_s": 4.0, "segment_workers": 1, "block_frames": 4096})
        assert led["mode"] == "long_streaming"
        al = _cand(led, "C_stem_align")
        got = {q["stem"]: q["delay_samples"] for q in led["long"]["delays"]}
        for k, t in enumerate(truth["delays_samples"]):
            if k in got:
                assert abs(got[k] - t) < 0.1, (got, truth["delays_samples"])
        assert set(got) >= {1, 2}
        assert al["status"] == "EVALUATED" and os.path.exists(al["file"])
        assert all(led["originals_unchanged"])


def test_adm_long_mode_renders_and_keeps_metadata():
    import adm_validate as V
    with tempfile.TemporaryDirectory() as d:
        files = V.make_cases(d)
        led = engine.run([files["D_common_bed_5_1"]], os.path.join(d, "out"), goal={"target_lufs": -23.0}, legacy=False,
                         long_threshold_s=1.0, long_opts={"segment_s": 1.0, "segment_workers": 1, "block_frames": 4096})
        assert led["mode"] == "long_streaming"
        ob = led["adm"]["object_based_output"]
        assert ob["chna_identical"] and ob["axml_identical"] and ob["render_check"]["passed"]
        assert {r["layout"] for r in led["adm"]["renders"]} >= {"0+2+0", "0+5+0"}
        assert all(led["originals_unchanged"])


def test_segment_bounds_cover_the_file_exactly():
    for n in (1, 44099, 44100 * 30, 44100 * 61 + 5, 44100 * 3600 + 17):
        b = long214.segment_bounds(n, 44100, 30.0)          # (start, frames)
        assert b[0][0] == 0 and b[-1][0] + b[-1][1] == n
        assert all(x[0] + x[1] == y[0] for x, y in zip(b, b[1:]))
        assert all(f >= 44100 * 30 for _, f in b[:-1]) and (len(b) == 1 or b[-1][1] >= 44100 * 15)


def test_long_mode_keeps_each_segments_input_integrity(tmp_path, monkeypatch):
    # long mode runs the legacy layer once per chosen segment: each segment's own summary (input-copy integrity,
    # command-line runs) is written next to its run, and the integrity of every segment reaches the input's summary
    from universal214 import legacy_bridge as LB
    sr = 8000
    x = ((np.arange(sr * 3) % 100) / 100.0 - 0.5)[:, None] * 0.1
    src = tmp_path / "src.f64"
    x.astype("<f8").tofile(str(src))
    bounds = [(0, sr), (sr, sr), (2 * sr, sr)]
    seen = []

    def fake_run(xs, rate, wav, work, rows, contracts, **kw):
        seen.append((len(xs), rate, os.path.exists(wav), float(xs[0, 0])))
        return ([{"technology_id": "LT00001", "status": "EXECUTED", "reason": "ran", "how": "direct"}],
                {"input_integrity": {"input.wav": {"sha256": "ab" * 32, "unchanged": True}},
                 "cli_contracts": [{"file": "qa/finish212/dry213.cjs", "rc": 0}]})
    monkeypatch.setattr(LB, "run", fake_run)
    monkeypatch.setattr(LB, "read_contracts", lambda p: {})
    monkeypatch.setattr(LB, "load_v5", lambda p: None)

    class Job:
        def step(self, name, fn):
            return fn()
    job = Job()
    job.sr = sr
    recs, summ = long214.legacy_segments(job, str(src), 1, bounds, str(tmp_path / "lw"), [], None, None, {"keep": True},
                                         which="all")
    assert [s[:3] for s in seen] == [(sr, sr, True)] * 3
    assert [round(s[3], 6) for s in seen] == [round(x[0, 0], 6), round(x[sr, 0], 6), round(x[2 * sr, 0], 6)]
    assert summ["input_integrity"] == {"seg_%05d:input.wav" % k: {"sha256": "ab" * 32, "unchanged": True}
                                       for k in range(3)}
    for k in range(3):
        j = json.load(open(tmp_path / "lw" / ("seg_%05d" % k) / "legacy_summary.json"))
        assert j["segment"] == k and j["input_integrity"]["input.wav"]["unchanged"] is True
        assert j["cli_contracts"][0]["rc"] == 0 and j["seconds_of_audio"] == 1.0
    assert recs[0]["status"] == "EXECUTED" and recs[0]["segments"] == [0, 1, 2]

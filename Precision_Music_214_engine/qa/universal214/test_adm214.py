"""ADM BWF support (adm214): reference vectors, render invariants, metadata preservation, engine run."""
import os
import struct
import sys
import tempfile

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from universal214 import adm214 as A  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PVS = os.path.join(HERE, "evidence", "adm_reference", "psp_pvs")
sys.path.insert(0, os.path.join(HERE, "tools"))


def _vectors():
    return sorted(f[:-4] for f in os.listdir(PVS) if f.endswith(".npz"))


@pytest.mark.parametrize("name", _vectors())
def test_point_source_panner_matches_bs2127_reference_vectors(name):
    ref = np.load(os.path.join(PVS, name + ".npz"))["pv"]
    lay = name.split("_")[0]
    chans = [dict(c) for c in A.layout_channels(lay)]
    if name == "4+9+0_45":
        for c in chans:
            if c["name"] in ("M+SC", "M-SC"):
                c["az"] = 45.0 if c["az"] > 0 else -45.0
    psp = A.PointSourcePanner(lay, chans)
    az, el = np.meshgrid(np.linspace(-180, 180, 31), np.linspace(-90, 90, 15))
    got = np.array([[psp.gains(A.cart(az[i, j], el[i, j])) for j in range(31)] for i in range(15)])
    assert np.max(np.abs(got - ref)) < 1e-10


def _cases(tmp):
    import adm_validate as V
    return V.make_cases(tmp)


def test_render_is_block_size_invariant_and_preserves_metadata():
    with tempfile.TemporaryDirectory() as d:
        files = _cases(d)
        p = files["B_moving_objects"]
        y1, rep = A.render(p, "4+7+0")
        y2, _ = A.render(p, "4+7+0", block_frames=997)
        assert np.max(np.abs(y1 - y2)) < 1e-12
        assert rep["channels"][3] == "LFE1" and len(rep["items"]) == 4
        dst = os.path.join(d, "g.wav")
        v = A.scale_preserving(p, dst, 0.5)
        assert v["chna_identical"] and v["axml_identical"]
        y3, _ = A.render(dst, "4+7+0")
        assert np.max(np.abs(y3 - 0.5 * y1)) < 1e-6


def test_native_refuses_extent_and_chna_only_uses_common_definitions():
    with tempfile.TemporaryDirectory() as d:
        files = _cases(d)
        with pytest.raises(A.NativeUnsupported):
            A.render(files["F_extent_diffuse"], "0+5+0")
        y, rep = A.render(files["G_chna_only_5_1"], "0+5+0")
        x = A.read_samples(files["G_chna_only_5_1"])
        assert np.array_equal(y, x)          # 5.1 common pack to 0+5+0 is an identity routing
        s = A.summary(files["G_chna_only_5_1"])
        assert s["common_definitions_used"] == 6 and s["item_types"] == {"DirectSpeakers": 6}


def test_matches_reference_renderer_when_installed():
    if not A.ear_python():
        pytest.skip("UNVERIFIED here: EBU ADM Renderer (ear) not installed")
    with tempfile.TemporaryDirectory() as d:
        files = _cases(d)
        for name in ("A_static_objects", "B_moving_objects", "D2_common_bed_7_1_4", "E_direct_speakers"):
            for lay in ("0+2+0", "4+7+0", "9+10+3"):
                y, _ = A.render(files[name], lay)
                r, rep = A.render_reference(files[name], lay, os.path.join(d, "%s_%s.wav" % (name, lay)))
                assert rep["status"] == "OK"
                assert np.max(np.abs(y - r)) < 2e-7, (name, lay)
        y, rec = A.render_any(files["F_extent_diffuse"], "0+5+0", os.path.join(d, "w"))
        assert y is not None and rec["path"] == "reference" and "extent" in rec["native_refused"]


def test_engine_run_on_adm_bwf():
    from universal214 import engine
    with tempfile.TemporaryDirectory() as d:
        files = _cases(d)
        led = engine.run([files["D_common_bed_5_1"]], os.path.join(d, "out"), goal={"target_lufs": -23.0}, legacy=False)
        assert led["inputs"][0]["adm"]["item_types"] == {"DirectSpeakers": 6, "Objects": 1}
        ob = led["adm"]["object_based_output"]
        assert ob["chna_identical"] and ob["axml_identical"] and ob["render_check"]["passed"]
        assert {r["layout"] for r in led["adm"]["renders"]} >= {"0+2+0", "0+5+0", "4+7+0"}
        assert all(led["originals_unchanged"])


def test_damf_is_reported_unsupported():
    from universal214 import io213
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "mix.atmos")
        open(p, "w").write("version: 1\n")
        info = io213.probe(p)
        assert info["status"] == "UNSUPPORTED" and "ADM BWF" in info["reason"]

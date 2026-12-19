"""Desktop bridge over loopback, and the command-line entry point.
Run: python3 -m pytest -q qa/universal214/test_bridge213.py"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))
from universal214 import bridge213, io213, synth213 as S  # noqa: E402


def _req(srv, path, data=None, token=None):
    url = "http://127.0.0.1:%d%s" % (srv.server_address[1], path)
    r = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    r.add_header("X-PM213-Token", srv.token if token is None else token)
    with urllib.request.urlopen(r, timeout=300) as f:
        return f.status, f.read(), f.headers.get("Content-Type")


@pytest.fixture()
def srv(tmp_path):
    s = bridge213.start_background(0, str(tmp_path / "bridge"))
    yield s
    s.shutdown(); s.server_close()


def test_bridge_loopback_analyze_and_fetch(srv, tmp_path):
    x, _ = S.music(44100, 120.0, 2, True)
    p = str(tmp_path / "in.wav")
    io213.write_wav(p, x, 44100, 16)
    raw = open(p, "rb").read()
    code, body, _ = _req(srv, "/health")
    assert code == 200 and json.loads(body)["version"] == "214.0.0"
    code, body, _ = _req(srv, "/registry")
    reg = json.loads(body)
    assert code == 200 and all(e["android_runtime"] == "UNAVAILABLE" for e in reg)
    q = "/analyze?goal=%7B%22target_lufs%22%3A-14%7D&protect=1-1.5"
    code, body, _ = _req(srv, q, raw)
    j = json.loads(body)
    assert code == 200 and j["originals_unchanged"] == [True]
    assert j["selection"]["user_approval"] == "PENDING"
    rec = next(c for c in j["candidates"] if c["id"] == j["selection"]["recommended"])
    assert abs(rec["metrics"]["lufs"] + 14) < 0.2 and rec["metrics"]["protected_exact"] is True
    code, wav, ctype = _req(srv, "/file?run=%s&name=%s" % (j["run_id"], rec["file"]))
    assert code == 200 and ctype == "audio/wav" and wav[:4] == b"RIFF"
    # the uploaded bytes on the bridge side are unchanged
    assert open(p, "rb").read() == raw


def test_bridge_rejects_wrong_token_and_bad_paths(srv):
    with pytest.raises(urllib.error.HTTPError) as e:
        _req(srv, "/health", token="wrong")
    assert e.value.code == 401
    with pytest.raises(urllib.error.HTTPError) as e:
        _req(srv, "/file?run=x&name=../../etc/passwd")
    assert e.value.code == 404
    assert srv.server_address[0] == "127.0.0.1"


def test_cli_demo_and_registry_export(tmp_path):
    env = dict(os.environ)
    # the demo runs the engine and then the whole legacy evaluation (6,322 technologies) on the generated example,
    # about as long as one batch input (the legacy layer alone took 32-55 min per input in batch214c): the 900 s this
    # limit had was too short, so the limit is a safety bound only
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "precision214.py"), "--demo", "--out", str(tmp_path / "demo")],
                       capture_output=True, text=True, timeout=7200, cwd=ROOT, env=env)
    assert r.returncode == 3, r.stdout + r.stderr        # recommendation waits for approval
    assert "recommended:" in r.stdout and "originals unchanged: [True]" in r.stdout
    out = str(tmp_path / "reg.json")
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "precision214.py"), "--registry-export", out],
                       capture_output=True, text=True, timeout=300, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    d = json.load(open(out))
    assert d["integrity_problems"] == [] and len(d["fields"]) == 25 and d["count"] == len(d["u213"])
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "precision214.py"), "--out", str(tmp_path / "x"),
                        "--input", str(tmp_path / "missing.wav")], capture_output=True, text=True, timeout=60, cwd=ROOT)
    assert r.returncode == 2


def test_cli_goal_parsing():
    sys.path.insert(0, ROOT)
    import precision214 as P
    assert P.parse_goal(['{"target_lufs": -14}', "denoise=true", "eq_bands=[[\"peak\",1000,1,3]]"]) == \
        {"target_lufs": -14, "denoise": True, "eq_bands": [["peak", 1000, 1, 3]]}
    assert P.parse_protect(["1-2.5"]) == [(1.0, 2.5)]
    with pytest.raises(ValueError):
        P.parse_protect(["3-1"])

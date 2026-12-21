"""SERVER_BRIDGE over TLS on 127.0.0.1 (no remote server is contacted).
Run: python3 -m pytest -q qa/universal214/test_server213.py"""
import hashlib
import json
import os
import ssl
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from universal214 import io213, server213 as SV, synth213 as S  # noqa: E402


@pytest.fixture()
def tls(tmp_path):
    return SV.make_self_signed(str(tmp_path / "cert.pem"), str(tmp_path / "key.pem"))


@pytest.fixture()
def srv(tls, tmp_path):
    s = SV.ServerBridge(*tls, out_root=str(tmp_path / "server"), max_workers=2, max_queue=3).start()
    yield s
    s.stop()


def _client(srv, tls, token=None):
    return SV.ServerClient("127.0.0.1", srv.address[1], token or srv.token, cafile=tls[0])


def _wav(tmp_path, name="in.wav", sr=44100):
    x = S.music(sr, 120.0, 2, True)[0]
    p = str(tmp_path / name)
    io213.write_wav(p, np.stack([x, 0.9 * x], 1), sr, 24)
    return p


def test_server_job_roundtrip_over_tls(srv, tls, tmp_path):
    c = _client(srv, tls)
    h = c.health()
    assert h["category"] == "SERVER_BRIDGE" and h["version"] == SV.VERSION
    src = _wav(tmp_path)
    before = SV.sha256_file(src)
    r = c.process(src, str(tmp_path / "dl"), goal={"target_lufs": -16.0})
    s = r["job"]
    assert s["status"] == "DONE", s
    assert r["original_unchanged"] and SV.sha256_file(src) == before
    assert s["summary"]["originals_unchanged"] == [True]
    rec = s["summary"]["selection"]["recommended"]
    cand = next(x for x in s["summary"]["candidates"] if x["id"] == rec)
    assert abs(cand["metrics"]["lufs"] + 16.0) < 0.2
    p, digest = r["download"]
    assert os.path.isfile(p) and hashlib.sha256(open(p, "rb").read()).hexdigest() == digest
    y, fmt = io213.read_wav(p)
    assert fmt["sr"] == 44100 and fmt["channels"] == 2 and np.all(np.isfinite(y))
    # the job was removed from the server afterwards
    with pytest.raises(SV.ServerError) as e:
        c.status(s["job_id"])
    assert e.value.status == 404
    assert not os.listdir(os.path.join(srv.out_root, "uploads"))
    log = [json.loads(l) for l in open(srv.audit_path)]
    assert [l["event"] for l in log][:1] == ["start"] and {"submit", "done", "delete"} <= {l["event"] for l in log}


def test_server_rejects_bad_token_digest_and_paths(srv, tls, tmp_path):
    bad = _client(srv, tls, token="wrong")
    with pytest.raises(SV.ServerError) as e:
        bad.health()
    assert e.value.status == 401
    c = _client(srv, tls)
    st, data, _ = c._call("POST", "/jobs", body=b"RIFFxxxx", headers={"X-PM213-SHA256": "0" * 64})
    assert st == 400
    st, _, _ = c._call("GET", "/jobs/../../etc/passwd")
    assert st == 404
    st, _, _ = c._call("GET", "/jobs/%s/files/x.wav" % ("a" * 24))
    assert st == 404
    st, data, _ = c._call("POST", "/jobs", body=b"abc", headers={"X-PM213-SHA256": SV.sha256_bytes(b"abc"), "X-PM213-Goal": "[1]"})
    assert st == 400


def test_server_bad_audio_fails_cleanly_and_queue_limit(srv, tls, tmp_path):
    c = _client(srv, tls)
    p = str(tmp_path / "junk.wav")
    with open(p, "wb") as f:
        f.write(b"not audio at all" * 10)
    j = c.submit(p)
    s = c.wait(j)
    assert s["status"] == "FAILED" and s["error"]
    assert c.health()["version"] == SV.VERSION          # still serving
    c.delete(j)
    # flood: the bounded queue answers 429 instead of growing without limit
    src = _wav(tmp_path, "q.wav")
    codes = []
    ids = []
    for _ in range(6):
        try:
            ids.append(c.submit(src)); codes.append(202)
        except SV.ServerError as e:
            codes.append(e.status)
    assert 429 in codes and codes[0] == 202
    for j in ids:
        assert c.wait(j)["status"] == "DONE"


def test_server_and_client_refuse_unapproved_network_exposure(tls, tmp_path):
    with pytest.raises(PermissionError):
        SV.ServerBridge(*tls, host="0.0.0.0", out_root=str(tmp_path / "s"))
    with pytest.raises(PermissionError):
        SV.ServerClient("203.0.113.10", 8443, "t")          # documentation address, never contacted
    cl = SV.ServerClient("203.0.113.10", 8443, "t", approved_remote="test: object construction only")
    assert cl.approved_remote


def test_client_rejects_untrusted_certificate(srv, tmp_path):
    other = SV.make_self_signed(str(tmp_path / "o.pem"), str(tmp_path / "o.key"))
    c = SV.ServerClient("127.0.0.1", srv.address[1], srv.token, cafile=other[0])
    with pytest.raises(ssl.SSLError):
        c.health()

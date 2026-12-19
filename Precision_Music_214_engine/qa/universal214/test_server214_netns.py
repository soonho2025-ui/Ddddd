"""SERVER_BRIDGE across two network stacks (214).

The server runs in its own Linux network namespace, bound to 10.214.0.1 on one end of a veth pair; the client in
the default namespace reaches it only through the veth link (10.214.0.2), never through loopback. This exercises
what 127.0.0.1 tests cannot: a non-loopback bind behind the approval guard, TLS verified against an IP SAN that is
not a loopback address, bearer-token auth and the transfer itself over a real network interface. It is still one
machine (two network stacks, no physical network, no public address): not a deployment to separate hardware.
Needs root and iproute2; skipped otherwise."""
import hashlib
import os
import shutil
import socket
import ssl
import subprocess
import sys
import time

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from universal214 import io213, server213 as SV, synth213 as S  # noqa: E402

NS, A, B = "pm214srv", "pm214a", "pm214b"
SIP, CIP, PORT = "10.214.0.1", "10.214.0.2", 8443
APPROVAL = "214 test: isolated network namespace %s/30 on this host, no route beyond the veth pair" % SIP

SERVER = r'''
import os, sys, time
sys.path.insert(0, %r)
from universal214 import server213 as SV
s = SV.ServerBridge(%r, %r, host=%r, port=%d, out_root=%r, token=os.environ["PM214_TOKEN"], max_workers=1,
                    approved_exposure=%r).start()
print("READY", s.address, flush=True)
sys.stdin.read()
s.stop()
'''


def _ip(*a, ns=None):
    cmd = (["ip", "netns", "exec", ns, "ip"] if ns else ["ip"]) + list(a)
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def _tx_bytes(dev):
    return int(open("/sys/class/net/%s/statistics/tx_bytes" % dev).read())


@pytest.fixture(scope="module")
def net(tmp_path_factory):
    if os.geteuid() != 0 or not shutil.which("ip"):
        pytest.skip("needs root and iproute2 for network namespaces")
    subprocess.run(["ip", "netns", "del", NS], capture_output=True)
    subprocess.run(["ip", "link", "del", A], capture_output=True)
    try:
        _ip("netns", "add", NS)
        _ip("link", "add", A, "type", "veth", "peer", "name", B)
        _ip("link", "set", B, "netns", NS)
        _ip("addr", "add", CIP + "/30", "dev", A)
        _ip("link", "set", A, "up")
        _ip("addr", "add", SIP + "/30", "dev", B, ns=NS)
        _ip("link", "set", B, "up", ns=NS)
        _ip("link", "set", "lo", "up", ns=NS)
    except subprocess.CalledProcessError as e:
        pytest.skip("network namespaces not permitted here: %s" % e.stderr)
    d = tmp_path_factory.mktemp("netns")
    cert, key = SV.make_self_signed(str(d / "cert.pem"), str(d / "key.pem"), host=SIP)
    token = SV.secrets.token_urlsafe(32)
    code = SERVER % (os.path.dirname(HERE), cert, key, SIP, PORT, str(d / "server"), APPROVAL)
    p = subprocess.Popen(["ip", "netns", "exec", NS, sys.executable, "-c", code], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ, PM214_TOKEN=token))
    line = p.stdout.readline()
    assert line.startswith("READY"), (line, p.stderr.read() if p.poll() is not None else "")
    yield {"cert": cert, "token": token, "dir": d, "proc": p}
    p.stdin.close()
    try:
        p.wait(timeout=30)
    except subprocess.TimeoutExpired:
        p.kill()
    subprocess.run(["ip", "netns", "del", NS], capture_output=True)
    subprocess.run(["ip", "link", "del", A], capture_output=True)


def _client(net, token=None, cafile=None):
    return SV.ServerClient(SIP, PORT, token or net["token"], cafile=cafile or net["cert"], approved_remote=APPROVAL)


def test_job_roundtrip_through_the_veth_link(net, tmp_path):
    x = S.music(44100, 120.0, 2, True)[0]
    src = str(tmp_path / "in.wav")
    io213.write_wav(src, np.stack([x, 0.9 * x], 1), 44100, 24)
    before = SV.sha256_file(src)
    tx0 = _tx_bytes(A)
    c = _client(net)
    assert c.health()["category"] == "SERVER_BRIDGE"
    r = c.process(src, str(tmp_path / "dl"), goal={"target_lufs": -16.0})
    s = r["job"]
    assert s["status"] == "DONE", s
    assert r["original_unchanged"] and SV.sha256_file(src) == before
    p, digest = r["download"]
    assert hashlib.sha256(open(p, "rb").read()).hexdigest() == digest
    # the upload went out through the veth interface of this namespace (not loopback)
    assert _tx_bytes(A) - tx0 >= os.path.getsize(src)


def test_server_is_not_on_this_stacks_loopback(net):
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", PORT), timeout=2).close()
    s = socket.create_connection((SIP, PORT), timeout=5)
    assert s.getsockname()[0] == CIP          # the client side of the link, not 127.0.0.1
    s.close()


def test_wrong_token_and_wrong_ca_are_refused(net, tmp_path):
    with pytest.raises(SV.ServerError) as e:
        _client(net, token="x" * 43).health()
    assert e.value.status == 401
    other, _ = SV.make_self_signed(str(tmp_path / "o.pem"), str(tmp_path / "o.key"), host=SIP)
    with pytest.raises(ssl.SSLError):
        _client(net, cafile=other).health()


def test_non_loopback_needs_explicit_approval(net, tmp_path):
    cert, key = SV.make_self_signed(str(tmp_path / "c.pem"), str(tmp_path / "k.pem"), host=CIP)
    with pytest.raises(PermissionError):
        SV.ServerBridge(cert, key, host=CIP, port=0, out_root=str(tmp_path / "s"))
    with pytest.raises(PermissionError):
        SV.ServerClient(SIP, PORT, net["token"], cafile=net["cert"])

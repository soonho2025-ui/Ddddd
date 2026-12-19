"""SERVER_BRIDGE: run the 213 engine on a separate server and use it from a client (spec 4.3:
"SERVER_BRIDGE: 사용자 승인 후 별도 서버에서 실행").

Server (ServerBridge / serve)
  * HTTPS only (TLS 1.2+; certificate and key files are required), bearer token in the
    Authorization header, compared in constant time.
  * Binds to loopback by default. Any other address is refused unless the operator passes
    approved_exposure=<text naming who approved it>; the approval is written to the server's audit log.
  * Job API (JSON):
      GET    /v1/health                          version, queue state, limits
      POST   /v1/jobs                            body = audio bytes; headers X-PM213-SHA256 (required),
                                                 X-PM213-Goal (JSON), X-PM213-Protect ("a-b,..."), X-PM213-Approve
                                                 -> 202 {job_id}; 400 when the digest does not match the body
      GET    /v1/jobs/<id>                       status: QUEUED / RUNNING / DONE / FAILED (+ summary when DONE)
      GET    /v1/jobs/<id>/files/<name>.wav      candidate audio, header X-PM213-SHA256 of the bytes sent
      DELETE /v1/jobs/<id>                       removes the job's upload and outputs from the server
  * Jobs run in a bounded worker pool (max_workers), the queue is bounded (max_queue -> 429),
    bodies are bounded (max_bytes -> 413). Uploads are written to new files only; originals never
    reach the server except as the uploaded copy.

Client (ServerClient)
  * Refuses any non-loopback server unless approved_remote=<text naming who approved it> is given:
    sending audio to another machine is the user's decision.
  * Verifies the server certificate (cafile), sends the SHA-256 of the upload, checks the SHA-256 of
    every downloaded file, and writes downloads as new files only (never overwrites).

Verification status: exercised over TLS on 127.0.0.1 by test_server213.py with a self-signed
certificate made for the test. It has NOT been deployed to or called on a real remote server;
that needs the user's approval and a server, so the remote runtime status stays UNVERIFIED.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import queue
import re
import secrets
import ssl
import shutil
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "214.0.0"
API = "/v1"
LOOPBACK = ("127.0.0.1", "::1", "localhost")


def _is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


class ServerBridge:
    def __init__(self, certfile, keyfile, host="127.0.0.1", port=0, out_root=None, token=None,
                 approved_exposure=None, max_workers=2, max_queue=8, max_bytes=512 * 1024 * 1024, audit_dir=None):
        if not _is_loopback(host) and not approved_exposure:
            raise PermissionError("binding SERVER_BRIDGE to %s exposes it beyond this machine; "
                                  "pass approved_exposure naming who approved it" % host)
        self.token = token or secrets.token_urlsafe(32)
        self.out_root = os.path.abspath(out_root or os.path.join(os.getcwd(), "server213_runs"))
        os.makedirs(os.path.join(self.out_root, "uploads"), exist_ok=True)
        self.audit_path = os.path.join(self.out_root, "server_audit.jsonl")
        self.max_bytes = max_bytes
        self.max_queue = max_queue
        self.jobs = {}
        self.lock = threading.Lock()
        self.q = queue.Queue()
        self.audit_dir = audit_dir
        self._log({"event": "start", "host": host, "approved_exposure": approved_exposure, "loopback": _is_loopback(host)})
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(certfile, keyfile)
        bridge = self

        class H(BaseHTTPRequestHandler):
            server_version = "PM213Server/" + VERSION
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, body=None, ctype="application/json", extra=None):
                data = body if body is not None else json.dumps(obj, default=str, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def _auth(self):
                got = self.headers.get("Authorization", "")
                if not secrets.compare_digest(got.encode(), ("Bearer " + bridge.token).encode()):
                    self._drain()
                    self._send(401, {"error": "missing or wrong bearer token"})
                    return False
                return True

            def _drain(self):
                n = int(self.headers.get("Content-Length") or 0)
                if 0 < n <= bridge.max_bytes:
                    self.rfile.read(n)

            def _job(self, jid):
                with bridge.lock:
                    return bridge.jobs.get(jid)

            def do_GET(self):
                if not self._auth():
                    return
                p = urllib.parse.urlparse(self.path).path
                if p == API + "/health":
                    with bridge.lock:
                        st = {}
                        for j in bridge.jobs.values():
                            st[j["status"]] = st.get(j["status"], 0) + 1
                    return self._send(200, {"version": VERSION, "category": "SERVER_BRIDGE", "jobs": st,
                                            "max_bytes": bridge.max_bytes, "max_queue": bridge.max_queue})
                m = re.fullmatch(API + r"/jobs/([0-9a-f]{24})", p)
                if m:
                    j = self._job(m.group(1))
                    if not j:
                        return self._send(404, {"error": "unknown job"})
                    return self._send(200, {k: v for k, v in j.items() if k not in ("dir", "upload")})
                m = re.fullmatch(API + r"/jobs/([0-9a-f]{24})/files/([A-Za-z0-9_]+\.wav)", p)
                if m:
                    j = self._job(m.group(1))
                    if not j or j["status"] != "DONE":
                        return self._send(404, {"error": "unknown or unfinished job"})
                    f = os.path.join(j["dir"], "candidates", m.group(2))
                    if not os.path.isfile(f):
                        return self._send(404, {"error": "no such file"})
                    with open(f, "rb") as fh:
                        data = fh.read()
                    return self._send(200, body=data, ctype="audio/wav", extra={"X-PM213-SHA256": sha256_bytes(data)})
                return self._send(404, {"error": "unknown path"})

            def do_POST(self):
                if not self._auth():
                    return
                if urllib.parse.urlparse(self.path).path != API + "/jobs":
                    self._drain()
                    return self._send(404, {"error": "unknown path"})
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > bridge.max_bytes:
                    return self._send(413, {"error": "body must be 1..%d bytes" % bridge.max_bytes}, extra={"Connection": "close"})
                data = self.rfile.read(n)
                want = (self.headers.get("X-PM213-SHA256") or "").lower()
                if not re.fullmatch(r"[0-9a-f]{64}", want) or want != sha256_bytes(data):
                    return self._send(400, {"error": "X-PM213-SHA256 missing or does not match the body"})
                try:
                    goal = json.loads(self.headers.get("X-PM213-Goal") or "{}")
                    if not isinstance(goal, dict):
                        raise ValueError("goal must be a JSON object")
                    prot = []
                    for part in (self.headers.get("X-PM213-Protect") or "").split(","):
                        if part.strip():
                            a, b = part.split("-", 1); prot.append((float(a), float(b)))
                    approve = self.headers.get("X-PM213-Approve") or None
                except (ValueError, json.JSONDecodeError) as e:
                    return self._send(400, {"error": "bad parameters: %s" % e})
                with bridge.lock:
                    pending = sum(1 for j in bridge.jobs.values() if j["status"] in ("QUEUED", "RUNNING"))
                    if pending >= bridge.max_queue:
                        return self._send(429, {"error": "queue full (%d jobs)" % pending})
                    jid = secrets.token_hex(12)
                    up = os.path.join(bridge.out_root, "uploads", "upload_%s.bin" % jid)
                    with open(up, "xb") as f:
                        f.write(data)
                    bridge.jobs[jid] = {"job_id": jid, "status": "QUEUED", "upload_sha256": want, "bytes": n,
                                        "submitted": time.time(), "upload": up, "dir": None}
                bridge._log({"event": "submit", "job": jid, "bytes": n, "sha256": want})
                bridge.q.put((jid, up, goal, prot, approve))
                return self._send(202, {"job_id": jid, "status": "QUEUED"})

            def do_DELETE(self):
                if not self._auth():
                    return
                m = re.fullmatch(API + r"/jobs/([0-9a-f]{24})", urllib.parse.urlparse(self.path).path)
                if not m:
                    return self._send(404, {"error": "unknown path"})
                with bridge.lock:
                    j = bridge.jobs.get(m.group(1))
                    if not j:
                        return self._send(404, {"error": "unknown job"})
                    if j["status"] in ("QUEUED", "RUNNING"):
                        return self._send(409, {"error": "job still %s" % j["status"].lower()})
                    del bridge.jobs[m.group(1)]
                removed = bridge._remove(j)
                bridge._log({"event": "delete", "job": j["job_id"], "removed": removed})
                return self._send(200, {"deleted": j["job_id"], "removed_paths": removed})

        self.httpd = ThreadingHTTPServer((host, port), H)
        self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
        self.address = self.httpd.server_address
        self.workers = [threading.Thread(target=self._work, daemon=True) for _ in range(max(1, max_workers))]
        for w in self.workers:
            w.start()

    def _remove(self, j):
        out = []
        if j.get("upload") and os.path.isfile(j["upload"]):
            os.remove(j["upload"]); out.append("upload")
        d = j.get("dir")
        if d and os.path.isdir(d) and os.path.commonpath([os.path.abspath(d), self.out_root]) == self.out_root:
            shutil.rmtree(d); out.append("outputs")
        return out

    def _log(self, rec):
        rec = dict(rec, t=time.time())
        with open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    def _work(self):
        from . import engine
        while True:
            item = self.q.get()
            if item is None:
                return
            jid, up, goal, prot, approve = item
            with self.lock:
                if jid not in self.jobs:
                    continue
                self.jobs[jid]["status"] = "RUNNING"; self.jobs[jid]["started"] = time.time()
            try:
                L = engine.run([up], os.path.join(self.out_root, "jobs", jid), goal=goal, protect=prot,
                               audit_dir=self.audit_dir, approve=approve)
                summ = {"run_id": L["run_id"], "status": L.get("status", "OK"),
                        "audio_type": (L.get("context") or {}).get("audio_type"), "selection": L.get("selection"),
                        "originals_unchanged": L.get("originals_unchanged"),
                        "status_counts": (L.get("audit") or {}).get("status_counts"),
                        "candidates": [{"id": c["id"], "status": c.get("status"), "chain": c.get("chain"),
                                        "file": os.path.basename(c.get("file") or "") or None,
                                        "metrics": {k: c.get("metrics", {}).get(k) for k in
                                                    ("lufs", "true_peak_dbtp", "goal_error", "lsd_db_vs_original")},
                                        "rejected": c.get("rejected")} for c in L.get("candidates", [])]}
                with self.lock:
                    self.jobs[jid].update(status="DONE", dir=L["out_dir"], summary=summ, finished=time.time())
                self._log({"event": "done", "job": jid, "run": L["run_id"]})
            except Exception as e:  # report, keep serving
                with self.lock:
                    self.jobs[jid].update(status="FAILED", error="%s: %s" % (type(e).__name__, e), finished=time.time())
                self._log({"event": "failed", "job": jid, "error": type(e).__name__})

    def start(self):
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close()
        for _ in self.workers:
            self.q.put(None)


def serve(certfile, keyfile, host="127.0.0.1", port=8443, out_root=None, approved_exposure=None):
    s = ServerBridge(certfile, keyfile, host, port, out_root, approved_exposure=approved_exposure)
    print("Precision Music 213 SERVER_BRIDGE on https://%s:%d%s  (Authorization: Bearer %s)" % (host, s.address[1], API, s.token), flush=True)
    print("jobs are written under", s.out_root, flush=True)
    try:
        s.httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        s.stop()
    return 0


class ServerError(RuntimeError):
    def __init__(self, status, payload):
        super().__init__("server answered %s: %s" % (status, payload))
        self.status = status; self.payload = payload


class ServerClient:
    def __init__(self, host, port, token, cafile=None, approved_remote=None, timeout=300):
        if not _is_loopback(host) and not approved_remote:
            raise PermissionError("sending audio to %s leaves this machine; pass approved_remote naming who approved it" % host)
        self.host, self.port, self.token, self.timeout = host, port, token, timeout
        self.ctx = ssl.create_default_context(cafile=cafile)
        self.approved_remote = approved_remote

    def _call(self, method, path, body=None, headers=None):
        c = http.client.HTTPSConnection(self.host, self.port, context=self.ctx, timeout=self.timeout)
        try:
            h = {"Authorization": "Bearer " + self.token}
            h.update(headers or {})
            c.request(method, API + path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
            return r.status, data, {k.lower(): v for k, v in r.getheaders()}
        finally:
            c.close()

    def _json(self, method, path, ok=(200,), **kw):
        st, data, _ = self._call(method, path, **kw)
        payload = json.loads(data.decode() or "{}")
        if st not in ok:
            raise ServerError(st, payload)
        return payload

    def health(self):
        return self._json("GET", "/health")

    def submit(self, path, goal=None, protect=None, approve=None):
        with open(path, "rb") as f:
            data = f.read()
        h = {"X-PM213-SHA256": sha256_bytes(data), "X-PM213-Goal": json.dumps(goal or {}),
             "Content-Type": "application/octet-stream"}
        if protect:
            h["X-PM213-Protect"] = ",".join("%g-%g" % ab for ab in protect)
        if approve:
            h["X-PM213-Approve"] = approve
        return self._json("POST", "/jobs", ok=(202,), body=data, headers=h)["job_id"]

    def status(self, jid):
        return self._json("GET", "/jobs/" + jid)

    def wait(self, jid, poll_s=0.5, timeout_s=900):
        t0 = time.time()
        while True:
            s = self.status(jid)
            if s["status"] in ("DONE", "FAILED"):
                return s
            if time.time() - t0 > timeout_s:
                raise TimeoutError("job %s still %s" % (jid, s["status"]))
            time.sleep(poll_s)

    def download(self, jid, name, out_dir):
        if not re.fullmatch(r"[A-Za-z0-9_]+\.wav", name):
            raise ValueError("bad file name")
        st, data, hd = self._call("GET", "/jobs/%s/files/%s" % (jid, name))
        if st != 200:
            raise ServerError(st, data[:200])
        if hd.get("x-pm213-sha256") != sha256_bytes(data):
            raise ServerError(st, "downloaded bytes do not match the server's SHA-256")
        os.makedirs(out_dir, exist_ok=True)
        p = os.path.join(out_dir, "%s_%s" % (jid, name))
        with open(p, "xb") as f:
            f.write(data)
        return p, hd["x-pm213-sha256"]

    def delete(self, jid):
        return self._json("DELETE", "/jobs/" + jid)

    def process(self, path, out_dir, goal=None, protect=None, approve=None, keep_on_server=False):
        """Submit, wait, download the recommended candidate (if any) and remove the job from the server."""
        before = sha256_file(path)
        jid = self.submit(path, goal, protect, approve)
        s = self.wait(jid)
        got = None
        if s["status"] == "DONE":
            rec = (s["summary"].get("selection") or {}).get("recommended")
            cand = next((c for c in s["summary"]["candidates"] if c["id"] == rec and c.get("file")), None)
            if cand:
                got = self.download(jid, cand["file"], out_dir)
        if not keep_on_server and s["status"] in ("DONE", "FAILED"):
            self.delete(jid)
        return {"job": s, "download": got, "original_unchanged": sha256_file(path) == before}


def make_self_signed(cert_path, key_path, host="127.0.0.1", days=2):
    """Test helper: self-signed certificate for host (uses the cryptography package)."""
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "pm213-test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    san = [x509.IPAddress(ipaddress.ip_address(host))] if host != "localhost" else [x509.DNSName("localhost")]
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    with open(key_path, "xb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with open(cert_path, "xb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path

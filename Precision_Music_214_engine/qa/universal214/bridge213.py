"""DESKTOP_BRIDGE: a small HTTP service on the loopback interface that lets another app on the same machine
(for example an Android app talking to a desktop over adb reverse / USB, or a local UI) use the engine.

Safety: binds only to 127.0.0.1, requires a per-start random token in the X-PM213-Token header,
limits request size, writes uploads to new files only, never touches the caller's originals.

Endpoints
  GET  /health                  -> version, native state, platform categories
  GET  /registry                -> technology ids with domain, kind and Android categories
  POST /analyze?goal=<json>&protect=<a-b,...>&approve=<id>
       body: audio file bytes (any format the engine reads) -> run summary (no audio in the response)
  GET  /file?run=<run_id>&name=<candidate>.wav -> candidate audio written by an earlier /analyze
Verification status: exercised over loopback by test_bridge213.py on the desktop. It has NOT been called
from an Android device (no device or SDK in the build environment).
"""
import json
import os
import re
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import engine, registry as R, native

VERSION = "214.0.0"
MAX_BYTES = 512 * 1024 * 1024


def make_server(port=0, out_root=None, token=None, audit_dir=None):
    token = token or secrets.token_urlsafe(24)
    out_root = os.path.abspath(out_root or os.path.join(os.getcwd(), "bridge213_runs"))
    os.makedirs(out_root, exist_ok=True)
    up_dir = os.path.join(out_root, "uploads")
    os.makedirs(up_dir, exist_ok=True)
    runs = {}

    class H(BaseHTTPRequestHandler):
        server_version = "PM213Bridge/" + VERSION

        def log_message(self, *a):
            pass

        def _send(self, code, obj=None, body=None, ctype="application/json"):
            data = body if body is not None else json.dumps(obj, default=str, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _auth(self):
            if not secrets.compare_digest(self.headers.get("X-PM213-Token", ""), token):
                self._send(401, {"error": "missing or wrong X-PM213-Token"})
                return False
            return True

        def do_GET(self):
            if not self._auth():
                return
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            if u.path == "/health":
                return self._send(200, {"version": VERSION, "native": native.state(),
                                        "categories": {"this_process": "DESKTOP_BRIDGE", "android_native": "UNAVAILABLE (not built/verified on Android)",
                                                       "server_bridge": "server213 (HTTPS job API): loopback-verified, remote UNVERIFIED"}})
            if u.path == "/registry":
                return self._send(200, [{"id": t.id, "domain": t.d["domain"], "kind": t.d["kind"],
                                         "android_target": R.entry_dict(t)["native_android_support"]["target_category"],
                                         "android_runtime": "UNAVAILABLE"} for t in R.T])
            if u.path == "/file":
                rid = (q.get("run") or [""])[0]; name = (q.get("name") or [""])[0]
                if rid not in runs or not re.fullmatch(r"[A-Za-z0-9_]+\.wav", name):
                    return self._send(404, {"error": "unknown run or file"})
                p = os.path.join(runs[rid], "candidates", name)
                if not os.path.isfile(p):
                    return self._send(404, {"error": "no such candidate"})
                with open(p, "rb") as f:
                    return self._send(200, body=f.read(), ctype="audio/wav")
            return self._send(404, {"error": "unknown path"})

        def do_POST(self):
            if not self._auth():
                return
            u = urllib.parse.urlparse(self.path)
            if u.path != "/analyze":
                return self._send(404, {"error": "unknown path"})
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BYTES:
                return self._send(413, {"error": "body must be 1..%d bytes" % MAX_BYTES})
            data = self.rfile.read(n)
            q = urllib.parse.parse_qs(u.query)
            try:
                goal = json.loads((q.get("goal") or ["{}"])[0])
                prot = []
                for part in ",".join(q.get("protect") or []).split(","):
                    if part.strip():
                        a, b = part.split("-", 1); prot.append((float(a), float(b)))
                approve = (q.get("approve") or [None])[0]
            except (ValueError, json.JSONDecodeError) as e:
                return self._send(400, {"error": "bad parameters: %s" % e})
            fd_path = os.path.join(up_dir, "upload_%s.bin" % secrets.token_hex(8))
            with open(fd_path, "xb") as f:
                f.write(data)
            try:
                L = engine.run([fd_path], out_root, goal=goal, protect=prot, audit_dir=audit_dir, approve=approve)
            except FileExistsError as e:
                return self._send(409, {"error": str(e)})
            except Exception as e:  # report, do not crash the bridge
                return self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})
            runs[L["run_id"]] = L["out_dir"]
            return self._send(200, {
                "run_id": L["run_id"], "status": L.get("status", "OK"), "audio_type": (L.get("context") or {}).get("audio_type"),
                "selection": L.get("selection"), "originals_unchanged": L.get("originals_unchanged"),
                "status_counts": (L.get("audit") or {}).get("status_counts"),
                "candidates": [{"id": c["id"], "status": c.get("status"), "chain": c.get("chain"), "file": os.path.basename(c.get("file") or "") or None,
                                "metrics": {k: c.get("metrics", {}).get(k) for k in ("lufs", "true_peak_dbtp", "goal_error", "lsd_db_vs_original", "protected_exact")},
                                "rejected": c.get("rejected")} for c in L.get("candidates", [])]})

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.token = token
    srv.out_root = out_root
    return srv


def serve(port, out_root=None):
    srv = make_server(port, out_root)
    print("Precision Music 213 bridge on http://127.0.0.1:%d  (header X-PM213-Token: %s)" % (srv.server_address[1], srv.token))
    print("runs are written under", srv.out_root)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


def start_background(port=0, out_root=None):
    srv = make_server(port, out_root)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv

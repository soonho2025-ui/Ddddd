"""Run the legacy test modules that load the package's Lua scripts, with the Lua call hook (luahook) installed.

Usage: run_lua_tests.py PKG_COPY OUT_DIR module_path [module_path ...]
PKG_COPY is a writable copy of the package (tests write next to themselves). Per-test outcomes go to
OUT_DIR/outcomes.jsonl, Lua function entries to OUT_DIR/hook/."""
import json
import os
import subprocess
import sys
import time

pkg, out = os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2])
mods = sys.argv[3:]
HERE = os.path.dirname(os.path.abspath(__file__))
scripts = os.path.join(pkg, "skills/precision-production/scripts")
qa = os.path.join(pkg, "qa")
CHILD = r'''
import sys, json, unittest, io, contextlib
sys.path[:0] = %r
name = %r
real = sys.__stdout__
mod = __import__(name)
suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
class R(unittest.TextTestResult):
    def _w(self, t, o, m=""): real.write("@@R@@" + json.dumps({"test": t.id(), "outcome": o, "msg": m[-400:]}) + "\n"); real.flush()
    def addSuccess(self, t): super().addSuccess(t); self._w(t, "PASS")
    def addFailure(self, t, e): super().addFailure(t, e); self._w(t, "FAIL", self._exc_info_to_string(e, t))
    def addError(self, t, e): super().addError(t, e); self._w(t, "ERROR", self._exc_info_to_string(e, t))
    def addSkip(self, t, r): super().addSkip(t, r); self._w(t, "SKIP", str(r))
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    unittest.TextTestRunner(stream=io.StringIO(), resultclass=R, verbosity=0).run(suite)
'''
os.makedirs(out, exist_ok=True)
env = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg", QT_QPA_PLATFORM="offscreen",
           PM214_LUAHOOK_DIR=os.path.join(out, "hook"), PYTHONPATH=os.path.join(HERE, "site"))
with open(os.path.join(out, "outcomes.jsonl"), "a") as o:
    for rel in mods:
        d, m = os.path.split(os.path.join(pkg, rel))
        m = m[:-3]
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable, "-B", "-c", CHILD % ([d, scripts, qa, os.path.join(qa, "compat")], m)],
                               cwd=d, capture_output=True, text=True, timeout=1800, env=env)
            lines, status = [l[5:] for l in r.stdout.splitlines() if l.startswith("@@R@@")], "RAN" if r.returncode == 0 else "EXIT_%d" % r.returncode
            err = r.stderr[-600:]
        except subprocess.TimeoutExpired:
            lines, status, err = [], "TIMEOUT", ""
        for l in lines:
            j = json.loads(l); j["file"] = rel; o.write(json.dumps(j) + "\n")
        o.write(json.dumps({"file_done": rel, "status": status, "seconds": round(time.time() - t0, 1), "tests": len(lines),
                            "stderr_tail": err if status != "RAN" else ""}) + "\n")
        o.flush()
        print(rel, status, len(lines), round(time.time() - t0, 1), flush=True)

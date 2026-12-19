"""Run every legacy unittest module of the package once with natcov (C/C++ gcov, JS V8 call counts, Lua call hook)
and record per-test outcomes (no Python tracer: plain speed, so this is also the 214 rerun of the legacy suite with
PyQt5, tkinter and OR-Tools installed).

Usage: run_natcov.py PKG_COPY ORIGINAL_PKG OUT_DIR [--shard i/n] [--timeout s] [--only LIST.json --tag NAME]
--only reruns just the listed modules (package-relative paths) into outcomes.<NAME>.<shard>.jsonl."""
import hashlib
import json
import os
import subprocess
import sys
import time

a = sys.argv[1:]
pkg, orig, out = (os.path.realpath(x) for x in a[:3])
shard, tmo = None, 1800
if "--shard" in a:
    shard = tuple(map(int, a[a.index("--shard") + 1].split("/")))
if "--timeout" in a:
    tmo = int(a[a.index("--timeout") + 1])
only = set(json.load(open(a[a.index("--only") + 1]))) if "--only" in a else None
tag = a[a.index("--tag") + 1] + "." if "--tag" in a else ""
HERE = os.path.dirname(os.path.abspath(__file__))
scripts = os.path.join(pkg, "skills/precision-production/scripts")
qa = os.path.join(pkg, "qa")
os.makedirs(out, exist_ok=True)
srcmap = os.path.join(out, "sources.json")
if not os.path.exists(srcmap):
    m = {}
    for d, ds, fs in os.walk(orig):
        for f in fs:
            if f.endswith((".c", ".cpp", ".cc", ".h", ".hpp", ".js", ".cjs", ".lua")):
                p = os.path.join(d, f)
                m.setdefault(hashlib.sha256(open(p, "rb").read()).hexdigest(), os.path.relpath(p, orig))
    json.dump(m, open(srcmap, "w"), indent=0)
files = [(scripts, f[:-3]) for f in sorted(os.listdir(scripts)) if f.startswith("test_") and f.endswith(".py")]
for root, dirs, fs in os.walk(qa):
    dirs.sort()
    for f in sorted(fs):
        if f.startswith("test_") and f.endswith(".py") and "universal21" not in root:
            files.append((root, f[:-3]))
files = [(k, d, m) for k, (d, m) in enumerate(files)]
if only is not None:
    files = [f for f in files if os.path.relpath(os.path.join(f[1], f[2] + ".py"), pkg) in only]
    files = [(k, d, m) for k, (_, d, m) in enumerate(files)]
if shard:
    files = [f for f in files if f[0] % shard[1] == shard[0]]
CHILD = r'''
import sys, json, unittest, io, contextlib
sys.path[:0] = %r
name = %r
real = sys.__stdout__
try:
    mod = __import__(name)
except BaseException as e:
    miss = getattr(e, "name", None) if isinstance(e, ImportError) else None
    real.write("@@R@@" + json.dumps({"module": name, "import_error": type(e).__name__, "missing": miss, "msg": str(e)[:300]}) + "\n")
    raise SystemExit(0)
suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
class R(unittest.TextTestResult):
    def _w(self, t, o, m=""): real.write("@@R@@" + json.dumps({"test": t.id(), "outcome": o, "msg": m[-600:]}) + "\n"); real.flush()
    def addSuccess(self, t): super().addSuccess(t); self._w(t, "PASS")
    def addFailure(self, t, e): super().addFailure(t, e); self._w(t, "FAIL", self._exc_info_to_string(e, t))
    def addError(self, t, e): super().addError(t, e); self._w(t, "ERROR", self._exc_info_to_string(e, t))
    def addSkip(self, t, r): super().addSkip(t, r); self._w(t, "SKIP", str(r))
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    unittest.TextTestRunner(stream=io.StringIO(), resultclass=R, verbosity=0).run(suite)
'''
env = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg", QT_QPA_PLATFORM="offscreen",
           PM214_NATCOV_DIR=os.path.join(out, "cov"), PM214_NATCOV_SOURCES=srcmap,
           PYTHONPATH=os.path.join(HERE, "site"))
outcomes = os.path.join(out, "outcomes.%s%s.jsonl" % (tag, "%d_%d" % shard if shard else "all"))
done = set()
if os.path.exists(outcomes):
    done = {json.loads(l).get("file_done") for l in open(outcomes)}
with open(outcomes, "a") as o:
    for k, d, m in files:
        rel = os.path.relpath(os.path.join(d, m + ".py"), pkg)
        if rel in done:
            continue
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable, "-B", "-c", CHILD % ([d, scripts, qa, os.path.join(qa, "compat")], m)],
                               cwd=d, capture_output=True, text=True, timeout=tmo, env=dict(env, PM214_NATCOV_MODULE=rel))
            lines = [l[5:] for l in r.stdout.splitlines() if l.startswith("@@R@@")]
            status = "RAN" if r.returncode == 0 else "EXIT_%d" % r.returncode
        except subprocess.TimeoutExpired as e:
            so = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
            lines = [l[5:] for l in so.splitlines() if l.startswith("@@R@@")]
            status = "TIMEOUT"
        for l in lines:
            j = json.loads(l); j["file"] = rel; o.write(json.dumps(j) + "\n")
        o.write(json.dumps({"file_done": rel, "status": status, "seconds": round(time.time() - t0, 1), "records": len(lines)}) + "\n")
        o.flush()

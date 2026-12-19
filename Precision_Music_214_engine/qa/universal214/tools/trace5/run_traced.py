"""Run every legacy unittest module of the 212.0.12 package under tracer v5 (and record test outcomes).

Usage: run_traced.py PKG_COPY OUT_DIR [--shard i/n] [--timeout s] [--only substr] [--modules k,k,...]

PKG_COPY must be a writable copy of the package (tests write fixtures next to themselves); the original folder is
never touched.  Each test module runs in its own process; the tracer (installed as sitecustomize, inert unless the
PM5_* variables are set) also follows every Python subprocess the tests start.  Output:
  OUT_DIR/blobs/                      content-addressed values (shared)
  OUT_DIR/mods/<n>/calls/*.jsonl      call / producer / process records of module n
  OUT_DIR/outcomes.jsonl              per-test outcomes and per-module status
"""
import json
import os
import subprocess
import sys
import time

args = sys.argv[1:]
pkg, out = os.path.realpath(args[0]), os.path.realpath(args[1])
shard = None
tmo = 1800
only = None
mods = None
skip = set()
i = 2
while i < len(args):
    if args[i] == "--shard":
        shard = tuple(map(int, args[i + 1].split("/"))); i += 2
    elif args[i] == "--timeout":
        tmo = int(args[i + 1]); i += 2
    elif args[i] == "--only":
        only = args[i + 1]; i += 2
    elif args[i] == "--skip":
        # (215) module numbers to leave out of this run (e.g. still running in another runner)
        skip = {int(k) for k in args[i + 1].split(",") if k.strip()}; i += 2
    elif args[i] == "--modules":
        # module numbers of an earlier full trace (OUT_DIR/mods/<k>): a targeted re-trace keeps the same numbers
        mods = {int(k) for k in args[i + 1].split(",") if k.strip()}; i += 2
    else:
        raise SystemExit("unknown option " + args[i])
LIB = os.path.dirname(os.path.abspath(__file__))
scripts = os.path.join(pkg, "skills/precision-production/scripts")
qa = os.path.join(pkg, "qa")

CHILD = r'''
import sys, json, unittest, os, io, contextlib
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
    def addSuccess(self, t): super().addSuccess(t); real.write("@@R@@" + json.dumps({"test": t.id(), "outcome": "PASS"}) + "\n"); real.flush()
    def addFailure(self, t, e): super().addFailure(t, e); real.write("@@R@@" + json.dumps({"test": t.id(), "outcome": "FAIL", "msg": self._exc_info_to_string(e, t)[-600:]}) + "\n"); real.flush()
    def addError(self, t, e):
        super().addError(t, e)
        miss = getattr(e[1], "name", None) if isinstance(e[1], ImportError) else None
        real.write("@@R@@" + json.dumps({"test": t.id(), "outcome": "BLOCKED" if miss else "ERROR", "missing": miss, "msg": self._exc_info_to_string(e, t)[-600:]}) + "\n"); real.flush()
    def addSkip(self, t, r): super().addSkip(t, r); real.write("@@R@@" + json.dumps({"test": t.id(), "outcome": "SKIP", "msg": str(r)[:300]}) + "\n"); real.flush()
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    unittest.TextTestRunner(stream=io.StringIO(), resultclass=R, verbosity=0).run(suite)
'''

files = [(scripts, f[:-3]) for f in sorted(os.listdir(scripts)) if f.startswith("test_") and f.endswith(".py")]
for root, dirs, fs in os.walk(qa):
    dirs.sort()
    for f in sorted(fs):
        if f.startswith("test_") and f.endswith(".py") and "universal21" not in root:
            files.append((root, f[:-3]))
files = [(k, d, m) for k, (d, m) in enumerate(files)]
if only:
    files = [f for f in files if only in os.path.join(f[1], f[2])]
if mods is not None:
    files = [f for f in files if f[0] in mods]
if shard:
    files = [f for f in files if f[0] % shard[1] == shard[0]]
files = [f for f in files if f[0] not in skip]

os.makedirs(out, exist_ok=True)
outcomes = os.path.join(out, "outcomes.%s.jsonl" % ("%d_%d" % shard if shard else "all"))
done = set()
import glob as _glob
for _oc in _glob.glob(os.path.join(out, "outcomes.*.jsonl")):   # (215) modules done by any runner of this output
    for line in open(_oc):
        try:
            j = json.loads(line)
            if "file_done" in j:
                done.add(j["file_done"])
        except ValueError:
            pass

with open(outcomes, "a") as o:
    for k, d, m in files:
        key = os.path.relpath(os.path.join(d, m + ".py"), pkg)
        if key in done:
            continue
        md = os.path.join(out, "mods", "%03d" % k)
        os.makedirs(md, exist_ok=True)
        env = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg", QT_QPA_PLATFORM="offscreen",
                   PM5_TRACE_DIR=md, PM5_TRACE_PKG=pkg, PM5_TRACE_LIB=LIB, PM5_TRACE_BLOBS=os.path.join(out, "blobs"),
                   PM5_TRACE_RUN="m%03d" % k, PM5_TRACE_TEST=key)
        paths = [d, scripts, qa, os.path.join(qa, "compat")]
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable, "-B", "-c", CHILD % (paths, m)], cwd=d, capture_output=True, text=True,
                               timeout=tmo, env=env)
            lines = [l[5:] for l in r.stdout.splitlines() if l.startswith("@@R@@")]
            status = "RAN"
        except subprocess.TimeoutExpired as e:
            so = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
            lines = [l[5:] for l in so.splitlines() if l.startswith("@@R@@")]
            status = "TIMEOUT"
        for l in lines:
            j = json.loads(l)
            j["file"] = key
            o.write(json.dumps(j) + "\n")
        o.write(json.dumps({"file_done": key, "mod_dir": os.path.relpath(md, out), "status": status,
                            "seconds": round(time.time() - t0, 1), "records": len(lines)}) + "\n")
        o.flush()

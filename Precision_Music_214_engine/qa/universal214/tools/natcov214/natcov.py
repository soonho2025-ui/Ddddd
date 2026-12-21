"""Function-level execution evidence for the legacy package's non-Python sources (C, C++, JS, Lua).

Installed from sitecustomize when PM214_NATCOV_DIR is set (observation only):
* C/C++: subprocess.Popen is wrapped; a gcc/g++/cc/c++ command that compiles a source whose bytes equal a package
  source (SHA-256 list in PM214_NATCOV_SOURCES) gets ``--coverage -fprofile-dir=D -dumpdir D/cN/``; any link step gets
  ``--coverage`` so instrumented objects link. gcov later reads per-function execution counts (gcov_collect.py).
* JS: a node command gets NODE_OPTIONS=--require cov_preload.cjs, which records precise V8 call counts and the
  source text of every script (also code passed with -e or run through vm) at exit (js_collect.py).
* Lua: tools/lua214/luahook.py (ctypes + liblua5.4 call hook)."""
import hashlib
import itertools
import json
import os
import subprocess
import sys

D = os.environ.get("PM214_NATCOV_DIR")
HERE = os.path.dirname(os.path.abspath(__file__))
_N = itertools.count(1)
_REAL_INIT = subprocess.Popen.__init__
CC = {"gcc", "g++", "cc", "c++", "clang", "clang++", "x86_64-linux-gnu-gcc-13", "x86_64-linux-gnu-g++-13"}
_shas = None


def _sources():
    global _shas
    if _shas is None:
        p = os.environ.get("PM214_NATCOV_SOURCES")
        _shas = json.load(open(p)) if p and os.path.exists(p) else {}
    return _shas


def _sha(p):
    try:
        with open(p, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


def _rec(name, obj):
    with open(os.path.join(D, name), "a") as fh:
        fh.write(json.dumps(obj) + "\n")


def _compile(args, cwd):
    cwd = os.fspath(cwd) if cwd is not None else None
    srcs = []
    for a in args[1:]:
        a = os.fspath(a) if isinstance(a, os.PathLike) else a
        if isinstance(a, str) and a.endswith((".c", ".cpp", ".cc", ".cxx")):
            p = a if os.path.isabs(a) else os.path.join(cwd or os.getcwd(), a)
            h = _sha(p)
            if h in _sources():
                srcs.append({"arg": a, "sha256": h, "original": _sources()[h]})
    strs = [os.fspath(a) if isinstance(a, os.PathLike) else a for a in args]
    if srcs:
        k = "c%d_%d" % (os.getpid(), next(_N))
        dd = os.path.join(D, "gcov", k)
        os.makedirs(dd, exist_ok=True)
        _rec("compiles.jsonl", {"id": k, "cwd": cwd or os.getcwd(), "argv": [str(x) for x in strs], "sources": srcs,
                                "module": os.environ.get("PM214_NATCOV_MODULE")})
        return list(args) + ["--coverage", "-fprofile-dir=" + os.path.join(D, "gcda"), "-dumpdir", dd + "/"]
    if "-c" not in strs and "-o" in strs and "-E" not in strs:
        return list(args) + ["--coverage"]
    return args


def _patched_init(self, args, *a, **kw):
    try:
        if D and isinstance(args, (list, tuple)) and args:
            exe = os.path.basename(os.fspath(args[0]))
            if exe in CC:
                args = _compile(list(args), kw.get("cwd"))
            elif exe == "reaper":
                sys.path.insert(0, os.path.join(os.path.dirname(HERE), "reaper214"))
                try:
                    import reaperhook
                finally:
                    sys.path.pop(0)
                args = reaperhook.wrap(list(args), os.path.join(D, "lua"))
            elif exe in ("node", "nodejs"):
                env = dict(kw.get("env") if kw.get("env") is not None else os.environ)
                pre = "--require " + os.path.join(HERE, "cov_preload.cjs")
                env["NODE_OPTIONS"] = (env.get("NODE_OPTIONS", "") + " " + pre).strip()
                env["PM214_NATCOV_DIR"] = D
                kw["env"] = env
    except Exception as e:      # never break the observed program
        _rec("errors.jsonl", {"error": repr(e), "module": os.environ.get("PM214_NATCOV_MODULE"),
                              "argv0": str(args[0]) if isinstance(args, (list, tuple)) and args else None})
    return _REAL_INIT(self, args, *a, **kw)


def install():
    if not D:
        return
    os.makedirs(D, exist_ok=True)
    subprocess.Popen.__init__ = _patched_init
    os.environ.setdefault("PM214_LUAHOOK_DIR", os.path.join(D, "lua"))
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lua214"))
    try:
        import luahook
        luahook._DIR = os.environ["PM214_LUAHOOK_DIR"]
        luahook.install()
    finally:
        sys.path.pop(0)

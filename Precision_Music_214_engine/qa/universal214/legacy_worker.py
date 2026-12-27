"""Sandboxed worker for legacy_bridge: imports ONE legacy module and evaluates its functions on the input.

Run as: python -I -B legacy_worker.py JOB.json RESULTS.jsonl   (started by legacy_bridge.run, never by hand)
One JSON line per technology is appended to RESULTS.jsonl as soon as it is decided, so a hang or crash loses
at most the function being called.
"""
import builtins
import contextlib
import copy
import importlib
import importlib.util
import inspect
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time

_PARENT = os.getppid()   # legacy_bridge, which started this worker

import numpy as np

import faulthandler
faulthandler.enable(file=sys.stderr, all_threads=True)  # a native crash leaves its stack in the .err file
try:  # one legacy function that allocates without bound gets MemoryError (recorded as FAILED) instead of the kernel
    import resource  # killing this or a neighbouring worker; PM214_WORKER_MEM_GB=0 turns the cap off
    _gb = float(os.environ.get("PM214_WORKER_MEM_GB", "3"))
    if _gb > 0:
        resource.setrlimit(resource.RLIMIT_DATA, (int(_gb * 2 ** 30), int(_gb * 2 ** 30)))
except (ImportError, ValueError, OSError):
    pass
try:  # 215 test harness (12-27): when the session's shared memory limit is hit, the kernel should end a worker (its
    # module is then retried or recorded as out of memory), never the corpus driver that holds the run's state
    with open("/proc/self/oom_score_adj", "w") as _f:
        _f.write(os.environ.get("PM215_WORKER_OOM_ADJ", "800"))
except OSError:
    pass

if os.environ.get("PM214_NATCOV_DIR"):
    # function-level evidence for C/C++ (gcov), JS (V8 call counts) and Lua (call hook) that legacy functions build
    # or run on this input: observation only (tools/natcov214/natcov.py)
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "natcov214"))
    try:
        import natcov as _natcov
        _natcov.install()
    except Exception as _e:   # noqa: BLE001 - evidence collection must never stop the evaluation
        sys.stderr.write("natcov not installed: %r\n" % (_e,))
    finally:
        sys.path.pop(0)

JOB = json.load(open(sys.argv[1]))
OUT = open(sys.argv[2], "a")
PKG = os.path.realpath(JOB["pkg"])
WORK = os.path.realpath(JOB["work"])
INP = JOB["inp"]
REL = JOB["file"]
CALL_TIMEOUT = float(JOB["call_timeout"])
OUT_DIR = JOB["out_dir"]

SR_NAMES = {"sr", "fs", "rate", "sample_rate", "samplerate", "sampling_rate", "sample_rate_hz", "sr_hz", "fs_hz"}
SR_VALUES = {8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000, 176400, 192000}
NOT_SR = {"n", "size", "length", "nfft", "n_fft", "hop", "win", "window", "count", "frames", "seed", "limit", "max_frames"}
AUDIO_NAMES = {"x", "y", "z", "audio", "signal", "sig", "samples", "data", "mono", "wave", "waveform", "buf", "buffer",
               "frames", "block", "mix", "src_audio", "audio_data", "pcm", "track", "input_signal"}
BYTES_NAMES = {"raw", "data", "blob", "packet", "wav_bytes", "payload", "content", "buf"}
GUESS = []
DIRSUB = []  # observed existing directories replaced by an empty sandbox directory (contents were not recorded)
PATH_IN_NAMES = {"path", "wav", "wav_path", "input_path", "infile", "in_path", "audio_path", "src", "source",
                 "file", "filename", "input", "input_file", "source_path", "src_path", "wav_file"}
PATH_OUT_NAMES = {"out", "output", "out_path", "dst", "dest", "target", "output_path", "outfile", "out_file",
                  "destination", "dst_path", "out_wav"}
DIR_NAMES = {"dir", "directory", "folder", "root", "workdir", "out_dir", "output_dir", "tmp", "tmpdir", "work_dir",
             "outdir"}
AUDIO_EXT = {".wav", ".wave", ".flac", ".mp3", ".aif", ".aiff", ".ogg", ".opus", ".m4a", ".aac", ".w64", ".caf"}
OUT_FLAGS = {"-o", "--out", "--output", "--out-dir", "--output-dir", "--report", "--json", "--dest", "--outdir"}
ALLOW_EXE = {"ffmpeg", "ffprobe", "gcc", "g++", "cc", "c++", "node", "cmp", "true"}


class SandboxRefusal(PermissionError):
    pass


def emit(obj):
    try:
        line = json.dumps(obj, default=str)
    except (ValueError, TypeError, RecursionError) as e:  # never lose a record over an unprintable value
        keep = {k: v for k, v in obj.items() if k in ("technology_id", "status", "reason", "how", "kind", "via", "file",
                                                      "contract_source", "seconds", "error", "output_file")}
        keep["result"] = {"t": "unprintable", "why": type(e).__name__}
        line = json.dumps(keep, default=lambda o: repr(o)[:200])
    OUT.write(line + "\n")
    OUT.flush()


# ------------------------------------------------------------------------------------------------ sandbox
EXTERNAL_LOG = []
BIN_SOURCES = {}
_real_popen_init = subprocess.Popen.__init__
_real_open = builtins.open
_real_os_open = os.open
_real_connect = socket.socket.connect


def _inside(p):
    try:
        rp = os.path.realpath(os.fspath(p))
    except TypeError:
        return True
    return rp == WORK or rp.startswith(WORK + os.sep) or rp == "/dev/null"


_real_remove = os.remove
_real_copyfile = shutil.copyfile
# the run's input copies (frames, WAV, original file) and the converted input files the replay hands out: every function
# gets the input read-only.  A function that writes to a path the replay bound to the input writes to its own copy
# (the replay never links the input into a call's paths); a write that would reach one of these files is refused.
PROTECTED = set()


def _protected(p):
    if not PROTECTED or isinstance(p, int):
        return False
    try:
        return os.path.realpath(os.fspath(p)) in PROTECTED
    except (TypeError, ValueError):
        return False


def protect(p):
    if p:
        PROTECTED.add(os.path.realpath(p))


# files opened (any mode) during one replayed call: shows whether a call actually read an input copy that the replay
# wrote under a relative file name (replay5.bare_audio_name)
OPENED = set()
OPENED_NAMES = set()


def _note_open(p, read=True):
    if not read or len(OPENED) >= 200000 or isinstance(p, int):
        return
    try:
        q = os.fspath(p)
        if isinstance(q, bytes):
            q = q.decode("utf-8", "surrogateescape")
        OPENED.add(os.path.realpath(q))
        OPENED_NAMES.add(os.path.basename(q))
    except Exception:       # noqa: BLE001
        pass


def _refuse_protected(p):
    raise SandboxRefusal("write to the input refused: every function gets the input read-only (%s)" %
                         os.path.basename(os.fspath(p)))


def _rel_pkg(p):
    rp = os.path.realpath(p)
    return os.path.relpath(rp, PKG) if rp.startswith(PKG + os.sep) else None


def _popen_init(self, args, *a, **kw):
    argv = [args] if isinstance(args, (str, bytes, os.PathLike)) else list(args)
    if kw.get("shell") and isinstance(args, str):
        argv = args.split()
    argv = [os.fspath(v) if isinstance(v, os.PathLike) else (v.decode() if isinstance(v, bytes) else str(v)) for v in argv]
    for v in argv[1:64]:
        if os.sep in v or os.path.splitext(v)[1]:
            _note_open(v)
    exe = argv[0] if argv else ""
    base = os.path.basename(exe)
    ok = base in ALLOW_EXE or (os.path.isabs(exe) and _inside(exe))
    if not ok and base == "ldconfig" and argv[1:] == ["-p"]:
        ok = True       # read-only library cache listing (ctypes.util.find_library); writes nothing
    if not ok and (exe == sys.executable or base.startswith("python")):
        script = next((v for v in argv[1:] if not v.startswith("-")), None)
        ok = bool(script) and os.path.exists(script) and _inside(script)
    if not ok:
        raise SandboxRefusal("external program '%s' is not available in the sandbox" % base)
    srcs = [r for r in (_rel_pkg(v) for v in argv[1:] if os.path.exists(v)) if r and re.search(r"\.(c|cc|cpp|hpp|h|js|cjs|mjs)$", r)]
    if base in ("gcc", "g++", "cc", "c++") and "-o" in argv:
        i = argv.index("-o")
        if i + 1 < len(argv):
            BIN_SOURCES[os.path.realpath(argv[i + 1])] = srcs
    srcs += BIN_SOURCES.get(os.path.realpath(exe), [])
    EXTERNAL_LOG.append({"exe": base, "source_files": sorted(set(srcs))})
    return _real_popen_init(self, args, *a, **kw)


def _guard_write(path, mode="r", flags=0):
    w = any(c in str(mode) for c in "wax+") or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
    if w and not isinstance(path, int) and not _inside(path):
        raise SandboxRefusal("write outside the sandbox refused: %s" % path)
    if w and not isinstance(path, int) and _protected(path):
        lp = os.fspath(path)
        if os.path.islink(lp):
            # a link to the input (left by an older replay step): the write goes to a private copy at the link's place
            tgt = os.path.realpath(lp)
            _real_remove(lp)
            if not ("w" in str(mode) or flags & os.O_TRUNC):
                _real_copyfile(tgt, lp)
            return
        _refuse_protected(path)


def _open(file, mode="r", *a, **kw):
    _guard_write(file, mode)
    _note_open(file, "r" in str(mode) or "+" in str(mode))
    return _real_open(file, mode, *a, **kw)


def _os_open(path, flags, *a, **kw):
    _guard_write(path, flags=flags)
    _note_open(path, (flags & os.O_ACCMODE) in (os.O_RDONLY, os.O_RDWR))
    return _real_os_open(path, flags, *a, **kw)


def _connect(self, address):
    host = address[0] if isinstance(address, tuple) else address
    if isinstance(host, str) and host not in ("127.0.0.1", "localhost", "::1") and not host.startswith("/"):
        raise SandboxRefusal("network connection to %s refused in the sandbox" % host)
    return _real_connect(self, address)


def _wrap_path_op(fn, name):
    def g(p, *a, **kw):
        if not _inside(p):
            raise SandboxRefusal("%s outside the sandbox refused: %s" % (name, p))
        if name not in ("mkdir", "makedirs") and _protected(p) and not (isinstance(p, (str, bytes, os.PathLike))
                                                                       and os.path.islink(p)):
            _refuse_protected(p)
        return fn(p, *a, **kw)
    return g


def _wrap_two(fn, name):
    def g(a1, a2, *a, **kw):
        if not _inside(a2) or (name in ("rename", "replace", "move") and not _inside(a1)):
            raise SandboxRefusal("%s outside the sandbox refused: %s -> %s" % (name, a1, a2))
        for q, moved in ((a1, name in ("rename", "replace", "move")), (a2, True)):
            if moved and _protected(q):
                if isinstance(q, (str, bytes, os.PathLike)) and os.path.islink(q):
                    if q is a2 and name in ("copy", "copy2", "copyfile", "copytree"):
                        _real_remove(q)    # copying onto a link to the input: replace the link, never its target
                    continue
                _refuse_protected(q)
        return fn(a1, a2, *a, **kw)
    return g


def _guard_soundfile():
    """libsndfile opens files in C, past the Python open() guard: SoundFile write modes are checked here. Only the
    real python-soundfile module is patched, once it is loaded (never imported here: the package's own
    qa/compat/soundfile.py adapter must stay importable under that name, as in the package's test runner)."""
    _sf = sys.modules.get("soundfile")
    if _sf is None or not hasattr(_sf, "_snd") or not hasattr(_sf, "SoundFile"):
        return
    real = _sf.SoundFile.__init__
    if getattr(real, "_pm214", False):
        return

    def init(self, file, mode="r", *a, **kw):
        if isinstance(file, (str, bytes, os.PathLike)):
            if any(c in str(mode) for c in "wx+"):
                _guard_write(file, "w" if "w" in str(mode) or "x" in str(mode) else "r+")
            _note_open(file, "r" in str(mode))
        return real(self, file, mode, *a, **kw)
    init._pm214 = True
    _sf.SoundFile.__init__ = init


def _refuse(name):
    def g(*a, **kw):
        raise SandboxRefusal("%s is not available in the sandbox" % name)
    return g


def install_guards():
    for q in (INP.get("wav"), INP.get("original"), INP.get("frames")):
        protect(q)
    _guard_soundfile()
    subprocess.Popen.__init__ = _popen_init
    builtins.open = _open
    io.open = _open
    os.open = _os_open
    socket.socket.connect = _connect
    for n in ("remove", "unlink", "rmdir", "removedirs", "mkdir", "makedirs", "chmod", "truncate"):
        if hasattr(os, n):
            setattr(os, n, _wrap_path_op(getattr(os, n), n))
    shutil.rmtree = _wrap_path_op(shutil.rmtree, "rmtree")
    for n in ("rename", "replace", "link", "symlink"):
        setattr(os, n, _wrap_two(getattr(os, n), n))
    for n in ("copy", "copy2", "copyfile", "move", "copytree"):
        setattr(shutil, n, _wrap_two(getattr(shutil, n), n))
    for n in ("system", "popen", "execv", "execve", "execvp", "execvpe", "execl", "execlp", "spawnv", "spawnl", "fork",
              "forkpty", "kill", "killpg"):
        if hasattr(os, n):
            setattr(os, n, _refuse("os." + n))
    try:
        import webbrowser
        webbrowser.open = _refuse("webbrowser")
    except Exception:
        pass


# ------------------------------------------------------------------------------------------------ input
FR = np.load(INP["frames"], mmap_mode="r")
SR = int(INP["sr"])
NFR, NCH = FR.shape
_tmpn = [0]


def tmp_path(ext=""):
    _tmpn[0] += 1
    d = os.path.join(WORK, "tmp", "w%d" % os.getpid())
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "o%d%s" % (_tmpn[0], ext))


def _clean_tmp(n0):
    """Remove the scratch entries made while one function was evaluated (replay sandboxes, folder snapshots filled
    with copies of the input): its record is written and signal outputs live in OUT_DIR. Cached input conversions
    (replay5 Ctx.input_as) are kept for the next functions."""
    import shutil
    ctx = _V5.get("ctx") if isinstance(globals().get("_V5"), dict) else None
    keep = {os.path.dirname(v) for v in getattr(ctx, "_conv", {}).values()} if ctx is not None else set()
    # normalized inputs (normalized_ctx, cached for the next functions) and their own conversions stay as well
    for nctx, _note, _x in list(_NORM.values()):
        keep.add(os.path.dirname(nctx.wav_path))
        keep.update(os.path.dirname(v) for v in getattr(nctx, "_conv", {}).values())
    d = os.path.join(WORK, "tmp", "w%d" % os.getpid())
    for n in range(n0 + 1, _tmpn[0] + 1):
        for p in (os.path.join(d, "o%d" % n),) + tuple(os.path.join(d, x) for x in _tmp_names_with(n, d)):
            if p in keep or not os.path.lexists(p):
                continue
            try:
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
            except OSError:
                pass
    _sweep_dropped(d, keep)


_SWEEP_FLOOR = [None]   # scratch numbers made up to the module import (module state may refer to them): never swept


def _sweep_dropped(d, keep):
    """(215, disk guard, test harness only) Scratch entries of functions already evaluated that are no longer kept:
    a normalized input dropped from the bounded cache (_NORM) and its conversions stayed on disk, because the
    per-function clean-up only covers the current function's own entries. On a 4-minute corpus track these filled
    the disk (12-22). Removing them changes no function's input or result: a dropped input is rebuilt the same way
    (normalized_ctx is deterministic) when a later function asks for it again."""
    import re as _re
    import shutil
    floor = _SWEEP_FLOOR[0]
    if floor is None:
        return
    try:
        names = os.listdir(d)
    except OSError:
        return
    cwd = os.path.realpath(os.getcwd())
    for x in names:
        m = _re.match(r"o(\d+)(?:\.|$)", x)
        if not m or int(m.group(1)) <= floor:
            continue
        p = os.path.join(d, x)
        if p in keep or os.path.realpath(p) == cwd or cwd.startswith(os.path.realpath(p) + os.sep):
            continue
        try:
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)
        except OSError:
            pass


def _tmp_names_with(n, d):
    pre = "o%d." % n
    try:
        return [x for x in os.listdir(d) if x.startswith(pre)]
    except OSError:
        return []


def tmp_dir():
    p = tmp_path("")
    os.makedirs(p, exist_ok=True)
    return p


def mono():
    return np.asarray(FR, dtype=np.float64).mean(axis=1) if NCH > 1 else np.array(FR[:, 0], dtype=np.float64)


def frames(dtype="float64"):
    return np.array(FR, dtype=dtype)


def in_path(ext):
    """A private copy of the input file (the original file when its extension matches, else the WAV copy) for one
    binding: a function that writes to its input path changes only its own copy."""
    src = INP["original"] if (ext and INP.get("original") and INP["original"].lower().endswith(ext)) else INP["wav"]
    p = tmp_path(os.path.splitext(src)[1])
    _real_copyfile(src, p)
    return p


class Unbound(Exception):
    pass


class NotApplicable(Exception):
    pass


# ------------------------------------------------------------------------------------------------ v5 replay
V5 = JOB.get("v5") or {}
_V5 = {"recs": None, "shas": None, "ctx": None}
GUARD_FUNCS = {"require", "_require", "need", "_need", "check", "_check", "ensure", "_ensure", "validate", "_validate",
               "_guard", "guard", "_assert", "expect", "_expect", "_fail", "fail", "reject", "_reject"}
CONSISTENCY_WORDS = ("digest", "sha", "hash", "changed", "mismatch", "duplicate", "identity", "stale", "drift",
                     "fingerprint", "earlier trial", "snapshot", "provenance", "signature", "pinned", "receipt")
DOMAIN_WORDS = ("khz", "hz", "sample", "mono", "stereo", "channel", "pitch", "pitched", "duration", "second", "frames",
                "length", "clip", "headroom", "pcm", "silen", "level", "harmonic", "fundamental", "transient", "onset",
                "tempo", "beat", "voice", "vocal", "speech", "segment", "window", "rate", "clock", "bits", "depth",
                "peak", "loud", "lufs", "noise", "room", "partial", "note", "chord", "formant", "vowel", "range",
                "magnitude", "bounded", "finite", "normalized", "lattice", "axis", "support", "isolat", "sustain")


def _load_replay5():
    """replay5 from this worker's own folder (python -I does not put the script folder on sys.path)."""
    if "pm214_replay5" in sys.modules:
        return sys.modules["pm214_replay5"]
    spec = importlib.util.spec_from_file_location("pm214_replay5", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                                "replay5.py"))
    m = importlib.util.module_from_spec(spec)
    sys.modules["pm214_replay5"] = m
    spec.loader.exec_module(m)
    return m


class _LazyRecs:
    """Read-only mapping over a bundle's sqlite side index (tools/trace5/bundle_index5.py):
    the same records, parsed one at a time on first use."""

    def __init__(self, path):
        import sqlite3
        self._db = sqlite3.connect("file:%s?mode=ro" % path, uri=True, check_same_thread=False)
        self._c = {}

    def _load(self, uid):
        if uid in self._c:
            return self._c[uid]
        row = self._db.execute("select j from r where uid=?", (uid,)).fetchone()
        v = json.loads(row[0]) if row else None
        self._c[uid] = v
        return v

    def get(self, uid, default=None):
        v = self._load(uid)
        return default if v is None else v

    def __contains__(self, uid):
        return self._load(uid) is not None

    def __getitem__(self, uid):
        v = self._load(uid)
        if v is None:
            raise KeyError(uid)
        return v


def v5_state():
    if _V5["recs"] is None and V5.get("bundle"):
        import gzip
        replay5 = _load_replay5()
        side = V5["bundle"][:-len(".json.gz")] + ".sqlite" if V5["bundle"].endswith(".json.gz") else ""
        if side and os.path.exists(side) and os.path.getmtime(side) >= os.path.getmtime(V5["bundle"]):
            recs = _LazyRecs(side)      # 215: large bundles are read record by record (memory cap)
        else:
            with gzip.open(V5["bundle"], "rt") as fh:
                recs = json.load(fh)["records"]
        try:
            shas = set(json.load(_real_open(V5["audio_hashes"]))) if V5.get("audio_hashes") else set()
        except OSError:
            shas = set()
        _V5["mod"] = replay5
        _V5["shas"] = shas
        _V5["ctx"] = replay5.Ctx(PKG, V5["blobs"], SR, frames, mono, in_path, tmp_dir, _import_rel, NFR, NCH, INP["wav"],
                                 INP.get("original"))
        _V5["ctx"].protect = protect
        _V5["recs"] = recs
    return _V5


ADAPT = []      # declared input adaptations (channel mapping) used by the current evaluation's 213-style binding


def bind_array(name, d):
    shape = d.get("shape") or []
    dt = d.get("dtype", "float64")
    if not (dt.startswith("float") or dt.startswith("int")):
        raise Unbound("array argument '%s' of dtype %s is not audio" % (name, dt))
    if dt.startswith("int"):
        # integer PCM: scale to the observed integer width
        bits = int(re.sub(r"\D", "", dt) or 16)
        scale = float(2 ** (bits - 1) - 1)
        conv = lambda a: np.clip(np.round(a * scale), -scale - 1, scale).astype(dt)
    else:
        conv = lambda a: a.astype(dt)
    nm = name.lower()
    minlen = 16 if (nm in AUDIO_NAMES or nm in ("x", "y", "xs", "left", "right", "dry", "wet", "ref", "reference")) else 1024
    if len(shape) == 1 and shape[0] >= minlen:
        return conv(mono()), "mono mixdown of the input" if NCH > 1 else "input samples (mono)"
    if len(shape) == 2:
        a, b = shape
        if a >= minlen and b <= 8:
            if b == NCH:
                return conv(frames()), "input frames (%d, %d)" % (NFR, NCH)
            if b == 1:
                return conv(mono()[:, None]), "mono mixdown as (frames, 1)"
            y, h = _load_replay5().adapt_channels(frames(), b)
            ADAPT.append("%s: %s" % (name, h))
            return conv(y), h
        if b >= max(minlen, 64) and a <= 8:
            if a == NCH:
                return conv(frames().T.copy()), "input channels-first (%d, %d)" % (NCH, NFR)
            if a == 1:
                return conv(mono()[None, :]), "mono mixdown as (1, frames)"
            y, h = _load_replay5().adapt_channels(frames(), a)
            ADAPT.append("%s: %s (channels-first)" % (name, h))
            return conv(y.T.copy()), h + " (channels-first)"
    raise Unbound("array argument '%s' of shape %s is an intermediate representation, not the input signal" % (name, shape))


def remap_str(s, key=""):
    """Map a path-like string seen in a test call to the sandbox. Returns (value, input_derived)."""
    if not isinstance(s, str) or ("/" not in s and os.sep not in s) or "\n" in s or len(s) > 400:
        return s, False
    ext = os.path.splitext(s)[1].lower()
    if re.fullmatch(r"\s*[-+]?\d+(\.\d+)?\s*/\s*\d+(\.\d+)?\s*", s):
        return s, False  # a ratio such as "1/48000", not a path
    if not ext and not s.startswith(("/", "./", "../", "~")):
        return s, False  # e.g. "audio/wav" or "a/b" labels: not a filesystem path
    k = (key or "").lower()
    outish = any(t in k for t in ("out", "dst", "dest", "target", "report", "save", "write"))
    if ext in AUDIO_EXT and not outish:
        return in_path(ext), True
    if outish or not ext:
        if not ext:
            DIRSUB.append(key or "path")
        return (tmp_path(ext) if ext else tmp_dir()), False
    raise Unbound("needs a %s file that is not derived from the audio input (%s)" % (ext, os.path.basename(s)))


def remap_literal(v, key=""):
    used = [False]

    def walk(o, k):
        if isinstance(o, str):
            r, u = remap_str(o, k)
            used[0] |= u
            return r
        if isinstance(o, list):
            out, prev = [], ""
            for e in o:
                if isinstance(e, str) and prev in OUT_FLAGS:
                    ext = os.path.splitext(e)[1].lower()
                    out.append(tmp_path(ext) if ext else tmp_dir()) if ("/" in e) else out.append(e)
                else:
                    out.append(walk(e, k))
                prev = e if isinstance(e, str) else ""
            return out
        if isinstance(o, dict):
            return {kk: walk(vv, str(kk)) for kk, vv in o.items()}
        return o
    return walk(copy.deepcopy(v), key), used[0]


def bind_from_contract(c, fn_obj):
    """Build (args list, kwargs, notes, input_derived) from an observed contract."""
    names = c["argnames"]
    kwargs, notes, derived = {}, {}, False
    params = None
    try:
        params = inspect.signature(fn_obj).parameters
    except (TypeError, ValueError):
        pass
    pos, varargs, varkw = [], [], {}
    for name in names:
        d = c["args"].get(name, {"t": "?"})
        if name in ("self", "cls") and names and name == names[0]:
            continue
        kind = params[name].kind if params is not None and name in params else inspect.Parameter.POSITIONAL_OR_KEYWORD
        val, how, inp = _bind_value(name, d, fn_obj)
        derived |= inp
        if how:
            notes[name] = how
        if kind == inspect.Parameter.VAR_POSITIONAL:
            varargs = list(val) if isinstance(val, (list, tuple)) else []
        elif kind == inspect.Parameter.VAR_KEYWORD:
            varkw = dict(val) if isinstance(val, dict) else {}
        elif kind == inspect.Parameter.POSITIONAL_ONLY:
            pos.append(val)
        else:
            kwargs[name] = val
    kwargs.update(varkw)
    return pos + varargs, kwargs, notes, derived


def _bind_value(name, d, fn_obj):
    t = d.get("t")
    if t == "ndarray":
        v, how = bind_array(name, d)
        return v, how, True
    if t in ("int", "float", "npscalar") and d.get("v") is not None:
        v = d["v"]
        if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) == v and int(v) in SR_VALUES and \
                (name.lower() in SR_NAMES or name.lower() not in NOT_SR):
            return (float(SR) if t == "float" else SR), "input sample rate %d Hz" % SR, True
        return v, None, False
    if t in ("bool", "None"):
        return d.get("v"), None, False
    if t in ("str", "Path"):
        if "path" in d:
            ext = d.get("ext", "")
            if d["path"] == "dir":
                DIRSUB.append(name)
                return tmp_dir(), "fresh sandbox directory", False
            outish = d["path"] == "new" or any(k in name.lower() for k in ("out", "dst", "dest", "target", "report"))
            if ext in AUDIO_EXT and not outish:
                p = in_path(ext)
                return (p if t == "str" else __import__("pathlib").Path(p)), "input audio file (%s)" % os.path.basename(p), True
            if outish:
                p = tmp_path(ext)
                return (p if t == "str" else __import__("pathlib").Path(p)), "sandbox output file", False
            raise Unbound("argument '%s' needs an existing %s file not derived from the audio input" % (name, ext or "data"))
        if "v" in d:
            return d["v"], None, False
        raise Unbound("argument '%s' is a long string not captured from the test call" % name)
    if t == "Fraction" and isinstance(d.get("v"), list):
        import fractions
        return fractions.Fraction(*d["v"]), None, False
    if t == "Decimal" and "v" in d:
        import decimal
        return decimal.Decimal(d["v"]), None, False
    if t in ("set", "frozenset") and ("v" in d or "items" in d):
        if "v" in d:
            v, inp = remap_literal(d["v"], name)
            v, hows = [tuple(e) if isinstance(e, list) else e for e in v], ["contains the input audio path"] if inp else []
        else:
            v, inp, hows = [], False, []
            for k, e in enumerate(d["items"]):
                ev, how, ei = _bind_value(name, e, fn_obj)
                v.append(ev); inp |= ei
                if how: hows.append("{%d}: %s" % (k, how))
        try:
            v = set(v) if t == "set" else frozenset(v)
        except TypeError:
            raise Unbound("argument '%s' is a %s whose members are not hashable after binding" % (name, t))
        return v, ("; ".join(hows) or None), inp
    if t == "dict" and "pairs" in d and "v" not in d:
        out, inp_any, hows = {}, False, []
        for ke, ve in d["pairs"]:
            kv, _, ki = _bind_value(name + "[key]", ke, fn_obj)
            vv, how, vi = _bind_value(name, ve, fn_obj)
            try:
                out[kv] = vv
            except TypeError:
                raise Unbound("argument '%s' is a dict whose keys are not hashable after binding" % name)
            inp_any |= ki or vi
            if how: hows.append("[%r]: %s" % (kv, how))
        return out, ("; ".join(hows) or None), inp_any
    if t == "obj" and d.get("attrs") is not None and d.get("file"):
        inst, how, inp = rebuild_object(name, d, fn_obj)
        return inst, how, inp
    if t in ("list", "tuple", "dict") and "items" in d and "v" not in d:
        inp_any, hows = False, []
        if t == "dict":
            out = {}
            for k, e in d["items"].items():
                v, how, inp = _bind_value(k, e, fn_obj)
                out[k] = v; inp_any |= inp
                if how: hows.append("%s: %s" % (k, how))
        else:
            out = []
            for k, e in enumerate(d["items"]):
                v, how, inp = _bind_value(name, e, fn_obj)
                out.append(v); inp_any |= inp
                if how: hows.append("[%d]: %s" % (k, how))
            out = tuple(out) if t == "tuple" else out
        return out, ("; ".join(hows) or None), inp_any
    if t == "obj" and d.get("dataclass") and d.get("file") and "fields" in d:
        try:
            m = _import_rel(d["file"])
            cls = getattr(m, d["cls"].rsplit(".", 1)[-1])
        except Exception as e:
            raise Unbound("argument '%s': dataclass %s could not be resolved (%s)" % (name, d["cls"], e))
        kw, inp_any, hows = {}, False, []
        for k, e in d["fields"].items():
            v, how, inp = _bind_value(k, e, fn_obj)
            kw[k] = v; inp_any |= inp
            if how: hows.append("%s: %s" % (k, how))
        return cls(**kw), "%s(%s)" % (d["cls"].split(".")[-1], "; ".join(hows)), inp_any
    if t in ("list", "tuple", "dict"):
        if "v" in d:
            v, inp = remap_literal(d["v"], name)
            if t == "tuple":
                v = tuple(v)
            return v, ("contains the input audio path" if inp else None), inp
        if t in ("list", "tuple") and d.get("n", 0) >= 1024 and (d.get("elem") or {}).get("t") == "float":
            v = mono().tolist()
            return (tuple(v) if t == "tuple" else v), "input samples as a Python %s" % t, True
        raise Unbound("argument '%s' is a %s whose contents were not captured (not JSON data)" % (name, t))
    if t == "function" and d.get("file") and d.get("qualname") and "<locals>" not in d["qualname"]:
        try:
            m = _import_rel(d["file"])
            o = m
            for part in d["qualname"].split("."):
                o = getattr(o, part)
            return o, "callback %s" % d["qualname"], False
        except Exception as e:
            raise Unbound("callback %s could not be resolved: %s" % (d["qualname"], e))
    if t == "bytes":
        if name.lower() in BYTES_NAMES:
            GUESS.append(name)
            return _real_open(INP["wav"], "rb").read(), "bytes of the input WAV file (guess: the test passed %d bytes)" % d.get("n", 0), True
        raise Unbound("argument '%s' is raw bytes not derived from the input by contract" % name)
    if t == "obj" and d.get("cls") == "numpy.memmap":
        GUESS.append(name)
        return frames(), "input frames (guess: the test passed a memory-mapped array)", True
    raise Unbound("argument '%s' is an object (%s) with no input-derived construction" % (name, d.get("cls") or t))


def _resolve_class(m, clsname):
    """Class from 'module.Qual.Name' where the module prefix may differ from how this worker imported it."""
    if "<locals>" in clsname:
        raise Unbound("class %s is defined inside a function" % clsname)
    parts = clsname.split(".")
    for k in range(len(parts) - 1, -1, -1):
        o = m
        try:
            for part in parts[k:]:
                o = getattr(o, part)
        except AttributeError:
            continue
        if inspect.isclass(o) and o.__name__ == parts[-1]:
            return o
    raise Unbound("class %s not found in %s" % (clsname, getattr(m, "__name__", "?")))


def rebuild_object(name, d, fn_obj):
    """Object rebuilt from the instance state observed in the test call (attributes bound to this input)."""
    try:
        m = _import_rel(d["file"])
        cls = _resolve_class(m, d["cls"])
    except Unbound:
        raise
    except Exception as e:
        raise Unbound("argument '%s': class %s could not be resolved (%s)" % (name, d.get("cls"), e))
    if any("__del__" in vars(c) for c in getattr(cls, "__mro__", ()) if c is not object):
        raise Unbound("argument '%s' is a %s that owns a native resource (defines __del__); recorded attributes would "
                      "hold a stale handle, so it cannot be rebuilt from observed state" % (name, d.get("cls")))
    try:
        inst = cls.__new__(cls)
    except Exception as e:
        raise Unbound("argument '%s': %s.__new__ failed (%s)" % (name, d.get("cls"), type(e).__name__))
    inp_any, hows = False, []
    for k, e in d["attrs"].items():
        v, how, inp = _bind_value(k, e, fn_obj)
        try:
            object.__setattr__(inst, k, v)
        except Exception:
            inst.__dict__[k] = v
        inp_any |= inp
        if how: hows.append("%s: %s" % (k, how))
    return inst, "%s state observed in the test call (%s)" % (cls.__name__, "; ".join(hows) or "constants"), inp_any


_CODE_CACHE = {}


def find_code(mod, line, qualname):
    """Code object of a function defined inside another function (compiled from the module's own source)."""
    path = getattr(mod, "__file__", None)
    if not path:
        return None
    if path not in _CODE_CACHE:
        try:
            _CODE_CACHE[path] = compile(_real_open(path, "rb").read(), path, "exec", dont_inherit=True)
        except Exception:
            _CODE_CACHE[path] = None
    root = _CODE_CACHE[path]
    if root is None:
        return None
    stack = [root]
    while stack:
        co = stack.pop()
        if co.co_firstlineno == line and co.co_qualname == qualname:
            return co
        stack.extend(c for c in co.co_consts if hasattr(c, "co_code"))
    return None


def build_nested(mod, code, c):
    """A function object for a nested function: its own code, the module globals and the closure values
    observed in the test call, bound to this input."""
    import types
    free = c.get("free") or {}
    cells, notes, derived = [], {}, False
    for n in code.co_freevars:
        if n not in free or "__error__" in free:
            raise Unbound("closure variable '%s' was not observed in the test call" % n)
        v, how, inp = _bind_value(n, free[n], None)
        cells.append(types.CellType(v))
        derived |= inp
        notes["closure." + n] = how or "value observed in the test call"
    fn = types.FunctionType(code, mod.__dict__, code.co_name, None, tuple(cells) or None)
    return fn, notes, derived


def bind_by_name(fn_obj):
    sig = inspect.signature(fn_obj)
    kwargs, notes, derived, missing = {}, {}, False, []
    for i, (name, p) in enumerate(sig.parameters.items()):
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        if i == 0 and name in ("self", "cls"):
            continue
        n = name.lower()
        if n in SR_NAMES:
            kwargs[name] = SR; notes[name] = "input sample rate"; derived = True
        elif n in AUDIO_NAMES and p.default is p.empty:
            kwargs[name] = frames() if n in ("frames",) else mono(); notes[name] = "input signal"; derived = True
        elif n in BYTES_NAMES and p.default is p.empty and p.annotation in (bytes, "bytes"):
            kwargs[name] = _real_open(INP["wav"], "rb").read(); notes[name] = "bytes of the input WAV file"; derived = True
        elif n in PATH_IN_NAMES and p.default is p.empty:
            kwargs[name] = in_path(".wav"); notes[name] = "input audio file"; derived = True
        elif n in PATH_OUT_NAMES and p.default is p.empty:
            kwargs[name] = tmp_path(".wav" if "wav" in n else ""); notes[name] = "sandbox output path"
        elif n in DIR_NAMES and p.default is p.empty:
            kwargs[name] = tmp_dir(); notes[name] = "sandbox directory"
        elif n == "pin" and p.default is p.empty and _manifest_pin_fn(fn_obj):
            # (215, A1; user decision 2 of 2026-12-19) a "pin" that the function compares with the SHA-256 of the
            # package's own package-integrity.json: computed from that file of this package copy, synthetic runs only.
            # Never an approval / consent / review / listening pin.
            kwargs[name] = _manifest_pin(); notes[name] = "package integrity pin (SHA-256 of the package's own " \
                "package-integrity.json; declared adaptation, user decision 2)"
        elif p.default is p.empty:
            missing.append(name)
    if missing:
        raise Unbound("required parameter(s) %s: no test call observed and no input-derived meaning by name" % ", ".join(missing))
    if p_kinds_positional_only(sig):
        raise Unbound("positional-only parameters cannot be bound by name")
    return [], kwargs, notes, derived


_PIN_SRC = re.compile(r"package-integrity\.json")
_PIN_APPROVAL = re.compile(r"approv|consent|review|listen|reviewer|signature|trust", re.I)


def _manifest_pin_fn(fn_obj):
    """True when the function (or, for a method, its class) reads the package's package-integrity.json and compares
    a parameter named pin with its digest, and nothing in that code calls the pin an approval, consent, review,
    listening, signature or trust value."""
    try:
        src = inspect.getsource(fn_obj)
    except (OSError, TypeError):
        return False
    if not _PIN_SRC.search(src):
        try:
            src = inspect.getsource(inspect.getmodule(fn_obj))
        except (OSError, TypeError):
            return False
        if not (_PIN_SRC.search(src) and re.search(r"digest\([^)]*package-integrity\.json[^)]*\)\s*==\s*pin|"
                                                   r"hexdigest\(\)\s*==\s*pin", src)):
            return False
    lines = [l for l in src.splitlines() if re.search(r"\bpin\b", l)]
    return bool(lines) and not any(_PIN_APPROVAL.search(l) for l in lines)


def _manifest_pin():
    import hashlib
    return hashlib.sha256(_real_open(os.path.join(PKG, "package-integrity.json"), "rb").read()).hexdigest()


def p_kinds_positional_only(sig):
    return any(p.kind == p.POSITIONAL_ONLY for p in sig.parameters.values())


# ------------------------------------------------------------------------------------------------ module import
def _module_name(rel):
    parts = rel[:-3].split("/")
    d = os.path.join(PKG, *parts[:-1])
    pkgparts = []
    while os.path.exists(os.path.join(d, "__init__.py")) and d.startswith(PKG):
        pkgparts.insert(0, os.path.basename(d))
        d = os.path.dirname(d)
    return d, ".".join(pkgparts + [parts[-1]]) if parts[-1] != "__init__" else ".".join(pkgparts)


_mods = {}


def _import_rel(rel):
    if rel in _mods:
        return _mods[rel]
    root, name = _module_name(rel)
    # same search path as the legacy test runner: module folder, scripts, qa, qa/compat (then the package root)
    base = [root, os.path.join(PKG, os.path.dirname(rel)), os.path.join(PKG, "skills", "precision-production", "scripts"),
            os.path.join(PKG, "qa"), os.path.join(PKG, "qa", "compat"), PKG]
    for p in reversed(base):
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)
    m = importlib.import_module(name)
    _mods[rel] = m
    return m


# ------------------------------------------------------------------------------------------------ profiler
ENTERED = set()


def _prof(frame, event, arg):
    if event == "call":
        fn = frame.f_code.co_filename
        if fn.startswith(PKG):
            co = frame.f_code
            ENTERED.add((os.path.relpath(fn, PKG), co.co_firstlineno, co.co_qualname))


class _Timeout(BaseException):
    pass


def _alarm(signum, frame):
    raise _Timeout()


def describe(v, depth=0):
    if isinstance(v, np.ndarray):
        return {"t": "ndarray", "shape": list(v.shape), "dtype": str(v.dtype)}
    if isinstance(v, int) and not isinstance(v, bool) and v.bit_length() > 64:
        return {"t": "int", "bits": v.bit_length()}
    if isinstance(v, (bool, int, float, str)) or v is None:
        return {"t": type(v).__name__, "v": v if not isinstance(v, str) else v[:120]}
    if isinstance(v, (list, tuple)):
        return {"t": type(v).__name__, "n": len(v), "first": describe(v[0], depth + 1) if v and depth < 2 else None}
    if isinstance(v, dict):
        return {"t": "dict", "keys": [str(k) for k in list(v)[:20]]}
    return {"t": type(v).__module__ + "." + type(v).__qualname__}


def signal_array(v):
    """Signal-shaped output (frames within 0.5x..2x of the input, <= 8 channels) or None."""
    cands = [v] + (list(v)[:3] if isinstance(v, (tuple, list)) else []) + \
        ([v[k] for k in list(v)[:20] if isinstance(v[k], np.ndarray)] if isinstance(v, dict) else [])
    for a in cands:
        if isinstance(a, np.ndarray) and a.dtype.kind == "f" and a.size >= 1024 and a.ndim in (1, 2):
            n = a.shape[0] if (a.ndim == 1 or a.shape[1] <= 8) else a.shape[1]
            ch = 1 if a.ndim == 1 else min(a.shape)
            if 0.5 * NFR <= n <= 2.0 * NFR and ch <= 8:
                return a
    return None


def nonfinite_scalars(v, depth=0):
    n = 0
    if isinstance(v, float):
        return 0 if np.isfinite(v) else 1
    if isinstance(v, np.ndarray) and v.dtype.kind == "f" and v.size <= 100000:
        return int(np.size(v) - np.isfinite(v).sum())
    if depth < 3 and isinstance(v, (list, tuple)):
        for e in list(v)[:200]:
            n += nonfinite_scalars(e, depth + 1)
    if depth < 3 and isinstance(v, dict):
        for e in list(v.values())[:200]:
            n += nonfinite_scalars(e, depth + 1)
    return n


_QT = []


def _qt_app():
    """Qt widgets abort the process unless a QApplication exists; the package's own Qt tests create one first
    (QApplication.instance() or QApplication([])), so the worker does the same once the code under test loaded Qt."""
    if not _QT and "PyQt5.QtWidgets" in sys.modules:
        W = sys.modules["PyQt5.QtWidgets"]
        _QT.append(W.QApplication.instance() or W.QApplication([]))


_RIGHTS_RE = re.compile(r"rights declaration required|declared auxiliary only|declared rights|rights_confirmed|"
                        r"rights_declared")
RIGHTS_STATEMENT = os.environ.get("PM215_RIGHTS_STATEMENT")   # the user's own written statement (file), or unset


def _with_rights(obj, depth=0):
    """Copy of a call argument with the package's rights fields set true: rights_confirmed / rights_declared keys that
    the argument already has, and rights_confirmed on a request dict the package's guard asks it of."""
    if depth > 6:
        return obj, False
    if isinstance(obj, dict):
        out, hit = {}, False
        for k, v in obj.items():
            if k in ("rights_confirmed", "rights_declared"):
                out[k] = True; hit = True
            else:
                out[k], h = _with_rights(v, depth + 1); hit |= h
        return out, hit
    if isinstance(obj, list):
        res = [_with_rights(v, depth + 1) for v in obj]
        return [r[0] for r in res], any(r[1] for r in res)
    return obj, False


def call(fn, args, kwargs):
    try:
        return _call(fn, args, kwargs)
    except ValueError as e:
        # (215, R-U) the package refuses an input without its rights declaration: when the person running the engine
        # wrote one themselves (PM215_RIGHTS_STATEMENT, their words kept verbatim in that file), the call is retried
        # once with the package's own rights fields set true, and the record names the statement as the source
        if not (RIGHTS_STATEMENT and os.path.isfile(RIGHTS_STATEMENT) and _RIGHTS_RE.search(str(e))):
            raise
        a2 = [_with_rights(a)[0] for a in args]
        kw2 = {k: _with_rights(v)[0] for k, v in kwargs.items()}
        if "rights declaration required" in str(e):
            for v in list(a2) + list(kw2.values()):
                if isinstance(v, dict) and "demo" not in v:
                    v["rights_confirmed"] = True
        ADAPT.append("declared adaptation: the package's rights fields set true on the user's own written statement "
                     "(%s)" % os.path.basename(RIGHTS_STATEMENT))
        return _call(fn, a2, kw2)


def _call(fn, args, kwargs):
    _qt_app()
    ENTERED.clear()
    sink = io.StringIO()
    signal.signal(signal.SIGALRM, _alarm)
    signal.setitimer(signal.ITIMER_REAL, CALL_TIMEOUT)
    t0 = time.perf_counter()
    sys.setprofile(_prof)
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            try:
                res = fn(*args, **kwargs)
                exit_code = None
            except SystemExit as e:
                res, exit_code = None, e.code
    finally:
        sys.setprofile(None)
        signal.setitimer(signal.ITIMER_REAL, 0)
    LAST_RES[0] = res
    return res, exit_code, time.perf_counter() - t0


LAST_RES = [None]
PAGE_DIR = os.path.join(OUT_DIR, "pages")
PAGE_MAX = 48 << 20


def _is_page(b):
    head = b[:2048].lstrip().lower()
    return head.startswith((b"<!doctype html", b"<html")) and b"<script" in b.lower()


def _save_pages(tid, rec, n0):
    """HTML pages a package call produced while it ran in this evaluation (returned as text/bytes, or written into its
    scratch folder) are kept for the Chromium step of the bridge, which runs the pages' own scripts with V8 coverage.
    The input level of the call is kept with the page (pages built from constants run input-independently)."""
    level = rec.get("input_level") or ("input" if rec.get("how") == "direct" else rec.get("how"))
    found = []
    res = LAST_RES[0]
    for v in ([res] if not isinstance(res, (list, tuple)) else list(res)[:4]):
        if isinstance(v, str):
            v = v.encode("utf-8", "surrogatepass")
        if isinstance(v, (bytes, bytearray)) and len(v) <= PAGE_MAX and _is_page(bytes(v)):
            found.append(bytes(v))
    d = os.path.join(WORK, "tmp", "w%d" % os.getpid())
    for n in range(n0 + 1, _tmpn[0] + 1):
        for root in [os.path.join(d, "o%d" % n)] + [os.path.join(d, x) for x in _tmp_names_with(n, d)]:
            if not os.path.isdir(root):
                continue
            for dp, dn, fs in os.walk(root):
                for f in fs:
                    if f.lower().endswith((".html", ".htm")) and len(found) < 6:
                        p = os.path.join(dp, f)
                        try:
                            if os.path.getsize(p) <= PAGE_MAX:
                                b = _real_open(p, "rb").read()
                                if _is_page(b):
                                    found.append(b)
                        except OSError:
                            pass
    if not found:
        return
    os.makedirs(PAGE_DIR, exist_ok=True)
    seen = set()
    for k, b in enumerate(found[:6]):
        import hashlib
        h = hashlib.sha256(b).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        p = os.path.join(PAGE_DIR, "%s_%d.html" % (tid, k))
        with _real_open(p, "wb") as fh:
            fh.write(b)
        with _real_open(os.path.join(PAGE_DIR, "pages.jsonl"), "a") as fh:
            fh.write(json.dumps({"page": p, "via": tid, "input_level": level, "sha256": h, "bytes": len(b)}) + "\n")


OOM_REASON = ("out of memory: needed more than this worker's memory cap of %s GB (RLIMIT_DATA, PM214_WORKER_MEM_GB; "
              "set by the legacy bridge on this 15 GB machine) (resource limit)" % os.environ.get("PM214_WORKER_MEM_GB", "3"))


# (215, disk guard, test harness only) a function's sandbox can hold many full-length copies of the input (a recorded
# test folder with each audio file replaced by the input): on the long real corpus tracks, several such functions at
# once filled the disk (12-22). While a function runs, a watcher stops it when the free disk falls below the floor;
# its record is then BLOCKED with DISK_REASON (an environment limit, not a result of the function) and the run
# evaluates it again later with one worker.
DISK_FLOOR_GB = float(os.environ.get("PM215_DISK_FLOOR_GB", "2"))
DISK_REASON = ("disk space: the free disk fell below %g GB while this function ran (environment limit, not a result of "
               "the function)" % DISK_FLOOR_GB)
_DISK = {"in_fn": False, "hit": False}


class _DiskFull(BaseException):
    pass


def _disk_sig(signum, frame):
    if _DISK["in_fn"]:
        raise _DiskFull()


def _disk_watch():
    while True:
        time.sleep(0.2)
        if not _DISK["in_fn"] or _DISK["hit"]:
            continue
        try:
            free = shutil.disk_usage(WORK).free
        except OSError:
            continue
        if free < DISK_FLOOR_GB * (1 << 30):
            _DISK["hit"] = True
            try:
                os.kill(os.getpid(), signal.SIGUSR1)
            except OSError:
                pass


def _disk_start():
    import threading
    signal.signal(signal.SIGUSR1, _disk_sig)
    threading.Thread(target=_disk_watch, daemon=True).start()


def classify_error(e):
    if isinstance(e, _DiskFull):
        return "BLOCKED", DISK_REASON
    if isinstance(e, _Timeout):
        return "BLOCKED", "exceeded the per-call time budget of %.0f s (resource limit)" % CALL_TIMEOUT
    if isinstance(e, SandboxRefusal):
        return "BLOCKED", str(e)
    if isinstance(e, ModuleNotFoundError):
        return "BLOCKED", "needs missing package '%s'" % e.name
    if isinstance(e, ImportError):
        return "BLOCKED", "import failed: %s" % str(e)[:200]
    if isinstance(e, MemoryError):
        return "BLOCKED", OOM_REASON
    return None, None


def last_frame(e):
    tb = e.__traceback__
    last = None
    while tb is not None:
        last = tb
        tb = tb.tb_next
    if last is None:
        return None
    return "%s:%d %s" % (os.path.relpath(last.tb_frame.f_code.co_filename, PKG) if last.tb_frame.f_code.co_filename.startswith(PKG) else
                         os.path.basename(last.tb_frame.f_code.co_filename), last.tb_lineno, last.tb_frame.f_code.co_name)


# ------------------------------------------------------------------------------------------------ main
def resolve(mod, qualname):
    if "<locals>" in qualname:
        return None
    o = mod
    parent = None
    for part in qualname.split("."):
        parent = o
        o = getattr(o, part)
    return o, parent


def make_instance(cls, plan_by_q, self_desc=None):
    """Instance from the observed constructor call, else the instance state observed in the method's own
    test call, else a constructor bound by parameter names."""
    init_q = cls.__qualname__ + ".__init__"
    _qt_app()
    tried = []
    for c in plan_by_q.get(init_q, []):
        try:
            args, kwargs, notes, derived = bind_from_contract(c, cls.__init__)
            return cls(*args, **kwargs), notes, derived, "constructor contract from %s" % c.get("via_test")
        except (Unbound, NotApplicable) as e:
            tried.append(str(e))
        except Exception as e:
            tried.append("observed constructor raised %s on this input" % type(e).__name__)
    if self_desc and self_desc.get("attrs") is not None and self_desc.get("file"):
        try:
            inst, how, derived = rebuild_object("self", self_desc, None)
            if isinstance(inst, cls):
                return inst, {"state": how}, derived, "instance state observed in the test call"
            tried.append("observed self is a %s, not %s" % (type(inst).__name__, cls.__name__))
        except (Unbound, NotApplicable) as e:
            tried.append(str(e))
    try:
        args, kwargs, notes, derived = bind_by_name(cls)
        return cls(*args, **kwargs), notes, derived, "constructor bound by parameter names"
    except Unbound as e:
        tried.append(str(e))
    raise Unbound("instance of %s could not be constructed: %s" % (cls.__qualname__, "; ".join(tried)[:300]))


def _guard_kind(e, at):
    """'domain' / 'consistency' / None for a ValueError raised by one of the package's own precondition guards."""
    if not isinstance(e, ValueError) or not at:
        return None
    fn = at.rsplit(" ", 1)[-1]
    if fn not in GUARD_FUNCS and not at.split(" ")[-1].startswith(("require", "_need", "_check")):
        return None
    msg = str(e).lower()
    if any(w in msg for w in CONSISTENCY_WORDS):
        return "consistency"
    if any(w in msg for w in DOMAIN_WORDS):
        return "domain"
    return "unclassified"


_NORM = {}


def normalized_ctx(rate, max_s=None, nch=None):
    """Replay context with the input resampled to `rate` (polyphase, scipy), optionally cut to max_s seconds and
    mapped to nch channels (replay5.adapt_channels: dual mono / ITU-R BS.775 fold-down). Returns (ctx, note)."""
    key = (rate, max_s, nch)
    if key in _NORM:
        return _NORM[key]
    st = v5_state()
    r5 = st.get("mod") or _load_replay5()      # no replay store (a run without one): replay5 from this folder
    from math import gcd
    from scipy.signal import resample_poly
    # (214) with a cut, only the input's first max_s seconds (plus one second, so the polyphase filter sees the same
    # samples around the cut point) are read and converted: on the 20-minute input a full-length float copy per
    # candidate filled the worker's memory cap. The kept samples are the same as cutting after the conversion.
    src = FR
    if max_s and NFR > int(max_s * SR) + SR:
        src = FR[:int(max_s * SR) + SR]
    x = np.asarray(src, dtype=np.float64)
    parts = []
    if nch and nch != x.shape[1]:
        x, how = r5.adapt_channels(x, int(nch))
        parts.append("channels %d -> %d (%s)" % (NCH, nch, how))
    if rate != SR:
        g = gcd(int(rate), int(SR))
        x = resample_poly(x, int(rate) // g, int(SR) // g, axis=0)
        parts.append("resampled %d -> %d Hz (polyphase)" % (SR, rate))
    if max_s and NFR > int(max_s * SR):
        x = x[:int(max_s * rate)]
        parts.append("cut to the first %g s" % max_s)
    elif max_s and NFR < int(max_s * SR) and len(x) < int(max_s * rate):
        # (215) the test's own audio is longer than the input and a guard sized to it (a sample map, an index range)
        # rejects the shorter input: digital silence appended up to the recorded length, declared
        pad = int(max_s * rate) - len(x)
        x = np.concatenate([x, np.zeros((pad, x.shape[1]))], axis=0)
        parts.append("zero-padded to %g s (the test's audio length; %d silent frames appended)" % (max_s, pad))
    pk = float(np.max(np.abs(x))) if x.size else 0.0
    if pk > 1.0:
        # (214, metric 10 cause c) a polyphase resample (or a fold-down) can overshoot full scale; the package guards
        # require |x| <= 1, so the whole adapted input is scaled (one gain, no clipping) to a 0.999 peak
        g = 0.999 / pk
        x = x * g
        parts.append("peak %.4f scaled to 0.999 (gain %.2f dB, no clipping)" % (pk, 20 * np.log10(g)))
    x = np.ascontiguousarray(x)
    p = os.path.join(tmp_dir(), "input_%d_%s.wav" % (rate, nch or "n"))
    import soundfile as sf
    sf.write(p, np.clip(x, -1, 1), int(rate), subtype="FLOAT")
    protect(p)
    m = x.mean(axis=1) if x.shape[1] > 1 else x[:, 0].copy()
    ctx = r5.Ctx(PKG, V5.get("blobs"), int(rate), lambda: x.copy(), lambda: m.copy(), lambda ext: p, tmp_dir,
                 _import_rel, len(x), x.shape[1], p, None)
    ctx.protect = protect
    note = "input %s because the function's own guard requires it" % ", ".join(parts or ["unchanged"])
    # (214) cached normalized inputs are bounded (~0.4 GB of samples): the oldest are dropped first, so cached copies
    # cannot push a later function over the worker's memory cap
    # (a full-length copy of the 20-minute input, ~0.9 GB, is not cached at all: it is freed once the function that
    # asked for it is done, so the next binding of the same function keeps the worker's memory)
    if x.nbytes > _NORM_CACHE_BYTES:
        return (ctx, note, x)
    while _NORM and sum(v[2].nbytes for v in _NORM.values()) + x.nbytes > _NORM_CACHE_BYTES:
        _NORM.pop(next(iter(_NORM)))
    _NORM[key] = (ctx, note, x)
    return _NORM[key]


_GC_FROZEN = []
_NORM_CACHE_BYTES = 4e8


_RATE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*khz", re.I)
# "48k mono/stereo", "44.1k PCM": a rate written with a bare k, only where an audio word follows (a count such as
# "8k frames" is not a rate)
_KRATE_RE = re.compile(r"\b(8|11\.025|16|22\.05|24|32|44\.1|48|88\.2|96)\s*k\b(?=\s*(?:mono|stereo|audio|sample.?rate|"
                       r"rate|wav|pcm|signal|source)\b|\s*[/,;)]|\s*$)", re.I)
_HZ_RE = re.compile(r"\b(8000|11025|16000|22050|24000|32000|44100|48000|88200|96000)\s*hz\b", re.I)
# "0.35 to 1 s", "10..30 s", and (214, metric 10 cause b) a lower bound with its own unit: "50 ms to 20 s"
_SPAN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:ms|s)?\s*(?:\.\.|\u2013|\u2014|-|to)\s*(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds)\b", re.I)
# a length bound that is not stated: also "frame budget", "regular file and budget", "mono extent" (214, cause b)
_LEN_RE = re.compile(r"\blength\b|duration|\bseconds?\b|too long|\bframes?\b|\bbudget\b|\bextent\b", re.I)
_CH_RE = re.compile(r"mono/stereo|stereo|two[- ]channel|2[- ]channel|1 or 2 channels|mono", re.I)


def _norm_hint(texts):
    """(rate, max_s, nch) asked for by a precondition message, when it differs from the input."""
    for t in texts:
        t = t or ""
        m = _RATE_RE.search(t)
        rate = int(round(float(m.group(1)) * 1000)) if m else None
        if rate is None:
            m2 = _HZ_RE.search(t)
            rate = int(m2.group(1)) if m2 else None
        if rate is None:
            m3 = _KRATE_RE.search(t)
            rate = int(round(float(m3.group(1)) * 1000)) if m3 else None
        if rate not in (8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000):
            rate = None
        ms = _SPAN_RE.search(t)
        max_s = float(ms.group(2)) if ms and NFR > float(ms.group(2)) * SR else None
        cm = _CH_RE.search(t)
        nch = None
        if cm and cm.group(0).lower() == "mono" and "stereo" not in t.lower() and NCH > 1:
            nch = 1      # (214, cause c) a mono-only guard: mono mixdown (mean of the channels), declared
        elif cm and NCH > 2:
            nch = 2
        elif cm and cm.group(0).lower() == "stereo" and NCH == 1 and "mono" not in t.lower():
            nch = 2
        if (rate and rate != SR) or nch or (ms and NFR > float(ms.group(2)) * SR):
            return (rate or SR), max_s, nch
    return None


_RATE_WORD = re.compile(r"sample.?rate|samplerate|\brate\b|khz|\bhz\b", re.I)
# a package WAV reader that rejects the input copy without naming what it needs (lab190.read_wav: 48 kHz, 1-2
# channels; backlog109: '48k mono/stereo and frame budget'; "48k source": backlog120's 'PCM16 48k source')
_FMT_REJECT = re.compile(r"unsupported format|frame budget", re.I)
_RATES = (8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000)
_SR_NAMES = ("SR", "RATE", "SAMPLE_RATE", "SAMPLERATE", "FS", "SR_HZ", "TARGET_SR")


def _sr_const(m):
    """A module's own sample-rate constant, or None."""
    for n in _SR_NAMES:
        v = getattr(m, n, None)
        if isinstance(v, int) and not isinstance(v, bool) and v in _RATES:
            return v
    return None


def _in_pkg(m):
    f = getattr(m, "__file__", None)
    return bool(f) and os.path.realpath(f).startswith(PKG + os.sep)


def _module_rate_hint(mod, texts):
    """A guard that asks for 'the specified sample rate' without a number: the module's own sample-rate constant
    (SR, RATE, SAMPLE_RATE, ...) is the rate it means. A package WAV reader that rejects the input copy as an
    'unsupported format': the module's rate, or (a module without one) the single rate the package modules it imports
    declare, and at most two channels (the readers take mono or stereo only)."""
    if mod is None:
        return None
    fmt = any(_FMT_REJECT.search(t or "") for t in texts)
    if not fmt and not any(_RATE_WORD.search(t or "") for t in texts):
        return None
    for n in _SR_NAMES:
        v = getattr(mod, n, None)
        if isinstance(v, int) and not isinstance(v, bool) and v in _RATES and v != SR:
            return v, None, (2 if NCH > 2 else None)
    if not fmt:
        return None
    r = _sr_const(mod)
    if r is None:
        seen = set()
        for o in list(vars(mod).values()):
            if inspect.ismodule(o) and _in_pkg(o):
                w = _sr_const(o)
                if w:
                    seen.add(w)
        r = seen.pop() if len(seen) == 1 else None
    r = r or SR
    if r != SR or NCH > 2:
        return r, None, (2 if NCH > 2 else None)
    return None


def _recorded_geometry(r, ctx_blob):
    """(rate, channels) of the audio in a recorded call: a sample-rate argument, the header of recorded WAV bytes, or
    the channel axis of a recorded audio array. None where the record does not say."""
    rate, nch, _ = _recorded_geometry3(r, ctx_blob)
    return rate, nch


def _recorded_geometry3(r, ctx_blob):
    """(rate, channels, seconds) of the audio in a recorded call (see _recorded_geometry); seconds from a recorded
    audio file / folder snapshot / WAV bytes header, or an audio array's length at the recorded rate."""
    rate = nch = secs = None
    alen = None
    for n, vr in (r.get("args") or {}).items():
        if not isinstance(vr, dict):
            continue
        if vr.get("k") == "path" and vr.get("kind") == "dir":
            for f in (vr.get("snap") or {}).get("files", []):
                a = f.get("audio") if isinstance(f, dict) else None
                if isinstance(a, dict) and a.get("sr") and a.get("frames"):
                    rate = rate or a["sr"]
                    nch = nch or a.get("channels")
                    secs = secs or a["frames"] / float(a["sr"])
                    break
        elif vr.get("k") == "path" and isinstance(vr.get("audio"), dict) and vr["audio"].get("sr") and vr["audio"].get("frames"):
            secs = secs or vr["audio"]["frames"] / float(vr["audio"]["sr"])
        elif vr.get("k") == "bytes" and vr.get("wav") and vr.get("sha"):
            try:
                import soundfile as sf
                info = sf.info(io.BytesIO(ctx_blob(vr["sha"])))
                secs = secs or info.frames / float(info.samplerate)
            except Exception:       # noqa: BLE001
                pass
        elif vr.get("k") == "arr" and (vr.get("audio_like") or vr.get("audio_named")):
            sh = vr.get("shape") or []
            if sh and alen is None:
                alen = max(sh) if len(sh) == 2 and min(sh) <= 16 else sh[0]
    rate2, nch2 = _recorded_geometry_base(r, ctx_blob)
    rate, nch = rate or rate2, nch or nch2
    if secs is None and alen and rate:
        secs = alen / float(rate)
    return rate, nch, secs


def _recorded_audio_len(r):
    """Frames of the first audio array argument of a recorded call (its shape), or None."""
    for n, vr in (r.get("args") or {}).items():
        if isinstance(vr, dict) and vr.get("k") == "arr" and (vr.get("audio_like") or vr.get("audio_named")):
            sh = vr.get("shape") or []
            if sh:
                return max(sh) if len(sh) == 2 and min(sh) <= 16 else sh[0]
    return None


def _recorded_geometry_base(r, ctx_blob):
    rate = nch = None
    for n, vr in (r.get("args") or {}).items():
        if not isinstance(vr, dict):
            continue
        k = vr.get("k")
        v = vr.get("v")
        if k == "lit" and isinstance(v, int) and not isinstance(v, bool) and v in (8000, 11025, 16000, 22050, 24000,
                32000, 44100, 48000, 88200, 96000) and n.lower() in ("sr", "fs", "rate", "sample_rate", "samplerate",
                                                                   "sampling_rate", "sr_hz", "fs_hz"):
            rate = rate or v
        elif k == "bytes" and vr.get("wav") and vr.get("sha"):
            try:
                import soundfile as sf
                info = sf.info(io.BytesIO(ctx_blob(vr["sha"])))
                rate, nch = rate or info.samplerate, nch or info.channels
            except Exception:       # noqa: BLE001
                pass
        elif k == "path" and isinstance(vr.get("audio"), dict):
            rate = rate or vr["audio"].get("sr")
            nch = nch or vr["audio"].get("channels")
        elif k == "arr" and (vr.get("audio_like") or vr.get("audio_named")):
            sh = vr.get("shape") or []
            if len(sh) == 2 and 1 <= min(sh) <= 16:
                nch = nch or min(sh)
    return rate, nch


@contextlib.contextmanager
def _normalized_globals(rate, max_s, nch):
    """The by-name / test-contract bindings read the input from module globals: they see the normalized input here."""
    global FR, SR, NFR, NCH, INP
    ctx, note, x = normalized_ctx(rate, max_s, nch)
    saved = (FR, SR, NFR, NCH, INP)
    FR, SR = x, int(rate)
    NFR, NCH = x.shape
    INP = dict(INP, wav=ctx.wav_path, original=None)
    try:
        yield note
    finally:
        FR, SR, NFR, NCH, INP = saved


PF_UIDS = []     # producers whose replay failed in the current evaluate_v5 (their recorded geometry is a hint)


_PEAK = {}


def _input_peak():
    """Peak of the input as given (computed once, block-wise: the 20 min input is a memory map)."""
    if "p" not in _PEAK:
        pk = 0.0
        for i in range(0, len(FR), 1 << 20):
            pk = max(pk, float(np.max(np.abs(FR[i:i + (1 << 20)]))))
        _PEAK["p"] = pk
    return _PEAK["p"]


def guard_locals(e):
    """(214, cause c) The length bounds the raising guard was called with: integer 'minimum' / 'maximum' locals of the
    frame that raised (extended_music.audio(x, 4096, SR*8), review_diagnostics.mono(x, 4096, SR*10), ...), with the
    guard module's own sample-rate constant. None when the frame has no such locals."""
    tb = e.__traceback__
    last = None
    while tb is not None:
        last = tb
        tb = tb.tb_next
    if last is None:
        return None
    fr = last.tb_frame
    loc = fr.f_locals
    out = {k: loc[k] for k in ("minimum", "maximum") if type(loc.get(k)) is int}
    if "maximum" not in out:
        return None
    g = fr.f_globals
    for n in _SR_NAMES:
        if type(g.get(n)) is int and g[n] in _RATES:
            out["rate"] = g[n]
            break
    return out


def guard_bounds(at):
    """(214, cause c) What the raising guard line itself checks, read from the package source at `at` ("rel:line fn"):
    'len' (a length bound), 'amp' (|x| <= 1), 'mono' (1-D only). Evidence for a declared normalization when the
    guard message does not name the bound."""
    out = set()
    if not at or ":" not in at:
        return out
    rel, rest = at.split(":", 1)
    try:
        ln = int(rest.split(" ", 1)[0])
    except ValueError:
        return out
    import linecache
    src = linecache.getline(os.path.join(PKG, rel), ln) if not os.path.isabs(rel) else ""
    if not src or "raise" not in src:
        return out
    if re.search(r"\blen\(", src):
        out.add("len")
    if re.search(r"max\(\s*(?:np\.)?abs\(|abs\([^)]*\)\s*\)?\s*>\s*1\b", src):
        out.add("amp")
    if re.search(r"ndim\s*!=\s*1\b", src):
        out.add("mono")
    return out


def _length_hint(hint, texts, uids, force=False):
    """A guard that bounds the length without saying the bound: the recorded call's own audio duration (the test's
    audio, which passed the guard) is the cut, declared like any other normalization. force: the raising guard line
    itself checks len() (guard_bounds), even though its message names no length."""
    if (not force and not _LEN_RE.search(" ".join(t or "" for t in texts))) or (hint and hint[1]):
        return hint
    st = v5_state()
    for u in uids:
        r = st["recs"].get(u, {})
        rr, rc, rs = _recorded_geometry3(r, st["ctx"].blob)
        if rs is None and not rr:
            # (214, cause b) an audio array recorded without a rate argument (the guard's default rate, e.g.
            # dsp190._audio(x, sr=SR)): its length at the rate the guard asks for (the hint's) gives the duration
            alen = _recorded_audio_len(r)
            rate = hint[0] if hint else None
            if alen and rate:
                rs = alen / float(rate)
        if rs and NFR > rs * SR * 1.0001 and rs >= 0.05:
            rs = round(rs, 3)
            if hint:
                return hint[0], rs, hint[2]
            return SR, rs, (rc if rc and rc < NCH else None)
    return hint


def evaluate_v5(item, mod):
    """(215) evaluate_v5_once; when that fails and a replayed folder held audio files of different lengths, once more
    with the folder's shorter audio files replaced by input excerpts of their recorded length (declared)."""
    st0 = v5_state() if (item.get("v5_targets") and V5.get("bundle")) else None
    if st0 is None:
        return evaluate_v5_once(item, mod)
    R5 = st0["mod"]
    R5.DIR_MULTI[0] = False
    del PF_ALL[:]
    t_start = time.time()
    rec, att = evaluate_v5_once(item, mod)
    if os.environ.get("PM215_DEBUG"):
        sys.__stderr__.write("DBG v5 %s %s multi=%s att=%s\n" % (item["technology_id"], (rec or {}).get("status"),
                                                               R5.DIR_MULTI[0], att[-3:]))
    if (rec is None or rec.get("status") not in ("EXECUTED", "ANALYSIS_ONLY")) and R5.DIR_MULTI[0]:
        R5.DIR_EXC[0] = True
        try:
            rec2, att2 = evaluate_v5_once(item, mod)
        finally:
            R5.DIR_EXC[0] = False
        if os.environ.get("PM215_DEBUG"):
            sys.__stderr__.write("DBG exc %s %s %s %s\n" % (item["technology_id"], (rec2 or {}).get("status"), att2[-3:],
                                                       ((rec2 or {}).get("reason") or "")[:300]))
        if rec2 is not None and rec2.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
            rec2.setdefault("adaptation", []).append("folder audio: shorter files replaced by input excerpts of their "
                                                     "recorded length")
            return rec2, att + ["with folder excerpts: " + "; ".join(att2)[:1500]]
        att = att + ["with folder excerpts: " + "; ".join(att2)[:1500]]
    if (rec is None or rec.get("status") not in ("EXECUTED", "ANALYSIS_ONLY")) and PF_ALL:
        # (215) producers in the chain rejected the input: their recorded results are used as is (audio replaced by the
        # input), as when the chain has no known producer; up to eight rounds as further producers reject it
        R5.CUT.clear()
        try:
            for _ in range(8):
                new = [u for u in dict.fromkeys(PF_ALL) if u not in R5.CUT]
                if not new or time.time() - t_start > 30:
                    break
                R5.CUT.update(new)
                if os.environ.get("PM215_DEBUG"):
                    sys.__stderr__.write("DBG cut %s %s\n" % (item["technology_id"], sorted(R5.CUT)))
                del PF_ALL[:]
                rec4, att4 = evaluate_v5_once(item, mod)
                if rec4 is not None and rec4.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
                    qn = sorted({st0["recs"].get(u, {}).get("qualname", u) for u in R5.CUT})
                    rec4.setdefault("adaptation", []).append(
                        "producer(s) %s rejected the input when recomputed; their recorded results were used with the "
                        "audio in them replaced by the input" % ", ".join(qn[:6]))
                    rec4["producers_cut"] = qn
                    # the cut producers' recorded results are the test's values: the call counts as run on the input
                    # only when some argument still came from the input (a note other than the cut notes says so)
                    b = rec4.get("binding") or {}
                    real = [k for k, v in b.items() if not str(k).endswith("#cut") and k != "input_normalization"
                            and re.search(r"\binput\b", str(v)) and "no input involved" not in str(v)]
                    if not real:
                        rec4["input_level"] = "none"
                        rec4["reason"] = (rec4.get("reason") or "") + "; no input-derived value reached the call after " \
                            "the rejecting producers' recorded results were used (counted as input-independent)"
                    return rec4, att + ["with rejecting producers' recorded results: " + "; ".join(att4)[:400]]
                att = att + ["with rejecting producers' recorded results: " + "; ".join(att4)[:400]]
        finally:
            R5.CUT.clear()
            del PF_ALL[:]
    texts = " ".join(att) + " " + ((rec or {}).get("reason") or "") + " " + ((rec or {}).get("error") or "")
    if (rec is None or rec.get("status") not in ("EXECUTED", "ANALYSIS_ONLY")) and _WINDOW_RE.search(texts):
        when = _trace_time(item.get("v5_targets") or [])
        if os.environ.get("PM215_DEBUG"):
            sys.__stderr__.write("DBG clock %s when=%s\n" % (item["technology_id"], when))
        if when is not None:
            with _clock_at(when):
                rec3, att3 = evaluate_v5_once(item, mod)
            note = ("clock set to the traced test's own run time (%s UTC) so the test's time-limited synthetic fixtures "
                    "(e.g. a trust window of about an hour around the test) apply as they did when it ran; no approval "
                    "effect" % time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(when)))
            if rec3 is not None and rec3.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
                rec3.setdefault("adaptation", []).append(note)
                rec3["clock_at_trace_time"] = when
                return rec3, att + ["with " + note]
            if os.environ.get("PM215_DEBUG"):
                sys.__stderr__.write("DBG clock3 %s %s %s %s\n" % (item["technology_id"], (rec3 or {}).get("status"), att3[-2:],
                                                              ((rec3 or {}).get("reason") or "")[:300]))
            att = att + ["with the clock at the trace time: " + "; ".join(att3)[:600]]
    texts = " ".join(att) + " " + ((rec or {}).get("reason") or "") + " " + ((rec or {}).get("error") or "")
    if (rec is None or rec.get("status") not in ("EXECUTED", "ANALYSIS_ONLY")) and _SIG_RE.search(texts) and \
            os.environ.get("PM215_RESIGN", "1") == "1":
        # (215) the test's synthetic signed fixtures signed again with fresh test keys (user: "시험용 키 허용")
        when = _trace_time(item.get("v5_targets") or [])
        R5.RESIGN[0] = True
        del R5.RESIGN_LOG[:]
        try:
            with (_clock_at(when) if when is not None else contextlib.nullcontext()):
                rec6, att6 = evaluate_v5_once(item, mod)
        finally:
            R5.RESIGN[0] = False
        if os.environ.get("PM215_DEBUG"):
            sys.__stderr__.write("DBG resign %s %s %s %s\n" % (item["technology_id"], (rec6 or {}).get("status"),
                                                              att6[-2:], ((rec6 or {}).get("reason") or "")[:300]))
        note = ("the test's synthetic signed fixtures (trust policy, baseline, approval) signed again with fresh "
                "synthetic test keys after the input replaced the test's audio (%s); test keys allowed by the user for "
                "synthetic runs; no approval effect" % ", ".join(dict.fromkeys(R5.RESIGN_LOG)) +
                ("; clock at the traced test's run time" if when is not None else ""))
        if rec6 is not None and rec6.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
            rec6.setdefault("adaptation", []).append(note)
            rec6["test_key_resigned"] = True
            if when is not None:
                rec6["clock_at_trace_time"] = when
            return rec6, att + ["with " + note]
        att = att + ["with test-key re-signing: " + "; ".join(att6)[:600]]
    return rec, att


_SIG_RE = re.compile(r"signature payload differs|InvalidSignature|trust policy pin mismatch|approval not bound|not granted by", re.I)


PF_ALL = []     # (215) producers that failed on the input in this evaluation (any attempt)
_WINDOW_RE = re.compile(r"expired|not active|not yet valid|validity window|lifetime", re.I)
_TT = {}


def _trace_time(uids):
    """Midpoint of the traced process's run (store's trace_times.json) for the first target that has one."""
    if "d" not in _TT:
        try:
            _TT["d"] = json.load(_real_open(os.path.join(os.path.dirname(V5["blobs"]), "trace_times.json")))
        except (OSError, ValueError, KeyError, TypeError):
            _TT["d"] = {}
    for u in uids:
        k = ".".join(str(u).split(".")[:2])
        if k in _TT["d"]:
            a, b = _TT["d"][k]
            return (a + b) / 2.0
    return None


@contextlib.contextmanager
def _clock_at(when):
    """datetime.datetime.now/utcnow/today shifted so that 'now' is `when` (a past wall time); every loaded module that
    bound the datetime class by name sees the shifted class for the duration. time.time is not changed."""
    import datetime as _dtm
    real = _dtm.datetime
    delta = _dtm.timedelta(seconds=time.time() - when)

    class _Shifted(real):
        @classmethod
        def now(cls, tz=None):
            return real.now(tz) - delta

        @classmethod
        def utcnow(cls):
            return real.utcnow() - delta

        @classmethod
        def today(cls):
            return real.today() - delta
    patched = []
    for m in list(sys.modules.values()):
        d = getattr(m, "__dict__", None)
        if not isinstance(d, dict):
            continue
        for k, v in list(d.items()):
            if v is real:
                try:
                    d[k] = _Shifted
                    patched.append((d, k))
                except Exception:
                    pass
    try:
        yield
    finally:
        for d, k in patched:
            d[k] = real



def _pad_hint(hint, uids):
    """(215) (rate, seconds, nch) with seconds = the longest audio among the recorded calls when that is longer than
    the input (normalized_ctx then appends silence)."""
    st = v5_state()
    best = 0.0
    for u in uids:
        r = st["recs"].get(u, {})
        rr, rc, rs = _recorded_geometry3(r, st["ctx"].blob)
        if rs is None:
            alen = _recorded_audio_len(r)
            rate = (hint[0] if hint else None) or rr
            if alen and rate:
                rs = alen / float(rate)
        if rs and rs > best:
            best = rs
    if best and NFR < best * SR * 0.9999 and best <= 600:
        return ((hint[0] if hint else SR), round(best, 4), (hint[2] if hint else None))
    return None


def evaluate_v5_once(item, mod):
    """Replay the traced calls of this function on the input (tracer v5). None = no v5 record applies."""
    targets = item.get("v5_targets") or []
    if not targets or not V5.get("bundle"):
        return None, []
    st = v5_state()
    del PF_UIDS[:]
    rec, attempts = _evaluate_v5(item, st["ctx"], None)
    if rec is not None and rec.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
        return rec, attempts
    texts = list(attempts) + ([rec.get("error", "")] if rec else [])
    cands = []
    hint = _norm_hint(texts) or _module_rate_hint(mod, texts)
    guarded = [rec["trace_call"]] if rec is not None and rec.get("status") in ("FAILED", "NOT_APPLICABLE") and \
        rec.get("trace_call") and rec.get("error") else []
    if not hint and (guarded or PF_UIDS):
        # the function's guard (or the guard of a producer in its chain) rejected the input without saying what it
        # needs: the recorded call's own audio geometry (sample rate, channel count) is the declared adaptation target
        for u in list(dict.fromkeys(guarded + PF_UIDS)):
            rr, rc, _ = _recorded_geometry3(st["recs"].get(u, {}), st["ctx"].blob)
            if (rr and rr != SR) or (rc and rc < NCH):
                hint = (rr or SR, None, rc if rc and rc < NCH else None)
                break
    gb = guard_bounds(rec.get("at")) if rec is not None and rec.get("status") in ("FAILED", "NOT_APPLICABLE") else set()
    if not hint and "mono" in gb and NCH > 1:
        hint = (SR, None, 1)
    elif hint and "mono" in gb and NCH > 1 and hint[2] != 1:
        hint = (hint[0], hint[1], 1)
    if not hint and "amp" in gb and _input_peak() > 1.0:
        hint = (SR, None, None)     # the input itself is over full scale: normalized_ctx scales it (declared)
    if hint:
        cands.append(hint)
    # a length bound the guard does not state: cut to the recorded call's own audio duration, tried only after the
    # attempt without a cut (the whole input is used whenever the guard accepts it)
    uids_all = list(dict.fromkeys(guarded + PF_UIDS + list(targets)))
    hl = _length_hint(hint, texts, uids_all)
    if hl and hl not in cands:
        cands.append(hl)
    if "len" in gb:
        hf = _length_hint(hint, texts, uids_all, force=True)
        gbd = (rec or {}).get("guard_bound") or {}
        if gbd.get("maximum") and not (hf and hf[1]):
            # the bound the guard was called with (its 'maximum' local, in samples at the guard module's rate): the
            # input is cut to it (one sample short), declared like any other normalization
            gr = gbd.get("rate") or (hint[0] if hint else SR)
            ms = round((gbd["maximum"] - 1) / float(gr), 3)
            if NFR > ms * SR * 1.0001 and ms >= 0.05:
                hf = ((hint[0] if hint else SR), ms, (hint[2] if hint else None))
        if hf and hf not in cands:
            cands.append(hf)
    if not any(c[2] for c in cands):
        # (214, cause c) no candidate maps the channels: the recorded call's own channel count (1 or 2), when it differs
        # from the input's, is one more declared target (a chain traced on stereo can fail on mono input without a
        # guard message, e.g. a producer result that lacks the second channel)
        for u in uids_all:
            rr, rc, _ = _recorded_geometry3(st["recs"].get(u, {}), st["ctx"].blob)
            if rc in (1, 2) and rc != NCH:
                b0 = cands[-1] if cands else (SR, None, None)
                g = ((rr if rr in _RATES else b0[0]), b0[1], rc)
                if g not in cands:
                    cands.append(g)
                break
    last = None
    k = 0
    while k < min(len(cands), 5):
        hint = cands[k]
        k += 1
        ctx, note, _ = normalized_ctx(*hint)
        rec2, att2 = _evaluate_v5(item, ctx, note)
        if rec2 is not None and rec2.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
            rec2.setdefault("adaptation", []).insert(0, note)
            return rec2, attempts + att2
        if not hint[1]:
            # (215) the rate/channel normalization got past the first guard and a later one bounds the length (e.g. a
            # file-size budget sized for the test's audio): the recorded call's own duration is the next declared cut
            t2 = list(att2) + ([(rec2 or {}).get("error", "")] if rec2 else [])
            guard2 = any("failed on this input (ValueError" in x or "failed on this input (AssertionError" in x
                         for x in att2) or ((rec2 or {}).get("status") in ("FAILED", "NOT_APPLICABLE"))
            # (215) a guard after the rate/channel step that states no length (e.g. a sample map or index range that
            # the test sized to its own audio): the recorded duration is tried as one more declared cut
            h2 = _length_hint(hint, t2, list(dict.fromkeys(PF_UIDS + uids_all)), force=guard2)
            if h2 and h2[1] and h2 not in cands:
                cands.insert(k, h2)
            elif guard2 and not re.search(r"budget|too long|too large|size", " ".join(t2), re.I):
                h3 = _pad_hint(hint, list(dict.fromkeys(PF_UIDS + uids_all)))
                if h3 and h3 not in cands:
                    cands.insert(k, h3)
        attempts = attempts + ["after normalization (%s): %s" % (note, "; ".join(att2)[:600] or (rec2 or {}).get("reason", "")[:200])]
        last = (note, rec2, att2)
    if rec is not None and last is not None:
        # the declared normalization was tried and did not get the function through: what stopped it then is kept
        # with the record (the status stays the one of the attempt on the input as given)
        note, rec2, att2 = last
        rec["normalization_attempt"] = {"note": note, "status": (rec2 or {}).get("status"),
                                        "reason": (((rec2 or {}).get("reason") or "") or "; ".join(att2))[:240]}
    return rec, attempts


def _evaluate_v5(item, ctx, norm_note):
    st = v5_state()
    targets = item.get("v5_targets") or []
    recs, R5 = st["recs"], st["mod"]
    tid = item["technology_id"]
    base = {"technology_id": tid, "how": "none"}
    attempts, failures, const_only = [], [], []
    for uid in targets:
        if uid not in recs:
            attempts.append("trace record %s is missing from the bundle" % uid)
            continue
        rp = R5.Replay(recs, ctx, st["shas"])
        try:
            lvl = rp.plan_call(uid)
        except Exception as e:
            attempts.append("plan of %s raised %s" % (uid, type(e).__name__))
            continue
        if not lvl:
            const_only.append(uid)
            continue
        holder = {}

        def chain(rp=rp, uid=uid, holder=holder):
            fn, a, kw = rp.target_callable(uid)
            holder["bound"] = True
            res = R5.call_in_sandbox(fn, a, kw, rp.sandbox())
            if inspect.isgenerator(res):
                import itertools
                res = list(itertools.islice(res, 100000))
            return res
        GUESS.clear(); DIRSUB.clear(); OPENED.clear(); OPENED_NAMES.clear()
        try:
            res, exit_code, dt = call(chain, [], {})
        except R5.NotApplicable as e:
            return dict(base, status="NOT_APPLICABLE", reason=str(e), contract_source="v5-replay", trace_call=uid), attempts
        except R5.Unbound as e:
            attempts.append("replay of %s: %s" % (uid, str(e)[:240]))
            continue
        except R5.ProducerFailed as e:
            attempts.append("replay of %s: producer %s failed on this input (%s)" % (uid, e.qualname, e.err[:160]))
            if re.match(r"(ValueError|AssertionError)\b", e.err or ""):
                PF_UIDS.append(e.uid)     # a guard in a producer: its recorded audio geometry can be the target
            PF_ALL.append(e.uid)
            continue
        except BaseException as e:
            stt, why = classify_error(e)
            if stt == "BLOCKED" and "time budget" in why:
                attempts.append("replay of %s: %s" % (uid, why))
                continue
            if stt:
                return dict(base, status=stt, reason=why, contract_source="v5-replay", trace_call=uid), attempts
            if not holder.get("bound"):
                attempts.append("replay of %s: binding raised %s: %s" % (uid, type(e).__name__, str(e)[:160]))
                continue
            failures.append({"uid": uid, "error": "%s: %s" % (type(e).__name__, str(e)[:240]), "at": last_frame(e),
                             "guard": _guard_kind(e, last_frame(e)), "binding": dict(rp.notes), "chain": len(rp.ran),
                             "bound": guard_locals(e)})
            continue
        entered = sorted(ENTERED)
        notes = dict(rp.notes)
        if norm_note:
            notes["input_normalization"] = norm_note
        rec = dict(base, how="direct", contract_source="v5-replay", trace_call=uid, via_test=recs[uid].get("via_test"),
                   binding=notes, producers_run=len(rp.ran), seconds=round(dt, 4), result=describe(res),
                   nonfinite_values=nonfinite_scalars(res), input_level=lvl)
        if rp.adapted:
            rec["adaptation"] = list(dict.fromkeys(rp.adapted))
        if rp.rebuilt:
            rec["native_rebuilt"] = list(dict.fromkeys(rp.rebuilt))
        if rp.bare_files:
            used = any(os.path.realpath(f) in OPENED or os.path.basename(f) in OPENED_NAMES for f in rp.bare_files)
            if used:
                notes["guessed_input_files"] = "the call opened the input copy written under the recorded file name " \
                                               "for reading"
            else:
                # the input copy was never read: the call's result does not depend on it
                rec["input_level"] = rp.plan_without_bare(uid) or "none"
                notes["guessed_input_files"] = "the input copy written under the recorded file name was never opened " \
                                               "for reading by the call (not counted as input-derived)"
            rec["binding"] = notes
        if exit_code not in (None, 0):
            failures.append({"uid": uid, "error": "SystemExit(%s)" % exit_code, "at": None, "guard": None, "binding": notes})
            continue
        sig = signal_array(res)
        if sig is not None and not np.isfinite(sig).all():
            failures.append({"uid": uid, "error": "signal output with %d non-finite samples" % int(np.size(sig) - np.isfinite(sig).sum()),
                             "at": None, "guard": None, "binding": notes})
            continue
        what = "replayed the traced call (%s, %d producer call(s) recomputed) on this input" % (recs[uid].get("via_test", "?").split("/")[-1], len(rp.ran))
        if sig is not None:
            p = os.path.join(OUT_DIR, tid + ".npy")
            if sig.nbytes <= 200e6:
                np.save(p, sig.astype(np.float32))
                rec["output_file"] = p
            rec.update(status="EXECUTED", reason="%s; returned a signal %s" % (what, list(sig.shape)))
        else:
            rec.update(status="ANALYSIS_ONLY", reason="%s; returned %s" % (what, rec["result"]["t"]))
        emit({"kind": "transitive", "via": tid, "entered": entered})
        return rec, attempts
    if failures:
        f = failures[0]
        dom = [x for x in failures if x["guard"] == "domain"]
        if dom and len(dom) == len(failures):
            return dict(base, status="NOT_APPLICABLE", how="direct", contract_source="v5-replay", trace_call=dom[0]["uid"],
                        error=dom[0]["error"], at=dom[0]["at"], guard_bound=dom[0].get("bound"), binding=dom[0]["binding"],
                        reason="outside the function's domain: its own precondition guard rejected this input (%s)" % dom[0]["error"][:200]), attempts
        con = [x for x in failures if x["guard"] == "consistency"]
        if con and len(con) == len(failures):
            return dict(base, status="UNSUPPORTED", how="direct", contract_source="v5-replay", trace_call=con[0]["uid"],
                        error=con[0]["error"], at=con[0]["at"],
                        reason="the traced call carries test-specific consistency values that the test computed itself (not by a "
                               "package call), so they cannot be recomputed for this input; the guard rejected the mix (%s)" % con[0]["error"][:160]), attempts
        return dict(base, status="FAILED", how="direct", contract_source="v5-replay", trace_call=f["uid"], error=f["error"],
                    at=f["at"], guard_bound=f.get("bound"), binding=f["binding"],
                    reason="replayed on this input with the whole provenance chain and raised %s" % f["error"][:200]), attempts
    if const_only and not attempts:
        # every traced call is constants-only (no input-derived value can reach it): run it inside this input's run with
        # the test's recorded constants (214 phase 3: input-independent execution, counted separately from execution on
        # the input). A failure of this constant run leaves the function NOT_APPLICABLE with the error as evidence.
        why = ("none of its %d traced call(s) receives audio, an audio file, audio bytes, a sample rate or a value "
               "computed from them" % len(const_only))
        ev = {}
        for uid in const_only[:3]:
            rp = R5.Replay(recs, ctx, st["shas"])
            ENTERED.clear()
            try:
                def chain(rp=rp, uid=uid):
                    fn, a, kw = rp.target_callable(uid)
                    return R5.call_in_sandbox(fn, a, kw, rp.sandbox())
                res, exit_code, dt = call(chain, [], {})
            except BaseException as e:
                stt, w2 = classify_error(e)
                ev.setdefault("constants_run", "raised %s: %s" % (type(e).__name__, str(e)[:120]))
                continue
            if exit_code not in (None, 0):
                ev.setdefault("constants_run", "exited with code %s" % exit_code)
                continue
            entered = sorted(ENTERED)
            d = describe(res)
            same = d.get("t") == (recs[uid].get("ret") or {}).get("t")
            emit({"kind": "transitive_none", "via": tid, "entered": entered})
            return dict(base, status="EXECUTED", how="constant_replay", input_level="none", contract_source="v5-replay",
                        trace_call=uid, via_test=recs[uid].get("via_test"), binding=dict(rp.notes), seconds=round(dt, 4),
                        result=d, nonfinite_values=nonfinite_scalars(res),
                        reason="input-independent execution: ran in this input's run with the test's recorded constant "
                               "arguments and returned %s%s; %s, so the result does not depend on the input"
                               % (d.get("t"), " (same type as in the test)" if same else "", why)), attempts
        return dict(base, status="NOT_APPLICABLE", contract_source="v5-replay", trace_call=const_only[0], evidence=ev,
                    reason="takes no audio-derived input: %s; the constant replay in this run %s"
                           % (why, ev.get("constants_run", "did not complete"))), attempts
    return None, attempts


def evaluate(item, mod, plan_by_q):
    _guard_soundfile()
    ADAPT.clear()
    RETRY_HINT[0] = None
    rec = _evaluate(item, mod, plan_by_q)
    if rec.get("status") not in ("EXECUTED", "ANALYSIS_ONLY", "BLOCKED") and rec.get("contract_source") != "v5-replay":
        texts = [rec.get("error", ""), rec.get("reason", "")]
        hint = _norm_hint(texts) or _module_rate_hint(mod, texts) or RETRY_HINT[0]
        tried = []
        while hint and len(tried) < 2 and tuple(hint) not in tried:
            # declared adaptation for the test-contract / by-name bindings too: the input in the rate / channel layout the
            # function's own guard asks for (a second pass when the retried forms meet a further requirement there)
            tried.append(tuple(hint))
            RETRY_HINT[0] = None
            with _normalized_globals(*hint) as note:
                ADAPT.clear()
                rec2 = evaluate_v4(item, mod, plan_by_q)
            if rec2.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
                rec2["adaptation"] = [note] + list(dict.fromkeys(ADAPT))
                rec2["first_attempt"] = {k: rec.get(k) for k in ("status", "reason")}
                return rec2
            rec["normalization_attempt"] = {"note": note, "status": rec2.get("status"),
                                            "reason": (rec2.get("reason") or "")[:240]}
            nh = RETRY_HINT[0]
            hint = (nh[0] or hint[0], nh[1] or hint[1], nh[2] or hint[2]) if nh else None
    if ADAPT and rec.get("status") in ("EXECUTED", "ANALYSIS_ONLY") and not rec.get("adaptation") and \
            rec.get("contract_source") != "v5-replay":
        rec["adaptation"] = list(dict.fromkeys(ADAPT))
    return rec


def _evaluate(item, mod, plan_by_q):
    tid, qn = item["technology_id"], item["qualname"]
    base = {"technology_id": tid, "how": "none"}
    try:
        r5, v5_attempts = evaluate_v5(item, mod)
    except BaseException as e:
        stt, why = classify_error(e)
        if stt:
            return dict(base, status=stt, reason=why, contract_source="v5-replay")
        r5, v5_attempts = None, ["v5 replay error %s: %s" % (type(e).__name__, str(e)[:160])]
    if r5 is None or r5.get("status") not in ("EXECUTED", "ANALYSIS_ONLY"):
        import gc
        # (214) normalized copies made by the replay attempts are freed before the next binding.
        # The first collection also freezes what survives (the loaded store and module state), so
        # later collections scan only what the next attempts allocate (a full scan of a
        # multi-GB heap after every function would eat the module's time budget).
        _t0 = time.time()
        gc.collect()
        if not _GC_FROZEN:
            gc.freeze()
            _GC_FROZEN.append(1)
        sys.stderr.write("gc %.2f s\n" % (time.time() - _t0))
    if r5 is not None and v5_attempts:
        r5["other_attempts"] = v5_attempts[:6]
    if r5 is not None and r5.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
        return r5
    rec = evaluate_v4(item, mod, plan_by_q)
    if rec.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
        if r5 is not None:
            rec["v5_result"] = {k: r5.get(k) for k in ("status", "reason", "trace_call")}
        return rec
    if r5 is not None:
        # replay evidence (a real attempt on this input, or proof of no audio input) is kept over the 213 binding
        r5["binding_213"] = {k: rec.get(k) for k in ("status", "reason")}
        return r5
    if v5_attempts:
        rec["reason"] = ("; ".join(dict.fromkeys(v5_attempts))[:400] + " | 213 binding: " + rec.get("reason", ""))[:900]
        rec["v5_attempts"] = v5_attempts[:6]
    return rec


# ------------------------------------------------------------------------------------------------ 214 phase 4: M9
# A by-name binding that the function itself rejected is retried with other standard forms of the same input values,
# one form at a time. The first form the function accepts is kept and declared as an adaptation (counted on its own,
# like resampling). Forms: the input samples as a JSON number list (mono mixdown), as a (frames, channels) or
# (frames, 1) array, or as (real, 0) complex pairs for a transform that takes complex samples, each cut to the longest
# power-of-two prefix that the function's own guard accepts (never below RETRY_MIN samples); an input path as a
# pathlib.Path; an input path as the {path, sha256} source reference that the package's pinned readers take
# (backlog108.receipt: the input copied into the sandbox root, outputs placed inside that root), written as 16-bit
# PCM when the guard asks for PCM16; a path the function must create as a new sandbox file. A module that declares
# its own sample rate gets the array and source forms only at that rate: evaluate() repeats the evaluation with the
# input resampled to it (declared as before).
RETRY_MAX = 60              # calls per rejected binding
RETRY_SECONDS = 150.0       # wall time per rejected binding; each call keeps the per-call time limit
RETRY_MIN = 128             # shortest prefix tried (samples / frames)
RETRY_LIST = 1 << 16        # a list form starts at this many samples: JSON vectors carry small budgets
RETRY_HINT = [None]         # (rate, max_s, nch) that evaluate() repeats the evaluation under
_STR_ATTR = re.compile(r"'str' object has no attribute '(\w+)'")
_MAPPING = re.compile(r"([\w.]+)\(\) argument after \*\* must be a mapping")
# the guard asks for 16-bit PCM, or the stdlib wave reader refuses the float copy ("unknown format: 3")
_PCM16 = re.compile(r"pcm ?_?16|16-bit|16 bit|unknown format: 3", re.I)
_COMPLEX = re.compile(r"complex|\bpairs?\b|\bdft\b|\bfft\b|_fft\b|_dft\b|\bfft_|\bdft_", re.I)
_DERIVED_NOTES = ("input signal", "input sample rate", "input audio file", "bytes of the input WAV file")


class _RetryBudget(Exception):
    pass


class _RetryGate(Exception):
    """A rejection names a rate / channel layout / span other than the input's: the forms are tried on the input
    normalized to it (evaluate() repeats the evaluation under that hint)."""


def _frames_prefix(n):
    return np.array(FR[:n], dtype=np.float64)


def _mono_prefix(n):
    a = np.asarray(FR[:n], dtype=np.float64)
    return a.mean(axis=1) if NCH > 1 else a[:, 0].copy()


def _pow2_below(n):
    """The largest power of two strictly below n (0 for n <= 1)."""
    return 1 << ((int(n) - 1).bit_length() - 1) if n > 1 else 0


def _is_guard(e):
    return _guard_kind(e, last_frame(e)) is not None


def _pairs_form(start):
    mix = " (mono mixdown)" if NCH > 1 else ""
    return ("input samples%s given as (real, 0) complex pairs" % mix,
            lambda n: [[v, 0.0] for v in _mono_prefix(n).tolist()], start)


def _array_forms(complex_mode):
    """[(label, make(n) -> value, first n)] tried for the audio-bound arguments, in order."""
    if complex_mode:
        return [_pairs_form(min(NFR, RETRY_LIST))]
    mix = " (mono mixdown)" if NCH > 1 else ""
    forms = [("input samples%s given as a JSON number list" % mix, lambda n: _mono_prefix(n).tolist(),
              min(NFR, RETRY_LIST)),
             ("input given as a (frames, %d) array" % NCH, _frames_prefix, NFR)]
    if NCH > 1:
        forms.append(("mono mixdown given as a (frames, 1) array", lambda n: _mono_prefix(n)[:, None], NFR))
    return forms


def _lookup_callee(name, mod):
    parts = name.split(".")
    o = sys.modules.get(parts[0]) or getattr(mod, parts[0], None)
    for a in parts[1:]:
        o = getattr(o, a, None)
    return o if callable(o) else None


def _retry_done(out, kw, notes2, labels, info):
    st, v = out
    info["accepted"] = "; ".join(labels)
    if st == "stop":
        return ("err", v, info)
    res, code, dt = v
    ADAPT.extend(labels)
    return ("ok", res, code, dt, kw, notes2, info)


def _source_forms(attempt, kwargs, notes, fk, dk, out_k, info):
    """The {path, sha256} source reference of an input copy inside the sandbox root (see the M9 note above)."""
    import hashlib
    import soundfile as sf
    root = kwargs[dk]
    pcm16 = False
    n = NFR
    while True:
        name = "input.wav" if (n == NFR and not pcm16) else "input_%d%s.wav" % (n, "_pcm16" if pcm16 else "")
        p = os.path.join(root, name)
        if not os.path.exists(p):
            if n == NFR and not pcm16:
                _real_copyfile(INP["wav"], p)
            else:
                sf.write(p, np.clip(np.asarray(FR[:n], dtype=np.float64), -1, 1), int(SR),
                         subtype="PCM_16" if pcm16 else "FLOAT")
            protect(p)
        with _real_open(p, "rb") as fh:
            sha = hashlib.sha256(fh.read()).hexdigest()
        kw = dict(kwargs)
        kw[fk] = {"path": name, "sha256": sha}
        for k in out_k:
            kw[k] = os.path.join(root, os.path.basename(kwargs[k]) or "out")
        lab = ["source %s given as the {path, sha256} reference that the package's pinned readers take (the input "
               "copied into the sandbox root%s)" % (fk, ", outputs inside that root" if out_k else "")]
        if pcm16:
            lab.append("input written as 16-bit PCM (the function's guard requires PCM16)")
        if n < NFR:
            lab.append("cut to the first %d of %d frames (%.3f s)" % (n, NFR, n / float(SR)))
        st, e = attempt(kw, "; ".join(lab))
        if st != "rejected":
            return _retry_done((st, e), kw, dict(notes, **{fk: "input audio file as a {path, sha256} source reference"}),
                               lab, info)
        if not pcm16 and _PCM16.search(str(e)):
            pcm16 = True
            continue
        nxt = _pow2_below(n)
        if not _is_guard(e) or nxt < RETRY_MIN:
            return None
        n = nxt



_FF_BITS = re.compile(r"\bPCM[ _-]?(16|24|32)\b|\b(16|24)[- ]?bit\b", re.I)
_FF_STEREO = re.compile(r"stereo|\uc2a4\ud14c\ub808\uc624", re.I)     # stereo, 스테레오
_FF_MONO = re.compile(r"\bmono\b|\ubaa8\ub178", re.I)                 # mono, 모노


def _file_format_guard(t):
    """(bits, nch, rate) named by a file guard such as '48 kHz PCM16 스테레오 WAV가 필요합니다', or None. Only a guard that
    names a sample width or one channel layout (not 'mono/stereo') counts."""
    b = _FF_BITS.search(t)
    st, mo = bool(_FF_STEREO.search(t)), bool(_FF_MONO.search(t))
    nch = 2 if st and not mo else (1 if mo and not st else None)
    if not b and nch is None:
        return None
    m = _RATE_RE.search(t)
    rate = int(round(float(m.group(1)) * 1000)) if m else None
    if rate not in _RATES:
        rate = None
    bits = int(b.group(1) or b.group(2)) if b else None
    if (bits is None or bits == 32) and (nch is None or nch == NCH) and (rate is None or rate == SR):
        return None
    return bits, nch, rate


def _input_as_format(bits, nch, rate):
    """Write the input copy as a WAV file in the named format (channel mapping by replay5.adapt_channels, polyphase
    resample, PCM width); returns (path, declared label)."""
    import soundfile as sf
    from math import gcd
    from scipy.signal import resample_poly
    r5 = (v5_state().get("mod") if V5.get("bundle") else None) or _load_replay5()
    x = np.asarray(FR, dtype=np.float64)
    parts = []
    if nch and nch != x.shape[1]:
        x, how = r5.adapt_channels(x, int(nch))
        parts.append("channels %d -> %d (%s)" % (NCH, nch, how))
    sr = rate or SR
    if sr != SR:
        g = gcd(int(sr), int(SR))
        x = resample_poly(x, int(sr) // g, int(SR) // g, axis=0)
        parts.append("resampled %d -> %d Hz (polyphase)" % (SR, sr))
    pk = float(np.max(np.abs(x))) if x.size else 0.0
    if pk > 1.0:
        x = x * (0.999 / pk)
        parts.append("peak %.4f scaled to 0.999" % pk)
    sub = {16: "PCM_16", 24: "PCM_24"}.get(bits, "FLOAT")
    if bits in (16, 24):
        parts.append("written as %d-bit PCM" % bits)
    p = tmp_path(".wav")
    sf.write(p, np.clip(x, -1, 1), int(sr), subtype=sub)
    protect(p)
    return p, "input copy %s because the function's file guard names that format" % ", ".join(parts)


_SANDBOX_NOTES = ("input audio file", "sandbox output path", "sandbox directory", "new sandbox file")


def _const_path_forms(err, kwargs, notes):
    """(215, B) For a constants-only call that failed on a path form: a str sandbox path given as pathlib.Path when the
    function calls a Path method on it, or a sandbox path that already exists given as a new sandbox path. Returns
    (kwargs, label) or (None, None). Only sandbox paths the binding itself made are changed."""
    import pathlib
    ks = [k for k, v in kwargs.items() if isinstance(v, str) and (notes.get(k) in _SANDBOX_NOTES or
                                                                 v.startswith(os.path.join(WORK, "tmp")))]
    m = _STR_ATTR.search(str(err))
    if isinstance(err, AttributeError) and m and ks:
        return (dict(kwargs, **{k: pathlib.Path(kwargs[k]) for k in ks}),
                "declared adaptation: sandbox path argument(s) %s given as pathlib.Path (the function calls .%s)"
                % (", ".join(ks), m.group(1)))
    if isinstance(err, FileExistsError):
        hit = [k for k in ks if os.path.realpath(kwargs[k]) == os.path.realpath(getattr(err, "filename", "") or "")]
        if hit:
            return (dict(kwargs, **{k: tmp_path(os.path.splitext(kwargs[k])[1]) for k in hit}),
                    "declared adaptation: sandbox path argument(s) %s bound to a path that does not exist yet (the "
                    "function creates it and refuses an existing one)" % ", ".join(hit))
    return None, None


class _GotParser(Exception):
    def __init__(self, parser):
        self.parser = parser


_CLI_IN = re.compile(r"^(wav|wav_path|input|in|inp|infile|in_path|input_path|audio|audio_path|path|src|source|file|"
                     r"filename|mix|track|take|recording)$")
_CLI_OUT = re.compile(r"(^|_)(out|output|dst|dest|report|json|result|proof|outdir|out_dir)($|_)")


_CLI_UNBOUND = []
_PARSER_SRC = [""]
_PIN_MOD_RE = re.compile(r"package-integrity\.json")


def _has_selftest(fn):
    try:
        src = inspect.getsource(inspect.getmodule(fn))
    except (OSError, TypeError):
        return False
    return "argparse" in src and re.search(r"['\"]--(self[-_]?test|smoke[-_]?test|self[-_]?check)['\"]", src) is not None


_CLI_SELFTEST = re.compile(r"^(self_?test|smoke_?test|self_?check)$")


def _argv_for(parser, argparse, depth):
    """argv for one parser (see _cli_by_parser); a subcommand is chosen among the parser's own subcommands: the first
    whose arguments all bind and that takes the input, else the first whose arguments all bind.
    Returns (argv, used_input, labels, unbound) with argv None when some required argument cannot be bound."""
    argv, used, labels, unbound = [], False, [], []
    for a in parser._actions:
        if isinstance(a, argparse._HelpAction):
            continue
        if a.option_strings and _CLI_SELFTEST.match((a.dest or "").lower()):
            # (215) the program's own self-test option (e.g. a GUI that clicks through itself and exits instead of
            # waiting for a user): set, so the run ends by itself; a value-taking one gets a new sandbox folder
            if a.nargs == 0:
                argv.append(a.option_strings[-1]); labels.append("%s set (the program's own self-test option)" % a.dest)
            else:
                argv += [a.option_strings[-1], tmp_path("")]
                labels.append("%s=new sandbox folder (the program's own self-test option)" % a.dest)
            continue
        if a.nargs == 0:
            continue
        if isinstance(a, argparse._SubParsersAction) and depth < 3:
            best = None
            for cmd, sub in a.choices.items():
                g = _argv_for(sub, argparse, depth + 1)
                if g[0] is None:
                    continue
                if best is None or (g[1] and not best[1][1]):
                    best = (cmd, g)
                if g[1]:
                    break
            if best is None:
                return None, False, labels, unbound + ["subcommand of %s (none binds)" % (a.dest or "command")]
            cmd, g = best
            argv += [cmd] + g[0]; used |= g[1]; labels += ["subcommand %s" % cmd] + g[2]
            continue
        positional = not a.option_strings
        if not positional and not a.required:
            continue
        name = (a.dest or "").lower()
        if a.choices:
            v = str(list(a.choices)[0]); labels.append("%s=%s (first choice)" % (a.dest, v))
        elif _CLI_OUT.search(name):
            v = tmp_path(".json" if "json" in name or "report" in name else ""); labels.append("%s=new sandbox path" % a.dest)
        elif _CLI_IN.match(name):
            v = in_path(".wav"); used = True; labels.append("%s=input audio copy" % a.dest)
        elif name in ("package", "package_root", "pkg") and os.path.isfile(os.path.join(PKG, "package-integrity.json")):
            v = PKG; labels.append("%s=this run's package copy" % a.dest)
        elif name == "pin" and _PIN_MOD_RE.search(_PARSER_SRC[0]):
            v = _manifest_pin(); labels.append("%s=SHA-256 of the package's own package-integrity.json (user decision 2)"
                                              % a.dest)
        elif name in ("sha256", "sha", "digest") and used:
            import hashlib
            src = next(x for x in argv if isinstance(x, str) and os.path.isfile(x) and x.startswith(WORK))
            v = hashlib.sha256(_real_open(src, "rb").read()).hexdigest()
            labels.append("%s=SHA-256 of the input copy passed above" % a.dest)
        else:
            unbound.append(a.dest)
            continue
        argv += ([v] if positional else [a.option_strings[-1], v])
    if unbound:
        return None, False, labels, unbound
    return argv, used, labels, unbound


def _cli_by_parser(fn):
    """(215, P0) A no-argument main() that stops in argparse (exit 2, the worker's own argv): its parser is read
    (argparse.ArgumentParser.parse_args intercepted once, nothing of the program runs past it) and argv is bound from
    the parser's own definitions: an input-like name gets this input's audio copy, an output-like name a new sandbox
    path, an argument with choices its first choice. Any other required argument leaves it unbound (None). The argv is
    declared on the record; input_level is strong when the input's copy was passed."""
    import argparse
    real_pa, real_pk = argparse.ArgumentParser.parse_args, argparse.ArgumentParser.parse_known_args

    def grab(self, *a, **k):
        raise _GotParser(self)
    argparse.ArgumentParser.parse_args = grab
    argparse.ArgumentParser.parse_known_args = grab
    parser = None
    try:
        try:
            call(fn, [], {})
        except _GotParser as g:
            parser = g.parser
        except BaseException:
            parser = None
    finally:
        argparse.ArgumentParser.parse_args, argparse.ArgumentParser.parse_known_args = real_pa, real_pk
    if parser is None:
        return None
    try:
        _PARSER_SRC[0] = inspect.getsource(inspect.getmodule(fn))
    except (OSError, TypeError):
        _PARSER_SRC[0] = ""
    got = _argv_for(parser, argparse, 0)
    if got[0] is None:
        _CLI_UNBOUND[:] = got[3]
        return None
    argv, used_input, labels = got[0], got[1], got[2]
    old = sys.argv
    sys.argv = [getattr(fn, "__module__", "prog") or "prog"] + argv
    usage = []
    real_err = argparse.ArgumentParser.error

    def err(self, message):
        usage.append(str(message))
        return real_err(self, message)
    argparse.ArgumentParser.error = err
    try:
        try:
            res, code, dt = call(fn, [], {})
        except BaseException as e:   # noqa: BLE001
            stt, why = classify_error(e)
            if stt == "BLOCKED":
                # the argv run did not finish within the per-call budget (or hit a resource limit): no result either
                # way, so it is evidence only, like an unbound argument
                _CLI_UNBOUND[:] = ["argv run (%s) stopped: %s" % ("; ".join(labels), why[:160])]
                return None
            return dict(status="FAILED", how="cli_argv", input_level="strong" if used_input else "none",
                        reason="main() with argv bound from its own argparse definitions (%s) raised %s: %s"
                               % ("; ".join(labels), type(e).__name__, str(e)[:160]),
                        adaptation=["declared adaptation: argv from the parser's own definitions: " + "; ".join(labels)])
    finally:
        sys.argv = old
        argparse.ArgumentParser.error = real_err
    if code == 2 and usage:
        # the parser rejected the argv built from its own definitions: no valid command line was found, which says
        # nothing about the program on this input (left unbound, like any argument with no input-derived meaning)
        _CLI_UNBOUND[:] = ["argparse rejected the generated argv (%s): %s" % ("; ".join(labels), usage[0][:160])]
        return None
    if code not in (None, 0):
        return dict(status="FAILED", how="cli_argv", input_level="strong" if used_input else "none",
                    reason="main() with argv bound from its own argparse definitions (%s) exited with code %s"
                           % ("; ".join(labels), code),
                    adaptation=["declared adaptation: argv from the parser's own definitions: " + "; ".join(labels)])
    d = describe(res)
    return dict(status="EXECUTED", how="cli_argv" if used_input else "constant_call",
                input_level="strong" if used_input else "none", seconds=round(dt, 4), result=d,
                nonfinite_values=nonfinite_scalars(res),
                reason=("main() ran with argv bound from its own argparse definitions (%s); %s" %
                        ("; ".join(labels), "this input's audio copy was passed" if used_input else
                         "no input-derived value reached it (input-independent execution)")),
                adaptation=["declared adaptation: argv from the parser's own definitions: " + "; ".join(labels)])


def _rejection_retry(fn, qn, args, kwargs, notes, err, mod):
    """Retry a by-name binding that the function rejected (see the M9 note above). Returns
    ("ok", result, exit_code, seconds, kwargs, notes, info); ("err", exception, info) when a form passed the guards
    and the call then hit a resource limit or a sandbox refusal; or ("none", info)."""
    t0 = time.time()
    info = {"first_error": "%s: %s" % (type(err).__name__, str(err)[:200]), "calls": 0, "tried": []}
    msgs = [str(err)]
    audio_k = [k for k in kwargs if notes.get(k) == "input signal"]
    file_k = [k for k in kwargs if notes.get(k) == "input audio file" and isinstance(kwargs[k], str)]
    out_k = [k for k in kwargs if notes.get(k) == "sandbox output path" and isinstance(kwargs[k], str)]
    dir_k = [k for k in kwargs if notes.get(k) == "sandbox directory" and isinstance(kwargs[k], str)]
    rate = _sr_const(mod) if mod is not None else None
    gated = None
    if rate and rate != SR and not any(notes.get(k) == "input sample rate" for k in kwargs):
        gated = (rate, None, 2 if NCH > 2 and _CH_RE.search(str(err)) else None)
    gated = _norm_hint([str(err)]) or gated
    mm = _MAPPING.search(str(err))
    source_ok = bool(file_k and dir_k and (mm or (_is_guard(err) and "source" in str(err).lower())))

    def attempt(kw, label):
        if info["calls"] >= RETRY_MAX or time.time() - t0 > RETRY_SECONDS:
            raise _RetryBudget()
        info["calls"] += 1
        try:
            res, code, dt = call(fn, args, kw)
        except BaseException as e:     # noqa: BLE001
            if classify_error(e)[0]:
                return "stop", e
            msgs.append(str(e))
            info["last_error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
            if len(info["tried"]) < 16:
                info["tried"].append("%s -> %s: %s" % (label[:160], type(e).__name__, str(e)[:100]))
            h = _norm_hint([str(e)])
            if h:
                raise _RetryGate(h)
            return "rejected", e
        return "ok", (res, code, dt)

    try:
        m = _STR_ATTR.search(str(err))
        if isinstance(err, AttributeError) and m:
            ks = [k for k in kwargs if notes.get(k) in ("input audio file", "sandbox output path", "sandbox directory")
                  and isinstance(kwargs[k], str)]
            if ks:
                import pathlib
                kw = dict(kwargs, **{k: pathlib.Path(kwargs[k]) for k in ks})
                lab = ["path argument%s %s given as pathlib.Path (the function calls Path methods such as .%s on %s)"
                       % ("s" if len(ks) > 1 else "", ", ".join(ks), m.group(1), "them" if len(ks) > 1 else "it")]
                out = attempt(kw, lab[0])
                if out[0] != "rejected":
                    return _retry_done(out, kw, notes, lab, info)
        if isinstance(err, FileExistsError) and file_k and \
                any(notes.get(k) in _DERIVED_NOTES for k in kwargs if k not in file_k):
            kw = dict(kwargs, **{k: tmp_path(os.path.splitext(kwargs[k])[1]) for k in file_k})
            lab = ["path %s bound to a new sandbox file (the function creates it and refuses an existing file)"
                   % ", ".join(file_k)]
            out = attempt(kw, lab[0])
            if out[0] != "rejected":
                return _retry_done(out, kw, dict(notes, **{k: "new sandbox file" for k in file_k}), lab, info)
        ff = _file_format_guard(str(err)) if file_k else None
        if ff:
            # (214, metric 10 cause e) a file guard that names the WAV format it reads (sample width, channel count,
            # rate; also in Korean): the input copy is written in that format, declared, and the call is retried
            pth, lab = _input_as_format(*ff)
            kw = dict(kwargs, **{k: pth for k in file_k})
            out = attempt(kw, lab)
            if out[0] != "rejected":
                return _retry_done(out, kw, dict(notes, **{k: "input audio file (%s)" % lab for k in file_k}), [lab], info)
        if source_ok and not gated:
            keys_ok = True
            callee = _lookup_callee(mm.group(1), mod) if mm else None
            if callee is not None:
                try:
                    ps = [p for i, p in enumerate(inspect.signature(callee).parameters.values())
                          if i > 0 and p.default is p.empty and p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)]
                    keys_ok = {p.name for p in ps} == {"path", "sha256"}
                except (TypeError, ValueError):
                    pass
            if keys_ok:
                out = _source_forms(attempt, kwargs, notes, file_k[0], dir_k[0], out_k, info)
                if out is not None:
                    return out
        if audio_k and not gated:
            cm = bool(_COMPLEX.search(qn.split(".")[-1]) or any(_COMPLEX.search(t) for t in msgs))
            queue = list(_array_forms(cm))
            pairs_seen = cm
            while queue:
                label, make, n = queue.pop(0)
                while True:
                    val = make(n)
                    kw = dict(kwargs)
                    for i, k in enumerate(audio_k):
                        kw[k] = val if i == 0 else copy.copy(val)
                    lab = [label] + (["cut to the first %d of %d samples (%.3f s)" % (n, NFR, n / float(SR))]
                                     if n < NFR else [])
                    st, e = attempt(kw, "; ".join(lab))
                    if st != "rejected":
                        return _retry_done((st, e), kw, dict(notes, **{k: "input signal (%s)" % label for k in audio_k}),
                                           lab, info)
                    if not pairs_seen and _COMPLEX.search(str(e)):
                        # the guard names complex pairs: the same length in the pairs form
                        pairs_seen = True
                        queue.insert(0, _pairs_form(n))
                        break
                    nxt = _pow2_below(n)
                    if not _is_guard(e) or nxt < RETRY_MIN:
                        break
                    n = nxt
    except _RetryBudget:
        info["stopped"] = "retry budget reached (%d calls or %.0f s)" % (RETRY_MAX, RETRY_SECONDS)
    except _RetryGate as g:
        gated = g.args[0]
    if gated and (audio_k or source_ok):
        RETRY_HINT[0] = tuple(gated)
        info["needs_normalization"] = list(gated)
    return ("none", info)


def evaluate_v4(item, mod, plan_by_q):
    tid, qn = item["technology_id"], item["qualname"]
    base = {"technology_id": tid, "how": "none"}
    nested = None
    const_cand = None
    if "<locals>" in qn:
        if not item.get("contracts"):
            return dict(base, status="UNSUPPORTED", reason="nested function: no test call observed, and its enclosing "
                                                           "function did not run it on this input")
        if qn.split("<locals>.")[-1].count(".") or (item["contracts"][0].get("argnames") or [""])[0] == "self":
            return dict(base, status="UNSUPPORTED", reason="method of a class defined inside a function; the class "
                                                           "exists only while its enclosing function runs")
        nested = find_code(mod, item["line"], qn)
        if nested is None:
            return dict(base, status="UNSUPPORTED", reason="nested function: code object not found in the module source")
    try:
        obj, parent = (None, None) if nested is not None else resolve(mod, qn)
    except AttributeError:
        return dict(base, status="UNSUPPORTED", reason="defined conditionally or removed at import time; no module attribute %s" % qn)
    if nested is not None:
        obj = lambda *a, **k: None  # replaced per contract below
    
    if inspect.isclass(obj):
        return dict(base, status="UNSUPPORTED", reason="class object (its methods are separate technologies)")
    if not callable(obj):
        return dict(base, status="UNSUPPORTED", reason="not callable after import (%s)" % type(obj).__name__)
    is_method = inspect.isclass(parent) and "." in qn
    static = None
    if is_method:
        static = inspect.getattr_static(parent, qn.split(".")[-1], None)
    contracts = item.get("contracts") or []
    attempts = []
    bindings = []
    for c in contracts:
        bindings.append(("test", c))
    bindings.append(("name", None))
    inst_notes, inst_derived = {}, False
    for source, c in bindings:
        fn = obj
        try:
            GUESS.clear(); DIRSUB.clear()
            if nested is not None:
                if source != "test":
                    break  # a nested function is only called with a contract observed in a test
                fn, inst_notes, inst_derived = build_nested(mod, nested, c)
                obj = fn
            elif is_method and not isinstance(static, (staticmethod, classmethod)):
                if qn.endswith(".__init__"):
                    fn = parent
                else:
                    sd = (c or {}).get("args", {}).get("self") if source == "test" else None
                    inst, inst_notes, inst_derived, how = make_instance(parent, plan_by_q, sd)
                    fn = getattr(inst, qn.split(".")[-1])
            if source == "test":
                args, kwargs, notes, derived = bind_from_contract(c, obj)
            else:
                if contracts or nested is not None:
                    # an observed contract exists but did not bind; by-name binding would only be a guess
                    break
                args, kwargs, notes, derived = bind_by_name(obj)
            derived |= inst_derived
            notes.update({(k if nested is not None else "self." + k): v for k, v in inst_notes.items()})
        except NotApplicable as e:
            return dict(base, status="NOT_APPLICABLE", reason=str(e), contract_source=source)
        except Unbound as e:
            attempts.append(str(e)); continue
        except BaseException as e:
            st, why = classify_error(e)
            if st:
                return dict(base, status=st, reason=why, contract_source=source)
            attempts.append("instance construction raised %s: %s" % (type(e).__name__, str(e)[:160])); continue
        if not derived:
            attempts.append("the %s binding uses no input-derived data (constants only), so it says nothing about this input"
                            % ("observed test" if source == "test" else "by-name"))
            if const_cand is None:
                const_cand = (fn, args, kwargs, notes, source)
            continue
        retry_info = None
        try:
            res, exit_code, dt = call(fn, args, kwargs)
        except BaseException as e:
            entered = sorted(ENTERED)
            st, why = classify_error(e)
            rec = dict(base, contract_source=source, binding=notes, seconds=None, error="%s: %s" % (type(e).__name__, str(e)[:240]),
                       at=last_frame(e))
            if st:
                return dict(rec, status=st, reason=why)
            if source == "test" and not GUESS and DIRSUB:
                return dict(rec, status="UNSUPPORTED", how="direct",
                            reason="the test passed existing director%s (%s) whose contents were not recorded; called with an "
                                   "empty sandbox directory instead, it raised %s" % ("y" if len(DIRSUB) == 1 else "ies",
                                                                                     ", ".join(DIRSUB), type(e).__name__))
            if source == "test" and not GUESS:
                return dict(rec, status="FAILED", how="direct",
                            reason="called with the test-observed contract bound to this input and raised %s" % type(e).__name__)
            if GUESS:
                return dict(rec, status="UNSUPPORTED", reason="argument(s) %s were bound by a guess (input bytes/frames) and the "
                                                              "function rejected them (%s)" % (", ".join(GUESS), type(e).__name__))
            # 214 phase 4 (M9): the other standard forms of the same input values, each a declared adaptation
            rr = _rejection_retry(fn, qn, args, kwargs, notes, e, mod)
            info = rr[-1]
            if rr[0] == "err":
                st2, why2 = classify_error(rr[1])
                return dict(rec, status=st2, reason="%s (in the form the function accepted after rejecting the by-name "
                                                    "binding: %s)" % (why2, info.get("accepted")), rejection_retry=info)
            if rr[0] != "ok":
                more = ""
                if info.get("calls"):
                    more = "; retried with %d other form(s) of the same input values, none accepted (last: %s)" % (
                        info["calls"], info.get("last_error", "")[:160])
                if info.get("needs_normalization"):
                    r_, s_, c_ = info["needs_normalization"]
                    more += ("; the guard or the module asks for %s, so the other forms are tried on the input "
                             "normalized to it" % ", ".join(x for x in ("%d Hz" % r_ if r_ != SR else "",
                                                                         "at most %g s" % s_ if s_ else "",
                                                                         "%d channels" % c_ if c_ else "") if x))
                if info.get("stopped"):
                    more += "; " + info["stopped"]
                return dict(rec, status="UNSUPPORTED", reason="binding by parameter names was rejected by the function (%s); "
                                                              "no test-observed contract exists%s" % (type(e).__name__, more),
                            rejection_retry=info)
            _, res, exit_code, dt, kwargs, notes, retry_info = rr
        entered = sorted(ENTERED)
        if exit_code not in (None, 0):
            return dict(base, status="FAILED" if source == "test" else "UNSUPPORTED", how="direct", contract_source=source,
                        binding=notes, seconds=round(dt, 4), reason="exited with code %s on this input" % exit_code,
                        **({"rejection_retry": retry_info} if retry_info else {}))
        sig = signal_array(res)
        rec = dict(base, how="direct", contract_source=source, binding=notes, seconds=round(dt, 4), result=describe(res),
                   nonfinite_values=nonfinite_scalars(res))
        if retry_info is not None:
            rec["rejection_retry"] = retry_info
            rec["first_attempt"] = {"status": "UNSUPPORTED", "reason": "binding by parameter names was rejected by the "
                                                                       "function (%s)" % retry_info["first_error"][:200]}
        if sig is not None and not np.isfinite(sig).all():
            return dict(rec, status="FAILED", reason="signal-shaped output contains %d non-finite samples" % int(np.size(sig) - np.isfinite(sig).sum()))
        if sig is not None:
            p = os.path.join(OUT_DIR, tid + ".npy")
            if sig.nbytes <= 200e6:
                np.save(p, sig.astype(np.float32))
                rec["output_file"] = p
            rec.update(status="EXECUTED", reason="called with %s binding on this input; returned a signal %s" %
                       ("the test-observed" if source == "test" else "a by-name", list(sig.shape)))
        else:
            rec.update(status="ANALYSIS_ONLY", reason="called with %s binding on this input; returned %s" %
                       ("the test-observed" if source == "test" else "a by-name", rec["result"]["t"]))
        emit({"kind": "transitive", "via": tid, "entered": entered})
        return rec
    if not attempts:
        attempts = ["no binding"]
    # constants-only bindings: no input-derived value can reach the function; run it inside this input's run with those
    # constants (214 phase 3: input-independent execution, counted separately)
    if all("constants only" in a for a in attempts):
        ev = None
        if const_cand is not None:
            fn, args, kwargs, notes, source = const_cand
            ENTERED.clear()
            if not args and not kwargs and getattr(fn, "__name__", "") == "main" and _has_selftest(fn):
                # (215) a no-argument main() with its own self-test option: run that way first (a plain call would open
                # the program's window and wait for a user)
                cli = _cli_by_parser(fn)
                if cli is not None and cli.get("status") == "EXECUTED":
                    return dict(base, **cli)
            try:
                try:
                    res, exit_code, dt = call(fn, args, kwargs)
                except (AttributeError, FileExistsError) as e0:
                    # (215, B) the by-name constants gave a sandbox path as str where the function calls Path methods,
                    # or a fresh sandbox path that already exists: the same declared forms as _rejection_retry, once
                    kw2, lab2 = _const_path_forms(e0, kwargs, notes)
                    if kw2 is None:
                        raise
                    res, exit_code, dt = call(fn, args, kw2)
                    kwargs, notes = kw2, dict(notes, _adaptation=lab2)
                if exit_code in (None, 0):
                    entered = sorted(ENTERED)
                    emit({"kind": "transitive_none", "via": tid, "entered": entered})
                    d = describe(res)
                    adapt = notes.pop("_adaptation", None)
                    extra = {"adaptation": [adapt]} if adapt else {}
                    return dict(base, status="EXECUTED", how="constant_call", input_level="none", contract_source=source,
                                binding=notes, seconds=round(dt, 4), result=d, nonfinite_values=nonfinite_scalars(res),
                                **extra,
                                reason="input-independent execution: called in this input's run with the %s binding, which "
                                       "uses no input-derived data (constants/defaults only), and returned %s; the result "
                                       "does not depend on the input" % ("observed test" if source == "test" else
                                                                         "by-name (defaults and sandbox paths)", d.get("t")))
                ev = "exited with code %s" % exit_code
                if exit_code == 2 and not args and not kwargs:
                    cli = _cli_by_parser(fn)
                    if cli is not None:
                        return dict(base, **cli)
                    ev += " (argparse; parser arguments with no input-derived meaning by name: %s)" % \
                        (", ".join(_CLI_UNBOUND[:8]) or "parser not reached")
            except BaseException as e:
                ev = "raised %s: %s" % (type(e).__name__, str(e)[:120])
        return dict(base, status="NOT_APPLICABLE", reason="takes no audio-derived input (" + attempts[0] + ")" +
                    ("; the constant call in this run %s" % ev if ev else ""))
    return dict(base, status="UNSUPPORTED", reason="; ".join(dict.fromkeys(attempts))[:500])


def _exit_with_parent(ppid, interval=1.0):
    """Stop this worker as soon as its parent is gone. legacy_bridge enforces the module time budget and reads the
    results; a bridge killed from outside (a time limit's SIGKILL, for one) cannot stop its workers, which would run
    on as orphans (seen once: the demo killed by a test's time limit). A daemon thread polls the parent once a second
    and ends the process with os._exit, as the bridge's own kill does (results already written stay readable).
    The thread blocks every signal, so SIGALRM (the per-call time limit) and SIGINT still reach the main thread and
    interrupt its blocking calls as before; its small stack keeps it out of the memory cap's way."""
    import threading

    def watch():
        while os.getppid() == ppid:
            time.sleep(interval)
        os._exit(70)

    old_mask = signal.pthread_sigmask(signal.SIG_BLOCK, signal.valid_signals())
    old_stack = threading.stack_size(256 * 1024)
    try:
        t = threading.Thread(target=watch, name="pm214-parent-watch", daemon=True)
        t.start()
    finally:
        threading.stack_size(old_stack)
        signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)
    return t


GUI_CLOSED = []


def _gui_autoclose():
    """(215) With a virtual display (PM215_XVFB_DISPLAY), a Tk window's event loop would wait for a user forever: the
    window is opened and drawn as the program builds it, then closed by the evaluator after 3 s. Declared on the
    record (gui_autoclosed); nothing else of the program changes."""
    if not os.environ.get("DISPLAY"):
        return
    try:
        import tkinter
    except Exception:
        return
    real = tkinter.Misc.mainloop

    def mainloop(self, n=0):
        try:
            top = self._root() if hasattr(self, "_root") else self
            top.after(3000, top.quit)
            GUI_CLOSED.append("Tk event loop entered; window closed by the evaluator after 3 s (no user)")
        except Exception:
            pass
        return real(self, n)
    tkinter.Misc.mainloop = mainloop


def main():
    _exit_with_parent(JOB.get("parent") or _PARENT)   # the bridge writes its own process id into the job
    install_guards()
    _gui_autoclose()
    _disk_start()
    os.chdir(tmp_dir())
    plan = JOB["plan"]
    plan_by_q = {}
    for it in plan:
        plan_by_q.setdefault(it["qualname"], []).extend(it.get("contracts") or [])
    t0 = time.perf_counter()
    sink = io.StringIO()
    signal.signal(signal.SIGALRM, _alarm)
    signal.setitimer(signal.ITIMER_REAL, max(CALL_TIMEOUT, 30.0))
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            sys.setprofile(_prof)
            mod = _import_rel(REL)
            sys.setprofile(None)
        signal.setitimer(signal.ITIMER_REAL, 0)
    except BaseException as e:
        sys.setprofile(None)
        signal.setitimer(signal.ITIMER_REAL, 0)
        st, why = classify_error(e)
        if not st:
            st, why = "FAILED", "module import raised %s: %s" % (type(e).__name__, str(e)[:200])
        for it in plan:
            emit({"technology_id": it["technology_id"], "status": st, "reason": "module import: " + why, "how": "none"})
        return
    import_entered = sorted(ENTERED)
    _SWEEP_FLOOR[0] = _tmpn[0]
    emit({"kind": "import", "file": REL, "seconds": round(time.perf_counter() - t0, 3)})
    for it in plan:
        emit({"kind": "begin", "begin": it["technology_id"]})
        n0 = _tmpn[0]
        del GUI_CLOSED[:]
        _DISK["hit"] = False
        _DISK["in_fn"] = True
        try:
            rec = evaluate(it, mod, plan_by_q)
        except BaseException as e:  # never lose a technology
            st, why = classify_error(e)
            rec = {"technology_id": it["technology_id"], "status": st or "FAILED", "how": "none",
                   "reason": why or "evaluation error %s: %s" % (type(e).__name__, str(e)[:200])}
        finally:
            _DISK["in_fn"] = False
        if _DISK["hit"] or "No space left on device" in json.dumps(rec, default=str):
            rec = {"technology_id": it["technology_id"], "status": "BLOCKED", "how": "none", "reason": DISK_REASON,
                   "disk_guard_record": {k: rec.get(k) for k in ("status", "how", "reason", "error")}}
        if GUI_CLOSED:
            rec["gui_autoclosed"] = GUI_CLOSED[0]
            rec.setdefault("adaptation", []).append(GUI_CLOSED[0])
        emit(rec)
        if rec.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
            try:
                _save_pages(it["technology_id"], rec, n0)
            except Exception:       # noqa: BLE001 - page capture never changes a record
                pass
        LAST_RES[0] = None
        _clean_tmp(n0)
        if EXTERNAL_LOG:
            emit({"kind": "external", "via": it["technology_id"], "calls": EXTERNAL_LOG[:20],
                  "source_files": sorted({f for x in EXTERNAL_LOG for f in x["source_files"]})})
            EXTERNAL_LOG.clear()
        if rec.get("reason") == OOM_REASON:
            # memory the failed call left behind (caches, fragmentation) would make every later function in this
            # process hit the cap too: end here; the bridge starts a fresh worker for the rest (exit 75 = not a crash)
            OUT.flush()
            os._exit(75)


if __name__ == "__main__":
    main()

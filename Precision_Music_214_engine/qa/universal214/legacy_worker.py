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

import numpy as np

import faulthandler
faulthandler.enable(file=sys.stderr, all_threads=True)  # a native crash leaves its stack in the .err file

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


def _rel_pkg(p):
    rp = os.path.realpath(p)
    return os.path.relpath(rp, PKG) if rp.startswith(PKG + os.sep) else None


def _popen_init(self, args, *a, **kw):
    argv = [args] if isinstance(args, (str, bytes, os.PathLike)) else list(args)
    if kw.get("shell") and isinstance(args, str):
        argv = args.split()
    argv = [os.fspath(v) if isinstance(v, os.PathLike) else (v.decode() if isinstance(v, bytes) else str(v)) for v in argv]
    exe = argv[0] if argv else ""
    base = os.path.basename(exe)
    ok = base in ALLOW_EXE or (os.path.isabs(exe) and _inside(exe))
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


def _open(file, mode="r", *a, **kw):
    _guard_write(file, mode)
    return _real_open(file, mode, *a, **kw)


def _os_open(path, flags, *a, **kw):
    _guard_write(path, flags=flags)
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
        return fn(p, *a, **kw)
    return g


def _wrap_two(fn, name):
    def g(a1, a2, *a, **kw):
        if not _inside(a2) or (name in ("rename", "replace", "move") and not _inside(a1)):
            raise SandboxRefusal("%s outside the sandbox refused: %s -> %s" % (name, a1, a2))
        return fn(a1, a2, *a, **kw)
    return g


def _refuse(name):
    def g(*a, **kw):
        raise SandboxRefusal("%s is not available in the sandbox" % name)
    return g


def install_guards():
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


def tmp_dir():
    p = tmp_path("")
    os.makedirs(p, exist_ok=True)
    return p


def mono():
    return np.asarray(FR, dtype=np.float64).mean(axis=1) if NCH > 1 else np.array(FR[:, 0], dtype=np.float64)


def frames(dtype="float64"):
    return np.array(FR, dtype=dtype)


def in_path(ext):
    if ext and INP.get("original") and INP["original"].lower().endswith(ext):
        return INP["original"]
    return INP["wav"]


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


def v5_state():
    if _V5["recs"] is None and V5.get("bundle"):
        import gzip
        replay5 = _load_replay5()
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
        _V5["recs"] = recs
    return _V5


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
            raise NotApplicable("needs %d-channel frames; the input has %d channel(s) (no channels are invented)" % (b, NCH))
        if b >= max(minlen, 64) and a <= 8:
            if a == NCH:
                return conv(frames().T.copy()), "input channels-first (%d, %d)" % (NCH, NFR)
            if a == 1:
                return conv(mono()[None, :]), "mono mixdown as (1, frames)"
            raise NotApplicable("needs %d channels (channels-first); the input has %d" % (a, NCH))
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
            kwargs[name] = INP["wav"]; notes[name] = "input audio file"; derived = True
        elif n in PATH_OUT_NAMES and p.default is p.empty:
            kwargs[name] = tmp_path(".wav" if "wav" in n else ""); notes[name] = "sandbox output path"
        elif n in DIR_NAMES and p.default is p.empty:
            kwargs[name] = tmp_dir(); notes[name] = "sandbox directory"
        elif p.default is p.empty:
            missing.append(name)
    if missing:
        raise Unbound("required parameter(s) %s: no test call observed and no input-derived meaning by name" % ", ".join(missing))
    if p_kinds_positional_only(sig):
        raise Unbound("positional-only parameters cannot be bound by name")
    return [], kwargs, notes, derived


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


def call(fn, args, kwargs):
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
    return res, exit_code, time.perf_counter() - t0


def classify_error(e):
    if isinstance(e, _Timeout):
        return "BLOCKED", "exceeded the per-call time budget of %.0f s (resource limit)" % CALL_TIMEOUT
    if isinstance(e, SandboxRefusal):
        return "BLOCKED", str(e)
    if isinstance(e, ModuleNotFoundError):
        return "BLOCKED", "needs missing package '%s'" % e.name
    if isinstance(e, ImportError):
        return "BLOCKED", "import failed: %s" % str(e)[:200]
    if isinstance(e, MemoryError):
        return "BLOCKED", "out of memory (resource limit)"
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


def normalized_ctx(rate, max_s=None):
    """Replay context with the input resampled to `rate` (polyphase, scipy) and optionally cut to max_s seconds."""
    key = (rate, max_s)
    if key in _NORM:
        return _NORM[key]
    st = v5_state()
    from math import gcd
    from scipy.signal import resample_poly
    x = np.asarray(FR, dtype=np.float64)
    if rate != SR:
        g = gcd(int(rate), int(SR))
        x = resample_poly(x, int(rate) // g, int(SR) // g, axis=0)
    if max_s and len(x) > int(max_s * rate):
        x = x[:int(max_s * rate)]
    x = np.ascontiguousarray(x)
    p = os.path.join(tmp_dir(), "input_%d.wav" % rate)
    import soundfile as sf
    sf.write(p, np.clip(x, -1, 1), int(rate), subtype="FLOAT")
    m = x.mean(axis=1) if x.shape[1] > 1 else x[:, 0].copy()
    ctx = st["mod"].Ctx(PKG, V5["blobs"], int(rate), lambda: x.copy(), lambda: m.copy(), lambda ext: p, tmp_dir,
                        _import_rel, len(x), x.shape[1], p, None)
    note = "input resampled %d -> %d Hz (polyphase)%s because the function's own guard requires it" % (
        SR, rate, (" and cut to the first %g s" % max_s) if max_s and len(FR) > max_s * SR else "")
    _NORM[key] = (ctx, note)
    return _NORM[key]


_RATE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*khz", re.I)
_SPAN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*\.\.\s*(\d+(?:\.\d+)?)\s*s\b")


def _norm_hint(texts):
    """(rate, max_s) asked for by a precondition message, when it differs from the input."""
    for t in texts:
        m = _RATE_RE.search(t or "")
        if m:
            rate = int(round(float(m.group(1)) * 1000))
            if rate in (16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000) and rate != SR:
                ms = _SPAN_RE.search(t)
                return rate, (float(ms.group(2)) if ms else None)
            ms = _SPAN_RE.search(t)
            if ms and NFR > float(ms.group(2)) * SR:
                return SR, float(ms.group(2))
    return None


def evaluate_v5(item, mod):
    """Replay the traced calls of this function on the input (tracer v5). None = no v5 record applies."""
    targets = item.get("v5_targets") or []
    if not targets or not V5.get("bundle"):
        return None, []
    st = v5_state()
    rec, attempts = _evaluate_v5(item, st["ctx"], None)
    if rec is not None and rec.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
        return rec, attempts
    texts = list(attempts) + ([rec.get("error", "")] if rec else [])
    hint = _norm_hint(texts)
    if hint:
        ctx, note = normalized_ctx(*hint)
        rec2, att2 = _evaluate_v5(item, ctx, note)
        if rec2 is not None and rec2.get("status") in ("EXECUTED", "ANALYSIS_ONLY"):
            return rec2, attempts + att2
        attempts = attempts + ["after normalization (%s): %s" % (note, "; ".join(att2)[:200] or (rec2 or {}).get("reason", "")[:200])]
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
            res = fn(*a, **kw)
            if inspect.isgenerator(res):
                import itertools
                res = list(itertools.islice(res, 100000))
            return res
        GUESS.clear(); DIRSUB.clear()
        try:
            res, exit_code, dt = call(chain, [], {})
        except R5.NotApplicable as e:
            return dict(base, status="NOT_APPLICABLE", reason=str(e), contract_source="v5-replay", trace_call=uid), attempts
        except R5.Unbound as e:
            attempts.append("replay of %s: %s" % (uid, str(e)[:240]))
            continue
        except R5.ProducerFailed as e:
            attempts.append("replay of %s: producer %s failed on this input (%s)" % (uid, e.qualname, e.err[:160]))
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
                             "guard": _guard_kind(e, last_frame(e)), "binding": dict(rp.notes), "chain": len(rp.ran)})
            continue
        entered = sorted(ENTERED)
        notes = dict(rp.notes)
        if norm_note:
            notes["input_normalization"] = norm_note
        rec = dict(base, how="direct", contract_source="v5-replay", trace_call=uid, via_test=recs[uid].get("via_test"),
                   binding=notes, producers_run=len(rp.ran), seconds=round(dt, 4), result=describe(res),
                   nonfinite_values=nonfinite_scalars(res), input_level=lvl)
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
                        error=dom[0]["error"], at=dom[0]["at"], binding=dom[0]["binding"],
                        reason="outside the function's domain: its own precondition guard rejected this input (%s)" % dom[0]["error"][:200]), attempts
        con = [x for x in failures if x["guard"] == "consistency"]
        if con and len(con) == len(failures):
            return dict(base, status="UNSUPPORTED", how="direct", contract_source="v5-replay", trace_call=con[0]["uid"],
                        error=con[0]["error"], at=con[0]["at"],
                        reason="the traced call carries test-specific consistency values that the test computed itself (not by a "
                               "package call), so they cannot be recomputed for this input; the guard rejected the mix (%s)" % con[0]["error"][:160]), attempts
        return dict(base, status="FAILED", how="direct", contract_source="v5-replay", trace_call=f["uid"], error=f["error"],
                    at=f["at"], binding=f["binding"],
                    reason="replayed on this input with the whole provenance chain and raised %s" % f["error"][:200]), attempts
    if const_only and not attempts:
        # every traced call is constants-only: run one as evidence, it cannot say anything about this input
        uid = const_only[0]
        rp = R5.Replay(recs, ctx, st["shas"])
        ev = {}
        try:
            def chain(rp=rp, uid=uid):
                fn, a, kw = rp.target_callable(uid)
                return fn(*a, **kw)
            res, exit_code, dt = call(chain, [], {})
            same = describe(res).get("t") == (recs[uid].get("ret") or {}).get("t")
            ev = {"constants_run": "returned %s%s" % (describe(res).get("t"), " (same type as in the test)" if same else "")}
        except BaseException as e:
            ev = {"constants_run": "raised %s: %s" % (type(e).__name__, str(e)[:120])}
        return dict(base, status="NOT_APPLICABLE", contract_source="v5-replay", trace_call=uid, evidence=ev,
                    reason="takes no audio-derived input: none of its %d traced call(s) receives audio, an audio file, audio "
                           "bytes, a sample rate or a value computed from them" % len(const_only)), attempts
    return None, attempts


def evaluate(item, mod, plan_by_q):
    tid, qn = item["technology_id"], item["qualname"]
    base = {"technology_id": tid, "how": "none"}
    try:
        r5, v5_attempts = evaluate_v5(item, mod)
    except BaseException as e:
        stt, why = classify_error(e)
        if stt:
            return dict(base, status=stt, reason=why, contract_source="v5-replay")
        r5, v5_attempts = None, ["v5 replay error %s: %s" % (type(e).__name__, str(e)[:160])]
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


def evaluate_v4(item, mod, plan_by_q):
    tid, qn = item["technology_id"], item["qualname"]
    base = {"technology_id": tid, "how": "none"}
    nested = None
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
            continue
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
            return dict(rec, status="UNSUPPORTED", reason="binding by parameter names was rejected by the function (%s); "
                                                          "no test-observed contract exists" % type(e).__name__)
        entered = sorted(ENTERED)
        if exit_code not in (None, 0):
            return dict(base, status="FAILED" if source == "test" else "UNSUPPORTED", how="direct", contract_source=source,
                        binding=notes, seconds=round(dt, 4), reason="exited with code %s on this input" % exit_code)
        sig = signal_array(res)
        rec = dict(base, how="direct", contract_source=source, binding=notes, seconds=round(dt, 4), result=describe(res),
                   nonfinite_values=nonfinite_scalars(res))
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
    # constants-only bindings: the function cannot take this input
    if all("constants only" in a for a in attempts):
        return dict(base, status="NOT_APPLICABLE", reason="takes no audio-derived input (" + attempts[0] + ")")
    return dict(base, status="UNSUPPORTED", reason="; ".join(dict.fromkeys(attempts))[:500])


def main():
    install_guards()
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
    emit({"kind": "import", "file": REL, "seconds": round(time.perf_counter() - t0, 3)})
    for it in plan:
        emit({"kind": "begin", "begin": it["technology_id"]})
        try:
            rec = evaluate(it, mod, plan_by_q)
        except BaseException as e:  # never lose a technology
            st, why = classify_error(e)
            rec = {"technology_id": it["technology_id"], "status": st or "FAILED", "how": "none",
                   "reason": why or "evaluation error %s: %s" % (type(e).__name__, str(e)[:200])}
        emit(rec)
        if EXTERNAL_LOG:
            emit({"kind": "external", "via": it["technology_id"], "calls": EXTERNAL_LOG[:20],
                  "source_files": sorted({f for x in EXTERNAL_LOG for f in x["source_files"]})})
            EXTERNAL_LOG.clear()


if __name__ == "__main__":
    main()

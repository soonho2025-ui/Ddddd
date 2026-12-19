"""PM214 tracer v5: how the legacy package's functions are really called, with VALUES and DATA PROVENANCE.

Installed by sitecustomize only when PM5_TRACE_DIR and PM5_TRACE_PKG are set (inert otherwise), so it also runs
inside every Python subprocess a legacy test starts (including ``python -I``), which the 213 tracer could not see.

For every call of a package function (non-test file under PM5_TRACE_PKG) a light entry keeps references to the
argument objects and, for each argument, where it came from:

* ``from``: the object is (a part of) the value returned by an earlier package call (identity match), or an array
  with the same content as such a return value (content-hash match);
* ``written_by``: a path argument names a file that an earlier package call created or modified.

The first calls of each function (per distinct argument signature) are written in full: argument values are
serialized (JSON literals inline, arrays/bytes/pickles as content-addressed blobs) together with their provenance.
Every earlier call they depend on is written too ("producer" records), recursively, so a replay can recompute the
whole chain from a new input.  Process records keep argv, cwd, stdin and snapshots of small input files of each
traced process.  Package files are never modified.
"""
import collections
import hashlib
import io
import itertools
import json
import os
import pickle
import sys
import threading
import time

PKG = os.path.realpath(os.environ["PM5_TRACE_PKG"])
OUTD = os.path.realpath(os.environ["PM5_TRACE_DIR"])
RUN = os.environ.get("PM5_TRACE_RUN", "r")
TEST = os.environ.get("PM5_TRACE_TEST", "")
FULL_PER_FUNC = int(os.environ.get("PM5_TRACE_FULL", "3"))
MAX_FULL_PER_FUNC = int(os.environ.get("PM5_TRACE_MAXFULL", "8"))
LRU_N = int(os.environ.get("PM5_TRACE_LRU", "15000"))
MAX_BLOB = int(os.environ.get("PM5_TRACE_MAX_BLOB", str(8 << 20)))
MAX_SNAP = int(os.environ.get("PM5_TRACE_MAX_SNAP", str(4 << 20)))
# a targeted re-trace may also keep values produced by package calls (normally recomputed through their producer):
# when the producer fell out of the provenance window before its consumer was written, the stored value is the only
# way a replay can rebuild the argument
STORE_PRODUCED = os.environ.get("PM5_TRACE_STORE_PRODUCED") == "1"
BLOBS = os.environ.get("PM5_TRACE_BLOBS") or os.path.join(OUTD, "blobs")
AUDIO_EXT = {".wav", ".wave", ".flac", ".mp3", ".aif", ".aiff", ".ogg", ".opus", ".m4a", ".aac", ".w64", ".caf"}
SKIP_FILES = ("/pm5trace.py", "/sitecustomize.py")
AUDIO_NAMES = {"x", "y", "z", "audio", "signal", "sig", "samples", "data", "mono", "wave", "waveform", "buf", "buffer",
               "frames", "block", "mix", "src_audio", "audio_data", "pcm", "track", "input_signal", "left", "right",
               "dry", "wet", "ref", "reference", "source", "target", "stereo", "lr", "st", "master", "stem", "stems",
               "clip", "segment", "a", "b", "s", "sources", "tracks", "original", "processed", "candidate", "render",
               "rendered", "output", "out_audio", "input_audio", "xs", "ys", "channel", "channels_data", "vocal",
               "voice", "speech", "music", "drums", "bass", "noise", "noisy", "clean"}
LRU_BYTES = int(os.environ.get("PM5_TRACE_LRU_BYTES", str(1 << 30)))


def audio_name(n):
    n = (n or "").lower()
    return n in AUDIO_NAMES or n.endswith(("_audio", "_signal", "_wav", "_pcm", "_samples", "_mix", "_stem"))

_tl = threading.local()
_lock = threading.RLock()
_seq = itertools.count()
_state = {"pid": None, "out": None}
_fileinfo = {}
_counts = {}
_sigs = {}
_lru = collections.OrderedDict()   # uid -> entry (light record of every call)
_prov = {}                         # id(obj) -> (uid, path)
_keep = collections.deque(maxlen=150000)
_hprov = {}                        # array content hash -> (uid, path)
_written = {}                      # realpath -> uid
_materialized = set()
_pending = {}
_snapcache = {}


def _busy():
    return getattr(_tl, "busy", False)


def _out():
    pid = os.getpid()
    if _state["pid"] != pid:  # first use or after fork
        _state["pid"] = pid
        d = os.path.join(OUTD, "calls")
        os.makedirs(d, exist_ok=True)
        os.makedirs(BLOBS, exist_ok=True)
        _state["out"] = open(os.path.join(d, "%s.%d.%d.jsonl" % (RUN, pid, int(time.time() * 1000) % 10 ** 9)), "a",
                             buffering=1)
        _materialized.clear()
    return _state["out"]


def _emit(obj):
    try:
        _out().write(json.dumps(obj, default=str) + "\n")
    except Exception:
        pass


def _uid():
    return "%s.%d.%d" % (RUN, os.getpid(), next(_seq))


def _info(fn):
    r = _fileinfo.get(fn, 0)
    if r != 0:
        return r
    if not fn or fn.startswith("<") or not os.path.isabs(fn) and not os.path.exists(fn):
        _fileinfo[fn] = None
        return None
    try:
        rp = os.path.realpath(fn)
    except Exception:
        rp = fn
    if rp.startswith(PKG + os.sep) and not os.path.basename(rp).startswith("test_") and not rp.endswith(SKIP_FILES):
        r = os.path.relpath(rp, PKG)
    else:
        r = None
    _fileinfo[fn] = r
    return r


# ------------------------------------------------------------------------------------------------ values
_budget = {"key": None, "left": None}
FUNC_BLOB_BUDGET = int(os.environ.get("PM5_TRACE_FUNC_BYTES", str(4 << 20)))
_func_bytes = {}


class _OverBudget(Exception):
    pass


def _blob(data):
    if _budget["key"] is not None and len(data) > 4096:
        used = _func_bytes.get(_budget["key"], 0)
        if used + len(data) > FUNC_BLOB_BUDGET:
            raise _OverBudget()
        _func_bytes[_budget["key"]] = used + len(data)
    h = hashlib.sha256(data).hexdigest()
    p = os.path.join(BLOBS, h[:2], h)
    if not os.path.exists(p):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".%d.tmp" % os.getpid()
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, p)
    return h


def _np():
    return sys.modules.get("numpy")


def _audio_like(a):
    if a.dtype.kind not in "fiu" or a.ndim not in (1, 2):
        return False
    if a.ndim == 1:
        return a.shape[0] >= 1024
    r, c = a.shape
    return (r >= 1024 and c <= 8) or (c >= 1024 and r <= 8)


def _arr_hash(a):
    try:
        if _dead_buffer(a):
            return None
        b = a.tobytes() if a.flags.c_contiguous else a.copy(order="C").tobytes()
        return hashlib.blake2b(b + repr((a.shape, str(a.dtype))).encode(), digest_size=16).hexdigest()
    except Exception:
        return None


def _snapshot_file(p):
    try:
        st = os.stat(p)
        if st.st_size <= MAX_SNAP:
            with open(p, "rb") as fh:
                return _blob(fh.read()), st.st_size
        return None, st.st_size
    except Exception:
        return None, None


def _audio_info(p):
    try:
        import soundfile as sf
        i = sf.info(p)
        return {"sr": i.samplerate, "channels": i.channels, "frames": i.frames, "subtype": i.subtype, "format": i.format}
    except Exception:
        return None


def _dir_snapshot(p, limit=200, total=16 << 20):
    files, size = [], 0
    try:
        for root, dirs, fs in os.walk(p):
            dirs[:] = [d for d in sorted(dirs) if d not in ("__pycache__", ".git")]
            for f in sorted(fs):
                fp = os.path.join(root, f)
                rel = os.path.relpath(fp, p)
                if len(files) >= limit:
                    return {"truncated": True, "files": files}
                st = os.stat(fp)
                ext = os.path.splitext(f)[1].lower()
                ent = {"rel": rel, "size": st.st_size, "ext": ext}
                if ext in AUDIO_EXT:
                    ent["audio"] = _audio_info(fp)  # content not kept: the replay puts the input here
                elif size + st.st_size <= total and st.st_size <= MAX_SNAP:
                    with open(fp, "rb") as fh:
                        ent["sha"] = _blob(fh.read())
                    size += st.st_size
                w = _written.get(os.path.realpath(fp))
                if w:
                    ent["written_by"] = w
                files.append(ent)
    except Exception as e:
        return {"error": type(e).__name__, "files": files}
    return {"files": files}


def _pathrec(s, cls):
    rec = {"k": "path", "s": s, "cls": cls}
    try:
        if len(s) > 1000 or "\n" in s or "\x00" in s:
            return None
        ext = os.path.splitext(s)[1].lower()
        rec["ext"] = ext
        if os.path.isdir(s):
            rec["kind"] = "dir"
            rp = os.path.realpath(s)
            if rp == PKG or rp.startswith(PKG + os.sep):
                rec["pkg_rel"] = os.path.relpath(rp, PKG)
            elif rp in ("/", "/tmp", os.path.expanduser("~")):
                rec["snap"] = {"skipped": "system folder"}
            else:
                try:
                    key = (rp, os.stat(rp).st_mtime_ns)
                except OSError:
                    key = None
                snap = _snapcache.get(key) if key else None
                if snap is None:
                    snap = _dir_snapshot(rp)
                    if key:
                        _snapcache[key] = snap
                rec["snap"] = snap
        elif os.path.isfile(s):
            rec["kind"] = "file"
            rp = os.path.realpath(s)
            if rp.startswith(PKG + os.sep):
                rec["pkg_rel"] = os.path.relpath(rp, PKG)
            elif ext in AUDIO_EXT:
                rec["audio"] = _audio_info(s)
                sha, size = _snapshot_file(s) if os.path.getsize(s) <= (1 << 20) else (None, None)
                if sha:
                    rec["sha"] = sha
            else:
                sha, size = _snapshot_file(s)
                rec["size"] = size
                if sha:
                    rec["sha"] = sha
            w = _written.get(rp)
            if w:
                rec["written_by"] = w
        else:
            if not ext and not s.startswith(("/", "./", "../", "~")):
                return None
            parent = os.path.dirname(s) or "."
            if not os.path.isdir(parent):
                return None
            rec["kind"] = "new"
    except Exception:
        return None
    return rec


def _looks_path(s):
    return 0 < len(s) <= 1000 and (os.sep in s or s.startswith(".")) and "\n" not in s


JSON_SCALARS = (bool, int, float, str, type(None))


def _dead_buffer(v):
    """(215) True for an array backed by a memory map that the package already closed (numpy.memmap after
    ``x._mmap.close()``): reading it crashes the process, so it is described, never read."""
    import mmap as _mm
    o = v
    for _ in range(8):
        if o is None:
            return False
        m = getattr(o, "_mmap", None)
        if m is not None and getattr(m, "closed", False):
            return True
        if isinstance(o, _mm.mmap) and o.closed:
            return True
        o = getattr(o, "base", None)
    return False


def val(v, depth=0, want_prov=True, name=""):
    """Serializable description of one value (with provenance when known)."""
    np = _np()
    rec = None
    t = type(v)
    if np is not None and isinstance(v, np.ndarray) and _dead_buffer(v):
        return {"k": "opaque", "cls": t.__module__ + "." + t.__qualname__, "closed_memory_map": True,
                "shape": list(v.shape), "dtype": str(v.dtype)}
    if want_prov and not _trivial(v):
        hh = None
        if np is not None and t is np.ndarray:
            hh = _arr_hash(v) if v.size <= 50_000_000 and v.dtype.kind != "O" else None
            pv = _hprov.get(hh) if hh else None
        else:
            pv = _prov.get(id(v))
        if pv is not None and _budget.get("cons") and not _earlier(pv[0], _budget["cons"]):
            pv = None  # provenance must point to an earlier call (a pass-through return is not its own source)
        if pv is not None:
            rec = {"from": list(pv)}
    base = rec or {}
    if v is None or t is bool:
        return dict(base, k="lit", v=v)
    if t is int:
        return dict(base, k="lit", v=v) if -2 ** 63 <= v < 2 ** 63 else dict(base, k="bigint", v=str(v))
    if t is float:
        return dict(base, k="lit", v=v) if v == v and abs(v) != float("inf") else dict(base, k="float", v=repr(v))
    if t is str:
        if _looks_path(v):
            pr = _pathrec(v, "str")
            if pr:
                return dict(base, **pr)
        return dict(base, k="lit", v=v) if len(v) <= 20000 else dict(base, k="blobstr", sha=_blob(v.encode("utf-8", "surrogatepass")))
    if t.__name__ in ("PosixPath", "Path", "WindowsPath", "PurePosixPath"):
        pr = _pathrec(str(v), "Path")
        if pr:
            return dict(base, **pr)
        return dict(base, k="pathstr", s=str(v))
    if np is not None and t is np.ndarray:
        al = _audio_like(v)
        d = dict(base, k="arr", shape=list(v.shape), dtype=str(v.dtype), audio_like=al)
        if v.dtype.kind != "O":
            d["h"] = _arr_hash(v)
        if v.dtype.kind == "O":
            d["k"] = "arrobj"
            try:
                d["sha"] = _blob(pickle.dumps(v, protocol=5))
            except Exception:
                d["sha"] = None
            return d
        if al and audio_name(name) and v.nbytes > 65536:
            d["audio_named"] = True  # the replay substitutes the input: content kept as a hash only
        elif rec is not None and v.nbytes > 65536 and not (STORE_PRODUCED and v.nbytes <= MAX_BLOB):
            d["recompute_only"] = True  # produced by a package call: the replay recomputes it
        elif v.nbytes <= MAX_BLOB:
            buf = io.BytesIO()
            np.save(buf, v, allow_pickle=False)
            try:
                d["sha"] = _blob(buf.getvalue())
            except _OverBudget:
                d["over_budget"] = True
        return d
    if np is not None and isinstance(v, np.generic):
        try:
            return dict(base, k="npscalar", dtype=str(v.dtype), v=v.item() if isinstance(v.item(), (int, float, bool, complex)) and not isinstance(v.item(), complex) else None,
                        sha=_blob(pickle.dumps(v, protocol=5)))
        except Exception:
            return dict(base, k="opaque", cls=t.__name__)
    if t in (bytes, bytearray):
        d = dict(base, k="bytes", n=len(v), cls=t.__name__)
        wav = len(v) >= 44 and bytes(v[:4]) == b"RIFF" and bytes(v[8:12]) == b"WAVE"
        if wav:
            d["wav"] = True
        if wav and len(v) > 65536:
            d["head_sha"] = _blob(bytes(v[:4096]))  # format only: the replay encodes the input in this format
        elif rec is not None and len(v) > 65536 and not (STORE_PRODUCED and len(v) <= MAX_BLOB):
            d["recompute_only"] = True
        elif len(v) <= MAX_BLOB:
            try:
                d["sha"] = _blob(bytes(v))
            except _OverBudget:
                d["over_budget"] = True
        return d
    if depth < 5 and t in (list, tuple, set, frozenset):
        items = list(v) if t in (list, tuple) else sorted(v, key=repr)
        if len(items) <= 512:
            return dict(base, k=t.__name__, items=[val(e, depth + 1, name=name) for e in items])
    if depth < 5 and t in (dict, collections.OrderedDict, collections.defaultdict):
        if len(v) <= 512:
            d = dict(base, k="dict", cls=t.__name__, items=[[val(kk, depth + 1), val(vv, depth + 1, name=str(kk))] for kk, vv in v.items()])
            if t is collections.defaultdict:
                d["factory"] = val(v.default_factory, depth + 1)
            return d
    if t.__name__ in ("Fraction",) and t.__module__ == "fractions":
        return dict(base, k="fraction", v=[str(v.numerator), str(v.denominator)])
    if t.__name__ == "Decimal" and t.__module__ == "decimal":
        return dict(base, k="decimal", v=str(v))
    if t is complex:
        return dict(base, k="complex", v=[v.real, v.imag])
    # callables
    if hasattr(v, "__code__") and hasattr(v, "__qualname__"):
        fi = _info(v.__code__.co_filename)
        mod = getattr(v, "__module__", None)
        d = dict(base, k="func", qualname=v.__qualname__, module=mod, file=fi, line=v.__code__.co_firstlineno)
        if "<locals>" in v.__qualname__ or v.__name__ == "<lambda>":
            try:
                import dill
                d["sha"] = _blob(dill.dumps(v, recurse=True))
                d["dill"] = True
            except Exception:
                pass
            if v.__closure__:
                try:
                    d["free"] = {n: val(c.cell_contents, depth + 1, name=n) for n, c in zip(v.__code__.co_freevars, v.__closure__)}
                except Exception:
                    pass
        return d
    if t.__name__ in ("method",) and hasattr(v, "__self__") and hasattr(v, "__func__"):
        return dict(base, k="bound", name=v.__func__.__name__, self=val(v.__self__, depth + 1))
    if isinstance(v, type):
        return dict(base, k="class", module=v.__module__, qualname=v.__qualname__)
    if t.__name__ in ("builtin_function_or_method",):
        return dict(base, k="builtin", module=getattr(v, "__module__", None), qualname=getattr(v, "__qualname__", None),
                    self_mod=getattr(getattr(v, "__self__", None), "__name__", None))
    if t.__name__ == "module":
        f = getattr(v, "__file__", None)
        return dict(base, k="module", name=v.__name__, file=_info(f) if f else None)
    if isinstance(v, io.IOBase) or t.__name__ in ("TextIOWrapper", "BufferedWriter", "BufferedReader", "StringIO", "BytesIO"):
        d = dict(base, k="stream", cls=t.__name__, text=isinstance(v, io.TextIOBase))
        try:
            if t.__name__ in ("StringIO", "BytesIO"):
                d["content"] = val(v.getvalue(), depth + 1)
        except Exception:
            pass
        return d
    mod = getattr(t, "__module__", "") or ""
    mf = getattr(sys.modules.get(mod), "__file__", None) or ""
    in_pkg = bool(mf) and os.path.realpath(mf).startswith(PKG + os.sep)
    try:
        data = pickle.dumps(v, protocol=5)
        if len(data) <= MAX_BLOB:
            try:
                sha = _blob(data)
            except _OverBudget:
                return dict(base, k="opaque", cls=mod + "." + t.__qualname__, over_budget=True)
            d = dict(base, k="pickle", cls=mod + "." + t.__qualname__, sha=sha)
            if in_pkg:
                d["file"] = os.path.relpath(os.path.realpath(mf), PKG)
            return d
    except Exception:
        pass
    st = getattr(v, "__dict__", None)
    if depth < 4 and isinstance(st, dict) and len(st) <= 200:
        return dict(base, k="obj", cls=mod + "." + t.__qualname__, qualname=t.__qualname__, module=mod,
                    file=os.path.relpath(os.path.realpath(mf), PKG) if in_pkg else None,
                    attrs={str(kk): val(vv, depth + 1, name=str(kk)) for kk, vv in st.items()})
    try:
        import dill
        data = dill.dumps(v)
        if len(data) <= MAX_BLOB:
            return dict(base, k="dill", cls=mod + "." + t.__qualname__, sha=_blob(data))
    except Exception:
        pass
    return dict(base, k="opaque", cls=mod + "." + getattr(t, "__qualname__", t.__name__))


def _earlier(p, c):
    pp, _, ps = p.rpartition(".")
    cp, _, cs = c.rpartition(".")
    try:
        return pp == cp and int(ps) < int(cs)
    except ValueError:
        return False


def _sigkey(args):
    def s(v):
        t = type(v).__name__
        if t == "ndarray":
            return "nd%d%s" % (v.ndim, v.dtype.kind)
        if t in ("list", "tuple", "dict"):
            return t + str(min(len(v), 3))
        return t
    return "|".join("%s:%s" % (k, s(v)) for k, v in args)


# ------------------------------------------------------------------------------------------------ registry
def _trivial(v):
    t = type(v)
    return (v is None or t is bool or (t is int and -1000 <= v <= 1000) or (t is str and len(v) < 24)
            or (t in (tuple, frozenset, bytes) and len(v) == 0) or t.__name__ in ("module", "type", "function",
            "builtin_function_or_method", "method", "NotImplementedType", "ellipsis"))


def _register(uid, obj, path=(), depth=0):
    np = _np()
    t = type(obj)
    if _trivial(obj):
        return
    if not (np is not None and t is np.ndarray):  # arrays are matched by content only (no strong reference kept)
        _prov[id(obj)] = (uid, list(path))
        _keep.append(obj)
    if np is not None and t is np.ndarray and obj.dtype.kind != "O" and 1 <= obj.size <= 20_000_000:
        h = _arr_hash(obj)
        if h:
            _hprov[h] = (uid, list(path))
    if depth >= 2:
        return
    if t in (tuple, list) and len(obj) <= 64:
        for i, e in enumerate(obj):
            _register(uid, e, list(path) + [["i", i]], depth + 1)
    elif isinstance(obj, dict) and len(obj) <= 128:
        for kk, e in obj.items():
            if isinstance(kk, (str, int)):
                _register(uid, e, list(path) + [["k", kk]], depth + 1)
    else:
        st = getattr(obj, "__dict__", None)
        if isinstance(st, dict) and len(st) <= 64 and _info(getattr(sys.modules.get(t.__module__), "__file__", "") or ""):
            for kk, e in st.items():
                _register(uid, e, list(path) + [["a", kk]], depth + 1)


def _path_state(v):
    try:
        if isinstance(v, str) or type(v).__name__ in ("PosixPath", "Path"):
            s = os.fspath(v)
            if not _looks_path(s):
                return None
            if os.path.isdir(s):
                out = {}
                for f in os.listdir(s)[:500]:
                    fp = os.path.join(s, f)
                    try:
                        st = os.stat(fp)
                        out[fp] = (st.st_mtime_ns, st.st_size)
                    except OSError:
                        pass
                return ("dir", s, out)
            if os.path.exists(s):
                st = os.stat(s)
                return ("file", s, (st.st_mtime_ns, st.st_size))
            return ("none", s, None)
    except Exception:
        return None
    return None


def _call(frame, co, rel):
    uid = _uid()
    n = co.co_argcount + co.co_kwonlyargcount
    names = list(co.co_varnames[:n])
    if co.co_flags & 0x04:
        names.append(co.co_varnames[n]); n += 1
    if co.co_flags & 0x08:
        names.append(co.co_varnames[n])
    loc = frame.f_locals
    vals = []
    for a in names:
        try:
            vals.append((a, loc.get(a)))
        except Exception:
            vals.append((a, None))
    free = []
    if co.co_freevars:
        for a in co.co_freevars:
            try:
                free.append((a, loc.get(a)))
            except Exception:
                pass
    key = (rel, co.co_firstlineno, co.co_qualname)
    cnt = _counts.get(key, 0)
    _counts[key] = cnt + 1
    sk = _sigkey(vals)
    seen = _sigs.setdefault(key, set())
    full = cnt < FULL_PER_FUNC or (sk not in seen and cnt < 4 * MAX_FULL_PER_FUNC and len(seen) < MAX_FULL_PER_FUNC)
    seen.add(sk)
    pstates = []
    for a, v in vals:
        ps = _path_state(v)
        if ps:
            pstates.append(ps)
    ent = {"uid": uid, "key": key, "vals": vals, "free": free, "gen": bool(co.co_flags & 0x20 or co.co_flags & 0x200),
           "pstates": pstates, "full": full, "t": time.time()}
    # provenance must be read now: later returns can reuse the same objects
    prov = {}
    for a, v in vals + free:
        t = type(v)
        if _trivial(v):
            continue
        if t.__name__ == "ndarray":
            h = _arr_hash(v) if v.dtype.kind != "O" and v.size <= 20_000_000 else None
            p = _hprov.get(h) if h else None
        else:
            p = _prov.get(id(v))
        if p is not None:
            prov[a] = p
    ent["prov"] = prov
    nb = 0
    for a, v in vals:
        nb += getattr(v, "nbytes", 0) if type(v).__name__ == "ndarray" else 0
    ent["nbytes"] = nb
    _lru[uid] = ent
    _state["lru_bytes"] = _state.get("lru_bytes", 0) + nb
    while len(_lru) > LRU_N or (_state["lru_bytes"] > LRU_BYTES and len(_lru) > 1):
        _, old_ent = _lru.popitem(last=False)
        _state["lru_bytes"] -= old_ent.get("nbytes", 0)
    return ent


def _materialize(uid, depth=0, why="target"):
    if uid in _materialized or depth > 40:
        return True
    ent = _lru.get(uid)
    if ent is None:
        return False
    _materialized.add(uid)
    prev_key, prev_cons = _budget["key"], _budget.get("cons")
    _budget["key"], _budget["cons"] = ent["key"], uid
    try:
        return _materialize_inner(uid, ent, depth, why)
    finally:
        _budget["key"], _budget["cons"] = prev_key, prev_cons


def _materialize_inner(uid, ent, depth, why):
    args = {}
    for a, v in ent["vals"]:
        try:
            args[a] = val(v, name=a)
        except Exception as e:
            args[a] = {"k": "opaque", "cls": type(v).__name__, "err": type(e).__name__}
        if a in ent["prov"] and "from" not in args[a]:
            args[a]["from"] = list(ent["prov"][a])
    free = {}
    for a, v in ent["free"]:
        try:
            free[a] = val(v, name=a)
        except Exception as e:
            free[a] = {"k": "opaque", "cls": type(v).__name__, "err": type(e).__name__}
        if a in ent["prov"] and "from" not in free[a]:
            free[a]["from"] = list(ent["prov"][a])
    deps = set()

    def scan(r):
        if isinstance(r, dict):
            if "from" in r:
                deps.add(r["from"][0])
            if "written_by" in r:
                deps.add(r["written_by"])
            for vv in r.values():
                if isinstance(vv, (dict, list)):
                    scan(vv)
        elif isinstance(r, list):
            for vv in r:
                scan(vv)
    scan(args); scan(free)
    missing = []
    for d in sorted(deps):
        if d != uid and not _materialize(d, depth + 1, "producer"):
            missing.append(d)
    rel, line, qn = ent["key"]
    rec = {"kind": "call", "uid": uid, "file": rel, "line": line, "qualname": qn, "argnames": [a for a, _ in ent["vals"]],
           "args": args, "role": why, "via_test": TEST, "proc": PROC_UID, "generator": ent["gen"]}
    if free:
        rec["free"] = free
    if missing:
        rec["missing_producers"] = missing
    if ent.get("ret") is not None:
        rec["ret"] = ent["ret"]
    if ent.get("writes"):
        rec["writes"] = ent["writes"]
    if ent.get("self_product"):
        rec["self_product"] = True
    _emit(rec)
    return True


def _short(v):
    np = _np()
    t = type(v)
    if np is not None and t is np.ndarray:
        return {"t": "ndarray", "shape": list(v.shape), "dtype": str(v.dtype)}
    if v is None or t in (bool, int, float):
        return {"t": t.__name__, "v": v if t is not float or (v == v and abs(v) != float("inf")) else repr(v)}
    if t is str:
        return {"t": "str", "n": len(v)}
    if t in (list, tuple, dict, set):
        return {"t": t.__name__, "n": len(v)}
    return {"t": t.__module__ + "." + t.__qualname__}


def _ret(ent, value):
    uid = ent["uid"]
    try:
        if not ent["gen"]:
            _register(uid, value)
        vals = ent["vals"]
        name = ent["key"][2].rsplit(".", 1)[-1]
        if vals and vals[0][0] == "self" and "." in ent["key"][2] and (not name.startswith("__") or name in
                                                                         ("__init__", "__call__", "__enter__", "__setitem__")):
            obj = vals[0][1]
            if not _trivial(obj) and getattr(type(obj), "__module__", "") != "builtins":
                _prov[id(obj)] = (uid, [["self"]])
                _keep.append(obj)
                ent["self_product"] = True
    except Exception:
        pass
    ent["ret"] = _short(value)
    writes = []
    for ps in ent["pstates"]:
        kind, s, before = ps
        try:
            if kind == "dir":
                for f in os.listdir(s)[:500]:
                    fp = os.path.join(s, f)
                    try:
                        st = os.stat(fp)
                    except OSError:
                        continue
                    if before.get(fp) != (st.st_mtime_ns, st.st_size) and os.path.isfile(fp):
                        _written[os.path.realpath(fp)] = uid
                        writes.append(fp)
            elif os.path.isfile(s):
                st = os.stat(s)
                if kind == "none" or before != (st.st_mtime_ns, st.st_size):
                    _written[os.path.realpath(s)] = uid
                    writes.append(s)
        except Exception:
            pass
    if writes:
        ent["writes"] = writes
        try:
            with open(os.path.join(OUTD, "writes.jsonl"), "a") as fh:
                for w in writes:
                    fh.write(json.dumps({"path": os.path.realpath(w), "uid": uid}) + "\n")
        except Exception:
            pass
    if ent["full"]:
        _materialize(uid)


def _prof(frame, event, arg):
    if _busy():
        return
    if event == "call":
        co = frame.f_code
        rel = _info(co.co_filename)
        if rel is None:
            return
        if co.co_flags & 0x2A0 and frame.f_lasti > 0:  # generator/coroutine resumption, not a new call
            return
        _tl.busy = True
        try:
            with _lock:
                ent = _call(frame, co, rel)
            _pending[id(frame)] = ent
        except Exception:
            pass
        finally:
            _tl.busy = False
    elif event == "return":
        ent = _pending.pop(id(frame), None)
        if ent is None:
            return
        _tl.busy = True
        try:
            with _lock:
                _ret(ent, arg)
        except Exception:
            pass
        finally:
            _tl.busy = False


# ------------------------------------------------------------------------------------------------ process
class _TeeIn(io.TextIOBase):
    def __init__(self, base):
        self._b = base
        self.cap = []
        self.buffer = _TeeBin(getattr(base, "buffer", None), self.cap) if getattr(base, "buffer", None) is not None else None

    def read(self, n=-1):
        s = self._b.read(n)
        self.cap.append(s.encode("utf-8", "surrogateescape") if isinstance(s, str) else s)
        return s

    def readline(self, n=-1):
        s = self._b.readline(n)
        self.cap.append(s.encode("utf-8", "surrogateescape"))
        return s

    def __iter__(self):
        return iter(self.readline, "")

    def fileno(self):
        return self._b.fileno()

    def isatty(self):
        return False

    @property
    def encoding(self):
        return getattr(self._b, "encoding", "utf-8")


class _TeeBin(io.RawIOBase):
    def __init__(self, base, cap):
        self._b, self.cap = base, cap

    def read(self, n=-1):
        s = self._b.read(n)
        self.cap.append(s)
        return s

    def readline(self, n=-1):
        s = self._b.readline(n)
        self.cap.append(s)
        return s

    def readable(self):
        return True


PROC_UID = None


def _load_writes():
    p = os.path.join(OUTD, "writes.jsonl")
    if os.path.exists(p):
        try:
            for line in open(p):
                j = json.loads(line)
                _written[j["path"]] = j["uid"]
        except Exception:
            pass


def _proc_end(rec, tee):
    if tee is not None and tee.cap:
        data = b"".join(c for c in tee.cap if c)
        if data:
            rec["stdin"] = {"sha": _blob(data), "n": len(data)}
            _emit({"kind": "proc_stdin", "uid": rec["uid"], "stdin": rec["stdin"]})


def install():
    global PROC_UID
    if os.environ.get("PM5_TRACE_OFF"):
        return
    _tl.busy = True
    try:
        _load_writes()
        PROC_UID = _uid()
        argv = list(sys.argv)
        rec = {"kind": "proc", "uid": PROC_UID, "pid": os.getpid(), "ppid": os.getppid(), "cwd": os.getcwd(),
               "via_test": TEST, "argv_raw": argv[:200], "executable": sys.executable,
               "flags": {"isolated": bool(sys.flags.isolated)}}
        _emit(rec)
        tee = None
        try:
            if sys.stdin is not None and not sys.stdin.isatty():
                tee = _TeeIn(sys.stdin)
                sys.stdin = tee
        except Exception:
            tee = None
        import atexit
        atexit.register(_proc_end, rec, tee)
        # argv is complete only after the interpreter parsed its own options: record it at first package call
        _state["argv_pending"] = rec
    finally:
        _tl.busy = False
    sys.setprofile(_prof)
    threading.setprofile(_prof)


def argv_record():
    """Called lazily: describe sys.argv entries (paths with snapshots) once the main script is known."""
    rec = _state.pop("argv_pending", None)
    if rec is None:
        return
    _tl.busy = True
    try:
        main = sys.modules.get("__main__")
        mf = getattr(main, "__file__", None)
        _emit({"kind": "proc_argv", "uid": rec["uid"], "argv": [val(a, want_prov=False) for a in sys.argv[:200]],
               "main_file": _info(mf) if mf else None, "main_path": mf, "cwd": os.getcwd()})
    finally:
        _tl.busy = False


_real_prof = _prof


def _prof_first(frame, event, arg):
    if event == "call" and "argv_pending" in _state and not _busy():
        if _info(frame.f_code.co_filename) is not None:
            argv_record()
    return _real_prof(frame, event, arg)


_prof = _prof_first

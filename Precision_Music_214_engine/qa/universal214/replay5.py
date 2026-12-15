"""Replay of traced legacy calls on a NEW input (tracer v5 records; worker side).

A target call record names a package function and, for each argument, its serialized value and where the value
came from (``from``: part of the result of an earlier package call; ``written_by``: a file an earlier call wrote).
To run the function on the current input the replay

1. replaces the test's audio by the input: arrays that the trace saw being passed as audio (by parameter name, or
   with the same content as such an array), audio files, WAV bytes and sample-rate values;
2. recomputes every value that came from another package call by re-running that call (recursively, memoized,
   including object state built by ``__init__`` and later method calls) on the input;
3. maps paths consistently: audio files to the input (converted to the extension the test used), files written by
   producers to where the replayed producer wrote them, small fixture files and folders restored from their
   snapshot (audio paths inside JSON remapped to the input), new output paths to a fresh sandbox location;
4. keeps every other value as recorded (JSON literal or content-addressed blob).

``plan()`` decides statically whether any of this makes the call input-derived; ``Replay.call_target()`` performs
it.  Nothing here writes outside the replay's sandbox directory.
"""
import collections
import copy
import fractions
import decimal
import importlib
import inspect
import io
import json
import os
import pickle
import re

import numpy as np

SR_NAMES = {"sr", "fs", "rate", "sample_rate", "samplerate", "sampling_rate", "sample_rate_hz", "sr_hz", "fs_hz",
            "fs_out", "sr_out", "target_sr", "source_rate", "rate_hz"}
SR_VALUES = {8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000, 176400, 192000}
NOT_SR = {"n", "size", "length", "nfft", "n_fft", "hop", "win", "window", "count", "frames", "seed", "limit",
          "max_frames", "samples", "n_samples", "max_samples", "budget", "max_cells", "max_states", "replicates"}
AUDIO_NAMES = {"x", "y", "z", "audio", "signal", "sig", "samples", "data", "mono", "wave", "waveform", "buf", "buffer",
               "frames", "block", "mix", "src_audio", "audio_data", "pcm", "track", "input_signal", "left", "right",
               "dry", "wet", "ref", "reference", "source", "target", "stereo", "lr", "st", "master", "stem", "stems",
               "clip", "segment", "a", "b", "s", "sources", "tracks", "original", "processed", "candidate", "render",
               "rendered", "output", "out_audio", "input_audio", "xs", "ys", "channel", "channels_data", "vocal",
               "voice", "speech", "music", "drums", "bass", "noise", "noisy", "clean"}
AUDIO_EXT = {".wav", ".wave", ".flac", ".mp3", ".aif", ".aiff", ".ogg", ".opus", ".m4a", ".aac", ".w64", ".caf"}


class Unbound(Exception):
    pass


class NativeRefused(Unbound):
    """A recorded object owns a native resource; only its producer can recreate it."""


class NotApplicable(Exception):
    pass


class ProducerFailed(Exception):
    def __init__(self, uid, qualname, err):
        super().__init__("%s (%s) raised %s" % (qualname, uid, err))
        self.uid, self.qualname, self.err = uid, qualname, err


def audio_name(n):
    n = (n or "").lower()
    return n in AUDIO_NAMES or n.endswith(("_audio", "_signal", "_wav", "_pcm", "_samples", "_mix", "_stem"))


def collect_audio_shas(records):
    """Content hashes of arrays that the trace saw being passed as audio (parameter name), over all records."""
    shas = set()

    def walk(name, vr):
        if not isinstance(vr, dict):
            return
        k = vr.get("k")
        if k == "arr" and vr.get("h") and vr.get("audio_like") and audio_name(name):
            shas.add(vr["h"])
        elif k in ("list", "tuple") and audio_name(name):
            for e in vr.get("items", []):
                walk(name, e)
        elif k == "dict":
            for kv in vr.get("items", []):
                if isinstance(kv, list) and len(kv) == 2 and isinstance(kv[0], dict) and kv[0].get("k") == "lit":
                    walk(str(kv[0].get("v")), kv[1])
        elif k == "obj":
            for an, av in (vr.get("attrs") or {}).items():
                walk(an, av)
    for r in records.values():
        for n, vr in (r.get("args") or {}).items():
            walk(n, vr)
        for n, vr in (r.get("free") or {}).items():
            walk(n, vr)
    return shas


class Ctx:
    """What the replay needs from the worker (input data, sandbox, module import)."""

    def __init__(self, pkg, blobs, sr, frames_fn, mono_fn, in_path_fn, tmp_dir_fn, import_rel, nfr, nch, wav_path,
                 orig_path=None):
        self.pkg, self.blobs, self.sr = pkg, blobs, sr
        self.frames, self.mono, self.in_path, self.tmp_dir, self.import_rel = frames_fn, mono_fn, in_path_fn, tmp_dir_fn, import_rel
        self.nfr, self.nch, self.wav_path, self.orig_path = nfr, nch, wav_path, orig_path
        self._conv = {}

    def blob(self, sha):
        p = os.path.join(self.blobs, sha[:2], sha)
        if not os.path.exists(p):
            raise Unbound("recorded value %s… is not in the blob store" % sha[:10])
        with open(p, "rb") as fh:
            return fh.read()

    def input_as(self, ext, info=None):
        """The input as an audio file with extension ext (converted once, cached)."""
        ext = (ext or ".wav").lower()
        if ext in (".wav", ".wave") and not info:
            return self.wav_path
        if self.orig_path and self.orig_path.lower().endswith(ext) and not info:
            return self.orig_path
        key = (ext, json.dumps(info, sort_keys=True) if info else None)
        if key in self._conv:
            return self._conv[key]
        d = self.tmp_dir()
        p = os.path.join(d, "input" + ext)
        x = np.asarray(self.frames(), dtype=np.float64)
        import soundfile as sf
        sub = None
        if info and info.get("subtype") and ext in (".wav", ".wave", ".flac", ".aif", ".aiff", ".w64", ".caf"):
            sub = info["subtype"]
        fmt = {".wav": "WAV", ".wave": "WAV", ".flac": "FLAC", ".aif": "AIFF", ".aiff": "AIFF", ".ogg": "OGG",
               ".w64": "W64", ".caf": "CAF"}.get(ext)
        try:
            if fmt:
                try:
                    sf.write(p, np.clip(x, -1, 1), self.sr, format=fmt, subtype=sub)
                except Exception:
                    sf.write(p, np.clip(x, -1, 1), self.sr, format=fmt)
            else:
                import subprocess
                subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", self.wav_path, p], check=True,
                               timeout=120)
        except Exception as e:
            raise Unbound("the input could not be converted to %s (%s)" % (ext, type(e).__name__))
        self._conv[key] = p
        return p

    def wav_bytes_like(self, original):
        """The input encoded as WAV bytes in the sample format of the recorded WAV bytes."""
        import soundfile as sf
        sub = "PCM_16"
        try:
            info = sf.info(io.BytesIO(original))
            sub = info.subtype
        except Exception:
            m = re.search(rb"fmt ", original[:256])
            if m:
                i = m.start() + 8
                fmt_tag = int.from_bytes(original[i:i + 2], "little")
                bits = int.from_bytes(original[i + 14:i + 16], "little")
                sub = "FLOAT" if fmt_tag == 3 and bits == 32 else "DOUBLE" if fmt_tag == 3 else {8: "PCM_U8", 16: "PCM_16", 24: "PCM_24", 32: "PCM_32"}.get(bits, "PCM_16")
        buf = io.BytesIO()
        try:
            sf.write(buf, np.clip(np.asarray(self.frames(), dtype=np.float64), -1, 1), self.sr, format="WAV", subtype=sub)
        except Exception:
            sf.write(buf, np.clip(np.asarray(self.frames(), dtype=np.float64), -1, 1), self.sr, format="WAV", subtype="PCM_16")
        return buf.getvalue(), sub


def navigate(value, path):
    for step in path or []:
        kind, key = step[0], (step[1] if len(step) > 1 else None)
        if kind == "i":
            value = value[key]
        elif kind == "k":
            if isinstance(value, dict) and key not in value and str(key) in value:
                key = str(key)
            value = value[key]
        elif kind == "a":
            value = getattr(value, key)
        elif kind == "self":
            pass
        else:
            raise Unbound("unknown provenance step %r" % (step,))
    return value


def _sig_bind(fn, names, values):
    """Positional/keyword split for recorded argument names."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        params = None
    pos, varargs, kwargs, varkw = [], [], {}, {}
    for name in names:
        if name not in values:
            continue
        v = values[name]
        kind = params[name].kind if params is not None and name in params else inspect.Parameter.POSITIONAL_OR_KEYWORD
        if kind == inspect.Parameter.VAR_POSITIONAL:
            varargs = list(v) if isinstance(v, (list, tuple)) else []
        elif kind == inspect.Parameter.VAR_KEYWORD:
            varkw = dict(v) if isinstance(v, dict) else {}
        elif kind == inspect.Parameter.POSITIONAL_ONLY or (params is None):
            pos.append(v)
        else:
            kwargs[name] = v
    kwargs.update(varkw)
    return pos + varargs, kwargs


class Replay:
    def __init__(self, records, ctx, audio_shas, max_depth=60):
        self.recs, self.ctx, self.audio_shas = records, ctx, audio_shas
        self.max_depth = max_depth
        self.memo = {}          # uid -> result (or instance)
        self.pathmap = {}       # original path -> sandbox path
        self.notes = collections.OrderedDict()
        self.root = None
        self.ran = []           # producer uids actually executed
        self._plan = {}
        self._cons = []         # stack of consumer call uids (provenance must point to earlier calls)
        self._active = set()

    # ------------------------------------------------------------------------------------------- planning
    def plan_call(self, uid, depth=0):
        """'strong' (audio samples/files/bytes reach the call), 'weak' (only sample rate), or None."""
        if uid in self._plan:
            return self._plan[uid]
        self._plan[uid] = None  # cycle guard
        r = self.recs.get(uid)
        if r is None or depth > self.max_depth:
            return None
        lv = None
        for n, vr in list((r.get("args") or {}).items()) + list((r.get("free") or {}).items()):
            lv = _max(lv, self.plan_val(n, vr, depth, uid))
        self._plan[uid] = lv
        return lv

    def _subst_array(self, name, vr):
        """True when this recorded array is the test's audio (to be replaced by the input)."""
        if vr.get("k") != "arr":
            return False
        if vr.get("audio_named") or (vr.get("h") and vr["h"] in self.audio_shas):
            return True
        if not vr.get("audio_like"):
            shape = vr.get("shape") or []
            return len(shape) == 1 and 16 <= shape[0] and vr.get("dtype", "").startswith("float") and \
                (name or "").lower() in ("x", "y", "audio", "signal", "samples", "mono")
        if not vr.get("sha") and not vr.get("recompute_only") and not vr.get("over_budget"):
            return True  # large (> 8 MB) audio-shaped array: always the test's audio
        return audio_name(name)

    def _from_ok(self, vr, cons):
        return "from" in vr and vr["from"][0] in self.recs and _before(vr["from"][0], cons)

    def _wb_ok(self, vr, cons):
        return vr.get("written_by") in self.recs and _before(vr["written_by"], cons)

    def plan_val(self, name, vr, depth=0, cons=None):
        if not isinstance(vr, dict):
            return None
        k = vr.get("k")
        if self._from_ok(vr, cons):
            p = self.plan_call(vr["from"][0], depth + 1)
            if p:
                return p
            if k == "arr" and self._subst_array(name, vr):
                return "strong"
        if k == "arr":
            if "from" in vr and not self._from_ok(vr, cons) and vr.get("audio_like") and not vr.get("sha"):
                return "strong"
            return "strong" if self._subst_array(name, vr) else None
        if k == "path":
            if self._wb_ok(vr, cons):
                p = self.plan_call(vr["written_by"], depth + 1)
                if p:
                    return p
            if vr.get("pkg_rel"):
                return None
            if vr.get("kind") == "file" and vr.get("ext") in AUDIO_EXT:
                return "strong"
            if vr.get("kind") == "file" and vr.get("ext") == ".json" and vr.get("sha"):
                try:
                    if _json_has_audio(json.loads(self.ctx.blob(vr["sha"]))):
                        return "strong"
                except Exception:
                    pass
            if vr.get("kind") == "dir":
                return "strong" if any(f.get("ext") in AUDIO_EXT for f in (vr.get("snap") or {}).get("files", [])) else None
            return None
        if k == "bytes":
            return "strong" if vr.get("wav") else None
        if k == "lit":
            v = vr.get("v")
            if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) == v and int(v) in SR_VALUES and \
                    (name.lower() in SR_NAMES or name.lower() not in NOT_SR):
                return "weak"
            return None
        lv = None
        if k in ("list", "tuple", "set", "frozenset"):
            for e in vr.get("items", []):
                lv = _max(lv, self.plan_val(name, e, depth + 1, cons))
        elif k == "dict":
            for kv in vr.get("items", []):
                kn = str(kv[0].get("v")) if isinstance(kv[0], dict) and kv[0].get("k") == "lit" else name
                lv = _max(lv, self.plan_val(kn, kv[1], depth + 1, cons))
        elif k == "obj":
            for an, av in (vr.get("attrs") or {}).items():
                lv = _max(lv, self.plan_val(an, av, depth + 1, cons))
        elif k == "bound":
            lv = self.plan_val("self", vr.get("self"), depth + 1, cons)
        elif k == "func" and vr.get("free"):
            for fn_, fv in vr["free"].items():
                lv = _max(lv, self.plan_val(fn_, fv, depth + 1, cons))
        return lv

    # ------------------------------------------------------------------------------------------- values
    def sandbox(self):
        if self.root is None:
            self.root = self.ctx.tmp_dir()
        return self.root

    def map_path(self, s, kind="new"):
        s = os.fspath(s)
        if s in self.pathmap:
            return self.pathmap[s]
        best = None
        for o, m in self.pathmap.items():
            if (s.startswith(o.rstrip("/") + "/")) and (best is None or len(o) > len(best[0])):
                best = (o, m)
        if best:
            p = os.path.join(best[1], os.path.relpath(s, best[0]))
        else:
            base = os.path.basename(s.rstrip("/")) or "p"
            p = os.path.join(self.sandbox(), "f%d" % len(self.pathmap), base)
        if kind == "dir":
            os.makedirs(p, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
        self.pathmap[s] = p
        return p

    def note(self, name, how):
        if how and name not in self.notes:
            self.notes[name] = how

    def value(self, name, vr, depth=0, top=False):
        if depth > self.max_depth:
            raise Unbound("provenance chain deeper than %d" % self.max_depth)
        k = vr.get("k")
        cons = self._cons[-1] if self._cons else None
        if "from" in vr and not self._from_ok(vr, cons) and k == "arr" and vr.get("audio_like") and not vr.get("sha"):
            # recorded as coming from a later pass-through call (a validator returning its argument): the test's audio
            return self._input_array(name, vr, None)
        if self._from_ok(vr, cons):
            uid, path = vr["from"]
            lvl = self.plan_call(uid, depth + 1)
            if not lvl and k == "arr" and self._subst_array(name, vr):
                return self._input_array(name, vr, "test audio generated by %s replaced by the input" % self.recs[uid]["qualname"])
            stored = vr.get("sha") or k in ("lit", "list", "tuple", "dict", "set", "frozenset", "pickle", "obj", "dill",
                                              "npscalar", "fraction", "decimal", "float", "bigint", "complex")
            if not (lvl or not stored) and k in ("pickle", "obj", "dill"):
                try:
                    return self.value(name, {kk: vv for kk, vv in vr.items() if kk != "from"}, depth + 1)
                except NativeRefused:
                    lvl = lvl or "native"   # a stored object holding a native handle: its producer recreates it
            if lvl or not stored:
                res = self.run_producer(uid, depth + 1)
                try:
                    v = navigate(res, path)
                except (KeyError, IndexError, AttributeError, TypeError) as e:
                    raise Unbound("producer result has no %s (%s)" % (path, type(e).__name__))
                self.note(name, ("recreated by %s (object holding a native handle)" if lvl == "native" else
                                 "recomputed on the input by %s" if lvl else "recomputed by %s (no input involved)") % self.recs[uid]["qualname"])
                return v
        if k == "lit":
            v = vr.get("v")
            if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) == v and int(v) in SR_VALUES and \
                    (name.lower() in SR_NAMES or name.lower() not in NOT_SR):
                self.note(name, "input sample rate %d Hz" % self.ctx.sr)
                return float(self.ctx.sr) if isinstance(v, float) else int(self.ctx.sr)
            return copy.deepcopy(v)
        if k == "bigint":
            return int(vr["v"])
        if k == "float":
            return float(vr["v"])
        if k == "complex":
            return complex(*vr["v"])
        if k == "fraction":
            return fractions.Fraction(int(vr["v"][0]), int(vr["v"][1]))
        if k == "decimal":
            return decimal.Decimal(vr["v"])
        if k == "blobstr":
            return self.ctx.blob(vr["sha"]).decode("utf-8", "surrogatepass")
        if k == "pathstr":
            return __import__("pathlib").Path(vr["s"])
        if k == "path":
            p = self._path(name, vr, depth)
            return __import__("pathlib").Path(p) if vr.get("cls") == "Path" else p
        if k == "arr":
            if self._subst_array(name, vr):
                return self._input_array(name, vr, None)
            if not vr.get("sha"):
                why = ("it is recomputed only through its producer, which is not available" if vr.get("recompute_only") else
                       "the per-function storage budget was exhausted in the trace" if vr.get("over_budget") else
                       "it was too large to store")
                raise Unbound("argument '%s' (array %s) was recorded as a hash only: %s" % (name, vr.get("shape"), why))
            return np.load(io.BytesIO(self.ctx.blob(vr["sha"])), allow_pickle=False)
        if k in ("arrobj", "npscalar", "pickle"):
            if not vr.get("sha"):
                raise Unbound("argument '%s': %s value not stored" % (name, k))
            try:
                return _SafeUnpickler(io.BytesIO(self.ctx.blob(vr["sha"])), name).load()
            except Unbound:
                raise
            except Exception as e:
                raise Unbound("argument '%s': recorded %s could not be restored (%s: %s)" % (name, vr.get("cls", k), type(e).__name__, str(e)[:80]))
        if k == "dill":
            try:
                import dill
                up = dill.Unpickler(io.BytesIO(self.ctx.blob(vr["sha"])))
                base_find = up.find_class

                def _fc(module, qn, _b=base_find, _n=name):
                    c = _b(module, qn)
                    if isinstance(c, type) and _owns_native(c):
                        raise NativeRefused("argument '%s' contains a %s that owns a native resource (defines __del__); "
                                      "it is recreated only by its producer" % (_n, c.__qualname__))
                    return c
                up.find_class = _fc
                return up.load()
            except Unbound:
                raise
            except Exception as e:
                raise Unbound("argument '%s': recorded %s could not be restored (%s)" % (name, vr.get("cls"), type(e).__name__))
        if k == "bytes":
            if vr.get("wav") and (vr.get("sha") or vr.get("head_sha")):
                b, sub = self.ctx.wav_bytes_like(self.ctx.blob(vr.get("sha") or vr["head_sha"]))
                self.note(name, "input encoded as WAV bytes (%s)" % sub)
                return bytearray(b) if vr.get("cls") == "bytearray" else b
            if not vr.get("sha"):
                raise Unbound("argument '%s' (bytes) was recorded as a hash only (%s)" % (name, "recomputed through its producer" if vr.get("recompute_only") else "storage budget"))
            b = self.ctx.blob(vr["sha"])
            return bytearray(b) if vr.get("cls") == "bytearray" else b
        if k in ("list", "tuple", "set", "frozenset"):
            items = [self.value(name, e, depth + 1) for e in vr.get("items", [])]
            if k == "list":
                return items
            if k == "tuple":
                return tuple(items)
            try:
                return set(items) if k == "set" else frozenset(items)
            except TypeError:
                raise Unbound("argument '%s': set members not hashable after binding" % name)
        if k == "dict":
            out = collections.OrderedDict() if vr.get("cls") == "OrderedDict" else {}
            if vr.get("cls") == "defaultdict":
                fac = self.value(name, vr["factory"], depth + 1) if vr.get("factory") else None
                out = collections.defaultdict(fac)
            for kv in vr.get("items", []):
                kn = str(kv[0].get("v")) if isinstance(kv[0], dict) and kv[0].get("k") == "lit" else name
                kk = self.value(name + "[key]", kv[0], depth + 1)
                try:
                    out[kk] = self.value(kn, kv[1], depth + 1)
                except TypeError:
                    raise Unbound("argument '%s': dict key not hashable" % name)
            return out
        if k == "func":
            return self._func(vr, depth)
        if k == "bound":
            obj = self.value("self", vr["self"], depth + 1)
            return getattr(obj, vr["name"])
        if k == "class":
            return self._resolve(vr.get("module"), vr.get("qualname"), None)
        if k == "builtin":
            mod = vr.get("module") or vr.get("self_mod") or "builtins"
            return self._resolve(mod, vr.get("qualname"), None)
        if k == "module":
            if vr.get("file"):
                return self.ctx.import_rel(vr["file"])
            return importlib.import_module(vr["name"])
        if k == "stream":
            c = vr.get("content")
            v = self.value(name, c, depth + 1) if c else ("" if vr.get("text") else b"")
            return io.StringIO(v) if vr.get("text") else io.BytesIO(v if isinstance(v, (bytes, bytearray)) else b"")
        if k == "obj":
            cls = self._resolve(vr.get("module"), vr.get("qualname"), vr.get("file"))
            self._refuse_native_cls(name, cls)
            try:
                inst = cls.__new__(cls)
            except Exception as e:
                raise Unbound("argument '%s': %s.__new__ failed (%s)" % (name, vr.get("qualname"), type(e).__name__))
            for an, av in (vr.get("attrs") or {}).items():
                v = self.value(an, av, depth + 1)
                try:
                    object.__setattr__(inst, an, v)
                except Exception:
                    try:
                        inst.__dict__[an] = v
                    except Exception:
                        raise Unbound("argument '%s': attribute %s could not be restored" % (name, an))
            return inst
        if k == "opaque":
            raise Unbound("argument '%s' is a %s that was neither serializable nor produced by a package call" % (name, vr.get("cls")))
        raise Unbound("argument '%s': unknown recorded kind %s" % (name, k))

    def _refuse_native_cls(self, name, cls):
        if _owns_native(cls):
            raise NativeRefused("argument '%s' is a %s that owns a native resource (defines __del__); a recorded handle would be a "
                          "stale pointer, so it is recreated only by its producer" % (name, getattr(cls, "__qualname__", cls)))

    def _input_array(self, name, vr, how):
        shape = vr.get("shape") or []
        dt = vr.get("dtype", "float64")
        if dt.startswith(("int", "uint")):
            bits = int(re.sub(r"\D", "", dt) or 16)
            scale = float(2 ** (bits - 1) - 1)
            conv = lambda a: np.clip(np.round(a * scale), -scale - 1, scale).astype(dt)
        else:
            conv = lambda a: a.astype(dt if dt.startswith(("float", "complex")) else "float64")
        nch = self.ctx.nch
        if len(shape) == 1:
            v = conv(self.ctx.mono())
            h = "mono mixdown of the input" if nch > 1 else "input samples"
        elif len(shape) == 2:
            a, b = shape
            if a >= b:
                if b == nch:
                    v, h = conv(self.ctx.frames()), "input frames"
                elif b == 1:
                    v, h = conv(self.ctx.mono()[:, None]), "mono mixdown as (frames, 1)"
                else:
                    raise NotApplicable("argument '%s' needs %d-channel frames; the input has %d channel(s) (no channels are invented)" % (name, b, nch))
            else:
                if a == nch:
                    v, h = conv(np.ascontiguousarray(self.ctx.frames().T)), "input channels-first"
                elif a == 1:
                    v, h = conv(self.ctx.mono()[None, :]), "mono mixdown as (1, frames)"
                else:
                    raise NotApplicable("argument '%s' needs %d channels (channels-first); the input has %d" % (name, a, nch))
        else:
            raise Unbound("argument '%s' of shape %s is not a signal" % (name, shape))
        self.note(name, how or h)
        return v

    def _path(self, name, vr, depth):
        s = vr["s"]
        if vr.get("pkg_rel"):
            return os.path.join(self.ctx.pkg, vr["pkg_rel"])
        wb = vr.get("written_by")
        cons = self._cons[-1] if self._cons else None
        if self._wb_ok(vr, cons) and self.plan_call(wb, depth + 1):
            self.run_producer(wb, depth + 1)
            p = self.map_path(s, "file")
            if not os.path.exists(p):
                raise Unbound("producer %s did not write %s on this input" % (self.recs[wb]["qualname"], os.path.basename(s)))
            self.note(name, "file written on the input by %s" % self.recs[wb]["qualname"])
            return p
        kind = vr.get("kind")
        ext = vr.get("ext") or ""
        if kind == "file" and ext in AUDIO_EXT:
            p = self.ctx.input_as(ext)
            mp = self.map_path(s, "file")
            if not os.path.exists(mp):
                try:
                    os.symlink(p, mp)
                except OSError:
                    import shutil
                    shutil.copyfile(p, mp)
            self.note(name, "input audio file (%s)" % ext)
            return mp
        if kind == "file":
            mp = self.map_path(s, "file")
            if not os.path.exists(mp):
                if not vr.get("sha"):
                    raise Unbound("argument '%s' needs the %s file %s, which was too large to record" % (name, ext or "data", os.path.basename(s)))
                data = self.ctx.blob(vr["sha"])
                if ext == ".json":
                    try:
                        j = json.loads(data)
                        j2, used = self._remap_json(j)
                        if used:
                            self.note(name, "fixture JSON with its audio paths mapped to the input")
                        data = json.dumps(j2).encode()
                    except Exception:
                        pass
                with open(mp, "wb") as fh:
                    fh.write(data)
            return mp
        if kind == "dir":
            mp = self.map_path(s, "dir")
            snap = vr.get("snap") or {}
            for f in snap.get("files", []):
                fp = os.path.join(mp, f["rel"])
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                if os.path.exists(fp):
                    continue
                if f.get("ext") in AUDIO_EXT:
                    import shutil
                    shutil.copyfile(self.ctx.input_as(f["ext"]), fp)
                    self.note(name, "folder with its audio files replaced by the input")
                elif f.get("sha"):
                    with open(fp, "wb") as fh:
                        fh.write(self.ctx.blob(f["sha"]))
            return mp
        p = self.map_path(s, "new")
        # the path did not exist when the recorded call was made; a file left there by an earlier replayed call is removed
        # so this call sees the same state (only inside the replay's own sandbox)
        if (os.path.islink(p) or os.path.isfile(p)) and os.path.realpath(os.path.dirname(p)).startswith(os.path.realpath(self.sandbox())):
            try:
                os.remove(p)
            except OSError:
                pass
        return p

    def _remap_json(self, j):
        used = [False]

        def walk(o):
            if isinstance(o, str) and os.path.splitext(o)[1].lower() in AUDIO_EXT and ("/" in o or os.sep in o):
                used[0] = True
                return self.ctx.input_as(os.path.splitext(o)[1].lower())
            if isinstance(o, str) and o in self.pathmap:
                return self.pathmap[o]
            if isinstance(o, list):
                return [walk(e) for e in o]
            if isinstance(o, dict):
                return {kk: walk(vv) for kk, vv in o.items()}
            return o
        return walk(j), used[0]

    def _resolve(self, module, qualname, file):
        try:
            m = self.ctx.import_rel(file) if file else importlib.import_module(module)
        except Exception as e:
            if module:
                try:
                    m = importlib.import_module(module)
                except Exception:
                    raise Unbound("module %s could not be imported (%s)" % (module or file, type(e).__name__))
            else:
                raise Unbound("module %s could not be imported (%s)" % (file, type(e).__name__))
        if not qualname or "<locals>" in qualname:
            raise Unbound("%s is defined inside a function" % qualname)
        o = m
        for part in qualname.split("."):
            try:
                o = getattr(o, part)
            except AttributeError:
                raise Unbound("%s has no attribute %s" % (getattr(m, "__name__", "?"), qualname))
        return o

    def _func(self, vr, depth):
        qn = vr.get("qualname") or ""
        if ("<locals>" in qn or qn.endswith("<lambda>")) and not vr.get("sha") and vr.get("file"):
            fn = self._rebuild_nested(dict(vr, free=vr.get("free") or {}), depth)
            if fn is not None:
                return fn
            raise Unbound("callback %s is defined inside a function and could not be rebuilt" % qn)
        if ("<locals>" in qn or qn.endswith("<lambda>")) and vr.get("sha"):
            if vr.get("free") and vr.get("file"):
                # rebuild with the module's own code and closure values bound to the input
                fn = self._rebuild_nested(vr, depth)
                if fn is not None:
                    return fn
            try:
                import dill
                up = dill.Unpickler(io.BytesIO(self.ctx.blob(vr["sha"])))
                base_find = up.find_class

                def _fc(module, qn, _b=base_find, _n=name):
                    c = _b(module, qn)
                    if isinstance(c, type) and _owns_native(c):
                        raise NativeRefused("argument '%s' contains a %s that owns a native resource (defines __del__); "
                                      "it is recreated only by its producer" % (_n, c.__qualname__))
                    return c
                up.find_class = _fc
                return up.load()
            except Unbound:
                raise
            except Exception as e:
                raise Unbound("callback %s could not be restored (%s)" % (qn, type(e).__name__))
        if vr.get("file"):
            return self._resolve(None, qn, vr["file"])
        return self._resolve(vr.get("module"), qn, None)

    def _rebuild_nested(self, vr, depth):
        import types
        try:
            mod = self.ctx.import_rel(vr["file"])
        except Exception:
            return None
        code = find_code(mod, vr.get("line"), vr.get("qualname"))
        if code is None:
            return None
        cells = []
        for n in code.co_freevars:
            if n not in vr["free"]:
                return None
            cells.append(types.CellType(self.value(n, vr["free"][n], depth + 1)))
        return types.FunctionType(code, mod.__dict__, code.co_name, None, tuple(cells) or None)

    # ------------------------------------------------------------------------------------------- calls
    def function_of(self, r, depth=0):
        """(callable, is_init, cls) for a record; methods are bound to the replayed self."""
        rel, qn = r["file"], r["qualname"]
        mod = self.ctx.import_rel(rel)
        if "<locals>" in qn:
            code = find_code(mod, r["line"], qn)
            if code is None:
                raise Unbound("nested function %s: code object not found" % qn)
            import types
            cells = []
            free = r.get("free") or {}
            self._cons.append(r["uid"])
            try:
                for n in code.co_freevars:
                    if n not in free:
                        raise Unbound("closure variable '%s' of %s was not recorded" % (n, qn))
                    cells.append(types.CellType(self.value(n, free[n], depth + 1)))
            finally:
                self._cons.pop()
            fn = types.FunctionType(code, mod.__dict__, code.co_name, None, tuple(cells) or None)
            return fn, False, None
        parts = qn.split(".")
        o, parent = mod, None
        for part in parts:
            parent = o
            try:
                o = getattr(o, part)
            except AttributeError:
                raise Unbound("%s: no module attribute %s (defined conditionally or removed at import)" % (rel, qn))
        if inspect.isclass(parent) and len(parts) > 1:
            st = inspect.getattr_static(parent, parts[-1], None)
            if isinstance(st, (staticmethod, classmethod)):
                return o, False, parent
            return o, parts[-1] == "__init__", parent
        return o, False, None

    def bind(self, r, depth=0, fn=None, cls=None):
        self._cons.append(r["uid"])
        try:
            return self._bind(r, depth, fn, cls)
        finally:
            self._cons.pop()

    def _bind(self, r, depth=0, fn=None, cls=None):
        names = r.get("argnames") or []
        args = r.get("args") or {}
        vals = {}
        lens = {}
        for n in names:
            vr = args.get(n)
            if isinstance(vr, dict) and vr.get("k") == "arr" and self._subst_array(n, vr) and vr.get("shape"):
                lens[n] = vr["shape"]
        audio_lens = {s[0] for s in lens.values() if s} | {max(s) for s in lens.values() if len(s) == 2}
        for n in names:
            vr = args.get(n)
            if vr is None:
                raise Unbound("argument '%s' was not recorded" % n)
            if vr.get("k") == "lit" and isinstance(vr.get("v"), int) and not isinstance(vr.get("v"), bool) and \
                    vr["v"] in audio_lens and vr["v"] >= 1024 and "from" not in vr:
                vals[n] = self.ctx.nfr
                self.note(n, "input length (%d frames)" % self.ctx.nfr)
                continue
            vals[n] = self.value(n, vr, depth)
        return vals

    def run_producer(self, uid, depth=0):
        if uid in self.memo:
            return self.memo[uid]
        if uid in self._active:
            raise Unbound("provenance cycle through %s" % self.recs.get(uid, {}).get("qualname", uid))
        self._active.add(uid)
        try:
            return self._run_producer(uid, depth)
        finally:
            self._active.discard(uid)

    def _run_producer(self, uid, depth=0):
        r = self.recs.get(uid)
        if r is None:
            raise Unbound("producer %s not recorded" % uid)
        if r.get("generator"):
            raise Unbound("producer %s is a generator" % r["qualname"])
        fn, is_init, cls = self.function_of(r, depth)
        vals = self.bind(r, depth, fn, cls)
        names = list(r.get("argnames") or [])
        try:
            if is_init:
                inst = cls.__new__(cls)
                rest = [n for n in names if n != "self"]
                a, kw = _sig_bind(cls.__init__, rest, vals)
                cls.__init__(inst, *a, **kw)
                res = inst
            elif names and names[0] == "self" and cls is not None:
                obj = vals["self"]
                bound = getattr(obj, r["qualname"].split(".")[-1])
                a, kw = _sig_bind(bound, names[1:], vals)
                out = bound(*a, **kw)
                res = _SelfOrResult(obj, out)
            else:
                a, kw = _sig_bind(fn, names, vals)
                res = fn(*a, **kw)
        except (Unbound, NotApplicable):
            raise
        except BaseException as e:
            if type(e).__name__ in ("_Timeout", "SandboxRefusal") or isinstance(e, (KeyboardInterrupt, MemoryError)):
                raise
            raise ProducerFailed(uid, r["qualname"], "%s: %s" % (type(e).__name__, str(e)[:160]))
        self.memo[uid] = res
        self.ran.append(uid)
        return res

    def target_callable(self, uid):
        """(callable, args, kwargs) for the target record, after the whole provenance chain ran."""
        r = self.recs[uid]
        fn, is_init, cls = self.function_of(r)
        vals = self.bind(r, 0, fn, cls)
        names = list(r.get("argnames") or [])
        if is_init:
            rest = [n for n in names if n != "self"]
            a, kw = _sig_bind(cls.__init__, rest, vals)
            return cls, a, kw
        if names and names[0] == "self" and cls is not None:
            obj = vals["self"]
            if isinstance(obj, _SelfOrResult):
                obj = obj.obj
            bound = getattr(obj, r["qualname"].split(".")[-1])
            a, kw = _sig_bind(bound, names[1:], vals)
            return bound, a, kw
        a, kw = _sig_bind(fn, names, vals)
        return fn, a, kw


class _SelfOrResult:
    """Result of a method producer: navigation path ["self"] gives the object, any other path the return value."""
    __slots__ = ("obj", "out")

    def __init__(self, obj, out):
        self.obj, self.out = obj, out


_orig_navigate = navigate


def navigate(value, path):  # noqa: F811 - wraps the plain version for method producers
    if isinstance(value, _SelfOrResult):
        if path and path[0] and path[0][0] == "self":
            return _orig_navigate(value.obj, path[1:])
        return _orig_navigate(value.out, path)
    return _orig_navigate(value, path)


def _before(p, c):
    """True when call p happened before call c (same traced process); provenance must point backwards."""
    if not c:
        return True
    pp, _, ps = p.rpartition(".")
    cp, _, cs = c.rpartition(".")
    if pp != cp:
        return False
    try:
        return int(ps) < int(cs)
    except ValueError:
        return False


def _max(a, b):
    order = {None: 0, "weak": 1, "strong": 2}
    return a if order[a] >= order[b] else b


def _json_has_audio(j, depth=0):
    if depth > 6:
        return False
    if isinstance(j, str):
        return os.path.splitext(j)[1].lower() in AUDIO_EXT and ("/" in j)
    if isinstance(j, list):
        return any(_json_has_audio(e, depth + 1) for e in j[:200])
    if isinstance(j, dict):
        return any(_json_has_audio(e, depth + 1) for e in list(j.values())[:200])
    return False


_CODE_CACHE = {}


def find_code(mod, line, qualname):
    path = getattr(mod, "__file__", None)
    if not path:
        return None
    if path not in _CODE_CACHE:
        try:
            with open(path, "rb") as fh:
                _CODE_CACHE[path] = compile(fh.read(), path, "exec", dont_inherit=True)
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


_NATIVE_SAFE = ("builtins", "numpy", "collections", "fractions", "decimal", "datetime", "pathlib", "enum")


def _owns_native(cls):
    """True for a class (outside a short list of known-safe libraries) whose instances run a finaliser."""
    try:
        mro = cls.__mro__
    except Exception:
        return False
    if (getattr(cls, "__module__", "") or "").split(".")[0] in _NATIVE_SAFE:
        return False
    return any("__del__" in vars(c) for c in mro if c is not object)


class _SafeUnpickler(pickle.Unpickler):
    def __init__(self, f, name):
        super().__init__(f)
        self._name = name

    def find_class(self, module, qn):
        c = super().find_class(module, qn)
        if isinstance(c, type) and _owns_native(c):
            raise NativeRefused("argument '%s' contains a %s that owns a native resource (defines __del__); a recorded handle "
                          "would be a stale pointer, so it is recreated only by its producer" % (self._name, c.__qualname__))
        return c

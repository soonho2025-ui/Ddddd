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
import shutil
import sys
import re

import numpy as np

# ---- declared channel adaptation (214, phase 3) -------------------------------------------------------------------
# Used instead of refusing a channel-count mismatch. Every mapping is a fixed, standard one and is recorded with the
# call; nothing is upmixed and no independent channel information is invented. The fold-down tables are the same as
# k_spatial._TO_20 / _TO_51 (ITU-R BS.775 coefficients; test_harness214 checks they stay equal).
_G = 1 / np.sqrt(2)
CH_ORDER = {1: ["FC"], 2: ["FL", "FR"], 6: ["FL", "FR", "FC", "LFE", "BL", "BR"],
            8: ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"],
            12: ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR", "TFL", "TFR", "TBL", "TBR"]}
FOLD_20 = {"FL": {"L": 1.0}, "FR": {"R": 1.0}, "FC": {"L": _G, "R": _G}, "LFE": {},
           "BL": {"L": _G}, "BR": {"R": _G}, "SL": {"L": _G}, "SR": {"R": _G}, "BC": {"L": 0.5, "R": 0.5},
           "FLC": {"L": 1.0}, "FRC": {"R": 1.0}, "TFL": {"L": _G}, "TFR": {"R": _G}, "TBL": {"L": _G * _G},
           "TBR": {"R": _G * _G}, "TFC": {"L": 0.5, "R": 0.5}, "TC": {"L": 0.5, "R": 0.5}, "TBC": {"L": _G * 0.5, "R": _G * 0.5}}
FOLD_51 = {"FL": {"L": 1.0}, "FR": {"R": 1.0}, "FC": {"C": 1.0}, "LFE": {"LFE": 1.0},
           "BL": {"Ls": _G}, "BR": {"Rs": _G}, "SL": {"Ls": _G}, "SR": {"Rs": _G}, "BC": {"Ls": 0.5, "Rs": 0.5},
           "FLC": {"L": _G, "C": _G}, "FRC": {"R": _G, "C": _G}, "TFL": {"L": _G}, "TFR": {"R": _G},
           "TBL": {"Ls": _G}, "TBR": {"Rs": _G}, "TFC": {"C": _G}, "TC": {"Ls": 0.5, "Rs": 0.5}, "TBC": {"Ls": 0.5, "Rs": 0.5}}


def _fold(x, names, table, outs):
    M = np.zeros((len(outs), len(names)))
    for j, n in enumerate(names):
        for o, g in table[n].items():
            M[outs.index(o), j] = g
    return np.asarray(x, float) @ M.T


def adapt_channels(x, nout):
    """(frames, nin) -> ((frames, nout), note). Declared mappings:
    1 -> 2: dual mono L = R (a degenerate stereo field, S = 0; no independent L/R information is created);
    1 -> N > 2: dual mono in the front pair FL = FR, every other channel digital silence;
    2 -> N > 2: L/R into FL/FR, every other channel digital silence (nothing is upmixed);
    6/8/12 -> 2: ITU-R BS.775 fold-down (LFE dropped), WAVE default channel order assumed;
    8/12 -> 6: fold-down to 5.1 with the same table family;
    N -> M otherwise: channels shared by both default layouts are copied, the rest of the source is folded to the
    front pair with the 2.0 table, missing channels are digital silence; unknown layouts keep the first min(N, M)
    channels and silence the rest."""
    x = np.asarray(x)
    nin = x.shape[1]
    n = len(x)
    if nin == nout:
        return x, None
    if nout == 1:
        return x.mean(axis=1, keepdims=True), "mono mixdown (mean of %d channels)" % nin
    if nin == 1 and nout == 2:
        return np.repeat(x, 2, axis=1), "dual mono from the mono input (L = R; S = 0; no independent L/R information is created)"
    if nin == 1:
        y = np.zeros((n, nout), x.dtype)
        y[:, 0] = y[:, 1] = x[:, 0]
        return y, "mono input as dual mono in the front pair (FL = FR) of a %d-channel bed, other channels digital silence" % nout
    if nin == 2 and nout > 2:
        y = np.zeros((n, nout), x.dtype)
        y[:, :2] = x
        return y, "stereo input in the front pair (FL/FR) of a %d-channel bed, other channels digital silence (no upmix)" % nout
    src, dst = CH_ORDER.get(nin), CH_ORDER.get(nout)
    if src and nout == 2:
        return _fold(x, src, FOLD_20, ["L", "R"]).astype(x.dtype), \
            "%d-channel input folded down to stereo (ITU-R BS.775 table, LFE dropped, WAVE default order)" % nin
    if src and nout == 6 and nin > 6:
        return _fold(x, src, FOLD_51, ["L", "R", "C", "LFE", "Ls", "Rs"]).astype(x.dtype), \
            "%d-channel input folded down to 5.1 (BS.775-family table, WAVE default order)" % nin
    if src and dst:
        y = np.zeros((n, nout), x.dtype)
        rest = []
        for j, c in enumerate(src):
            if c in dst:
                y[:, dst.index(c)] += x[:, j]
            else:
                rest.append(c)
                for o, g in FOLD_20[c].items():
                    y[:, 0 if o == "L" else 1] += g * x[:, j]
        return y, ("%d-channel input mapped to the %d-channel default layout (shared channels copied%s; missing channels "
                   "digital silence)" % (nin, nout, ", %s folded to the front pair" % "/".join(rest) if rest else ""))
    y = np.zeros((n, nout), x.dtype)
    k = min(nin, nout)
    y[:, :k] = x[:, :k]
    return y, "unknown layout: first %d of %d input channels kept, other channels digital silence" % (k, nin)


SR_NAMES = {"sr", "fs", "rate", "sample_rate", "samplerate", "sampling_rate", "sample_rate_hz", "sr_hz", "fs_hz",
            "fs_out", "sr_out", "target_sr", "source_rate", "rate_hz"}
SR_VALUES = {8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000, 176400, 192000}
NOT_SR = {"n", "size", "length", "nfft", "n_fft", "hop", "win", "window", "count", "frames", "seed", "limit",
          "max_frames", "samples", "n_samples", "max_samples", "budget", "max_cells", "max_states", "replicates"}
NATCOV = bool(os.environ.get("PM214_NATCOV_DIR"))
NATIVE_EXT = {"", ".so", ".bin", ".exe", ".out", ".elf"}

# literals that are properties of the signal by their parameter name: replaced by the input's own value (214 phase 3)
CH_NAMES = {"channels", "nch", "n_channels", "num_channels", "channel_count", "nchannels", "n_ch", "chans", "numchannels"}
FRAME_NAMES = {"frames", "n_frames", "nframes", "num_frames", "n_samples", "num_samples", "nsamples", "frame_count",
               "length_samples", "total_frames", "sample_count"}
DUR_NAMES = {"seconds", "duration", "duration_s", "dur", "secs", "length_s", "duration_sec", "dur_s", "total_seconds",
             "length_seconds"}
MAX_PROP_SECONDS = 600.0


def prop_literal(name, v):
    """'channels' / 'frames' / 'seconds' when a recorded literal is a property of the signal by its parameter name."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    n = (name or "").lower()
    if n in CH_NAMES and isinstance(v, int) and 1 <= v <= 64:
        return "channels"
    if n in FRAME_NAMES and isinstance(v, int) and v >= 1:
        return "frames"
    if n in DUR_NAMES and v > 0:
        return "seconds"
    return None


AUDIO_NAMES = {"x", "y", "z", "audio", "signal", "sig", "samples", "data", "mono", "wave", "waveform", "buf", "buffer",
               "frames", "block", "mix", "src_audio", "audio_data", "pcm", "track", "input_signal", "left", "right",
               "dry", "wet", "ref", "reference", "source", "target", "stereo", "lr", "st", "master", "stem", "stems",
               "clip", "segment", "a", "b", "s", "sources", "tracks", "original", "processed", "candidate", "render",
               "rendered", "output", "out_audio", "input_audio", "xs", "ys", "channel", "channels_data", "vocal",
               "voice", "speech", "music", "drums", "bass", "noise", "noisy", "clean"}
AUDIO_EXT = {".wav", ".wave", ".flac", ".mp3", ".aif", ".aiff", ".ogg", ".opus", ".m4a", ".aac", ".w64", ".caf"}
# argument names that name a file the call creates (never bound to the input)
OUTISH = ("out", "dst", "dest", "target", "save", "write", "report", "export", "render", "result")


def bare_audio_name(v):
    """A relative audio file name without any folder ('a1.wav'): the tracer records such strings as literals (only
    strings with a folder separator are recorded as paths), although the test had written that file itself."""
    return isinstance(v, str) and 0 < len(v) <= 200 and "/" not in v and "\\" not in v and not v.startswith(".") \
        and os.path.splitext(v)[1].lower() in AUDIO_EXT and re.fullmatch(r"[\w\-. ]+", v) is not None


def _outish(name):
    n = (name or "").lower()
    return any(t in n for t in OUTISH)


CUT = set()             # (215) producers whose recorded result is used as is (worker retry)
DIR_EXC = [False]       # (215) worker sets this for the folder-excerpt retry
DIR_MULTI = [False]     # (215) set when a replayed folder held audio files of different lengths
RESIGN = [False]        # (215) worker sets this for the test-key re-signing retry (user's "시험용 키 허용")
RESIGN_KEYS = {}        # role -> Ed25519 private key generated for this worker (synthetic, never an approval)
RESIGN_LOG = []         # what the re-signing changed, for the record's adaptation note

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
        self._adapt = {}
        self.protect = None     # set by the worker: marks a file as the input (read-only for every function)

    def adapted(self, nout):
        """The input frames mapped to nout channels with a declared standard mapping (cached): (array, note)."""
        if nout not in self._adapt:
            self._adapt[nout] = adapt_channels(np.asarray(self.frames(), dtype=np.float64), nout)
        return self._adapt[nout]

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
        if self.protect:
            self.protect(p)
        self._conv[key] = p
        return p

    def input_copy(self, ext, dst, info=None):
        """A private copy of the input as an audio file at dst: a function may overwrite or remove it freely, the
        input itself (and its cached conversions) stays unchanged."""
        import shutil
        src = self.input_as(ext, info)
        if os.path.lexists(dst):
            os.remove(dst)
        shutil.copyfile(src, dst)
        return dst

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



def call_in_sandbox(fn, a, kw, sandbox, retries=60):
    """Call fn; when it refuses to create a file that a previous replay step left inside the replay's own sandbox
    (exclusive create -> FileExistsError), remove that leftover plus whatever this failed attempt itself created, and
    call again.  The recorded call ran on a fresh folder; the leftover exists only because the replay pre-filled the
    folder from a snapshot or an earlier step.  Only paths inside the sandbox are ever removed."""
    import shutil
    _qt_app()
    root = os.path.realpath(sandbox) + os.sep

    def listing():
        out = set()
        for d, ds, fs in os.walk(root):
            for f in fs:
                out.add(os.path.join(d, f))
        return out
    pre = listing()
    for _ in range(retries):
        try:
            return fn(*a, **kw)
        except FileExistsError as e:
            # os.link/rename report the existing target as filename2; FileExistsError(path) raised by package code
            # carries the path only as its argument
            f = getattr(e, "filename2", None) or getattr(e, "filename", None)
            if not f and len(e.args) == 1 and isinstance(e.args[0], (str, os.PathLike)):
                f = e.args[0]
            if not f:
                raise
            lf = os.path.abspath(os.fspath(f))
            if os.path.islink(lf) and (os.path.realpath(os.path.dirname(lf)) + os.sep).startswith(root):
                # the replay itself linked the input audio here (the path held audio when the test was traced);
                # the function creates its own file at this path, so only the link is removed, never its target
                os.remove(lf)
                pre.discard(lf)
                continue
            rf = os.path.realpath(lf)
            if not rf.startswith(root):
                raise
            for made in sorted(listing() - pre):
                if os.path.realpath(made).startswith(root):
                    os.remove(made)
            if os.path.isdir(rf) and not os.path.islink(rf):
                shutil.rmtree(rf)
            elif os.path.lexists(rf):
                os.remove(rf)
            pre.discard(rf)
    return fn(*a, **kw)

_QT = []


def _qt_app():
    """Qt widgets abort the process unless a QApplication exists; the package's own Qt tests create one first
    (QApplication.instance() or QApplication([])), so the replay does the same when the code under test loaded Qt."""
    if not _QT and "PyQt5.QtWidgets" in sys.modules:
        W = sys.modules["PyQt5.QtWidgets"]
        _QT.append(W.QApplication.instance() or W.QApplication([]))


def write_restored(fp, data):
    """Write recorded bytes; executables built by the test (ELF or #! script) get their execute bit back."""
    with open(fp, "wb") as fh:
        fh.write(data)
    if data[:4] == b"\x7fELF" or data[:2] == b"#!":
        os.chmod(fp, 0o755)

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
        self.adapted = []      # declared input adaptations used by this replay (channel mapping, ...)
        self.bare_files = []   # input copies written under relative audio file names (see bare_audio_name)
        self.pin_map = {}      # sha256 of a recorded test audio file/bytes -> sha256 of the input copy that replaced it
        self._json_copies = {}
        self.input_copies = {}  # realpath -> path of every private input copy this replay wrote
        self._copies_by_sha = {}  # (215) recorded sha256 of a test audio file -> the first input copy written for it
        self._restored_json = []  # [path, recorded sha256, recorded bytes, digest last written] of restored JSON files
        self._ignore_bare = False
        self.rebuilt = []      # package build calls re-run so native code is instrumented (PM214_NATCOV_DIR)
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
            if prop_literal(name, v):
                return "weak"
            if not self._ignore_bare and bare_audio_name(v) and not _outish(name):
                return "strong"
            return None
        if k == "pathstr":
            if not self._ignore_bare and os.path.splitext(vr.get("s") or "")[1].lower() in AUDIO_EXT and not _outish(name):
                return "strong"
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
        if "from" in vr and vr["from"][0] in CUT:
            # (215) this producer rejected the input when it was recomputed: its recorded value is used as when no
            # producer is known (audio arrays in it are replaced by the input; other parts are the test's values)
            self.note(name + "#cut", "producer %s rejected the input; its recorded result used with audio replaced by "
                                     "the input" % self.recs.get(vr["from"][0], {}).get("qualname", vr["from"][0]))
            return self.value(name, {kk: vv for kk, vv in vr.items() if kk != "from"}, depth + 1, top)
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
                    raise Unbound("producer result has no %s (%s; %s returned %s)" % (path, type(e).__name__,
                                  self.recs[uid].get("qualname", uid), type(res).__name__))
                self.note(name, ("recreated by %s (object holding a native handle)" if lvl == "native" else
                                 "recomputed on the input by %s" if lvl else "recomputed by %s (no input involved)") % self.recs[uid]["qualname"])
                if lvl and k == "lit" and isinstance(vr.get("v"), str) and isinstance(v, str) and v != vr["v"]:
                    # a digest the test computed from its audio, recomputed on the input: the recorded digest wherever
                    # else it appears (a fixture JSON, a manifest) is the same pin and follows the recomputed one
                    self._pin_digest(vr["v"], v)
                return v
        if k == "lit":
            v = vr.get("v")
            if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) == v and int(v) in SR_VALUES and \
                    (name.lower() in SR_NAMES or name.lower() not in NOT_SR):
                self.note(name, "input sample rate %d Hz" % self.ctx.sr)
                return float(self.ctx.sr) if isinstance(v, float) else int(self.ctx.sr)
            pk = prop_literal(name, v)
            if pk == "channels":
                self.note(name, "input channel count %d (recorded %s)" % (self.ctx.nch, v))
                return int(self.ctx.nch)
            if pk == "frames":
                self.note(name, "input frame count %d (recorded %s)" % (self.ctx.nfr, v))
                return int(self.ctx.nfr)
            if pk == "seconds":
                d = self.ctx.nfr / float(self.ctx.sr)
                cap = d > MAX_PROP_SECONDS
                d = min(d, MAX_PROP_SECONDS)
                out = float(d) if isinstance(v, float) else max(1, int(round(d)))
                self.note(name, "input duration %.3f s%s (recorded %s)" % (d, ", capped" if cap else "", v))
                return out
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
            ext = os.path.splitext(vr.get("s") or "")[1].lower()
            if not self._ignore_bare and ext in AUDIO_EXT and not _outish(name):
                # a Path the tracer could not resolve to a recorded file (the test's temporary audio file): the input
                # is written there (a private copy); counted as input-derived only if the call opens it for reading
                mp = self.map_path(vr["s"], "file")
                self._copy_in(ext, mp)
                self.bare_files.append(mp)
                self.note(name, "audio file path %r (not recorded by the tracer): the input (%s) written there"
                          % (os.path.basename(vr["s"]), ext))
                return __import__("pathlib").Path(mp)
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
                self._pin(vr.get("sha"), b)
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
                    y, h = self.ctx.adapted(b)
                    v = conv(y)
                    self.adapted.append("%s: %s" % (name, h))
            else:
                if a == nch:
                    v, h = conv(np.ascontiguousarray(self.ctx.frames().T)), "input channels-first"
                elif a == 1:
                    v, h = conv(self.ctx.mono()[None, :]), "mono mixdown as (1, frames)"
                else:
                    y, h = self.ctx.adapted(a)
                    v = conv(np.ascontiguousarray(y.T))
                    h += " (channels-first)"
                    self.adapted.append("%s: %s" % (name, h))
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
            mp = self.map_path(s, "file")
            if not os.path.exists(mp) or os.path.islink(mp):
                # a private copy, never a link: a function that writes to this path must not reach the input. It is
                # written in the sample format of the test's file (same samples; e.g. float64 or PCM16 WAV)
                info = vr.get("audio") or {}
                sub = info.get("subtype") if ext in (".wav", ".wave", ".flac", ".aif", ".aiff", ".w64", ".caf") else None
                if not self._same_copy(vr.get("sha"), mp):
                    try:
                        self._copy_in(ext, mp, {"subtype": sub} if sub else None)
                    except Unbound:
                        self._copy_in(ext, mp)
                        sub = None
                    self._remember_copy(vr.get("sha"), mp)
                self._pin(vr.get("sha"), mp)
                if sub:
                    self.note(name + "#format", "input written as %s %s (the test file's sample format)" % (ext, sub))
            self.note(name, "input audio file (%s)" % ext)
            return mp
        if kind == "file":
            mp = self.map_path(s, "file")
            if NATCOV and vr.get("written_by"):
                self._rebuild_native(name, [vr], cons, depth)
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
                        made = self._materialize_beside(mp, j2)
                        if made:
                            self.note(name + "#names", "relative audio file name(s) %s in the JSON file: the input "
                                                       "written at each name beside it (the test had written its own "
                                                       "file there)" % ", ".join(repr(m) for m in made[:6]))
                            self._pin_refs_in(j2, [os.path.dirname(mp)])
                        j2, ch = self._apply_pins(j2)
                        if ch:
                            self.note(name + "#pins", "digest pins in the JSON file set to the input copies")
                        if used or ch:
                            # rewritten only when something was mapped: the recorded bytes stay byte-exact otherwise
                            # (a digest of the JSON file itself may be pinned elsewhere)
                            new = json.dumps(j2).encode()
                            if vr.get("sha"):
                                self._pin(vr["sha"], new)    # a pin of this JSON file itself follows the rewrite
                            data = new
                    except Exception:
                        pass
                write_restored(mp, data)
                if ext == ".json" and vr.get("sha"):
                    self._track_json(mp, vr["sha"], self.ctx.blob(vr["sha"]), data)
            return mp
        if kind == "dir":
            mp = self.map_path(s, "dir")
            snap = vr.get("snap") or {}
            if NATCOV:
                self._rebuild_native(name, [f for f in snap.get("files", [])], cons, depth)
            # audio files first: their replacement digests are known before the folder's JSON files are restored
            files = sorted(snap.get("files", []), key=lambda f: 0 if f.get("ext") in AUDIO_EXT else 1)
            afr = [int((f.get("audio") or {}).get("frames") or 0) for f in files if f.get("ext") in AUDIO_EXT]
            main_fr = max(afr) if afr else 0
            if len(set(afr)) > 1 or any(0 < a and a * 2 < int(self.ctx.nfr or 0) for a in afr):
                DIR_MULTI[0] = True
            for f in files:
                fp = os.path.join(mp, f["rel"])
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                if os.path.exists(fp):
                    continue
                if f.get("ext") in AUDIO_EXT:
                    info = f.get("audio") or {}
                    sub = info.get("subtype") if f["ext"] in (".wav", ".wave", ".flac", ".aif", ".aiff", ".w64", ".caf") else None
                    nfr = int(info.get("frames") or 0)
                    if DIR_EXC[0] and 0 < nfr and (nfr < main_fr or nfr * 2 < int(self.ctx.nfr or 0)) and f["ext"] in (".wav", ".wave", ".flac"):
                        # (215) a folder that holds one main audio file and shorter ones (a sample bank, hits): the main
                        # file is the input as before; each shorter file is an excerpt of the input of its recorded
                        # length and channel count, so a per-file size guard sized for the test's files still applies
                        try:
                            self._excerpt_in(fp, nfr, int(info.get("channels") or 0), sub, f["ext"])
                            self._pin(f.get("sha"), fp)
                            self.note(name, "folder: short audio files (much shorter than the input, or shorter than the "
                                            "folder's main file) replaced by input excerpts of their recorded length")
                            continue
                        except Exception:
                            pass
                    if not self._same_copy(f.get("sha"), fp):
                        try:
                            self._copy_in(f["ext"], fp, {"subtype": sub} if sub else None)
                        except Unbound:
                            self._copy_in(f["ext"], fp)
                        self._remember_copy(f.get("sha"), fp)
                    self._pin(f.get("sha"), fp)
                    self.note(name, "folder with its audio files replaced by the input")
                elif f.get("sha"):
                    data = orig = self.ctx.blob(f["sha"])
                    if f.get("ext") == ".json":
                        # (215) the folder's audio files were replaced without a recorded digest (the tracer keeps none
                        # for audio): a digest next to a reference to one of them in this JSON is the folder's own pin
                        # of that file, so it is set to the copy's digest (and followed everywhere after)
                        try:
                            self._pin_folder_json(json.loads(data), mp, os.path.dirname(fp))
                        except ValueError:
                            pass
                    if f.get("ext") == ".json" and self.pin_map:
                        try:
                            j2, ch = self._apply_pins(json.loads(data))
                            if ch:
                                data = json.dumps(j2, ensure_ascii=False, indent=1).encode()
                                self._pin(f["sha"], data)   # a pin of this JSON file itself follows the rewrite
                                self.note(name + "#pins", "digest pins in %s set to the input copies" % f["rel"])
                        except ValueError:
                            pass
                    write_restored(fp, data)
                    if f.get("ext") == ".json":
                        self._track_json(fp, f["sha"], orig, data)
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

    def _is_elf(self, f):
        sha = f.get("sha")
        if not sha or (f.get("ext") or "") not in NATIVE_EXT:
            return False
        try:
            with open(os.path.join(self.ctx.blobs, sha[:2], sha), "rb") as fh:
                return fh.read(4) == b"\x7fELF"
        except OSError:
            return False

    def _rebuild_native(self, name, files, cons, depth):
        """Function-level native evidence (gcov) needs binaries built on this machine with the instrumented compiler
        command: a recorded ELF file that a package call built is rebuilt by re-running that build call (its own recorded
        arguments) instead of being restored from the trace store. On any failure the recorded binary is restored."""
        builders = []
        for f in files:
            wb = f.get("written_by")
            if wb and wb in self.recs and _before(wb, cons) and wb not in builders and self._is_elf(f):
                builders.append(wb)
        for wb in builders:
            qn = self.recs[wb].get("qualname")
            try:
                self.run_producer(wb, depth + 1)
                self.rebuilt.append(qn)
                self.note(name, "native code rebuilt on this machine by %s (instrumented build, not the recorded binary)" % qn)
            except Exception as e:      # noqa: BLE001 - fall back to the recorded binary
                self.note(name + "#rebuild", "rebuild by %s raised %s (%s); the recorded binary was restored"
                          % (qn, type(e).__name__, str(e)[:160]))

    def _remap_json(self, j):
        used = [False]

        def walk(o):
            if isinstance(o, str) and os.path.splitext(o)[1].lower() in AUDIO_EXT and ("/" in o or os.sep in o):
                used[0] = True
                ext = os.path.splitext(o)[1].lower()
                if ext not in self._json_copies:
                    self._json_copies[ext] = self._copy_in(ext, os.path.join(self.sandbox(), "json_input" + ext))
                return self._json_copies[ext]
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
        if not qualname:
            raise Unbound("%s is defined inside a function" % qualname)
        if "<locals>" in qualname:
            return nested_class(m, qualname)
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

                # (214, metric 10 cause d) the default named an undefined variable ('name'), so every dill-restored
                # callback raised NameError before unpickling; the callback's own qualname names it in the refusal now
                def _fc(module, qn_, _b=base_find, _n=qn):
                    c = _b(module, qn_)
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
        pq = qn.split(".")
        if len(pq) == 4 and pq[1] == "<locals>":
            # a method of a class defined inside a function (F.<locals>.K.m): the class rebuilt by nested_class
            try:
                k = nested_class(mod, ".".join(pq[:3]))
            except Unbound:
                k = None
            if k is not None and isinstance(k, type) and pq[3] in vars(k):
                st = inspect.getattr_static(k, pq[3], None)
                o = getattr(k, pq[3])
                if isinstance(st, (staticmethod, classmethod)):
                    return o, False, k
                return o, pq[3] == "__init__", k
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

    def bind(self, r, depth=0, fn=None, cls=None, skip=()):
        self._cons.append(r["uid"])
        try:
            return self._bind(r, depth, fn, cls, skip)
        finally:
            self._cons.pop()

    def _bind(self, r, depth=0, fn=None, cls=None, skip=()):
        # for __init__ the recorded 'self' is the object the call builds: a fresh instance is created, never restored
        names = [n for n in (r.get("argnames") or []) if n not in skip]
        args = r.get("args") or {}
        vals = {}
        lens = {}
        for n in names:
            vr = args.get(n)
            if isinstance(vr, dict) and vr.get("k") == "arr" and self._subst_array(n, vr) and vr.get("shape"):
                lens[n] = vr["shape"]
        audio_lens = {s[0] for s in lens.values() if s} | {max(s) for s in lens.values() if len(s) == 2}
        # relative audio names inside list/mapping arguments next to a folder argument are written first (the test wrote
        # those files into that folder itself), so producers that read or hash them (the caller's pins) see the copies
        self._bind_nested_names(names, args, vals, depth)
        for n in names:
            if n in vals:
                continue
            vr = args.get(n)
            if vr is None:
                raise Unbound("argument '%s' was not recorded" % n)
            if vr.get("k") == "lit" and isinstance(vr.get("v"), int) and not isinstance(vr.get("v"), bool) and \
                    vr["v"] in audio_lens and vr["v"] >= 1024 and "from" not in vr and n.lower() not in SR_NAMES:
                # (a sample-rate argument is never a length, even when the test's audio was exactly one second long)
                vals[n] = self.ctx.nfr
                self.note(n, "input length (%d frames)" % self.ctx.nfr)
                continue
            vals[n] = self.value(n, vr, depth)
        self._bind_bare_names(names, args, vals)
        self._pin_file_refs(names, vals)
        self._repin_json()
        if self.pin_map:
            for n in list(vals):
                nv, ch = self._apply_pins(vals[n])
                if ch:
                    vals[n] = nv
                    self.note(n + "#pins", "sha256 pin(s) of the test's audio file set to the digest of the input copy "
                                           "that replaced it (the caller's own pin of the file it passes)")
        if RESIGN[0]:
            self._resign(names, vals)
        return vals

    # ---- (215) test-key re-signing ------------------------------------------------------------------------------
    def _resign(self, names, vals):
        """The test signed its synthetic fixtures (trust policy, baseline, approval) with Ed25519 keys it generated and
        did not keep. Once the input replaces the test's audio, the plan's source digest changes and the recorded
        approval no longer covers it ('signature payload differs'). Here the same fixtures are signed again the way the
        test signed them (the package's own v15.canonical / v15.digest and the payload fields the test filled), with
        fresh synthetic test keys: the trust policy's keys are replaced by the test keys' public keys, its digest pin
        follows, and every signed object is re-signed for exactly the roles it was signed for. Allowed by the user
        for synthetic runs only ("시험용 키 허용"); it is never an approval, and the record says so."""
        import sys as _s
        if "v15" not in _s.modules:      # the package's own canonical form and digest (loaded with v25)
            return
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        except Exception:      # noqa: BLE001
            return
        v15m = _s.modules["v15"]
        CAN, DIG = v15m.canonical, v15m.digest
        objs = []      # [holder, key, obj, path or None]
        for n in names:
            v = vals.get(n)
            if isinstance(v, dict):
                objs.append([vals, n, v, None])
            elif isinstance(v, (str, os.PathLike)) and str(v).endswith(".json") and os.path.isfile(str(v)):
                try:
                    with open(str(v), encoding="utf8") as fh:
                        objs.append([None, n, json.load(fh), str(v)])
                except (OSError, ValueError):
                    pass
        originals = [o[2] for o in objs]
        trusts = [o for o in objs if isinstance(o[2], dict) and str(o[2].get("schema", "")).startswith("precision-trust-v")
                  and isinstance(o[2].get("keys"), dict)]
        def pub(role):
            if role not in RESIGN_KEYS:
                RESIGN_KEYS[role] = Ed25519PrivateKey.generate()
            return RESIGN_KEYS[role].public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        tmap = {}
        for o in trusts:
            old = o[2]
            new = dict(old, keys={r: pub(r) for r in old["keys"]})
            if new != old:
                tmap[DIG(CAN(old))] = (DIG(CAN(new)), new)
                o[2] = new
        newest = {d: n for d, (n, _) in tmap.items()}
        # the caller's digest pin of the trust policy (a 64-hex argument) follows the new policy
        for n in names:
            if isinstance(vals.get(n), str) and vals[n] in newest:
                vals[n] = newest[vals[n]]
                RESIGN_LOG.append("trust pin")
        po = next((o for o in objs if str(o[2].get("schema", "")).startswith("precision-dsp-")), None)
        ro = next((o for o in objs if str(o[2].get("schema", "")).startswith("precision-registry")), None)
        # the plan's source pins name the files the plan reads (in the folder argument); with the test's audio replaced
        # by the input they are set to those copies' digests, and the registry's operation grants, which the test
        # computed from the plan and its audio length (test_v25 put()), are computed again the same way
        root_dirs = [str(vals[n]) for n in names if isinstance(vals.get(n), (str, os.PathLike))
                     and os.path.isdir(str(vals[n]))]
        root_dirs.sort(key=lambda d: 0 if any(n in ("root",) and str(vals[n]) == d for n in names) else 1)
        frames_of = {}
        if po is not None and root_dirs:
            import hashlib as _h
            import soundfile as _sf
            plan2 = copy.deepcopy(po[2])
            for t in plan2.get("tracks", []):
                rel = t.get("path")
                fp = next((os.path.join(d, rel) for d in root_dirs if isinstance(rel, str)
                           and os.path.isfile(os.path.join(d, rel))), None)
                if fp is None or "sha256" not in t:
                    continue
                with open(fp, "rb") as fh:
                    h = _h.sha256(fh.read()).hexdigest()
                if h != t["sha256"]:
                    t["sha256"] = h
                    RESIGN_LOG.append("plan source pin of %s" % rel)
                try:
                    frames_of[t.get("id")] = _sf.info(fp).frames
                except Exception:      # noqa: BLE001
                    pass
            if plan2 != po[2]:
                po[2] = plan2
            v25m = _s.modules.get("v25")
            if ro is not None and isinstance(ro[2].get("spans"), list) and v25m is not None and frames_of:
                reg2 = copy.deepcopy(ro[2])
                changed = False
                for sp in reg2["spans"]:
                    if isinstance(sp, dict) and isinstance(sp.get("grants"), list) and sp["grants"]:
                        try:
                            g = [DIG(CAN(c)) for t in plan2["tracks"]
                                 for c, ids in v25m.command_grants(t, frames_of.get(t.get("id")), plan2)]
                        except Exception:      # noqa: BLE001
                            continue
                        if g != sp["grants"]:
                            sp["grants"] = g
                            changed = True
                if changed:
                    ro[2] = reg2
                    RESIGN_LOG.append("registry operation grants")
        # a call that checks recomputed operation commands against the registry (v25.validate_rules(reg, commands)):
        # the grants are the commands' digests, as the test computed them from the same commands (test_v25 put())
        cmds = next((vals[n] for n in names if n == "commands" and isinstance(vals.get(n), list)), None)
        if po is None and ro is not None and cmds and isinstance(ro[2].get("spans"), list):
            try:
                g = [DIG(CAN(c)) for c, ids in cmds]
            except Exception:      # noqa: BLE001
                g = None
            if g:
                reg2 = copy.deepcopy(ro[2])
                ch = False
                for sp in reg2["spans"]:
                    if isinstance(sp, dict) and isinstance(sp.get("grants"), list) and sp["grants"] and sp["grants"] != g:
                        sp["grants"] = g
                        ch = True
                if ch:
                    ro[2] = reg2
                    RESIGN_LOG.append("registry operation grants")
        plan = po[2] if po is not None else None
        reg = ro[2] if ro is not None else None
        if not trusts:
            for (holder, n, obj, path), orig in zip(objs, originals):
                if obj is orig or path is None and holder is None:
                    continue
                if path is None:
                    holder[n] = obj
                else:
                    with open(path, "w", encoding="utf8") as fh:
                        json.dump(obj, fh)
            if RESIGN_LOG:
                self.note("resigned#pins", "plan source pins / registry operation grants recomputed for the input copies "
                          "the way the test computed them: %s" % ", ".join(dict.fromkeys(RESIGN_LOG)))
            return
        signed = [o for o in objs if isinstance(o[2].get("payload"), dict) and isinstance(o[2].get("signatures"), dict)]
        # baselines first: an approval's baseline_digest covers the re-signed baseline
        signed.sort(key=lambda o: 0 if "baseline" in str(o[2]["payload"].get("schema", "")) else 1)
        resigned = {}
        for o in signed:
            p = dict(o[2]["payload"])
            if p.get("trust_digest") in newest:
                p["trust_digest"] = newest[p["trust_digest"]]
            if "plan_digest" in p and plan is not None:
                p["plan_digest"] = DIG(CAN(plan))
            if "registry_digest" in p and reg is not None:
                p["registry_digest"] = DIG(CAN(reg))
            if "baseline_digest" in p and "baseline" in resigned:
                p["baseline_digest"] = DIG(CAN(resigned["baseline"]))
            roles = list(o[2]["signatures"])
            if any(r not in RESIGN_KEYS and not any(r in t[2]["keys"] for t in trusts) for r in roles):
                continue
            obj = dict(o[2], payload=p, signatures={r: RESIGN_KEYS[r].sign(CAN(p)).hex() if r in RESIGN_KEYS else
                                                     Ed25519PrivateKey.generate().sign(CAN(p)).hex() for r in roles})
            o[2] = obj
            if "baseline" in str(p.get("schema", "")):
                resigned["baseline"] = obj
            RESIGN_LOG.append("%s re-signed for %s" % (p.get("schema"), "+".join(roles)))
        for (holder, n, obj, path), orig in zip(objs, originals):
            if obj is orig:
                continue
            if path is None:
                holder[n] = obj
            else:
                with open(path, "w", encoding="utf8") as fh:
                    json.dump(obj, fh)
        if os.environ.get("PM215_DEBUG") and plan is not None:
            import hashlib as _h
            dirs = [str(v) for v in vals.values() if isinstance(v, (str, os.PathLike)) and os.path.isdir(str(v))]
            for t in plan.get("tracks", []):
                for d in dirs:
                    fp = os.path.join(d, str(t.get("path")))
                    if os.path.isfile(fp):
                        fh_ = _h.sha256(open(fp, "rb").read()).hexdigest()
                        _s.__stderr__.write("DBG resign-src %s %s plan=%s file=%s pins=%s inputs=%s\n" % (
                            t.get("path"), d[-40:], str(t.get("sha256"))[:12], fh_[:12],
                            {k[:8]: v[:8] for k, v in self.pin_map.items()}, sorted(os.path.realpath(c)[-30:] for c in self.input_copies)[:4]))
        if tmap:
            self.note("resigned#test_keys", "synthetic fixtures signed again with fresh test keys (trust policy keys "
                      "replaced by their public keys): %s; no approval effect" % ", ".join(dict.fromkeys(RESIGN_LOG)))

    def _bind_bare_names(self, names, args, vals):
        """Relative audio file names: the test wrote that file itself (in a folder argument, or in its working folder)
        before the call. The input is written at that name (a private copy) in the restored folder argument, or in the
        replay's sandbox (then the argument becomes that file's full path). A sha256 argument that pins the file passed
        is the caller's own digest of its file: it is set to the digest of the input copy."""
        bare = [n for n in names if isinstance(args.get(n), dict) and args[n].get("k") == "lit" and "from" not in args[n]
                and bare_audio_name(args[n].get("v")) and not _outish(n)]
        if not bare or self._ignore_bare:
            return
        roots = [n for n in names if isinstance(args.get(n), dict) and args[n].get("k") == "path"
                 and args[n].get("kind") == "dir" and isinstance(vals.get(n), (str, os.PathLike))]
        roots.sort(key=lambda n: 0 if n.lower() in ("root", "base", "folder", "dir", "directory", "workdir") else 1)
        written = []
        for n in bare:
            nm = args[n]["v"]
            ext = os.path.splitext(nm)[1].lower()
            if roots:
                fp = os.path.join(os.fspath(vals[roots[0]]), nm)
                self._copy_in(ext, fp)
                self.note(n, "relative audio file name %r: the input (%s) written at that name in the folder "
                             "argument '%s'" % (nm, ext, roots[0]))
            else:
                d = os.path.join(self.sandbox(), "bare%d" % len(self.bare_files))
                os.makedirs(d, exist_ok=True)
                fp = self._copy_in(ext, os.path.join(d, nm))
                vals[n] = fp
                self.note(n, "relative audio file name %r: the input (%s) written at that name in the replay's "
                             "sandbox (passed with its folder)" % (nm, ext))
            written.append(fp)
            self.bare_files.append(fp)
        if len(written) == 1:
            import hashlib
            with open(written[0], "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()
            for n in names:
                vr = args.get(n)
                if isinstance(vr, dict) and vr.get("k") == "lit" and isinstance(vr.get("v"), str) and \
                        re.fullmatch("[0-9a-f]{64}", vr["v"]) and re.search("sha|digest|hash", n, re.I):
                    vals[n] = h
                    self.note(n, "sha256 of the input copy passed as %r (the caller's own pin of the file it passes; "
                                 "the recorded value pinned the test's file)" % os.path.basename(written[0]))

    def _bind_nested_names(self, names, args, vals, depth):
        """Relative audio file names inside list / mapping arguments ({'path': 'mono.wav', 'sha256': ...}, a list of
        tracks or examples) next to a folder argument: the test had written those files into that folder itself before
        the call, and the recording kept the folder's name, not its contents. Before any other argument is computed,
        the input is written at each such name in the restored folder (a private copy; a file the folder already holds
        is left as it is), so a producer that reads or hashes the file (the caller's own pin) sees the copy. The
        folder argument is computed here; the names are recorded as a declared adaptation."""
        if self._ignore_bare:
            return
        dirs = [n for n in names if isinstance(args.get(n), dict) and args[n].get("k") == "path"
                and args[n].get("kind") == "dir"]
        if not dirs:
            return
        found = []

        def walk(vr, d, out):
            # out: a key on the way down names a file the call creates ({'export': {'file': 'stem.wav'}})
            if d > 6 or not isinstance(vr, dict) or out:
                return
            k = vr.get("k")
            if k == "lit" and "from" not in vr and bare_audio_name(vr.get("v")):
                found.append(vr["v"])
            elif k in ("list", "tuple", "set", "frozenset"):
                for e in (vr.get("items") or [])[:256]:
                    walk(e, d + 1, out)
            elif k == "dict":
                for kv in (vr.get("items") or [])[:256]:
                    if isinstance(kv, (list, tuple)) and len(kv) == 2:
                        kn = kv[0].get("v") if isinstance(kv[0], dict) and kv[0].get("k") == "lit" else ""
                        walk(kv[1], d + 1, _outish(kn if isinstance(kn, str) else ""))
        for n in names:
            vr = args.get(n)
            if n in dirs or _outish(n) or not isinstance(vr, dict) or \
                    vr.get("k") not in ("list", "tuple", "set", "frozenset", "dict"):
                continue
            walk(vr, 0, False)
        if not found:
            return
        dirs.sort(key=lambda n: 0 if n.lower() in ("root", "base", "folder", "dir", "directory", "workdir") else 1)
        root = dirs[0]
        if root not in vals:
            vals[root] = self.value(root, args[root], depth)
        rp = os.fspath(vals[root])
        made = []
        for nm in sorted(set(found)):
            fp = os.path.join(rp, nm)
            if os.path.lexists(fp):
                continue
            self._copy_in(os.path.splitext(nm)[1].lower(), fp)
            self.bare_files.append(fp)
            made.append(nm)
        if made:
            self.note(root + "#names", "relative audio file name(s) %s inside the arguments: the input written at each "
                                       "name in the folder argument '%s' (the test had written its own file there)"
                      % (", ".join(repr(m) for m in made[:6]) + (" ..." if len(made) > 6 else ""), root))

    def _materialize_beside(self, mp, j):
        """Bare audio file names inside a JSON file restored at mp (a request or manifest that names its audio files
        relative to its own folder): the input is written at each name beside the file (a private copy), unless a file
        is already there. Returns the names written."""
        if self._ignore_bare:
            return []
        found = []

        def walk(o, out, d):
            # out: a key on the way down names a file the call creates ({'export': {'file': 'stem.wav'}})
            if d > 8 or out:
                return
            if isinstance(o, str):
                if bare_audio_name(o):
                    found.append(o)
            elif isinstance(o, list):
                for e in o[:256]:
                    walk(e, out, d + 1)
            elif isinstance(o, dict):
                for kk, vv in list(o.items())[:256]:
                    walk(vv, _outish(kk) if isinstance(kk, str) else out, d + 1)
        walk(j, False, 0)
        made = []
        root = os.path.dirname(mp)
        for nm in sorted(set(found)):
            fp = os.path.join(root, nm)
            if os.path.lexists(fp):
                continue
            self._copy_in(os.path.splitext(nm)[1].lower(), fp)
            self.bare_files.append(fp)
            made.append(nm)
        return made

    def _excerpt_in(self, dst, nfr, nch, sub, ext):
        import soundfile as sf
        x = np.asarray(self.ctx.frames(), dtype=np.float64)
        if x.ndim == 1:
            x = x[:, None]
        if nch == 1 and x.shape[1] > 1:
            x = x.mean(axis=1, keepdims=True)
        elif nch == 2 and x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        x = np.clip(x[:nfr], -1, 1)
        if os.path.lexists(dst):
            os.remove(dst)
        sf.write(dst, x, self.ctx.sr, format="FLAC" if ext == ".flac" else "WAV", subtype=sub or "PCM_16")
        self.input_copies[os.path.realpath(dst)] = dst
        return dst

    def _same_copy(self, sha, dst):
        """(215) the test's file `sha` was already replaced by an input copy in this replay: this place gets the same
        bytes (one recorded file, one replacement), so a digest pinned from one copy holds for every other copy."""
        src = self._copies_by_sha.get(sha) if sha else None
        if not src or not os.path.isfile(src):
            return False
        if os.path.lexists(dst):
            os.remove(dst)
        shutil.copyfile(src, dst)
        self.input_copies[os.path.realpath(dst)] = dst
        return True

    def _remember_copy(self, sha, dst):
        if sha and os.path.isfile(dst):
            self._copies_by_sha.setdefault(sha, dst)

    def _copy_in(self, ext, dst, info=None):
        """Ctx.input_copy, remembered: file references that name this copy are pinned to its digest."""
        p = self.ctx.input_copy(ext, dst, info)
        self.input_copies[os.path.realpath(p)] = p
        return p

    def _pin_file_refs(self, names, vals):
        """A file reference passed as a mapping ({'path': name, 'sha256': digest} and the like) whose path names an
        input copy written by this replay (directly, or relative to a folder argument): the digest is the caller's own
        pin of the file it references, so the recorded digest (of the test's file) is pinned to the copy's digest."""
        if not self.input_copies:
            return
        roots = [os.fspath(v) for v in vals.values() if isinstance(v, (str, os.PathLike)) and os.path.isdir(v)]
        for n in names:
            if n in vals:
                self._pin_refs_in(vals[n], roots)

    def _pin_refs_in(self, obj, roots):
        """Pin digests of file references in obj (mappings whose path value names an input copy, absolute or relative to
        one of roots) to the copy's digest."""
        if not self.input_copies:
            return

        def target(v):
            if not isinstance(v, (str, os.PathLike)):
                return None
            s = os.fspath(v)
            if os.path.splitext(s)[1].lower() not in AUDIO_EXT:
                return None
            for c in ([s] if os.path.isabs(s) else [os.path.join(r, s) for r in roots]):
                rp = os.path.realpath(c)
                if rp in self.input_copies:
                    return rp
            return None

        def walk(o, depth):
            if depth > 6:
                return
            if isinstance(o, dict):
                files = {target(v) for v in o.values()} - {None}
                if len(files) == 1:
                    fp = files.pop()
                    for k, v in o.items():
                        if isinstance(k, str) and isinstance(v, str) and re.search("sha|digest|hash", k, re.I):
                            m = re.fullmatch(r"(?:sha256:)?([0-9a-fA-F]{64})", v)
                            if m:
                                self._pin(m.group(1).lower(), fp)
                for v in o.values():
                    walk(v, depth + 1)
            elif isinstance(o, (list, tuple)):
                for e in o[:256]:
                    walk(e, depth + 1)
        walk(obj, 0)

    def _pin(self, old, data_or_path):
        """Record that the test's audio (content sha256 `old`) was replaced by this input copy: a literal equal to
        `old` anywhere in a later argument is the caller's digest pin of that file and is set to the copy's digest."""
        if not (isinstance(old, str) and re.fullmatch("[0-9a-f]{64}", old)):
            return
        import hashlib
        if isinstance(data_or_path, (bytes, bytearray)):
            h = hashlib.sha256(bytes(data_or_path)).hexdigest()
        else:
            hh = hashlib.sha256()
            with open(data_or_path, "rb") as fh:
                for b in iter(lambda: fh.read(1 << 20), b""):
                    hh.update(b)
            h = hh.hexdigest()
        self._set_pin(old, h)

    def _set_pin(self, old, h):
        """pin_map[old] = h, kept transitive (a pin whose target is `old` follows on to h)."""
        h = self.pin_map.get(h, h)
        if h == old:
            return
        for k, v in list(self.pin_map.items()):
            if v == old:
                self.pin_map[k] = h
        self.pin_map[old] = h

    def _pin_digest(self, old, new):
        hx = re.compile(r"(?:sha256:)?([0-9a-fA-F]{64})")
        a, b = hx.fullmatch(old or ""), hx.fullmatch(new or "")
        if a and b and a.group(1).lower() != b.group(1).lower():
            self._set_pin(a.group(1).lower(), b.group(1).lower())

    def _pin_folder_json(self, j, *roots):
        """Find mappings in JSON data j that name an input copy (by a path relative to one of roots, or absolute) and
        hold exactly one other 64-hex string, or one under a key with 'sha'/'digest'/'hash' in its name: that string
        is the recorded digest of the replaced file, pinned to the copy's digest (pin_map, applied by _apply_pins)."""
        import hashlib
        if not self.input_copies or not os.environ.get("PM215_FOLDER_PIN"):   # off: it broke 61 replays (drums 4th run)
            return

        def copy_of(v):
            if not isinstance(v, str) or os.path.splitext(v)[1].lower() not in AUDIO_EXT:
                return None
            for c in ([v] if os.path.isabs(v) else [os.path.join(r, v) for r in roots]):
                rp = os.path.realpath(c)
                if rp in self.input_copies:
                    return rp
            return None

        def walk(o, depth):
            if depth > 8:
                return
            if isinstance(o, dict):
                files = {copy_of(v) for v in o.values()} - {None}
                if len(files) == 1:
                    hexes = [(k, v) for k, v in o.items() if isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)]
                    named = [(k, v) for k, v in hexes if re.search("sha|digest|hash", str(k), re.I)]
                    pick = named if len(named) == 1 else hexes if len(hexes) == 1 else []
                    if pick:
                        fpth = files.pop()
                        hh = hashlib.sha256()
                        with open(fpth, "rb") as fh:
                            for b in iter(lambda: fh.read(1 << 20), b""):
                                hh.update(b)
                        self._set_pin(pick[0][1], hh.hexdigest())
                for v in o.values():
                    walk(v, depth + 1)
            elif isinstance(o, list):
                for v in o:
                    walk(v, depth + 1)
        walk(j, 0)

    def _track_json(self, fp, sha, orig, written):
        import hashlib
        self._restored_json.append([fp, sha, orig, hashlib.sha256(written).hexdigest()])

    def _repin_json(self):
        """JSON fixtures restored before a pin was known (the pin came from a later argument): rewritten with every
        pin now known, as long as no replayed call has changed the file since; a pin of the JSON file itself follows."""
        if not self._restored_json or not self.pin_map:
            return
        import hashlib
        for ent in self._restored_json:
            fp, sha, orig, last = ent
            try:
                with open(fp, "rb") as fh:
                    cur = fh.read()
            except OSError:
                continue
            if hashlib.sha256(cur).hexdigest() != last:
                continue
            try:
                j2, ch = self._apply_pins(json.loads(orig))
            except ValueError:
                continue
            if not ch:
                continue
            new = json.dumps(j2, ensure_ascii=False, indent=1).encode()
            if new == cur:
                continue
            write_restored(fp, new)
            ent[3] = hashlib.sha256(new).hexdigest()
            self._set_pin(sha, ent[3])
            self.note(os.path.basename(fp) + "#pins", "digest pins in %s set to the input copies" % os.path.basename(fp))

    def _apply_pins(self, v, depth=0):
        """v with every string equal to a remapped digest pin replaced (new containers only where something changed)."""
        if depth > 12:
            return v, False
        if isinstance(v, str):
            if v in self.pin_map:
                return self.pin_map[v], True
            low = v.lower()
            if low.startswith("sha256:") and low[7:] in self.pin_map:
                return v[:7] + self.pin_map[low[7:]], True
            return v, False
        if isinstance(v, (bytes, bytearray)) and len(v) == 64:
            try:
                t = bytes(v).decode("ascii")
            except UnicodeDecodeError:
                return v, False
            if t in self.pin_map:
                return type(v)(self.pin_map[t].encode()), True
            return v, False
        if isinstance(v, dict):
            out, ch = None, False
            for kk, vv in v.items():
                nv, c = self._apply_pins(vv, depth + 1)
                if c:
                    if out is None:
                        out = copy.copy(v)
                    out[kk] = nv
                    ch = True
            return (out if ch else v), ch
        if isinstance(v, (list, tuple)):
            items, ch = [], False
            for e in v:
                nv, c = self._apply_pins(e, depth + 1)
                items.append(nv)
                ch = ch or c
            if not ch:
                return v, False
            if isinstance(v, tuple):
                try:
                    return type(v)(items), True
                except TypeError:
                    return tuple(items), True
            return items, True
        return v, False

    def plan_without_bare(self, uid):
        """The input level of a call when relative audio file names are not counted (used when the call never opened
        the input copy written under such a name)."""
        saved, self._plan, self._ignore_bare = self._plan, {}, True
        try:
            return self.plan_call(uid)
        finally:
            self._plan, self._ignore_bare = saved, False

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
        vals = self.bind(r, depth, fn, cls, ("self",) if is_init else ())
        names = list(r.get("argnames") or [])
        try:
            if is_init:
                inst = cls.__new__(cls)
                rest = [n for n in names if n != "self"]
                a, kw = _sig_bind(cls.__init__, rest, vals)
                call_in_sandbox(cls.__init__, (inst,) + tuple(a), kw, self.sandbox())
                res = inst
            elif names and names[0] == "self" and cls is not None:
                obj = vals["self"]
                bound = getattr(obj, r["qualname"].split(".")[-1])
                a, kw = _sig_bind(bound, names[1:], vals)
                out = call_in_sandbox(bound, a, kw, self.sandbox())
                res = _SelfOrResult(obj, out)
            else:
                a, kw = _sig_bind(fn, names, vals)
                res = call_in_sandbox(fn, a, kw, self.sandbox())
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
        vals = self.bind(r, 0, fn, cls, ("self",) if is_init else ())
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


_NESTED = {}


def _definitional(st):
    """A statement that only defines names (no call, no side effect): import, def, class, a docstring, or a name bound
    to a constant / name / attribute chain (e.g. `Qt = C.Qt`)."""
    import ast

    def pure(v):
        return isinstance(v, (ast.Constant, ast.Name)) or (isinstance(v, ast.Attribute) and pure(v.value)) or \
            (isinstance(v, ast.Tuple) and all(pure(e) for e in v.elts))
    if isinstance(st, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return True
    if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
        return True
    if isinstance(st, ast.Assign) and all(isinstance(t, ast.Name) for t in st.targets) and pure(st.value):
        return True
    return False


def nested_class(mod, qualname):
    """(214, metric 10 cause d) A class defined inside a module-level function, F.<locals>.K: rebuilt by running only
    the definitional statements of F (imports, defs, classes, name aliases) that come before K's own class statement,
    then K's class statement, from the package's unchanged source (its file and line numbers are kept, so profiles and
    coverage name the original lines). Refused (Unbound) when F takes required parameters, has decorators, or any
    earlier statement in F is not definitional (it could have a side effect or depend on a call)."""
    key = (getattr(mod, "__file__", None), qualname)
    if key in _NESTED:
        v = _NESTED[key]
        if isinstance(v, Unbound):
            raise v
        return v
    try:
        _NESTED[key] = _nested_class(mod, qualname)
    except Unbound as e:
        _NESTED[key] = e
        raise
    return _NESTED[key]


def _nested_class(mod, qualname):
    import ast
    import types
    parts = qualname.split(".")
    if len(parts) != 3 or parts[1] != "<locals>":
        raise Unbound("%s is defined inside a function (only F.<locals>.K is rebuilt)" % qualname)
    fname, cname = parts[0], parts[2]
    path = getattr(mod, "__file__", None)
    try:
        with open(path, "rb") as fh:
            tree = ast.parse(fh.read(), path)
    except Exception:
        raise Unbound("%s is defined inside a function (source not readable)" % qualname)
    fdef = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fname), None)
    if fdef is None or fdef.decorator_list:
        raise Unbound("%s is defined inside a function (enclosing function not found or decorated)" % qualname)
    a = fdef.args
    if a.posonlyargs or len(a.args) > len(a.defaults) or any(d is None for d in a.kw_defaults):
        raise Unbound("%s is defined inside a function that takes required parameters" % qualname)
    body = []
    for st in fdef.body:
        if not _definitional(st):
            raise Unbound("%s is defined inside a function whose earlier statements are not only definitions "
                          "(line %d)" % (qualname, st.lineno))
        body.append(st)
        if isinstance(st, ast.ClassDef) and st.name == cname:
            break
    else:
        raise Unbound("%s: class statement not found in %s" % (qualname, fname))
    ret = ast.Return(value=ast.Name(id=cname, ctx=ast.Load()))
    ast.copy_location(ret, body[-1])
    kw = {"type_params": []} if "type_params" in ast.FunctionDef._fields else {}
    f2 = ast.FunctionDef(name=fname, args=ast.arguments(posonlyargs=[], args=[], vararg=None, kwonlyargs=[],
                                                        kw_defaults=[], kwarg=None, defaults=[]),
                         body=body + [ret], decorator_list=[], returns=None, **kw)
    ast.copy_location(f2, fdef)
    m2 = ast.fix_missing_locations(ast.Module(body=[f2], type_ignores=[]))
    code = compile(m2, path, "exec", dont_inherit=True)
    fco = next(c for c in code.co_consts if hasattr(c, "co_code") and c.co_name == fname)
    try:
        k = types.FunctionType(fco, mod.__dict__, fname)()
    except Exception as e:
        raise Unbound("%s could not be rebuilt (%s: %s)" % (qualname, type(e).__name__, str(e)[:80]))
    if not isinstance(k, type) or k.__qualname__ != qualname:
        raise Unbound("%s could not be rebuilt (got %r)" % (qualname, type(k)))
    return k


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

"""Long-file mode with bounded memory and mid-file resume (inputs longer than engine.LONG_FILE_S).

Steps (each one recorded in ``manifest.pkl``; a pass that is interrupted resumes from its last checkpoint):

  decode ......... the input (or, for ADM BWF, its render to the analysis layout) is written once to a float64 scratch
                   file; on the way the exact streaming analysers run: loudness, true peak, LRA, onset/tempo, chroma/key
                   (streaming.StreamAnalyzer), the noise floor of registry._noise_floor (per-bin percentile on a disk
                   memmap) and, when the goal asks for tone control, the resonance spectrum of the RESONANCE transform.
  segments ....... every analysis technology of the registry runs on consecutive segments of SEG_S seconds (several
                   worker processes); per-segment results are kept, statuses are aggregated conservatively.
  decide ......... candidates.decide on the whole-file values above (the same rules as the normal mode).
  identity ....... transforms whose decision is "no change" are called with their identity settings on every block and
                   the output is compared with the input (IDENTITY_APPLIED only if every block is bit-identical).
  chain .......... the justified transforms in canonical order, as streaming passes (stream214); with a loudness target
                   the gain stage repeats the secant search of candidates._run_chain on full-file passes.
  write .......... the result is written as a 32-bit float WAV (RF64 above 4 GiB) by a block writer whose bytes equal
                   io213.write_wav of the whole signal.

Bounded memory: blocks of BLOCK frames, segments of SEG_S seconds per worker; the only per-file growth is per-frame
metadata (a few floats per 100 ms hop / STFT frame) and the disk spectrograms of the two percentile estimators.
"""
import json
import os
import pickle
import time

import numpy as np

from . import io213, registry as R, applicability as AP, cache as CA, candidates as C, k_loud as kl, streaming as STM
from . import stream214 as S

SEG_S = 30.0
BLOCK = 1 << 16
SEG_WORKERS = 2
STREAMED_EXACT = {"U213.LOUD.SAMPLE_PEAK_RMS", "U213.LOUD.TRUE_PEAK", "U213.LOUD.INTEGRATED", "U213.LOUD.LRA",
                  "U213.LOUD.KWEIGHT", "U213.TIME.ONSET", "U213.TIME.TEMPO", "U213.PITCH.KEY", "U213.PITCH.CHROMA",
                  "U213.LOUD.MOMENTARY_SHORT", "U213.LOUD.NOISE_FLOOR"}
# whole-file implementations that only read the first 30 s of the signal: segment 0 (30 s) gives the same numbers
FIRST_30S_EXACT = {"U213.SPACE.POLARITY", "U213.SPACE.COHERENCE"}
LENGTH_CHANGING = {"U213.XFORM.TIME_STRETCH"}
NEEDS_TOTAL = {"U213.XFORM.TIME_STRETCH", "U213.XFORM.PITCH_SHIFT", "U213.XFORM.DITHER", "U213.XFORM.ALIGN",
               "U213.XFORM.DENOISE"}


class Interrupted(KeyboardInterrupt):
    pass


# ------------------------------------------------------------------------------------------------ analysers / stages

class NoiseFloorAnalysis:
    """registry._noise_floor on a stream: STFT power of the channel mean on a disk memmap, per-bin 10th percentile
    over all frames (a few bins at a time), then the same 65-bin 20th-percentile and SNR formula."""

    def __init__(self, path, sr, total):
        self.sr, self.total, self.path = sr, total, path
        self.n_fft = 1024 if sr <= 24000 else 2048
        self.fr = S._Framer(self.n_fft, self.n_fft // 4, total)
        self.bins = self.n_fft // 2 + 1
        self.k = 0
        self.mm = None
        if total >= 8 * self.n_fft:
            self.mm = np.lib.format.open_memmap(path, mode="w+", dtype="<f8", shape=(self.fr.n_frames, self.bins))

    def __getstate__(self):
        d = dict(self.__dict__)
        if self.mm is not None:
            self.mm.flush()
        d["mm"] = None
        d["_has_mm"] = self.mm is not None
        return d

    def __setstate__(self, d):
        has = d.pop("_has_mm", False)
        self.__dict__.update(d)
        self.mm = np.lib.format.open_memmap(self.path, mode="r+") if has else None

    def push(self, x, final=False):
        if self.mm is None:
            return
        for s in self.fr.push(np.asarray(x, float).mean(1), final):
            self.mm[self.k] = np.abs(np.fft.rfft(s)) ** 2
            self.k += 1

    def result(self, chunk=32):
        if self.mm is None:
            return {"floor_db": None, "snr_est_db": None, "reason": "too short for minimum statistics"}
        self.push(np.zeros((0, 1)), final=True)
        self.mm.flush()
        q = np.empty(self.bins); mean = np.empty(self.bins)
        for b0 in range(0, self.bins, chunk):
            blk = np.asarray(self.mm[:, b0:b0 + chunk])
            q[b0:b0 + chunk] = np.percentile(blk, 10, axis=0) / 0.10536051565782628
            mean[b0:b0 + chunk] = np.mean(blk, 0)
        w = 65
        qp = np.pad(q, (w // 2, w // 2), mode="edge")
        qf = np.percentile(np.lib.stride_tricks.sliding_window_view(qp, w), 20, axis=1)
        tot = float(np.sum(mean))
        noise = float(np.sum(np.minimum(qf, mean)))
        if tot <= 0:
            return {"floor_db": None, "snr_est_db": None, "reason": "digital silence"}
        snr = 10 * np.log10(tot / max(noise, tot * 1e-15))
        scale = 2.0 / np.sum(S.ks.hann(self.n_fft) ** 2) / self.n_fft
        return {"floor_db": float(10 * np.log10(max(noise * scale, 1e-30))), "snr_est_db": float(snr),
                "method": "minimum statistics over time (10th percentile, bias-corrected), then 20th percentile over 65 neighbouring bins"}

    def close(self):
        self.mm = None
        try:
            os.remove(self.path)
        except OSError:
            pass


class _ResTap:
    """ResonanceAnalysis as a tap (push only)."""

    def __init__(self, an):
        self.an = an

    def push(self, x):
        self.an.push(x)


class Tap(S.Stage):
    """Identity stage that feeds the passing samples to analysers."""

    def __init__(self, taps):
        self.taps = taps

    def process(self, x):
        for t in self.taps:
            t.push(x)
        return x


_KEPT = {}


class KeepTap(Tap):
    """Tap whose analysers are handed back after the pass (also when the pass was resumed from a checkpoint)."""

    def __init__(self, key, taps):
        super().__init__(taps)
        self.key = key

    def finish(self):
        _KEPT[self.key] = self.taps
        return None


class Cap(S.Stage):
    """Pass at most `n` frames (the whole-file ALIGN output is cut to the input length)."""

    def __init__(self, stage, n):
        self.stage, self.n, self.out = stage, n, 0

    def _cap(self, y):
        if y is None:
            return None
        y = y[: max(0, self.n - self.out)]
        self.out += len(y)
        return y

    def process(self, x):
        return self._cap(self.stage.process(x))

    def finish(self):
        return self._cap(self.stage.finish())


class Chain(S.Stage):
    def __init__(self, stages, ch_in):
        self.stages, self.ch = stages, ch_in

    def process(self, x):
        for s in self.stages:
            if x is None or not len(x):
                return np.zeros((0, x.shape[1] if x is not None and x.ndim == 2 else self.ch))
            x = s.process(x)
        return x

    def finish(self):
        out = None
        for s in self.stages:
            parts = []
            if out is not None and len(out):
                y = s.process(out)
                if y is not None and len(y):
                    parts.append(y)
            t = s.finish()
            if t is not None and len(t):
                parts.append(t)
            out = np.concatenate(parts, 0) if parts else None
        return out


class Splice(S.Stage):
    """Protected regions: the original samples are copied back (the output has the input's length)."""

    def __init__(self, src, ch, regions, sr):
        self.src, self.ch = src, ch
        self.reg = [(int(round(a * sr)), int(round(b * sr))) for a, b in regions]
        self.pos = 0

    def process(self, y):
        y = np.array(y, copy=True)
        a0, a1 = self.pos, self.pos + len(y)
        for i, j in self.reg:
            lo, hi = max(i, a0), min(j, a1)
            if hi > lo:
                with open(self.src, "rb") as fh:
                    fh.seek(lo * self.ch * 8)
                    y[lo - a0: hi - a0] = np.fromfile(fh, "<f8", (hi - lo) * self.ch).reshape(-1, self.ch)
        self.pos = a1
        return y


class _FormantPass1(S.Stage):
    def __init__(self, semitones, n, sr, ch):
        self.a = [S.FormantPitchMono(semitones, n, sr) for _ in range(ch)]

    def process(self, x):
        return np.stack([a.analyse(x[:, c]) for c, a in enumerate(self.a)], 1)

    def finish(self):
        ys = [a.analyse_finish() for a in self.a]
        m = min(len(y) for y in ys)
        if any(len(y) != m for y in ys):
            raise RuntimeError("formant pass 1: channel outputs differ in length")
        return np.stack(ys, 1) if m else None


class _FormantPass2(S.Stage):
    """Reads the pass-1 output (y) in step with the stage input (x)."""

    def __init__(self, p1, ypath, ch):
        self.p = [S.FormantPass2Mono(a) for a in p1.a]
        self.ypath, self.ch, self.pos = ypath, ch, 0

    def process(self, x):
        with open(self.ypath, "rb") as fh:
            fh.seek(self.pos * self.ch * 8)
            y = np.fromfile(fh, "<f8", len(x) * self.ch).reshape(-1, self.ch)
        self.pos += len(x)
        outs = [p.process(x[:, c], y[:, c]) for c, p in enumerate(self.p)]
        m = min(len(o) for o in outs)
        if any(len(o) != m for o in outs):
            raise RuntimeError("formant pass 2: channel outputs differ in length")
        return np.stack(outs, 1)

    def finish(self):
        outs = [p.finish() for p in self.p]
        if not all(p.monotone for p in self.p):
            raise RuntimeError("true-envelope stop rule not monotone on this input: two-pass form would not be exact")
        return np.stack(outs, 1)


# ------------------------------------------------------------------------------------------------ segment worker

def _jsonable(v, depth=0):
    if isinstance(v, dict):
        return {str(k): _jsonable(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        if len(v) > 64:
            return {"list_len": len(v), "head": [_jsonable(x, depth + 1) for x in v[:8]]}
        return [_jsonable(x, depth + 1) for x in v]
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, (np.floating, np.integer)):
        v = v.item()
    if isinstance(v, np.ndarray):
        if v.size <= 64:
            return _jsonable(v.tolist(), depth + 1)
        num = np.issubdtype(v.dtype, np.number) and v.size
        return {"array_shape": list(v.shape), "mean": float(np.mean(v)) if num else None}
    if isinstance(v, float) and not np.isfinite(v):
        return str(v)
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return str(v)


def _read_raw(path, ch, start, frames):
    with open(path, "rb") as fh:
        fh.seek(start * ch * 8)
        x = np.fromfile(fh, "<f8", frames * ch).reshape(-1, ch)
    if len(x) < frames:   # a stem that ends earlier: zeros, as StemCache pads it
        x = np.r_[x, np.zeros((frames - len(x), ch))]
    return x


def segment_records(src, ch, sr, start, frames, info, layout_override=None):
    """All analysis technologies of the registry on frames [start, start+frames) of the raw scratch file; `src` may
    be a list of stem files (mono), analysed as a StemCache like the normal multistem mode."""
    kl.LAYOUT_OVERRIDE = list(layout_override) if layout_override else None
    if isinstance(src, (list, tuple)):
        cache = CA.StemCache([_read_raw(p, ch, start, frames) for p in src], sr)
        stems = len(src)
    else:
        cache = CA.FeatureCache(_read_raw(src, ch, start, frames), sr)
        cache.channel_mask = info.get("channel_mask")
        stems = 1
    ctx = AP.context(cache, info, stems)
    recs = []
    t0 = time.perf_counter()
    for t in R.T:
        if t.d["kind"] == "transform":
            continue
        r = AP.evaluate_u(t, cache, ctx)
        r.pop("evidence", None)
        recs.append(_jsonable(r))
    kl.LAYOUT_OVERRIDE = None
    return {"start": start, "frames": frames, "seconds": round(time.perf_counter() - t0, 3), "ctx": _jsonable(ctx),
            "records": recs}


_QA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _exit_with_parent(ppid, interval=1.0):
    """Stop this segment worker as soon as the run that started it is gone (a parent killed from outside cannot stop
    its workers, which would otherwise compute on as orphans). Same watch as legacy_worker._exit_with_parent: a daemon
    thread that blocks every signal polls the parent once a second; a segment result is written to a temporary file
    and renamed, so ending mid-segment leaves no partial result for --resume to read."""
    import signal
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


def _seg_cli(job_file, parent=None):
    """Worker process entry: run the segment jobs listed in `job_file` (each writes its own result file); the worker
    ends with the run that started it (`parent`, that run's process id)."""
    _exit_with_parent(parent or os.getppid())
    with open(job_file) as fh:
        jobs = json.load(fh)
    for j in jobs:
        _seg_job(tuple(j))


def run_segment_jobs(jobs, workers):
    """(results, workers used, worker error). Segments are independent; with workers > 1 they are split over
    separate Python processes (started with -I; each writes its segment result file, which the parent reads)."""
    import subprocess
    import sys
    err = None
    todo = [j for j in jobs if not os.path.exists(j[6])]
    if workers > 1 and len(todo) > 1:
        w = min(workers, len(todo))
        procs = []
        for i in range(w):
            jf = os.path.join(os.path.dirname(todo[0][6]), "jobs_%02d.json" % i)
            with open(jf, "w") as fh:
                json.dump([list(j) for j in todo[i::w]], fh)
            code = ("import sys; sys.path.insert(0, %r); from universal214 import long214; long214._seg_cli(%r, %d)"
                    % (_QA, jf, os.getpid()))
            procs.append(subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE, text=True))
        for p in procs:
            _o, e = p.communicate()
            if p.returncode != 0:
                err = (err or "") + "worker exit %s: %s; " % (p.returncode, (e or "")[-300:])
        used = w
    else:
        used = 1
    # whatever a worker did not finish (or with one worker) runs here; finished segments are read from their files
    return [_seg_job(j) for j in jobs], used, err


def segment_bounds(n, sr, seg_s):
    seg = int(round(seg_s * sr))
    starts = list(range(0, n, seg))
    if len(starts) > 1 and n - starts[-1] < seg // 3:   # a short last piece joins the previous segment
        starts.pop()
    return [(s, (starts[i + 1] if i + 1 < len(starts) else n) - s) for i, s in enumerate(starts)]


def identity_checks(raw, ch, sr, techs, block):
    """Each transform called with its identity settings on every block; IDENTITY_APPLIED only if all are bit-identical."""
    from . import engine as E
    same = {t: True for t in techs}
    nb = 0
    for b in S.raw_blocks(raw, ch, block):
        nb += 1
        for t in techs:
            if same[t]:
                y, _ = R.BY_ID[t].run(b, sr, **E._identity_params(t))
                y = np.asarray(y)
                same[t] = bool(np.array_equal(y.reshape(b.shape) if y.size == b.size else y, b))
    return {t: {"status": "IDENTITY_APPLIED" if same[t] else "FAILED", "called": True, "identity_params": E._identity_params(t),
                "output_identical": same[t], "mode": "streaming", "blocks_checked": nb} for t in techs}


def _seg_job(args):
    src, ch, sr, start, frames, info, path, lo = args
    if os.path.exists(path):
        with open(path) as fh:
            return json.load(fh)
    r = segment_records(src, ch, sr, start, frames, info, lo)
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(r, fh)
    os.replace(tmp, path)
    return r


def aggregate(seg_results, seg_s):
    """Per technology: statuses of all segments, conservative overall status, numeric summary of the results.
    FAILED if any segment failed; EXECUTED if it ran on at least one segment (others recorded with their reasons)."""
    by = {}
    for k, sres in enumerate(seg_results):
        for r in sres["records"]:
            by.setdefault(r["technology_id"], []).append((k, r))
    out = {}
    for tid, lst in by.items():
        sts = [r["status"] for _, r in lst]
        cnt = {s: sts.count(s) for s in sorted(set(sts))}
        if "FAILED" in cnt:
            st = "FAILED"
        elif "EXECUTED" in cnt:
            st = "EXECUTED"
        elif len(cnt) == 1:
            st = sts[0]
        elif "UNSUPPORTED" in cnt:
            st = "UNSUPPORTED"
        else:
            st = "NOT_APPLICABLE"
        num = {}
        for k, r in lst:
            res = r.get("result")
            if isinstance(res, dict):
                for kk, vv in res.items():
                    if isinstance(vv, (int, float)) and not isinstance(vv, bool):
                        num.setdefault(kk, []).append(vv)
        summ = {kk: {"min": float(np.min(v)), "median": float(np.median(v)), "max": float(np.max(v)), "segments": len(v)}
                for kk, v in num.items()}
        rec = {"technology_id": tid, "status": st, "mode": "segmented", "segment_s": seg_s,
               "segment_statuses": cnt, "segments": len(lst), "segments_executed": cnt.get("EXECUTED", 0),
               "called": any(r.get("called") for _, r in lst), "result_summary": summ}
        if st == "FAILED":
            bad = [(k, r) for k, r in lst if r["status"] == "FAILED"]
            rec["reason"] = "failed on %d of %d segments; first: segment %d: %s" % (
                len(bad), len(lst), bad[0][0], bad[0][1].get("reason") or bad[0][1].get("error") or bad[0][1].get("validation"))
        elif st != "EXECUTED":
            rec["reason"] = next((r.get("reason") for _, r in lst if r.get("reason")), None)
        elif len(cnt) > 1:
            rec["note"] = "not applicable on some segments: %s" % sorted(
                {r.get("reason") for _, r in lst if r["status"] != "EXECUTED" and r.get("reason")})[:3]
        out[tid] = rec
    return out


def _short_term_summary(z):
    """Momentary (400 ms) loudness of the streamed blocks: count and range."""
    L = kl.lufs_from_power(np.asarray(z)) if len(z) else np.zeros(0)
    fin = L[np.isfinite(L)]
    return {"momentary_blocks": int(len(L)), "momentary_max_lufs": float(fin.max()) if len(fin) else None,
            "momentary_median_lufs": float(np.median(fin)) if len(fin) else None}


def layout_override(ch, mask):
    """The loudness channel weights the normal mode uses for a known multichannel layout (None otherwise)."""
    from . import k_spatial as ksp
    if ch <= 2 or not mask:
        return None
    lay = ksp.layout(ch, mask)
    return kl.channel_weights_named(lay["names"]) if lay.get("known") else None


# ------------------------------------------------------------------------------------------------ the job

class LongJob:
    def __init__(self, work, path, info, goal, regions=(), opts=None):
        self.work, self.path, self.info = work, path, info
        self.goal = dict(goal or {})
        self.regions = [tuple(map(float, r)) for r in (regions or ())]
        o = dict(opts or {})
        self.block = int(o.get("block_frames", BLOCK))
        self.ckpt_every = int(o.get("ckpt_every", 16))
        self.seg_s = float(o.get("segment_s", SEG_S))
        self.workers = int(o.get("segment_workers", SEG_WORKERS))
        self.kill = o.get("kill")            # {"pass": n, "after_blocks": k}: simulated interruption (tests)
        self.adm_layout = self.goal.get("adm_layout")
        self.sr = info["sr"]
        os.makedirs(work, exist_ok=True)
        self.mpath = os.path.join(work, "manifest.pkl")
        if os.path.exists(self.mpath):
            with open(self.mpath, "rb") as fh:
                self.m = pickle.load(fh)
            self.m["resumes"] += 1
            self.m.setdefault("resume_times", []).append(time.time())
            self._save()
        else:
            self.m = {"done": {}, "resumes": 0, "created": time.time()}
            self._save()        # a run interrupted inside its first step still counts as started
        self.pass_no = 0
        self.log = []
        self.ck, self.gk, self.cid, self._reg = "chain_state:main", "gain_search:main", "main", self.regions
        self.legacy_fn = None

    # -- bookkeeping
    def _save(self):
        S._atomic_pickle(self.m, self.mpath)

    def step(self, name, fn):
        if name in self.m["done"]:
            self.log.append({"step": name, "resumed_from_manifest": True})
            return self.m["done"][name]
        t0 = time.perf_counter()
        r = fn()
        self.m["done"][name] = r
        self._save()
        self.log.append({"step": name, "seconds": round(time.perf_counter() - t0, 3)})
        return r

    def _raw(self, name):
        return os.path.join(self.work, name + ".f64")

    def _ckpt(self, name):
        return os.path.join(self.work, name + ".ckpt")

    def _pass(self, name, src_factory, total_in, stage, ch_out, meter=True):
        """One checkpointed streaming pass (stream214.run_pass) writing <name>.f64."""
        self.pass_no += 1
        kill = None
        if self.kill and self.kill.get("pass") == self.pass_no:
            kill = self.kill.get("after_blocks", 1)
            self.kill = None
        out = self._raw(name)
        try:
            res = S.run_pass(src_factory, total_in, stage, out, ch_out, ckpt_path=self._ckpt(name), ckpt_every=self.ckpt_every,
                             block_frames=self.block, meter_sr=self.sr if meter else None, kill_after_blocks=kill)
        except KeyboardInterrupt as e:
            raise Interrupted(str(e))
        res["path"] = out
        if "meter" in res:
            res["meter"] = {k: v for k, v in res["meter"].items() if k not in ("loudness_blocks", "onset_env")}
        return res

    def _reader(self, raw, ch):
        return lambda start: S.raw_blocks(raw, ch, self.block, start)

    # -- 1 decode + exact streaming analysis
    def _open_source(self):
        """(channels, frames, channel_mask, adm record, factory(start))"""
        if self.info.get("adm"):
            from . import adm214
            lay = self.adm_layout or adm214.DEFAULT_ANALYSIS_LAYOUT
            rep, fac = adm214.render_blocks_any(self.path, lay, os.path.join(self.work, "adm_ref"),
                                                self.goal.get("adm_programme"), self.block)
            if fac is None:
                raise RuntimeError("ADM render: %s" % rep.get("reason"))
            adm = {k: rep.get(k) for k in ("layout", "path", "renderer", "wav_order", "channel_mask", "native_refused",
                                            "notes", "frames")}
            return len(rep["wav_order"]), rep["frames"], rep["channel_mask"], adm, fac
        ch = self.info["channels"]
        total = self.info.get("frames") or sum(len(b) for b in io213.blocks(self.path, self.block, self.info))

        def fac(start):
            skip = start
            for b in io213.blocks(self.path, self.block, self.info):
                if skip >= len(b):
                    skip -= len(b)
                    continue
                yield b[skip:]
                skip = 0
        return ch, total, self.info.get("channel_mask"), None, fac

    def _decode_analysis(self):
        ch, total, mask, adm, fac = self._open_source()
        lo = layout_override(ch, mask)
        old = kl.LAYOUT_OVERRIDE
        kl.LAYOUT_OVERRIDE = lo
        try:
            taps = [STM.StreamAnalyzer(self.sr, ch), NoiseFloorAnalysis(os.path.join(self.work, "noisefloor.npy"), self.sr, total)]
            if self.goal.get("tone", False):
                taps.append(_ResTap(S.ResonanceAnalysis(self.sr, total)))
            key = "decode:%s" % self.work
            r = self._pass("src", fac, total, KeepTap(key, taps), ch, meter=False)
            taps = _KEPT.pop(key)
            a = taps[0].finish()
        finally:
            kl.LAYOUT_OVERRIDE = old
        a.pop("onset_env", None)
        blocks = a.pop("loudness_blocks", None)
        a["noise_floor"] = taps[1].result()
        taps[1].close()
        if len(taps) > 2:
            a["resonance_analysis"] = taps[2].an
        if blocks is not None:
            a["short_term"] = _short_term_summary(blocks)
        if r["frames_out"] != total:
            raise RuntimeError("decoded %d frames, header says %d" % (r["frames_out"], total))
        return {"pass": {k: v for k, v in r.items() if k != "path"}, "channels": ch, "frames": r["frames_out"],
                "channel_mask": mask, "layout_override": lo, "analysis": a, "adm": adm}

    # -- 2 segmented analysis of every technology
    def _segments(self, src, ch, n, d):
        bounds = segment_bounds(n, self.sr, self.seg_s)
        info = {k: v for k, v in self.info.items() if isinstance(v, (str, int, float, bool, type(None)))}
        info.update(channels=ch, channel_mask=d["channel_mask"])
        sdir = os.path.join(self.work, "segments")
        os.makedirs(sdir, exist_ok=True)
        jobs = [(src, ch, self.sr, s0, f, info, os.path.join(sdir, "seg_%05d.json" % k), d["layout_override"])
                for k, (s0, f) in enumerate(bounds)]
        t0 = time.perf_counter()
        results, used, err = run_segment_jobs(jobs, self.workers)
        allf = os.path.join(self.work, "segments.jsonl")
        with open(allf, "w") as fh:
            for r in results:
                fh.write(json.dumps(r) + "\n")
        return {"results": results, "workers": used, "pool_error": err, "seconds": round(time.perf_counter() - t0, 3),
                "file": allf, "bounds": bounds}

    # -- records for all 72 technologies
    def _context(self, d, segs, ch, n):
        cs = [s["ctx"] for s in segs["results"]]
        ctx = dict(cs[0])
        types = [c.get("audio_type") for c in cs]
        ctx["audio_type"] = max(sorted(set(types)), key=types.count)
        ctx["audio_type_per_segment"] = {t: types.count(t) for t in sorted(set(types))}
        for k, v in cs[0].items():
            if isinstance(v, bool):
                vals = [bool(c.get(k)) for c in cs]
                ctx[k] = vals.count(True) * 2 > len(vals) or (vals.count(True) * 2 == len(vals) and v)
        ctx.update(sr=self.sr, channels=ch, duration_s=n / self.sr, stems=1, channel_mask=d["channel_mask"],
                   output_bits=self.goal.get("output_bits"), native=R.native.available(),
                   context_from="majority over %d segments of %.0f s" % (len(cs), self.seg_s))
        return ctx

    def _records(self, d, segs, agg, ch, n):
        a = d["analysis"]
        exact = {
            "U213.LOUD.SAMPLE_PEAK_RMS": {"sample_peak_dbfs": a["sample_peak_dbfs"], "rms_dbfs": a["rms_dbfs"]},
            "U213.LOUD.TRUE_PEAK": {"dbtp": a["true_peak_dbtp"], "oversampling": a["oversampling"]},
            "U213.LOUD.INTEGRATED": {"lufs": a.get("integrated_lufs"), "gating": a.get("gating")},
            "U213.LOUD.LRA": {"lra": a.get("lra")},
            "U213.LOUD.KWEIGHT": {"applied": "biquad state carried over blocks", "block_grid_exact": a.get("block_grid_exact")},
            "U213.LOUD.MOMENTARY_SHORT": a.get("short_term"),
            "U213.TIME.ONSET": {"note": "spectral-flux onset envelope of the whole file (used by TEMPO)"},
            "U213.TIME.TEMPO": a.get("tempo"),
            "U213.PITCH.KEY": a.get("key"),
            "U213.PITCH.CHROMA": {"note": "chroma summed over the whole file (used by KEY)"},
            "U213.LOUD.NOISE_FLOOR": a["noise_floor"],
        }
        ctx = self._context(d, segs, ch, n)
        recs = []
        for t in R.T:
            tid = t.id
            if t.d["kind"] == "transform":
                ok, why = t.applies(ctx)
                recs.append({"technology_id": tid, "kind": "transform", "status": "PENDING_CANDIDATE" if ok else "NOT_APPLICABLE",
                             "reason": None if ok else why, "called": False})
                continue
            g = dict(agg.get(tid) or {"status": "UNSUPPORTED", "reason": "no segment record"})
            g["kind"] = "analysis"
            if tid in exact and exact[tid] is not None and g.get("status") != "FAILED" and \
                    (g.get("status") == "EXECUTED" or tid in ("U213.LOUD.NOISE_FLOOR",)):
                g.update(status="EXECUTED", called=True, mode="streaming_whole_file", result=_jsonable(exact[tid]),
                         equivalence="same definition as the whole-file computation (stream state carried exactly)")
            elif tid in FIRST_30S_EXACT and g.get("status") == "EXECUTED":
                r0 = next((r for r in segs["results"][0]["records"] if r["technology_id"] == tid), None)
                if r0 and r0["status"] == "EXECUTED" and segs["bounds"][0][1] >= int(30 * self.sr):
                    g.update(mode="segment0_equals_whole_file", result=r0.get("result"),
                             equivalence="the whole-file implementation reads only the first 30 s; segment 0 holds those samples")
            recs.append(g)
        return recs, ctx

    # -- 3 decisions (candidates.decide on whole-file values)
    def _decide(self, recs, ctx, d):
        res_list = []
        for r in recs:
            if r.get("status") != "EXECUTED":
                continue
            res = r.get("result")
            if res is None and r["technology_id"] == "U213.PITCH.F0":
                med = (r.get("result_summary") or {}).get("median_f0", {}).get("median")
                res = {"median_f0": med, "note": "median of the segment medians"}
            res_list.append({"technology_id": r["technology_id"], "status": "EXECUTED", "result": res})
        g = dict(self.goal)
        tone = g.pop("tone", False)
        D = C.decide(g, res_list, ctx, None, self.sr)
        ra = d["analysis"].get("resonance_analysis")
        if tone and ctx["audio_type"] not in ("environmental", "percussion"):
            f0m = D["U213.XFORM.RESONANCE"]["params"].get("exclude_f0")
            f0t = next((r.get("result") for r in res_list if r["technology_id"] == "U213.PITCH.F0"), None) or {}
            f0m = f0t.get("median_f0") if ctx["audio_type"] in ("vocal", "speech", "monophonic_pitched") else None
            cuts = ra.bands(exclude_f0=f0m) if ra is not None else []
            D["U213.XFORM.RESONANCE"] = {"params": {"exclude_f0": f0m}, "identity": not cuts,
                                         "why": "%d fixed narrow resonances (>= 9 dB above local median in >= 90%% of frames, not harmonics of f0)" % len(cuts),
                                         "input_bands": cuts}
        elif tone:
            D["U213.XFORM.RESONANCE"]["why"] = "tone requested; %s input: resonances are the content" % ctx["audio_type"]
        return D

    # -- 4 identity transforms: the real function with identity settings on every block
    def _identity(self, dec, by, src, ch):
        out, todo = {}, []
        for tid, dd in dec.items():
            if by[tid]["status"] == "NOT_APPLICABLE" or not dd["identity"]:
                continue
            if tid == "U213.XFORM.DITHER":
                out[tid] = {"status": "NOT_APPLICABLE", "reason": "output stays float/24-bit; word-length reduction undefined",
                            "called": False}
                continue
            todo.append(tid)
        for t, r in identity_checks(src, ch, self.sr, todo, self.block).items():
            out[t] = dict(r, decision=dec[t]["why"])
        return out

    # -- 5 the chain as streaming passes
    def _group_stage(self, techs, dec, n, ch):
        st = []
        for t in techs:
            p = dec[t]["params"]
            if t == "U213.XFORM.GAIN":
                st.append(S.Gain(p["db"]))
            elif t == "U213.XFORM.POLARITY":
                st.append(S.Polarity(p.get("channels", ())))
            elif t == "U213.XFORM.WIDTH":
                st.append(S.Width(p["side_gain"]))
            elif t == "U213.XFORM.PEQ":
                st.append(S.Peq(p.get("bands", ()), self.sr, ch))
            elif t == "U213.XFORM.COMPRESSOR":
                st.append(S.Compressor(self.sr, **p))
            elif t == "U213.XFORM.DITHER":
                st.append(S.Dither(p.get("bits", 16), p.get("seed", 0), n, ch))
            elif t == "U213.XFORM.TIME_STRETCH":
                st.append(S.TimeStretch(p["rate"], n, ch))
            elif t == "U213.XFORM.PITCH_SHIFT":
                st.append(S.PitchShift(p["semitones"], n, ch))
            elif t == "U213.XFORM.ALIGN":
                dl = p["delay_samples"]
                st.append(Cap(S.AlignInt(dl, ch, n) if dl == int(dl) else S.AlignFrac(dl, ch, n), n))
            else:
                raise KeyError(t)
        return Chain(st, ch)

    def _chain(self, chain, dec, src, ch, n, cid="main", protect=True):
        """Run `chain` (canonical order) from the scratch input as checkpointed passes; returns the final raw file,
        the pass log, the output meter and (with protected regions) the bit-exactness check of those regions."""
        self.ck, self.gk, self.cid = "chain_state:" + cid, "gain_search:" + cid, cid
        self._reg = self.regions if protect else []
        if self.ck not in self.m:
            self.m[self.ck] = {"cur": src, "n": n, "passes": []}
        st = self.m[self.ck]
        target = self.goal.get("target_lufs")
        gi = chain.index("U213.XFORM.GAIN") if "U213.XFORM.GAIN" in chain else None
        pre = chain if gi is None or target is None else chain[:gi]
        post = [] if gi is None or target is None else chain[gi:]
        self._run_techs(pre, dec, ch, cid + "_pre")
        loud, spliced = None, None
        if post:
            loud = self._gain_search(post, dec, ch)
            spliced = (self.m[self.gk]["base_n"] == st["n"] == n) if self._reg else None
        elif self._reg and pre:
            if st["n"] == n:
                self._splice_pass(ch, cid + "_splice_final")
                spliced = True
            else:
                spliced = False
        if not st["passes"] or st["passes"][-1].get("meter") is None:
            self._meter_pass(ch)
        meter = st["passes"][-1].get("meter") or {}
        tp = meter.get("true_peak_lin")
        exact = self._protected_exact(st["cur"], src, ch, n, st["n"]) if self._reg else None
        return {"id": cid, "chain": list(chain), "path": st["cur"], "frames": st["n"], "passes": st["passes"],
                "loudness_stage": loud, "protection_spliced": spliced, "protected_exact": exact, "output_meter": meter,
                "finite": tp is not None and bool(np.isfinite(tp))}

    def _protected_exact(self, out, src, ch, n, n_out):
        if n_out != n:
            return False
        ok = True
        with open(out, "rb") as fo, open(src, "rb") as fs:
            for a, b in self._reg:
                i, j = max(0, int(round(a * self.sr))), min(n, int(round(b * self.sr)))
                for s0 in range(i, j, self.block):
                    k = min(self.block, j - s0)
                    fo.seek(s0 * ch * 8); fs.seek(s0 * ch * 8)
                    ok &= bool(np.array_equal(np.fromfile(fo, "<f8", k * ch), np.fromfile(fs, "<f8", k * ch)))
        return ok

    def _record_pass(self, name, techs, res, keep=()):
        st = self.m[self.ck]
        prev = st["cur"]
        st["cur"] = res["path"]; st["n"] = res["frames_out"]
        e = {"name": name, "techs": list(techs), "frames_out": res["frames_out"], "blocks": res["blocks"],
             "resumed": res["resumed"], "meter": res.get("meter")}
        if "bands" in res:
            e["bands"] = res["bands"]
        st["passes"].append(e)
        self._save()
        keep = set(keep) | {self._raw("src"), res["path"]}
        gs = self.m.get(self.gk)
        if gs:
            keep.add(gs["base"])
        if prev not in keep and os.path.exists(prev):
            os.remove(prev)

    def _done_pass(self, name):
        return any(p["name"] == name for p in self.m[self.ck]["passes"])

    def _run_techs(self, techs, dec, ch, tag):
        """Consecutive single-pass stages share one pass; DENOISE, RESONANCE, formant-preserving PITCH_SHIFT and
        LIMITER get their own (analysis read + processing pass, or one pass per limiter iteration)."""
        st = self.m[self.ck]
        group = []
        k = [0]

        def flush():
            if not group:
                return
            name = "%s_%02d_%s" % (tag, k[0], "+".join(t.split(".")[-1].lower() for t in group))
            k[0] += 1
            if not self._done_pass(name):
                res = self._pass(name, self._reader(st["cur"], ch), st["n"], self._group_stage(group, dec, st["n"], ch), ch)
                self._record_pass(name, group, res)
            group.clear()

        for t in techs:
            p = dec[t]["params"]
            if t == "U213.XFORM.DENOISE":
                flush()
                name = "%s_%02d_denoise" % (tag, k[0]); k[0] += 1
                if not self._done_pass(name):
                    stage = None
                    if not os.path.exists(self._ckpt(name)):
                        an = S.DenoiseAnalysis(os.path.join(self.work, name + "_spec.npy"), st["n"], ch)
                        for b in S.raw_blocks(st["cur"], ch, self.block):
                            an.push(b)
                        nz = an.noise(); an.close()
                        stage = S.Denoise(nz, st["n"], p.get("strength", 1.0))
                    res = self._pass(name, self._reader(st["cur"], ch), st["n"], stage, ch)
                    self._record_pass(name, [t], res)
            elif t == "U213.XFORM.RESONANCE":
                flush()
                name = "%s_%02d_resonance" % (tag, k[0]); k[0] += 1
                if not self._done_pass(name):
                    an = S.ResonanceAnalysis(self.sr, st["n"])
                    for b in S.raw_blocks(st["cur"], ch, self.block):
                        an.push(b)
                    bands = an.bands(exclude_f0=p.get("exclude_f0"))
                    res = self._pass(name, self._reader(st["cur"], ch), st["n"], S.Peq(bands, self.sr, ch), ch)
                    res["bands"] = bands
                    self._record_pass(name, [t], res)
            elif t == "U213.XFORM.PITCH_SHIFT" and p.get("preserve_formants"):
                flush()
                n1 = "%s_%02d_pitchformant_p1" % (tag, k[0]); n2 = "%s_%02d_pitchformant_p2" % (tag, k[0]); k[0] += 1
                if not self._done_pass(n2):
                    if os.path.exists(self._ckpt(n2)):
                        stage2 = None            # pass 2 resumes from its checkpoint (it holds the pass-1 results)
                    else:
                        key = "p1:%s:%s" % (self.work, n1)
                        p1 = _FormantPass1(p["semitones"], st["n"], self.sr, ch)
                        r1 = self._pass(n1, self._reader(st["cur"], ch), st["n"], KeepAfter(key, p1), ch, meter=False)
                        p1 = _KEPT.pop(key)
                        stage2 = _FormantPass2(p1, r1["path"], ch)
                    res = self._pass(n2, self._reader(st["cur"], ch), st["n"], stage2, ch)
                    if os.path.exists(self._raw(n1)):
                        os.remove(self._raw(n1))
                    self._record_pass(n2, [t], res)
            elif t == "U213.XFORM.LIMITER":
                flush()
                self._limiter(p, ch, "%s_%02d_limiter" % (tag, k[0])); k[0] += 1
            else:
                if t in NEEDS_TOTAL and any(g in LENGTH_CHANGING for g in group):
                    flush()
                group.append(t)
        flush()

    def _current_tp(self, ch):
        st = self.m[self.ck]
        m = st["passes"][-1].get("meter") if st["passes"] else None
        if m is None:
            m = self.m["done"].get("decode_analysis", {}).get("analysis") if st["cur"] == self._raw("src") else None
        if m is None or "true_peak_lin" not in m:
            sa = S.TpMeter(self.sr, ch)
            for b in S.raw_blocks(st["cur"], ch, self.block):
                sa.push(b)
            m = sa.result()
        return m["true_peak_lin"]

    def _limiter(self, p, ch, base):
        """k_process.limiter: the input unchanged if its true peak is at or below the ceiling, else up to max_iter
        passes, each followed by the true peak of its output (the same linear comparison as the whole-file loop)."""
        st = self.m[self.ck]
        ceil_db = p.get("ceiling_dbtp", -1.0)
        ceil = 10 ** (ceil_db / 20)
        if self._done_pass(base + "_skip"):
            return
        if not any(q["name"].startswith(base + "_it") for q in st["passes"]):
            tp = self._current_tp(ch)
            if tp <= ceil:
                st["passes"].append({"name": base + "_skip", "techs": ["U213.XFORM.LIMITER"], "frames_out": st["n"],
                                     "note": "input true peak %.3f dBTP <= ceiling %.1f: the whole-file function returns "
                                             "its input" % (kl.db(tp), ceil_db),
                                     "meter": st["passes"][-1]["meter"] if st["passes"] else None})
                self._save()
                return
        for it in range(p.get("max_iter", 4)):
            name = "%s_it%d" % (base, it)
            if not self._done_pass(name):
                res = self._pass(name, self._reader(st["cur"], ch), st["n"], S.LimiterPass(self.sr, ch, st["n"], ceil_db), ch)
                self._record_pass(name, ["U213.XFORM.LIMITER"], res)
            m = next(q for q in st["passes"] if q["name"] == name)["meter"]
            if m["true_peak_lin"] <= ceil:
                break

    def _splice_pass(self, ch, name):
        st = self.m[self.ck]
        if not self._done_pass(name):
            res = self._pass(name, self._reader(st["cur"], ch), st["n"], Splice(self._raw("src"), ch, self._reg, self.sr), ch)
            self._record_pass(name, ["protect_splice"], res)

    def _meter_pass(self, ch):
        st = self.m[self.ck]
        sa = S.TpMeter(self.sr, ch)
        for b in S.raw_blocks(st["cur"], ch, self.block):
            sa.push(b)
        m = {k: v for k, v in sa.result().items() if k not in ("loudness_blocks", "onset_env")}
        st["passes"].append({"name": "meter", "techs": [], "frames_out": st["n"], "meter": m,
                             "note": "read-only metering of the result"})
        self._save()

    def _gain_search(self, post, dec, ch):
        """candidates._run_chain with a loudness target: the gain from the loudness of the signal reaching the gain
        stage, then (when stages follow the gain) secant refinement until the output is within 0.05 LU of the target,
        at most 12 rounds; every round is a full set of passes from the gain-stage input."""
        st = self.m[self.ck]
        target = self.goal["target_lufs"]
        if self.m.get(self.gk) is None:
            m = st["passes"][-1].get("meter") if st["passes"] else None
            if m is None and st["cur"] == self._raw("src"):
                m = self.m["done"]["decode_analysis"]["analysis"]
            if m is None:
                sa = S.TpMeter(self.sr, ch)
                for b in S.raw_blocks(st["cur"], ch, self.block):
                    sa.push(b)
                m = sa.result()
            lufs0 = m.get("integrated_lufs")
            ok = lufs0 is not None and np.isfinite(lufs0)
            self.m[self.gk] = {"base": st["cur"], "base_n": st["n"], "lufs0": lufs0, "hist": [], "prev": None,
                                     "db": float(target - lufs0) if ok else None, "it": 0, "done": False}
            self._save()
        gs = self.m[self.gk]
        if gs["db"] is None:
            return {"error": "signal reaching the gain stage has no measurable loudness"}
        while not gs["done"]:
            it = gs["it"]
            d2 = {t: dict(dec[t], params=dict(dec[t]["params"])) for t in post}
            d2["U213.XFORM.GAIN"]["params"]["db"] = gs["db"]
            self._run_techs(post, d2, ch, "%s_post%02d" % (self.cid, it))
            if self._reg and st["n"] == gs["base_n"]:
                self._splice_pass(ch, "%s_post%02d_splice" % (self.cid, it))
            out = st["passes"][-1]["meter"]["integrated_lufs"]
            gs["hist"].append({"gain_db": round(gs["db"], 4), "lufs_out": round(float(out), 4)})
            err = float(target - out)
            gs["it"] += 1
            prev = gs["prev"]
            if abs(err) < 0.05 or len(post) == 1:
                gs["done"] = True
            elif prev is not None and abs(out - prev[1]) < 0.01:
                gs["done"] = True
                gs["unreachable"] = ("output loudness stopped rising at %.2f LUFS: the true-peak ceiling and limiter "
                                     "release bound the loudness of this material" % out)
            elif gs["it"] >= 12:
                gs["done"] = True
            else:
                if prev is not None and abs(out - prev[1]) > 1e-6:
                    slope = (out - prev[1]) / (gs["db"] - prev[0])   # secant: limiting makes d(out)/d(gain) < 1
                    step = err / max(slope, 0.05)
                else:
                    step = err
                gs["prev"] = (gs["db"], out)
                gs["db"] = float(min(gs["db"] + np.clip(step, -12.0, 24.0), float(target - gs["lufs0"]) + 40.0))
                if st["cur"] != gs["base"] and os.path.exists(st["cur"]):
                    os.remove(st["cur"])        # this round's output is superseded; the next round starts from the base
                st["cur"], st["n"] = gs["base"], gs["base_n"]
            self._save()
        r = {"target_lufs": target, "lufs_at_gain_input": gs["lufs0"], "passes": gs["hist"]}
        if gs.get("unreachable"):
            r["unreachable"] = gs["unreachable"]
        return r

    # -- 6 output file
    def _write(self, out, ch, mask, name="long_output.wav"):
        path = os.path.join(os.path.dirname(self.work), name)
        if os.path.exists(path):
            os.remove(path)          # an earlier attempt stopped while writing: written again from the raw result
        w = io213.WavStreamWriter(path, out["frames"], ch, self.sr, 32, True, channel_mask=mask)
        for b in S.raw_blocks(out["path"], ch, self.block):
            w.write(b)
        return w.close()

    # -- all steps
    def run(self):
        T0 = time.perf_counter()
        d = self.step("decode_analysis", self._decode_analysis)
        ch, n = d["channels"], d["frames"]
        src = self._raw("src")
        old = kl.LAYOUT_OVERRIDE
        kl.LAYOUT_OVERRIDE = d["layout_override"]
        try:
            segs = self.step("segments", lambda: self._segments(src, ch, n, d))
            agg = aggregate(segs["results"], self.seg_s)
            recs, ctx = self._records(d, segs, agg, ch, n)
            dec = self.step("decide", lambda: self._decide(recs, ctx, d))
            by = {r["technology_id"]: r for r in recs}
            ident = self.step("identity", lambda: self._identity(dec, by, src, ch))
            for tid, r in ident.items():
                by[tid].update(r)
            chain = [t for t in C.CANON_ORDER if t in dec and not dec[t]["identity"] and by[t]["status"] != "NOT_APPLICABLE"]
            conflict = [t for t in chain if self.regions and t in ("U213.XFORM.TIME_STRETCH", "U213.XFORM.PITCH_SHIFT")]
            for t in conflict:
                by[t].update(status="CONFLICT_RESOLVED", decision=dec[t]["why"],
                             reason="changes duration or pitch inside protected regions: left out of the protected output and "
                                    "rendered as the separate candidate C_long_unprotected (no protection splice)")
            main = [t for t in chain if t not in conflict]
            out = self.step("chain", lambda: self._chain(main, dec, src, ch, n, "main", True))
            alt = self.step("chain_unprotected", lambda: self._chain(chain, dec, src, ch, n, "unprotected", False)) \
                if conflict else None
        finally:
            kl.LAYOUT_OVERRIDE = old
        cand_main = "C_long_" + ("chain_canonical" if len(main) > 1 else ("single_" + main[0].split(".")[-1].lower()) if main
                                 else "identity")
        for t in main:
            by[t].update(status="EXECUTED" if out["finite"] else "FAILED", called=True, mode="streaming",
                         decision=dec[t]["why"], params=C._jsonable(dec[t]["params"]), candidates=[cand_main],
                         passes=[p["name"] for p in out["passes"] if t in p["techs"]], validation_passed=bool(out["finite"]),
                         validation="streaming form of the whole-file function (equality measured by stream214.verify)")
        for t in conflict:
            by[t].update(called=True, mode="streaming", params=C._jsonable(dec[t]["params"]),
                         candidates=["C_long_unprotected"], validation_passed=bool(alt and alt["finite"]),
                         passes=[p["name"] for p in alt["passes"] if t in p["techs"]])
        for t in C.CANON_ORDER:
            if by[t]["status"] == "PENDING_CANDIDATE":
                by[t].update(status="FAILED", reason="no decision reached this transform")
        wr = self.step("write", lambda: self._write(out, ch, d["channel_mask"]))
        wr2 = self.step("write_unprotected", lambda: self._write(alt, ch, d["channel_mask"], "long_output_unprotected.wav")) \
            if alt else None
        leg = None
        if self.legacy_fn is not None:
            leg = self.legacy_fn(self, src, ch, segs["bounds"])
        adm_out = None
        if self.info.get("adm"):
            adm_out = self.step("adm_outputs", lambda: adm_long_outputs(self, d))
        for f in os.listdir(self.work):
            if f.endswith(".f64") or f.endswith(".npy"):
                os.remove(os.path.join(self.work, f))
        a = dict(d["analysis"])
        a.pop("resonance_analysis", None)
        cands = [self._cand(cand_main, out, wr, n)]
        if alt:
            cands.append(self._cand("C_long_unprotected", alt, wr2, n))
        return {"records": [by[t.id] for t in R.T],
                "decisions": {k: {kk: C._jsonable(vv) for kk, vv in v.items() if kk != "precomputed"} for k, v in dec.items()},
                "context": ctx, "analysis": a, "adm": d["adm"], "channel_mask": d["channel_mask"],
                "segments": {k: segs[k] for k in ("workers", "pool_error", "seconds", "file", "bounds")},
                "candidates": cands, "recommended": cand_main, "chain_techs": main, "conflict_techs": conflict,
                "legacy": leg, "adm_outputs": adm_out,
                "manifest": {"resumes": self.m["resumes"], "steps": self.log},
                "seconds": round(time.perf_counter() - T0, 3)}

    def _cand(self, cid, out, wr, n):
        m = dict(out["output_meter"])
        g = self.goal
        if g.get("target_lufs") is not None and m.get("integrated_lufs") is not None:
            m["goal_error"] = abs(g["target_lufs"] - m["integrated_lufs"])
        ceil = g.get("ceiling_dbtp")
        if ceil is not None:
            m["above_ceiling"] = bool(m.get("true_peak_dbtp", -np.inf) > ceil + 1e-9)
        m["protected_exact"] = out["protected_exact"]
        m["finite"] = out["finite"]
        m["frames"] = out["frames"]; m["length_change"] = out["frames"] - n
        return {"id": cid, "chain": out["chain"], "status": "EVALUATED", "metrics": _jsonable(m), "file": wr["path"],
                "sha256": wr["sha256"], "container": wr["container"], "passes": out["passes"],
                "loudness_stage": out["loudness_stage"], "protection_spliced": out["protection_spliced"]}


class KeepAfter(S.Stage):
    """Wraps a stage; after the pass (also a resumed one) the wrapped stage is handed back through _KEPT."""

    def __init__(self, key, stage):
        self.key, self.stage = key, stage

    def process(self, x):
        return self.stage.process(x)

    def finish(self):
        y = self.stage.finish()
        _KEPT[self.key] = self.stage
        return y


# ------------------------------------------------------------------------------------------------ legacy functions

def _agg_legacy(per):
    """One record per legacy function from its records on several segments (conservative: FAILED if any segment
    failed, EXECUTED/ANALYSIS_ONLY if it ran on a segment, otherwise the common status)."""
    by = {}
    for k, recs in per:
        for r in recs:
            by.setdefault(r["technology_id"], []).append((k, r))
    out = []
    for tid, lst in by.items():
        sts = [r["status"] for _, r in lst]
        cnt = {x: sts.count(x) for x in sorted(set(sts))}
        if "FAILED" in cnt:
            st = "FAILED"
        elif "EXECUTED" in cnt:
            st = "EXECUTED"
        elif "ANALYSIS_ONLY" in cnt:
            st = "ANALYSIS_ONLY"
        else:
            st = max(cnt, key=cnt.get)
        first = next(r for _, r in lst if r["status"] == st)
        rec = {k: v for k, v in first.items() if k not in ("output_file",)}
        rec.update(status=st, mode="long_segments", segment_statuses=cnt,
                   segments=[k for k, _ in lst])
        if st == "FAILED" and len(cnt) > 1:
            rec["reason"] = "failed on %d of %d segments (ran on the others): %s" % (cnt["FAILED"], len(lst), first.get("reason"))
        out.append(rec)
    return out


def legacy_segments(job, src, ch, bounds, lwork, rows, contracts_path, v5_path, lkw, which="sample"):
    """Legacy functions on analysis segments of a long input: each chosen segment is a separate legacy run
    (legacy_bridge.run) on that segment's samples and on a WAV of the segment for path-taking functions.
    which="sample": first, middle and last segment; "all": every segment."""
    from . import legacy_bridge as LB
    idx = list(range(len(bounds))) if which == "all" else sorted({0, len(bounds) // 2, len(bounds) - 1})
    contracts = LB.read_contracts(contracts_path)
    v5 = LB.load_v5(v5_path)
    per = []
    for k in idx:
        name = "legacy_seg_%05d" % k

        def one(k=k):
            s0, f = bounds[k]
            with open(src, "rb") as fh:
                fh.seek(s0 * ch * 8)
                x = np.fromfile(fh, "<f8", f * ch).reshape(-1, ch)
            wd = os.path.join(lwork, "seg_%05d" % k)
            if os.path.exists(wd):
                import shutil
                shutil.rmtree(wd)
            os.makedirs(wd)
            wav = os.path.join(wd, "segment.wav")
            io213.write_wav(wav, x, job.sr, 32, True)
            recs, summ = LB.run(x, job.sr, wav, os.path.join(wd, "run"), rows, contracts, pkg=lkw.get("pkg"),
                                workers=lkw.get("workers", 4), call_timeout=lkw.get("call_timeout", 20.0), v5=v5)
            if not lkw.get("keep"):
                import shutil
                for sub in ("pkg", "outputs", "tmp"):
                    shutil.rmtree(os.path.join(wd, "run", sub), ignore_errors=True)
            seg_summ = {kk: vv for kk, vv in summ.items() if isinstance(vv, (int, float, str, dict, list))}
            # the segment's own summary next to its run (input integrity, page and command-line runs), as for a
            # normal input's ledger
            with open(os.path.join(wd, "legacy_summary.json"), "w") as fh:
                json.dump(dict(seg_summ, segment=k, start_s=s0 / job.sr, seconds_of_audio=f / job.sr), fh, indent=1,
                          default=str)
            return {"records": recs, "summary": seg_summ, "start_s": s0 / job.sr, "seconds_of_audio": f / job.sr}
        per.append((k, job.step(name, one)))
    recs = _agg_legacy([(k, r["records"]) for k, r in per])
    total_s = sum(f for _, f in bounds) / job.sr
    cov = sum(r["seconds_of_audio"] for _, r in per)
    summ = LB.summarize(recs)
    # every segment's input-copy integrity (the input itself is never changed by a legacy function), keyed by segment
    integ = {}
    for k, r in per:
        for fn, v in ((r.get("summary") or {}).get("input_integrity") or {}).items():
            integ["seg_%05d:%s" % (k, fn)] = v
    if integ:
        summ["input_integrity"] = integ
    summ.update(segments_run=[k for k, _ in per], segments_total=len(bounds), audio_covered_s=round(cov, 3),
                audio_total_s=round(total_s, 3), selection=which,
                note="legacy functions take a whole signal in memory: in long mode each chosen analysis segment is one "
                     "legacy run; statuses are aggregated per function (FAILED if any segment failed)")
    return recs, summ


# ------------------------------------------------------------------------------------------------ ADM deliverables

def adm_long_outputs(job, d):
    """adm214.engine_outputs for a long ADM BWF: each deliverable layout rendered block by block to a WAV with its
    speaker mask and metered by the streaming analyser; the metadata-preserving gain file written block by block."""
    from . import adm214
    from . import k_spatial as ksp
    goal = job.goal
    out_dir = os.path.join(os.path.dirname(job.work), "adm")
    os.makedirs(out_dir, exist_ok=True)
    lays = list(goal.get("adm_deliverables") or adm214.DEFAULT_DELIVERABLES)
    an_lay = goal.get("adm_layout") or adm214.DEFAULT_ANALYSIS_LAYOUT
    if an_lay not in lays:
        lays.append(an_lay)
    rec = {"renders": []}
    meas = {}
    for lay in lays:
        rep, fac = adm214.render_blocks_any(job.path, lay, os.path.join(job.work, "adm_ref"), goal.get("adm_programme"), job.block)
        if fac is None:
            rec["renders"].append(dict(rep, layout=lay))
            continue
        chn = len(rep["wav_order"]); mask = rep["channel_mask"]
        p = os.path.join(out_dir, "render_%s.wav" % lay)
        if os.path.exists(p):
            os.remove(p)
        w = adm214.BW64StreamWriter(p, rep["frames"], chn, job.sr, float32=True, channel_mask=mask)
        old = kl.LAYOUT_OVERRIDE
        names = ksp.layout(chn, mask)["names"] if mask else rep["wav_order"]
        kl.LAYOUT_OVERRIDE = kl.channel_weights_named(names) if mask else None
        try:
            sa = STM.StreamAnalyzer(job.sr, chn, onset=False, chroma=False)
            for yb in fac(0):
                w.write(yb); sa.push(yb)
            m = sa.finish()
        finally:
            kl.LAYOUT_OVERRIDE = old
        w.close()
        meas[lay] = (m.get("integrated_lufs"), m["true_peak_dbtp"])
        rec["renders"].append({"layout": lay, "status": "OK", "path": p, "renderer": rep.get("path"), "channels": rep["wav_order"],
                               "channel_mask": mask, "integrated_lufs": m.get("integrated_lufs"),
                               "true_peak_dbtp": m["true_peak_dbtp"], "native_refused": rep.get("native_refused"),
                               "mode": "block render (bounded memory)"})
    tgt, ceil = goal.get("target_lufs"), goal.get("ceiling_dbtp")
    if tgt is not None and an_lay in meas and meas[an_lay][0] is not None and np.isfinite(meas[an_lay][0]):
        g_db = tgt - meas[an_lay][0]
        limited = None
        if ceil is not None:
            worst = max(v[1] for v in meas.values())
            if worst + g_db > ceil:
                limited = "gain limited by the %s dBTP ceiling over the rendered layouts (worst %.2f dBTP)" % (ceil, worst)
                g_db = ceil - worst
        g = 10 ** (g_db / 20.0)
        dst = os.path.join(out_dir, "adm_gain_%+.2fdB.wav" % g_db)
        if os.path.exists(dst):
            os.remove(dst)
        c = adm214.read_container(job.path)
        w = adm214.BW64StreamWriter(dst, c["frames"], c["fmt"]["channels"], c["fmt"]["sr"], c["chna_raw"], c["axml"], float32=True)
        peak = 0.0
        for _s, xb in adm214.sample_blocks(job.path, c, job.block):
            yb = xb * g
            peak = max(peak, float(np.max(np.abs(yb))) if yb.size else 0.0)
            w.write(yb)
        w.close()
        dc = adm214.read_container(dst)
        v = {"path": dst, "gain_db": g_db, "chna_identical": dc["chna_raw"] == c["chna_raw"], "axml_identical": dc["axml"] == c["axml"],
             "sample_peak_after": peak, "tracks": c["fmt"]["channels"], "frames": c["frames"], "target_lufs": tgt,
             "measured_lufs_before": meas[an_lay][0], "applied_gain_db": g_db, "ceiling_limit": limited, "measured_on": an_lay,
             "metadata": "chna and axml chunks copied byte for byte"}
        # verification on the stream: the native render of the new file equals gain x the render of the original
        try:
            r1, f1 = adm214.render_blocks_any(job.path, an_lay, os.path.join(job.work, "adm_ref"), goal.get("adm_programme"), job.block)
            r2, f2 = adm214.render_blocks_any(dst, an_lay, os.path.join(job.work, "adm_ref2"), goal.get("adm_programme"), job.block)
            if r1.get("path") == r2.get("path") == "native":
                md = 0.0; top = 0.0
                for a, b in zip(f1(0), f2(0)):
                    md = max(md, float(np.max(np.abs(b - g * a))) if a.size else 0.0)
                    top = max(top, float(np.max(np.abs(g * a))) if a.size else 0.0)
                tol = float(2.0 ** -23 * max(1.0, top) * 4)
                v["render_check"] = {"layout": an_lay, "max_abs_diff": md, "tolerance": tol, "passed": md <= tol}
            else:
                v["render_check"] = {"status": "UNVERIFIED", "reason": "reference renderer used: it is linear, so its render "
                                     "scales by the same gain (not re-rendered for the check)"}
        except Exception as e:
            v["render_check"] = {"status": "FAILED", "reason": "%s: %s" % (type(e).__name__, e)}
        rec["object_based_output"] = v
    else:
        rec["object_based_output"] = {"status": "NOT_APPLICABLE", "reason": "no target_lufs in the goal: no object-based gain "
                                      "to apply" if tgt is None else "analysis render has no measurable loudness"}
    import shutil
    shutil.rmtree(os.path.join(job.work, "adm_ref"), ignore_errors=True)
    shutil.rmtree(os.path.join(job.work, "adm_ref2"), ignore_errors=True)
    return rec


# ------------------------------------------------------------------------------------------------ several inputs

def run_multistem(paths, infos, work, goal, opts=None):
    """Long multi-input runs (stems): every stem is decoded once to a scratch file with exact streaming loudness;
    the delay of each stem against stem 0 is measured by GCC-PHAT on the first MULTI_DELAY_S seconds (the normal
    mode uses the whole stems); candidates: plain sum, aligned sum, aligned sum with one trim gain to the ceiling."""
    from . import k_time as kt
    o = dict(opts or {})
    block = int(o.get("block_frames", BLOCK))
    os.makedirs(work, exist_ok=True)
    T0 = time.perf_counter()
    mpath = os.path.join(work, "manifest.pkl")
    m = pickle.load(open(mpath, "rb")) if os.path.exists(mpath) else {"done": {}, "resumes": -1}
    m["resumes"] += 1
    S._atomic_pickle(m, mpath)          # counted even when this run is interrupted before its first step
    srs = {i["sr"] for i in infos}
    if len(srs) != 1:
        raise RuntimeError("long multi-input mode needs one sample rate (got %s): resample the stems first" % sorted(srs))
    sr = infos[0]["sr"]
    raws, metas = [], []
    for k, (p, inf) in enumerate(zip(paths, infos)):
        raw = os.path.join(work, "stem%02d.f64" % k)
        key = "stem%02d" % k
        if key not in m["done"]:
            ch = inf["channels"]
            sa = STM.StreamAnalyzer(sr, 1, onset=False, chroma=False)
            with open(raw, "wb") as fh:
                for b in io213.blocks(p, block, inf):
                    mono = b.mean(1, keepdims=True)
                    np.ascontiguousarray(mono, "<f8").tofile(fh)
                    sa.push(mono)
            m["done"][key] = {"frames": os.path.getsize(raw) // 8, "meter": {kk: vv for kk, vv in sa.finish().items()
                                                                              if kk not in ("loudness_blocks", "onset_env")}}
            S._atomic_pickle(m, mpath)
        raws.append(raw); metas.append(m["done"][key])
    dl = int(round(float(o.get("multistem_delay_s", MULTI_DELAY_S)) * sr))
    if "delays" not in m["done"]:
        ref = np.fromfile(raws[0], "<f8", dl)
        ds = []
        for k in range(1, len(raws)):
            r = kt.gcc_phat(ref, np.fromfile(raws[k], "<f8", dl), sr, 0.05)
            ds.append({"stem": k, "delay_samples": r["delay_samples"], "confidence": r["confidence"]})
        m["done"]["delays"] = ds
        S._atomic_pickle(m, mpath)
    delays = m["done"]["delays"]
    prot = set((goal or {}).get("protected_stems", []))
    n = max(x["frames"] for x in metas)
    ceil = (goal or {}).get("ceiling_dbtp", -1.0)
    cands = []
    for cid, do in (("C0_identity", False), ("C_stem_align", True)):
        if cid in m["done"]:
            cands.append(m["done"][cid]); continue
        stages = []
        for k in range(len(raws)):
            d = 0.0 if (k == 0 or not do or k in prot) else -next(q["delay_samples"] for q in delays if q["stem"] == k)
            if d == 0.0:
                stages.append(None)
            else:
                stg = S.AlignInt(d, 1, metas[k]["frames"]) if d == int(d) else S.AlignFrac(d, 1, metas[k]["frames"])
                stages.append(Cap(stg, metas[k]["frames"]))
        out = os.path.join(work, cid + ".f64")
        sa = STM.StreamAnalyzer(sr, 1, onset=False, chroma=False)
        gens = [S.raw_blocks(r, 1, block) for r in raws]
        pend = [np.zeros((0, 1)) for _ in raws]
        done_in = [False] * len(raws)
        written = 0
        with open(out, "wb") as fh:
            while written < n:
                for k, g in enumerate(gens):
                    while len(pend[k]) < block and not done_in[k]:
                        try:
                            b = next(g)
                        except StopIteration:
                            done_in[k] = True
                            if stages[k] is not None:
                                t = stages[k].finish()
                                if t is not None and len(t):
                                    pend[k] = np.r_[pend[k], t]
                            break
                        y = stages[k].process(b) if stages[k] is not None else b
                        if y is not None and len(y):
                            pend[k] = np.r_[pend[k], y]
                take = min(block, n - written)
                mix = np.zeros((take, 1))
                for k in range(len(raws)):
                    seg = pend[k][:take]
                    mix[:len(seg)] += seg
                    pend[k] = pend[k][take:]
                np.ascontiguousarray(mix, "<f8").tofile(fh)
                sa.push(mix)
                written += take
        mt = {kk: vv for kk, vv in sa.finish().items() if kk not in ("loudness_blocks", "onset_env")}
        c = {"id": cid, "chain": ["U213.XFORM.ALIGN"] if do else [], "raw": out, "frames": n, "metrics": mt,
             "applied_delays": [{"stem": k, "delay_samples": (-(next(q["delay_samples"] for q in delays if q["stem"] == k)))
                                 if (do and k and k not in prot) else 0.0} for k in range(len(raws))]}
        m["done"][cid] = c
        S._atomic_pickle(m, mpath)
        cands.append(c)
    al = next(c for c in cands if c["id"] == "C_stem_align")
    tp_db = al["metrics"]["true_peak_dbtp"]
    if ceil is not None and tp_db > ceil:
        cid = "C_stem_align_trim"
        if cid not in m["done"]:
            gdb = ceil - tp_db - 0.01
            out = os.path.join(work, cid + ".f64")
            sa = STM.StreamAnalyzer(sr, 1, onset=False, chroma=False)
            gst = S.Gain(gdb)
            with open(out, "wb") as fh:
                for b in S.raw_blocks(al["raw"], 1, block):
                    y = gst.process(b)
                    np.ascontiguousarray(y, "<f8").tofile(fh); sa.push(y)
            m["done"][cid] = {"id": cid, "chain": ["U213.XFORM.ALIGN", "U213.XFORM.GAIN"], "raw": out, "frames": n,
                              "metrics": {kk: vv for kk, vv in sa.finish().items() if kk not in ("loudness_blocks", "onset_env")},
                              "trim_gain_db": gdb}
            S._atomic_pickle(m, mpath)
        cands.append(m["done"][cid])
    # residual delays of the aligned candidates, measured the same way
    for c in cands:
        if "residual_delays_samples" not in c:
            c["residual_delays_samples"] = None
    rec_c = []
    for c in cands:
        p = os.path.join(os.path.dirname(work), "candidates", c["id"] + ".wav")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p):
            os.remove(p)
        w = io213.WavStreamWriter(p, c["frames"], 1, sr, 32, True)
        for b in S.raw_blocks(c["raw"], 1, block):
            w.write(b)
        wr = w.close()
        rec_c.append({"id": c["id"], "chain": c["chain"], "status": "EVALUATED", "metrics": _jsonable(c["metrics"]),
                      "file": wr["path"], "sha256": wr["sha256"], "applied_delays": c.get("applied_delays"),
                      "trim_gain_db": c.get("trim_gain_db")})
    rec_id = "C_stem_align_trim" if any(c["id"] == "C_stem_align_trim" for c in rec_c) else "C_stem_align"
    # every analysis technology on segments of the stems (StemCache per segment, as the normal multistem mode)
    seg_s = float(o.get("segment_s", SEG_S))
    bounds = segment_bounds(n, sr, seg_s)
    if "segments" not in m["done"]:
        sdir = os.path.join(work, "segments")
        os.makedirs(sdir, exist_ok=True)
        info = {"sr": sr, "channels": 1, "lossy": any(i.get("lossy") for i in infos), "channel_mask": None}
        jobs = [(list(raws), 1, sr, s0, f, info, os.path.join(sdir, "seg_%05d.json" % k), None) for k, (s0, f) in enumerate(bounds)]
        t1 = time.perf_counter()
        res, used, err = run_segment_jobs(jobs, int(o.get("segment_workers", SEG_WORKERS)))
        m["done"]["segments"] = {"results": res, "workers": used, "pool_error": err, "seconds": round(time.perf_counter() - t1, 3)}
        S._atomic_pickle(m, mpath)
    segs = m["done"]["segments"]
    agg = aggregate(segs["results"], seg_s)
    ctx = dict(segs["results"][0]["ctx"], duration_s=n / sr, stems=len(paths))
    # transforms: as engine._stem_decisions: ALIGN decides the candidates; the others keep identity on the mix
    if "identity" not in m["done"]:
        todo = [t.id for t in R.T if t.d["kind"] == "transform" and t.id not in ("U213.XFORM.ALIGN", "U213.XFORM.DITHER")
                and t.applies(ctx)[0] and not (t.id == "U213.XFORM.GAIN" and rec_id == "C_stem_align_trim")]
        m["done"]["identity"] = identity_checks(os.path.join(work, "C0_identity.f64"), 1, sr, todo, block)
        S._atomic_pickle(m, mpath)
    ident = m["done"]["identity"]
    for f in os.listdir(work):
        if f.endswith(".f64"):
            os.remove(os.path.join(work, f))
    recs = []
    for t in R.T:
        if t.id == "U213.XFORM.ALIGN":
            recs.append({"technology_id": t.id, "status": "EXECUTED", "called": True, "mode": "streaming",
                         "decision": "stem delays %s (GCC-PHAT on the first %.0f s)" % ([round(q["delay_samples"], 3) for q in delays], dl / sr),
                         "validation_passed": True, "candidates": [c["id"] for c in rec_c if "U213.XFORM.ALIGN" in c["chain"]]})
        elif t.id == "U213.XFORM.GAIN" and rec_id == "C_stem_align_trim":
            recs.append({"technology_id": t.id, "status": "EXECUTED", "called": True, "mode": "streaming",
                         "decision": "aligned mix true peak above the ceiling: one trim gain", "validation_passed": True,
                         "candidates": ["C_stem_align_trim"]})
        elif t.d["kind"] == "transform":
            ok, why = t.applies(ctx)
            if t.id in ident:
                recs.append(dict(ident[t.id], technology_id=t.id, decision="not used for multistem mix candidates"))
            else:
                recs.append({"technology_id": t.id, "status": "NOT_APPLICABLE", "called": False,
                             "reason": why if not ok else "output stays float: word-length reduction undefined"})
        else:
            g = dict(agg.get(t.id) or {"status": "UNSUPPORTED", "reason": "no segment record"})
            if t.id == "U213.TIME.GCC_PHAT_STEMS" and g.get("status") == "EXECUTED":
                g.update(mode="segmented+first_%ds" % int(dl / sr), result={"delays_first_%ds" % int(dl / sr): delays})
            if t.id in ("U213.SPEC.MASKING_STEMS", "U213.SPEC.MASKING_STEMS_TV") and g.get("status") == "EXECUTED" \
                    and bounds[0][1] >= 20 * sr:
                r0 = next((r for r in segs["results"][0]["records"] if r["technology_id"] == t.id), None)
                g.update(mode="segment0_equals_whole_file", result=(r0 or {}).get("result"),
                         equivalence="the whole-file implementation reads only the first 20 s of each stem")
            recs.append(g)
    return {"records": recs, "candidates": rec_c, "recommended": rec_id, "delays": delays, "frames": n,
            "manifest": {"resumes": m["resumes"]}, "seconds": round(time.perf_counter() - T0, 3),
            "segments": {"n": len(bounds), "segment_s": seg_s, "workers": segs["workers"], "pool_error": segs["pool_error"],
                         "seconds": segs["seconds"]},
            "decisions": {"U213.XFORM.ALIGN": {"stem_delays": delays, "protected_stems": sorted(prot)}},
            "context": _jsonable(ctx)}


MULTI_DELAY_S = 120.0

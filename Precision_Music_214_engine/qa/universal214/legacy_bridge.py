"""Legacy execution bridge: connects every legacy technology of the original package to one input.

For each of the legacy technologies found by the static audit (legacy_technology_ledger.json) this module
decides, for the CURRENT input, one of the nine statuses with evidence, and really calls the function when a
binding to the input exists:

* Python functions are imported from a sandbox copy of the original package, one subprocess per module.
  Arguments are bound from an *observed invocation contract* (how the legacy tests called the function,
  recorded by evidence/tools/legacy_tracer.py) or, when no test called it, from the signature by name.
  Array arguments are bound to the input signal (mono mixdown or the (frames, channels) matrix), sample-rate
  arguments to the input rate, audio path arguments to a WAV copy of the input; constants come from the
  observed test call.  A profiler records every package function that runs inside a call, so functions that
  ran as part of processing this input are recorded too (how="transitive").
* A function is EXECUTED (signal-shaped output) or ANALYSIS_ONLY (any other output) only when it was really
  called with input-derived data and returned finite output within the time budget.
* Lua sources need REAPER's Lua host (BLOCKED); C/C++/JS sources are only counted as run when a sandboxed call
  built or ran them on this input, and per-function execution inside a native binary is not traced
  (UNVERIFIED).

The sandbox: a copy of the package under the run directory; external programs other than a short allow-list
(ffmpeg, ffprobe, gcc/g++/cc, node, and binaries or Python scripts inside the sandbox) are refused, file
writes and deletes outside the sandbox are refused, and network connections other than to localhost are
refused.  Refusals are recorded as BLOCKED with the program, path or host.
"""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_natcov_collect():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pm214_natcov_collect", os.path.join(HERE, "tools", "natcov214", "collect.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


NC = _load_natcov_collect()
SR_NAMES = {"sr", "fs", "rate", "sample_rate", "samplerate", "sampling_rate", "sample_rate_hz", "sr_hz", "fs_hz"}
SR_VALUES = {8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000, 176400, 192000}
AUDIO_NAMES = {"x", "y", "audio", "signal", "sig", "samples", "data", "mono", "wave", "waveform", "buf", "buffer",
               "frames", "block", "mix", "a", "s", "src_audio", "audio_data", "pcm", "track", "input_signal"}
STEREO_NAMES = {"stereo", "lr", "st"}
PATH_IN_NAMES = {"path", "wav", "wav_path", "input_path", "infile", "in_path", "audio_path", "src", "source",
                 "file", "filename", "input", "input_file", "source_path", "src_path", "wav_file"}
PATH_OUT_NAMES = {"out", "output", "out_path", "dst", "dest", "target", "output_path", "outfile", "out_file",
                  "destination", "dst_path", "out_wav"}
DIR_NAMES = {"dir", "directory", "folder", "root", "workdir", "out_dir", "output_dir", "tmp", "tmpdir", "work_dir",
             "base", "base_dir", "outdir"}
AUDIO_EXT = {".wav", ".wave", ".flac", ".mp3", ".aif", ".aiff", ".ogg", ".opus", ".m4a", ".aac", ".w64", ".caf"}
STATUSES = ("EXECUTED", "ANALYSIS_ONLY", "IDENTITY_APPLIED", "NOT_APPLICABLE", "CONFLICT_RESOLVED", "BLOCKED",
            "UNSUPPORTED", "FAILED", "UNVERIFIED")


def py_index(pkg, rel):
    """For one source file: {(def line, audit qualname): (co_firstlineno, Python __qualname__)}.
    The static audit names a nested function "outer.inner"; Python names it "outer.<locals>.inner", and a
    decorated function's code starts at its first decorator line."""
    import ast
    try:
        tree = ast.parse(open(os.path.join(pkg, rel), encoding="utf-8", errors="replace").read())
    except (SyntaxError, OSError, ValueError):
        return {}
    out = {}

    def walk(node, aq, pq, in_func):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = aq + ch.name
                q = pq + ch.name
                first = min([ch.lineno] + [d.lineno for d in ch.decorator_list])
                out[(ch.lineno, a)] = (first, q)
                walk(ch, a + ".", q + ".<locals>.", True)
            elif isinstance(ch, ast.ClassDef):
                walk(ch, aq + ch.name + ".", pq + ch.name + ".", in_func)
            else:
                walk(ch, aq, pq, in_func)
    walk(tree, "", "", False)
    return out


def find_package(start=None):
    """The original package: the engine's own tree (working copy) or the sibling folder of the release."""
    base = os.path.abspath(start or os.path.join(HERE, "..", ".."))
    if os.path.exists(os.path.join(base, "skills", "precision-production", "scripts")):
        return base
    parent = os.path.dirname(base)
    for name in sorted(os.listdir(parent)):
        p = os.path.join(parent, name)
        if name.startswith("Precision_Music_212") and os.path.isdir(os.path.join(p, "skills")):
            return p
    return None


def load_contracts(paths):
    """Merge tracer outputs into {(file, line, qualname): [contract, ...]} (at most 3 distinct per function)."""
    out = {}
    for p in paths:
        if not os.path.exists(p):
            continue
        with open(p) as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if "qualname" not in j:
                    continue
                k = (j["file"], j["line"], j["qualname"])
                lst = out.setdefault(k, [])
                if len(lst) < 3 and all(c["sigkey"] != j["sigkey"] for c in lst):
                    c = {"argnames": j["argnames"], "args": j["args"], "sigkey": j["sigkey"],
                         "ret": j.get("ret"), "via_test": j.get("via_test")}
                    if "free" in j:
                        c["free"] = j["free"]
                    lst.append(c)
    return out


def compact_contracts(contracts, path):
    rows = [{"file": k[0], "line": k[1], "qualname": k[2], "contracts": v} for k, v in sorted(contracts.items())]
    with open(path, "w") as fh:
        json.dump(rows, fh)
    return len(rows)


def read_contracts(path):
    if not path or not os.path.exists(path):
        return {}
    return {(r["file"], r["line"], r["qualname"]): r["contracts"] for r in json.load(open(path))}


# ----------------------------------------------------------------------------------------------- parent side
def _sandbox(pkg, work):
    dst = os.path.join(work, "pkg")
    if not os.path.exists(dst):
        shutil.copytree(pkg, dst, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    return dst


def _write_inputs(work, x, sr, input_path):
    """Input data shared with the workers: float64 frames, a 24-bit WAV copy and the original file copy."""
    from . import io213
    os.makedirs(work, exist_ok=True)
    np.save(os.path.join(work, "input_frames.npy"), np.ascontiguousarray(x, dtype=np.float64))
    wav = os.path.join(work, "input.wav")
    # always written fresh (a resumed run never reuses an earlier copy)
    if os.path.lexists(wav):
        os.remove(wav)
    io213.write_wav(wav, x, sr, 24, False)
    orig = None
    if input_path:
        ext = os.path.splitext(input_path)[1].lower()
        orig = os.path.join(work, "input_original" + ext)
        if os.path.lexists(orig):
            os.remove(orig)
        shutil.copyfile(input_path, orig)
    return {"frames": os.path.join(work, "input_frames.npy"), "wav": wav, "original": orig, "sr": int(sr),
            "channels": int(x.shape[1]), "frames_n": int(x.shape[0])}


def load_v5(store):
    """Tracer-v5 store: {"dir", "index": {file: {"bundle", "targets": {"line|qualname": [uid, ...]}}}}, or None."""
    if not store:
        return None
    store = os.path.abspath(store)
    ix = os.path.join(store, "index.json")
    if not os.path.exists(ix):
        return None
    with open(ix) as fh:
        index = json.load(fh)
    return {"dir": store, "index": index["files"], "blobs": os.path.join(store, "blobs"),
            "audio_hashes": os.path.join(store, "audio_hashes.json"), "built": index.get("built")}


HEAVY_BUNDLE_BYTES = float(os.environ.get("PM214_HEAVY_BUNDLE_MB", "12")) * 1e6
HEAVY_MEM_GB = os.environ.get("PM214_HEAVY_MEM_GB", "8")
DISK_RESERVE_GB = float(os.environ.get("PM215_DISK_RESERVE_GB", "8"))   # (215) see the disk guard in run()


def _heavy(v5job):
    try:
        return bool(v5job) and os.path.getsize(v5job["bundle"]) > HEAVY_BUNDLE_BYTES
    except OSError:
        return False


def run(x, sr, input_path, work, rows, contracts, pkg=None, workers=4, call_timeout=20.0, module_budget=240.0,
        progress=None, v5=None):
    """Evaluate every legacy row for this input. Returns (records, summary)."""
    t0 = time.perf_counter()
    work = os.path.abspath(work)
    pkg = pkg or find_package()
    if pkg is None:
        recs = [_rec(r, "BLOCKED", "original package folder not found next to the engine") for r in rows]
        return recs, summarize(recs, t0)
    os.makedirs(work, exist_ok=True)
    sand = _sandbox(pkg, work)
    inp = _write_inputs(work, x, sr, input_path)
    integrity0 = _input_digests(inp)
    py = {}
    other = []
    for r in rows:
        f = r["original_source_file"]
        if f.endswith(".py"):
            py.setdefault(f, []).append(r)
        else:
            other.append(r)
    jobs = []
    by_key = {}
    for f, rs in sorted(py.items()):
        idx = py_index(sand, f)
        plan = []
        v5f = (v5 or {}).get("index", {}).get(f) if v5 else None
        for r in rs:
            first, pq = idx.get((r["line"], r["original_function"]), (r["line"], r["original_function"]))
            by_key[(f, first, pq)] = r["technology_id"]
            item = {"technology_id": r["technology_id"], "line": first, "qualname": pq,
                    "audit_qualname": r["original_function"], "contracts": contracts.get((f, first, pq), [])}
            if v5f:
                item["v5_targets"] = v5f["targets"].get("%d|%s" % (first, pq), [])
            plan.append(item)
        jobs.append((f, plan, ({"bundle": os.path.join(v5["dir"], "bundles", v5f["bundle"]), "blobs": v5["blobs"],
                                 "audio_hashes": v5["audio_hashes"]} if v5f else None)))
    res_dir = os.path.join(work, "results"); os.makedirs(res_dir, exist_ok=True)
    out_dir = os.path.join(work, "outputs")
    # (215, test harness only) resume after a reboot of the run's machine (see engine.run, PM215_CORPUS_RESUME): the
    # interrupted run's outputs and native-coverage files are moved back to the same paths its records name
    prior = os.environ.pop("PM215_PRIOR_LEGACY", None)
    if prior and os.path.isdir(prior):
        for d in ("outputs", "natcov"):
            if os.path.isdir(os.path.join(prior, d)) and not os.path.exists(os.path.join(work, d)):
                os.rename(os.path.join(prior, d), os.path.join(work, d))
        for d in ("pkg", "tmp"):
            shutil.rmtree(os.path.join(prior, d), ignore_errors=True)
    else:
        prior = None
    os.makedirs(out_dir, exist_ok=True)
    running = []
    pending = list(jobs)
    attempts_by_file = {}
    done = {}
    env = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg", QT_QPA_PLATFORM="offscreen", HOME=work,
               TMPDIR=os.path.join(work, "tmp"), PYTHONDONTWRITEBYTECODE="1")
    env.pop("DISPLAY", None)
    # (215, I_env) package GUI functions that require a local display (e.g. bench195_ui: "local display required") get
    # the virtual X display the batch runner started (PM215_XVFB_DISPLAY, Xvfb); declared in the legacy summary.
    # (215, R-U) the user's own written rights statement (PM215_RIGHTS_STATEMENT): the documented commands marked
    # "rights" may then run (PM214_INPUT_RIGHTS_CONFIRMED=1), and the worker sets the package's rights fields
    if os.environ.get("PM215_RIGHTS_STATEMENT") and os.path.isfile(os.environ["PM215_RIGHTS_STATEMENT"]):
        env["PM214_INPUT_RIGHTS_CONFIRMED"] = os.environ["PM214_INPUT_RIGHTS_CONFIRMED"] = "1"
    if os.environ.get("PM215_XVFB_DISPLAY"):
        env["DISPLAY"] = os.environ["PM215_XVFB_DISPLAY"]
    # natcov: native/JS/Lua code that legacy functions build or run on this input is counted per function
    ncov = os.path.join(work, "natcov")
    os.makedirs(ncov, exist_ok=True)
    smap = NC.source_map(pkg)
    with open(os.path.join(work, "natcov_sources.json"), "w") as fh:
        json.dump(smap, fh)
    env.update(PM214_NATCOV_DIR=ncov, PM214_NATCOV_SOURCES=os.path.join(work, "natcov_sources.json"))
    os.makedirs(env["TMPDIR"], exist_ok=True)
    reused = 0
    if prior:
        keep = []
        for job in pending:
            got = _prior_complete(os.path.join(prior, "results"), res_dir, job[0], job[1])
            if got is None:
                keep.append(job)
            else:
                done.update(got)
                reused += 1
        pending = keep
        with open(os.path.join(work, "resume215.json"), "w") as fh:
            json.dump({"prior": prior, "modules_reused": reused, "modules_evaluated_again": len(pending)}, fh)
    while pending or running:
        while pending and len(running) < workers:
            # (215, disk guard, test harness only) a new worker starts only while the disk keeps a reserve free: on
            # the long real corpus tracks a function's sandbox holds several full-length copies of the input, and
            # four such workers at once filled the disk (12-22, records then failed with 'No space left on device').
            # The module's time budget starts when its worker starts, so waiting here changes no budget.
            if running and shutil.disk_usage(env["TMPDIR"]).free < DISK_RESERVE_GB * (1 << 30):
                break
            # a module whose recorded-call bundle is large (its worker needs ~4-7 GB) gets a larger cap; at most one
            # such worker runs at a time, next to at most two ordinary ones, so the caps together stay within memory
            heavy_running = any(x[7] for x in running)
            pick = None
            for k, job in enumerate(pending):
                hv = _heavy(job[2])
                if hv and (heavy_running or len(running) > 2):
                    continue
                if not hv and heavy_running and len(running) >= 3:
                    continue
                pick = k
                break
            if pick is None:
                break
            f, plan, v5job = pending.pop(pick)[:3]
            attempt = sum(1 for x in attempts_by_file.get(f, []))
            attempts_by_file.setdefault(f, []).append(1)
            h = hashlib.sha1(f.encode()).hexdigest()[:12] + ("" if not attempt else ".r%d" % attempt)
            jf = os.path.join(res_dir, h + ".jobs.json")
            rf = os.path.join(res_dir, h + ".jsonl")
            with open(jf, "w") as fh:
                json.dump({"file": f, "plan": plan, "pkg": sand, "work": work, "inp": inp, "call_timeout": call_timeout,
                           "out_dir": out_dir, "v5": v5job, "parent": os.getpid()}, fh)
            budget = min(module_budget, 30.0 + call_timeout * max(1, len(plan)))
            env_j = dict(env, PM214_WORKER_MEM_GB=HEAVY_MEM_GB) if hv else env
            if hv:
                budget = max(budget, min(module_budget * 3, 30.0 + call_timeout * max(1, len(plan))))
            p = subprocess.Popen([sys.executable, "-I", "-B", os.path.join(HERE, "legacy_worker.py"), jf, rf],
                                 cwd=work, env=env_j, stdout=subprocess.DEVNULL, stderr=open(rf + ".err", "w"))
            running.append((p, f, plan, rf, time.perf_counter(), budget, v5job, hv))
        time.sleep(0.05)
        still = []
        for p, f, plan, rf, ts, budget, v5job, hv in running:
            rc = p.poll()
            if rc is None and time.perf_counter() - ts < budget:
                still.append((p, f, plan, rf, ts, budget, v5job, hv)); continue
            timed_out = rc is None
            if timed_out:
                p.kill(); p.wait()
            # (214) the ended worker's scratch folder (its cached input conversions and normalized copies, ~0.6 GB each
            # on the 20-minute input) is of no use to any other worker: removed so the run cannot fill the disk
            shutil.rmtree(os.path.join(env["TMPDIR"], "w%d" % p.pid), ignore_errors=True)
            got = _read_results(rf)
            left = [it for it in plan if it["technology_id"] not in got]
            if left and not timed_out and rc == 75 and len(attempts_by_file.get(f, [])) <= 80:
                # the worker stopped itself after a function hit the memory cap (that function's record is written);
                # a fresh worker continues with the rest
                pending.append((f, left, v5job))
                done.update(got)
                continue
            if left and timed_out and len(attempts_by_file.get(f, [])) <= 12:
                # (215, I_time) the module budget ran out while one function was being evaluated: that function is
                # charged with the time limit and a fresh worker (same budget rule) evaluates the rest, so functions
                # after a slow one are evaluated instead of being marked "budget exceeded before evaluation"
                begun = _last_begun(rf)
                slow = next((it for it in left if it["technology_id"] == begun), None)
                if slow is not None:
                    got[slow["technology_id"]] = {
                        "technology_id": slow["technology_id"], "status": "BLOCKED", "how": "none",
                        "reason": "did not finish within the module time budget of %.0f s (the worker evaluating it "
                                  "was stopped; the functions after it were evaluated by a fresh worker)" % budget}
                    _persist(res_dir, f, [got[slow["technology_id"]]])
                    rest = [it for it in left if it is not slow]
                    if rest:
                        pending.append((f, rest, v5job))
                    done.update(got)
                    continue
            if left and not timed_out and rc != 0 and len(attempts_by_file.get(f, [])) <= 6:
                # the worker died (native crash): the function being evaluated is charged with the crash and a fresh
                # worker continues with the rest, so one crashing function cannot cost its neighbours their evaluation
                begun = _last_begun(rf)
                crashed = next((it for it in left if it["technology_id"] == begun), left[0])
                got[crashed["technology_id"]] = {
                    "technology_id": crashed["technology_id"], "status": "FAILED", "how": "none",
                    "reason": "worker process died (exit %s, native crash) while this function was evaluated: %s" % (rc, _tail(rf + ".err"))}
                _persist(res_dir, f, [got[crashed["technology_id"]]])
                rest = [it for it in left if it is not crashed]
                if rest:
                    pending.append((f, rest, v5job))
                done.update(got)
                continue
            for item in plan:
                if item["technology_id"] not in got:
                    why = ("module time budget of %.0f s exceeded before this function was evaluated" % budget) if timed_out \
                        else "worker ended (exit %s) before this function was evaluated: %s" % (rc, _tail(rf + ".err"))
                    got[item["technology_id"]] = {"technology_id": item["technology_id"], "status": "BLOCKED" if timed_out else "FAILED",
                                                  "reason": why, "how": "none"}
                    _persist(res_dir, f, [got[item["technology_id"]]])
            done.update(got)
            if progress:
                progress(len(done), len(rows))
        running = still
    # transitive executions: functions entered while an input-dependent call succeeded
    trans = {}
    for rf in os.listdir(res_dir):
        if rf.endswith(".jsonl"):
            for line in open(os.path.join(res_dir, rf)):
                try:
                    j = json.loads(line)
                except ValueError:      # (215) a line cut short when the disk filled: no event in it
                    continue
                if j.get("kind") == "transitive":
                    for k in j["entered"]:
                        trans.setdefault(tuple(k), j["via"])
    for k, via in trans.items():
        tid = by_key.get(tuple(k) if isinstance(k, list) else k)
        if tid is None:
            continue
        cur = done.get(tid)
        if cur and cur["status"] in ("EXECUTED", "ANALYSIS_ONLY") and cur.get("input_level") != "none":
            continue
        prev = {kk: cur.get(kk) for kk in ("status", "reason")} if cur else None
        done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "transitive", "via": via,
                     "reason": "ran inside %s while it processed this input" % via, "direct_attempt": prev}
    # the package's documented command lines that take an audio file, run on this input's copy (214 phase 4): every
    # package function their processes entered ran while the command processed this input
    doc_in = {}
    doc_run = []
    if os.environ.get("PM214_DOC_INPUT", "1") == "1":
        doc_in, doc_run = _doc_input_commands(work, inp, x, sr, sand)
    for k, (name, desc, parts) in doc_in.items():
        tid = by_key.get(tuple(k))
        if tid is None:
            continue
        cur = done.get(tid)
        if cur and cur["status"] in ("EXECUTED", "ANALYSIS_ONLY") and cur.get("input_level") != "none":
            continue
        prev = {kk: cur.get(kk) for kk in ("status", "reason", "how")} if cur else None
        done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "documented_cli", "via": desc,
                     "command": name, "reason": "ran while %s processed this input" % desc, "direct_attempt": prev}
        if parts:
            done[tid]["adaptation"] = "; ".join(parts)
    # input-independent executions (214 phase 3): functions entered while a constant-argument call ran in this input's
    # run. They only replace NOT_APPLICABLE (and the "enclosing function did not run it" UNSUPPORTED of nested
    # functions); a FAILED/BLOCKED/UNVERIFIED/other UNSUPPORTED result on the input is never hidden by them.
    tnone = {}
    for rf in os.listdir(res_dir):
        if rf.endswith(".jsonl"):
            for line in open(os.path.join(res_dir, rf)):
                try:
                    j = json.loads(line)
                except ValueError:      # (215) a line cut short when the disk filled: no event in it
                    continue
                if j.get("kind") == "transitive_none":
                    for k in j["entered"]:
                        tnone.setdefault(tuple(k), j["via"])
    for k, via in tnone.items():
        tid = by_key.get(tuple(k) if isinstance(k, list) else k)
        if tid is None or tid == via:
            continue
        cur = done.get(tid)
        if cur and cur["status"] in ("EXECUTED", "ANALYSIS_ONLY"):
            continue
        if cur and not (cur["status"] == "NOT_APPLICABLE" or (cur["status"] == "UNSUPPORTED" and
                                                              cur.get("reason", "").startswith("nested function:"))):
            cur.setdefault("also_ran_input_independent_inside", via)
            continue
        prev = {kk: cur.get(kk) for kk in ("status", "reason")} if cur else None
        done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "transitive_none", "input_level": "none",
                     "via": via, "direct_attempt": prev,
                     "reason": "input-independent execution: ran inside %s's constant-argument call in this input's run "
                               "(no input-derived value reached it)" % via}
    # native / JS / Lua sources
    ran_files = {}
    for rf in os.listdir(res_dir):
        if rf.endswith(".jsonl"):
            for line in open(os.path.join(res_dir, rf)):
                try:
                    j = json.loads(line)
                except ValueError:      # (215) a line cut short when the disk filled: no event in it
                    continue
                if j.get("kind") == "external":
                    for f in j.get("source_files", []):
                        ran_files.setdefault(f, j["via"])
    # HTML pages that legacy functions built while they ran on this input: their own scripts are run in Chromium with
    # V8 coverage (tools/ui214/drive_pages.py); pages built from constants only are counted as input-independent
    pages_run = _drive_pages(out_dir, ncov, env, pkg)
    # package scripts run through their own documented command line on this input (CLI_CONTRACTS), and their own
    # synthetic node test once (input-independent)
    cli_notes, cli_cov, cli_run = _cli_contracts(work, x, sr, ncov, env, sand)
    for cf in cli_notes:
        ran_files.setdefault(cf, "documented command line")
    nat_weak, nat_none, nat_cli = {}, {}, {}
    try:
        nat = NC.collect(rows, ncov, smap, pkg)["functions"]
        # page coverage of pages built from the input's properties only (js_weak) or from constants only (js_none) is
        # collected on its own, so each function's record says which kind of input its run depended on
        for sub, keep in (("js_weak", nat_weak), ("js_none", nat_none)):
            if os.path.isdir(os.path.join(ncov, sub)):
                sdir = os.path.join(work, "natcov_" + sub)
                os.makedirs(sdir, exist_ok=True)
                if not os.path.lexists(os.path.join(sdir, "js")):
                    os.symlink(os.path.join(ncov, sub), os.path.join(sdir, "js"))
                keep.update(NC.collect(rows, sdir, smap, pkg)["functions"])
        if cli_cov:
            nat_cli.update(NC.collect(rows, cli_cov, smap, pkg)["functions"])
    except Exception as e:     # noqa: BLE001
        nat = {}
        sys.stderr.write("natcov collection failed: %r\n" % (e,))
    mach = _machine_evidence()
    for r in other:
        f = r["original_source_file"]
        tid = r["technology_id"]
        ext = f.rsplit(".", 1)[-1]
        ev = nat.get(tid)
        me = mach.get(tid)
        if ev and ev.get("ran"):
            done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "native_" + ev["how"], "via": ran_files.get(f),
                         "calls": ev["count"],
                         "reason": ("gcov line counts show this function's own lines executed (lines %s; it has no "
                                    "out-of-line copy: inlined into its callers), the busiest %d time(s), while legacy "
                                    "functions processed this input" % ("-".join(map(str, ev.get("lines") or [])), ev["count"]))
                                   if ev["how"] == "gcov_lines" else
                                   "%s counted %d call(s) of this function while legacy functions processed this input"
                                   % ({"gcov": "gcov", "v8": "V8 precise coverage"}.get(ev["how"], ev["how"]), ev["count"])}
            if f in cli_notes:
                cn = cli_notes[f]
                done[tid].update(via="documented command line (%s)" % cn["doc"], adaptation=cn["adaptation"],
                                 reason="V8 precise coverage counted %d call(s) of this function while the script's own "
                                        "documented command line (%s: %s) ran on this input's copy"
                                        % (ev["count"], cn["doc"], cn["usage"]))
        elif ext == "lua":
            lu = (me or {}).get("lua") or {}
            ms = lu.get("status")
            if ms == "EXECUTED":
                # input-independent execution inside REAPER on this machine (phase 4: counted like the documented
                # commands, in the input_independent tier; the input's own answer is kept as direct_attempt)
                done[tid] = lua_executed_record(tid, lu)
                if me and me.get("tests"):
                    done[tid]["machine_evidence"] = me["tests"]
                continue
            elif ms in ("FAILED", "BLOCKED", "UNVERIFIED"):
                st, why = ms, "machine-level result of this REAPER script function (not input-dependent): " + lu.get("reason", "")
            elif lu.get("needs_reaper", True):
                st, why = "BLOCKED", "REAPER Lua script function: needs REAPER's ReaScript host and no REAPER session " \
                                     "evidence for it is recorded (evidence/lua214/status.json)"
            else:
                st, why = "NOT_APPLICABLE", "pure Lua helper of a REAPER project script (no REAPER API use, Lua 5.4 bytecode " \
                                            "analysis): it takes project paths/configuration, never the input audio"
            done[tid] = {"technology_id": tid, "status": st, "how": "machine_evidence" if ms else "none", "reason": why}
        elif nat_weak.get(tid, {}).get("ran"):
            e2 = nat_weak[tid]
            done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "native_v8_page", "input_level": "weak",
                         "calls": e2["count"],
                         "reason": "V8 precise coverage counted %d call(s) of this function in Chromium on a page that a "
                                   "legacy function built in this input's run from the input's properties only (sample "
                                   "rate / channel count / length, not its samples)" % e2["count"]}
        elif nat_none.get(tid, {}).get("ran"):
            e2 = nat_none[tid]
            done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "native_v8_constant_page", "input_level": "none",
                         "calls": e2["count"],
                         "reason": "input-independent execution: V8 precise coverage counted %d call(s) of this function in "
                                   "Chromium on a page that a legacy function built from constants in this input's run"
                                   % e2["count"]}
        elif nat_cli.get(tid, {}).get("ran"):
            e2 = nat_cli[tid]
            done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "native_v8_constant_test", "input_level": "none",
                         "calls": e2["count"],
                         "reason": "input-independent execution: V8 precise coverage counted %d call(s) of this function "
                                   "while the package's own synthetic node test (%s) ran in this input's run (constants "
                                   "only, no input-derived value)" % (e2["count"], ", ".join(t["file"] for t in CLI_TESTS))}
        elif f in ran_files or (ev and ev.get("compiled")):
            done[tid] = {"technology_id": tid, "status": "UNVERIFIED", "how": "native", "via": ran_files.get(f),
                         "reason": "this source was built or run on this input (%s) but this function's own code was not "
                                   "counted (gcov/V8 recorded no call of it)" % (ran_files.get(f) or "instrumented build")}
        elif me and (me.get("tests") or {}).get("how") == "v8_chromium" and (me.get("tests") or {}).get("ran"):
            # (215) the same machine-level rule as REAPER Lua: V8 counted the function in Chromium on the package's own
            # review page (evidence/ui214, driven by the reviewer controls on this machine); input-independent
            t2 = me["tests"]
            done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "native_v8_constant_machine",
                         "input_level": "none", "calls": t2.get("calls"),
                         "reason": "input-independent execution: V8 precise coverage counted %s call(s) of this function "
                                   "in Chromium on the package's own review page, operated with its reviewer controls on "
                                   "this machine (%s); no input-derived value reaches it" % (t2.get("calls"), t2.get("source"))}
        else:
            done[tid] = {"technology_id": tid, "status": "UNSUPPORTED", "how": "none",
                         "reason": "%s source: no Python caller built or ran it for this input, and no invocation contract "
                                   "binds it to audio directly" % ext}
        if me and me.get("tests"):
            done[tid]["machine_evidence"] = me["tests"]
    doc_stats = _apply_documented(done, rows)
    vst_stats = _apply_vst(done, rows)
    test_stats = _apply_tests(done, rows)
    recs = []
    for r in rows:
        d = done.get(r["technology_id"]) or _rec(r, "UNVERIFIED", "no result recorded")
        d.setdefault("file", r["original_source_file"]); d.setdefault("function", r["original_function"])
        recs.append(d)
    summ = summarize(recs, t0)
    integrity1 = _input_digests(inp)
    summ["input_integrity"] = {k: {"sha256": v, "unchanged": integrity1.get(k) == v} for k, v in integrity0.items()}
    summ["pages_run"] = pages_run
    summ["cli_contracts"] = cli_run
    summ["documented_commands"] = doc_stats
    summ["native_vst214"] = vst_stats
    summ["package_tests"] = test_stats
    summ["documented_input_commands"] = doc_run
    if not all(e["unchanged"] for e in summ["input_integrity"].values()):
        sys.stderr.write("WARNING: an input copy changed during the legacy run: %r\n" % summ["input_integrity"])
    return recs, summ


def lua_executed_record(tid, x):
    """A REAPER Lua function that was entered inside REAPER on this machine in a session that passed the package's
    own check (evidence/lua214/status.json status EXECUTED). It works on the package's fixed synthetic REAPER session
    (project/configuration files), never on the input audio, so for every input it is an input-independent execution
    (tier input_independent, like the documented commands): the input's own answer (NOT_APPLICABLE) is kept as
    direct_attempt. tools/summarize_batch214.py lua_final builds the same record."""
    return {"technology_id": tid, "status": "EXECUTED", "how": "reaper_lua_constant", "input_level": "none",
            "via": "REAPER (evidence/lua215, 215 copy)" if x.get("copy215") else "REAPER (evidence/lua214)",
            "adaptation": ["215 copy of the package with declared REAPER 7.86 fixes (patches215)"] if x.get("copy215") else [],
            "direct_attempt": {"status": "NOT_APPLICABLE", "how": "machine_evidence",
                               "reason": "REAPER session script function: it works on the package's fixed synthetic "
                                         "REAPER session (project/configuration files), never on the input audio"},
            "reason": "input-independent execution: entered inside REAPER on this machine and the session passed the "
                      "package's own check (%s; evidence/lua214); it works on the package's fixed synthetic REAPER "
                      "session, no input-derived value reached it" % x.get("reason", "EXECUTED")}


def _input_digests(inp):
    """sha256 of the run's input copies (frames, WAV, original file): recorded before and after the run, as evidence
    that no legacy function changed the input it was given (every function gets it read-only)."""
    out = {}
    for k in ("frames", "wav", "original"):
        p = inp.get(k)
        if p and os.path.exists(p):
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for b in iter(lambda: fh.read(1 << 20), b""):
                    h.update(b)
            out[os.path.basename(p)] = h.hexdigest()
    return out


_MACH = None


def _machine_evidence():
    """Function-level evidence from the package's own tests on this machine (evidence/natcov214/functions.json,
    evidence/lua214/status.json): attached to non-Python rows as context. For Lua rows the machine-level REAPER result
    is the per-input status when it is FAILED/BLOCKED/UNVERIFIED (those do not depend on the input)."""
    global _MACH
    if _MACH is None:
        _MACH = {}
        ev = os.path.join(HERE, "evidence")
        p = os.path.join(ev, "natcov214", "functions.json")
        if os.path.exists(p):
            for tid, e in json.load(open(p)).get("functions", {}).items():
                _MACH.setdefault(tid, {})["tests"] = {"how": e["how"], "ran": e["ran"], "calls": e["count"]}
        p = os.path.join(ev, "ui214", "functions.json")      # Chromium (panel204.js) and node (dry213.cjs) V8 coverage
        if os.path.exists(p):
            for tid, e in json.load(open(p)).get("functions", {}).items():
                _MACH.setdefault(tid, {})["tests"] = {"how": e["how"], "ran": e["ran"], "calls": e["calls"], "source": e["source"]}
        p = os.path.join(ev, "lua214", "status.json")
        if os.path.exists(p):
            for x in json.load(open(p)).get("records", []):
                d = _MACH.setdefault(x["technology_id"], {})
                d["lua"] = x
                d["tests"] = {"how": "lua_hook", "status": x["status"], "hosts_at_entry": x.get("hosts_at_entry")}
        p = os.path.join(ev, "lua215", "reaper_215copy.json")
        if os.path.exists(p) and os.environ.get("PM215_LUA_215COPY", "1") == "1":
            # (215) REAPER 7.86 sessions on the 215 copy (patches215: declared fixes of the package's REAPER 7.86
            # defects, user decision 1): a function 214 saw entered only in rejected sessions, entered here in a
            # session whose package check passed, is EXECUTED (machine-level, input-independent)
            for u in json.load(open(p)).get("upgrades", []):
                d = _MACH.get(u["technology_id"])
                if d and d.get("lua", {}).get("status") in ("FAILED", "BLOCKED"):
                    x = dict(d["lua"])
                    x.update(status="EXECUTED", reason="entered inside REAPER 7.86 in session(s) %s on the 215 copy of "
                             "the package (declared REAPER 7.86 fixes, qa/universal214/patches215/PATCHES.md); 214 on "
                             "the original: %s" % ("; ".join(u["sessions"]), (x.get("reason") or "")[:200]),
                             copy215=True)
                    d["lua"] = x
                    d["tests"] = {"how": "lua_hook", "status": "EXECUTED", "hosts_at_entry": u["sessions"]}
        p = os.path.join(ev, "lua214", "analysis.json")
        if os.path.exists(p):
            for x in json.load(open(p)):
                if "technology_id" in x:
                    _MACH.setdefault(x["technology_id"], {}).setdefault("lua", x)
    return _MACH


_DOCEV = None
# Parts of a result that say something about this input: such a result is kept, whatever ran elsewhere
_INPUT_SIGNS = ("failed on this input", "rejected by the function", "the function rejected", "producer result has no",
                "worker process died", "no result recorded")
_COUNTED_BY = {"python": "Python profile hook (the function's code object was entered)", "gcov": "gcov call count",
               "gcov_lines": "gcov line counts of the function's own lines (no out-of-line copy: inlined)",
               "v8": "V8 precise coverage", "v8_page": "V8 precise coverage in Chromium, on a page the commands wrote"}


def _documented_evidence():
    """evidence/cli214 (tools/cli214/run_documented.py + collect_documented.py): the package's own documented command
    lines, run once on this machine on the package's own examples. ({technology_id: {how, commands, calls}},
    {command number: command}); empty when the evidence is not there."""
    global _DOCEV
    if _DOCEV is None:
        _DOCEV = ({}, {})
        d = os.path.join(HERE, "evidence", "cli214")
        try:
            funcs = json.load(open(os.path.join(d, "functions.json")))["functions"]
            runs = {c["n"]: c for c in json.load(open(os.path.join(d, "runs.json")))["commands"]}
            _DOCEV = (funcs, runs)
        except (OSError, ValueError, KeyError):
            pass
        # 215: evidence/cli215 (tools/cli215: documented lines the cli214 collector skipped or left as interactive,
        # and the documented desktop windows pressed through like a reviewer); command numbers from 9001
        d2 = os.path.join(HERE, "evidence", "cli215")
        if os.environ.get("PM215_CLI215", "1") == "1" and os.path.isfile(os.path.join(d2, "functions.json")):
            try:
                f2 = json.load(open(os.path.join(d2, "functions.json")))["functions"]
                r2 = {c["n"]: c for c in json.load(open(os.path.join(d2, "runs.json")))["commands"]}
                funcs, runs = dict(_DOCEV[0]), dict(_DOCEV[1])
                for tid, e in f2.items():
                    if tid in funcs:
                        funcs[tid] = dict(funcs[tid], commands=funcs[tid]["commands"] + e["commands"])
                    else:
                        funcs[tid] = e
                runs.update(r2)
                _DOCEV = (funcs, runs)
            except (OSError, ValueError, KeyError):
                pass
    return _DOCEV


def _doc_replaceable(cur):
    """Whether this input's result may be replaced by the input-independent documented-command execution: a
    NOT_APPLICABLE result, an UNSUPPORTED result that only says no call contract binds the function to the input
    (no test call observed, argument recorded as a hash only, instance not constructible, nested function, no Python
    caller of a native source, ...), and an UNVERIFIED native result whose code was built but not counted. FAILED,
    BLOCKED and any result that says something about this input (a producer failed on it, the function rejected the
    input-derived binding) are kept."""
    if cur is None:
        return True
    st, why = cur.get("status"), cur.get("reason") or ""
    if st == "NOT_APPLICABLE":
        return True
    if st == "UNSUPPORTED":
        return not any(s in why for s in _INPUT_SIGNS)
    if st == "UNVERIFIED":
        return cur.get("how") == "native" and "was not counted" in why
    return False


def _doc_cmd_desc(n, c):
    """One documented command for a reason text: what ran, where the documentation gives it and how it counted."""
    kind = c.get("kind") or "script"
    rc = c.get("rc")
    docs = c.get("docs") or ["?"]
    flags = " ".join(f for f in c.get("flags") or [] if f in ("-I", "-B", "-E", "-s", "-u", "-O"))
    flags = (flags + " ") if flags else ""
    where = docs[0]
    if kind == "example":
        what = "the fenced Python example(s) of %s, run in order in one interpreter" % docs[0].rsplit(":", 1)[0]
        where = "lines " + ", ".join(d.rsplit(":", 1)[-1] for d in docs)
    elif kind == "module":
        what = "`%s %s-m %s %s`" % (c.get("interp", "python"), flags, c.get("module"), (c.get("args") or "")[:70].strip())
    elif kind == "inline":
        what = "`%s %s-c \"%s...\"`" % (c.get("interp", "python"), flags, (c.get("code") or "")[:60])
    elif kind == "late":
        what = "`%s` (its program written by an earlier documented command; values derived and declared)" % (
            (c.get("args") or "")[:90].strip())
    elif kind == "gui":
        what = "the documented window of `%s %s` pressed through like a reviewer" % (
            c.get("script_rel") or c.get("script"), (c.get("args") or "")[:40].strip())
    elif kind == "smoke":
        what = "the request-example script `%s` (the documents name it as the routes' examples), run as `python -B " \
               "SCRIPT OUT` with each route call kept as a unit" % (c.get("script_rel") or c.get("script"))
        if len(docs) > 1:
            where = "%s and %d more mention(s)" % (docs[0], len(docs) - 1)
    else:
        what = "`%s %s %s`" % (c.get("interp", "python"), c.get("script_rel") or c.get("script"),
                               (c.get("args") or "")[:70].strip())
    if c.get("evidence") == "passed_tests":
        u = c.get("units") or {}
        rest = ", ".join("%d %s" % (v, k) for k, v in sorted(u.items()) if k != "passed")
        status = "exit %s; counted only inside its %d %s that passed%s" % (
            rc, u.get("passed", 0), "route call(s)" if kind == "smoke" else "unit(s)",
            " (others: %s)" % rest if rest else "")
    else:
        status = "exit %s%s" % (rc, "" if rc == 0 else ", documented as a completed result")
    if c.get("evidence") == "error_path":
        status = "exit %s, the documented outcome on this machine: %s" % (rc, c.get("note", ""))
    if c.get("adaptation"):
        status += "; declared adaptation: " + c["adaptation"]
    elif c.get("cwd_note"):
        status += "; " + c["cwd_note"]
    dv = {k: v for k, v in (c.get("derived_values") or {}).items() if isinstance(v, dict) and "from" in v}
    if dv:
        status += "; placeholders derived: " + "; ".join("%s from %s" % (k, str(v["from"])[:80])
                                                         for k, v in list(dv.items())[:3])
        if len(dv) > 3:
            status += " and %d more" % (len(dv) - 3)
    if c.get("natcov_off"):
        trig = c.get("natcov_trigger") or {}
        status += "; its block ran without native coverage (a command compiled a package source with coverage flags" + (
            " (#%s)" % ", #".join(map(str, trig["built"])) if trig.get("built") else "") + " and a command failed" + (
            " (#%s)" % ", #".join(map(str, trig["failed"])) if trig.get("failed") else "") + ")"
    return "#%s %s (%s; %s)" % (n, what, where, status)


def _doc_desc(e, runs):
    out = []
    for n in e["commands"][:3]:
        if n == "pages":
            out.append("the pages those commands wrote, driven in Chromium like a reviewer (tools/ui214/drive_pages.py)")
            continue
        c = runs.get(n)
        if c:
            out.append(_doc_cmd_desc(n, c))
    more = len(e["commands"]) - 3
    return "; ".join(out) + (" and %d more" % more if more > 0 else "")


def _apply_documented(done, rows):
    """Input-independent executions in the package's own documented command lines (evidence/cli214), applied to this
    input's results by _doc_replaceable; every replaced result keeps the input's own attempt (direct_attempt), every
    kept one is annotated (also_ran_in_documented_commands)."""
    funcs, runs = _documented_evidence()
    stats = {"evidence": bool(funcs), "replaced": {}, "annotated": {}}
    if not funcs:
        return stats
    for r in rows:
        tid = r["technology_id"]
        e = funcs.get(tid)
        if not e:
            continue
        cur = done.get(tid)
        if cur and cur["status"] in ("EXECUTED", "ANALYSIS_ONLY"):
            continue
        if not _doc_replaceable(cur):
            cur["also_ran_in_documented_commands"] = e["commands"][:8]
            stats["annotated"][cur["status"]] = stats["annotated"].get(cur["status"], 0) + 1
            continue
        prev = {kk: cur.get(kk) for kk in ("status", "reason", "how")} if cur else None
        ps = prev["status"] if prev else "none"
        stats["replaced"][ps] = stats["replaced"].get(ps, 0) + 1
        done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "documented_cli_constant", "input_level": "none",
                     "counted_by": _COUNTED_BY.get(e["how"], e["how"]), "commands": e["commands"][:8],
                     "calls": e.get("calls") or None, "via": "documented command line", "direct_attempt": prev,
                     "reason": "input-independent execution: ran once on this machine in the package's own documented "
                               "command(s) %s on the package's own example data (evidence/cli214, counted by %s); no "
                               "input-derived value reached it" % (_doc_desc(e, runs), _COUNTED_BY.get(e["how"], e["how"]))}
        cmd_recs = [runs.get(n) for n in e["commands"] if n != "pages"]
        if cmd_recs and all(c and c.get("adaptation") for c in cmd_recs):
            done[tid]["adaptation"] = cmd_recs[0]["adaptation"]
    return stats


_VSTEV = None
_VST_HOW = {
    "host214": ("native_host214_constant",
                "%s when host214 (a conformance-style VST3 host written for this "
                "engine, tools/vst214/host214.cpp) loaded the package plug-in built from this source with the package's "
                "own compiler command (%s) and called its whole VST3 interface in specification order on host214's own "
                "test signal"),
    "probe214": ("native_probe214_constant",
                 "%s when the package's own host (%s), built with the "
                 "package's own compiler command, ran with probe214 or shim214 (a conformance probe plug-in and a "
                 "forwarding module written for this engine, tools/vst214) that call the host-side methods none of the "
                 "package's plug-ins calls (the package's own probe checks all passed)"),
    "lv2_pair": ("native_lv2_pair_constant",
                 "%s when the package's LV2 pair (%s) was built with external192's "
                 "own compiler commands and run the way external192.lv2 runs it, on a synthetic input"),
}


def _vst_evidence():
    """evidence/vst214 (tools/vst214/run_vst214.py): the package's VST3 plug-ins under host214, the package's own hosts
    with probe214/shim214, and the LV2 pair, run once on this machine with gcov. {technology_id: {how, calls, driver,
    builds}}; empty when the evidence is not there."""
    global _VSTEV
    if _VSTEV is None:
        _VSTEV = {}
        try:
            _VSTEV = json.load(open(os.path.join(HERE, "evidence", "vst214", "functions.json")))["functions"]
        except (OSError, ValueError, KeyError):
            pass
    return _VSTEV


def _apply_vst(done, rows):
    """Input-independent native executions of evidence/vst214, applied to this input's results by the rule of
    _doc_replaceable (after the documented commands); replaced results keep the input's own attempt (direct_attempt),
    kept ones are annotated (also_ran_natively_in)."""
    funcs = _vst_evidence()
    stats = {"evidence": bool(funcs), "replaced": {}, "annotated": {}, "by_driver": {}}
    if not funcs:
        return stats
    for r in rows:
        tid = r["technology_id"]
        e = funcs.get(tid)
        if not e or e.get("driver") not in _VST_HOW:
            continue
        cur = done.get(tid)
        if cur and cur["status"] in ("EXECUTED", "ANALYSIS_ONLY"):
            continue
        builds = ", ".join(e.get("builds") or []) or "?"
        if not _doc_replaceable(cur):
            cur["also_ran_natively_in"] = "evidence/vst214 (%s: %s)" % (e["driver"], builds)
            stats["annotated"][cur["status"]] = stats["annotated"].get(cur["status"], 0) + 1
            continue
        prev = {kk: cur.get(kk) for kk in ("status", "reason", "how")} if cur else None
        ps = prev["status"] if prev else "none"
        stats["replaced"][ps] = stats["replaced"].get(ps, 0) + 1
        stats["by_driver"][e["driver"]] = stats["by_driver"].get(e["driver"], 0) + 1
        how, text = _VST_HOW[e["driver"]]
        done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": how, "input_level": "none",
                     "counted_by": _COUNTED_BY.get(e.get("how"), "gcov call count"), "calls": e.get("calls") or None,
                     "builds": e.get("builds"),
                     "via": "evidence/vst214", "direct_attempt": prev,
                     "reason": "input-independent execution: " + text % (
                         ("gcov line counts show this function's own lines %s executed, the busiest %s time(s) (it has "
                          "no out-of-line copy: inlined into its callers)" % ("-".join(map(str, e.get("lines") or [])),
                                                                              e.get("calls")))
                         if e.get("how") == "gcov_lines" else "gcov counted %s call(s) of this function" % e.get("calls"),
                         builds) + " (evidence/vst214); no input-derived value reached it"}
    return stats


_TESTEV = None


def _tests_evidence():
    """evidence/tests214 (tools/trace5/tests_evidence.py): the package's own unit tests, run on this machine under the
    tracer; functions with a kept call that returned normally. ({technology_id: {returned, calls_kept, via_tests}},
    run summary); empty when the evidence is not there."""
    global _TESTEV
    if _TESTEV is None:
        _TESTEV = ({}, {})
        d = os.path.join(HERE, "evidence", "tests214")
        try:
            _TESTEV = (json.load(open(os.path.join(d, "functions.json")))["functions"],
                       json.load(open(os.path.join(d, "runs.json"))))
        except (OSError, ValueError, KeyError):
            pass
    return _TESTEV


def _apply_tests(done, rows):
    """Input-independent executions in the package's own unit tests (evidence/tests214), applied last, by the rule of
    _doc_replaceable; replaced results keep the input's own attempt (direct_attempt), kept ones are annotated
    (also_ran_in_package_tests)."""
    funcs, runs = _tests_evidence()
    stats = {"evidence": bool(funcs), "replaced": {}, "annotated": {}}
    if not funcs:
        return stats
    oc = runs.get("test_outcomes") or {}
    summary = "%s passed, %s failed, %s skipped" % (oc.get("PASS", 0), oc.get("FAIL", 0) + oc.get("ERROR", 0),
                                                     oc.get("SKIP", 0))
    for r in rows:
        tid = r["technology_id"]
        e = funcs.get(tid)
        if not e:
            continue
        cur = done.get(tid)
        if cur and cur["status"] in ("EXECUTED", "ANALYSIS_ONLY"):
            continue
        if not _doc_replaceable(cur):
            cur["also_ran_in_package_tests"] = e.get("via_tests", [])[:4]
            stats["annotated"][cur["status"]] = stats["annotated"].get(cur["status"], 0) + 1
            continue
        prev = {kk: cur.get(kk) for kk in ("status", "reason", "how")} if cur else None
        ps = prev["status"] if prev else "none"
        stats["replaced"][ps] = stats["replaced"].get(ps, 0) + 1
        tests = e.get("via_tests") or []
        done[tid] = {"technology_id": tid, "status": "EXECUTED", "how": "package_test_constant", "input_level": "none",
                     "counted_by": "tracer v5 call record with a return value", "calls": e.get("returned"),
                     "via": "package unit tests", "tests": tests[:4], "direct_attempt": prev,
                     "reason": "input-independent execution: called and returned normally in %s kept call(s) during the "
                               "package's own unit test(s) %s%s, run on this machine (traced run of the package's test "
                               "modules: %s; evidence/tests214); no input-derived value reached it"
                               % (e.get("returned"), ", ".join(tests[:2]),
                                  " and %d more" % (len(tests) - 2) if len(tests) > 2 else "", summary)}
    return stats


PAGE_DRIVER = os.path.join(HERE, "tools", "ui214", "drive_pages.py")
PAGE_LIMIT = int(os.environ.get("PM214_PAGES_MAX", "16"))


def _drive_pages(out_dir, ncov, env, pkg=None):
    """Run tools/ui214/drive_pages.py on the pages kept by the workers (OUT_DIR/pages/pages.jsonl). Returns its summary
    (or the reason it did not run); never raises."""
    pj = os.path.join(out_dir, "pages", "pages.jsonl")
    if not os.path.exists(pj) or os.environ.get("PM214_PAGES", "1") != "1":
        return None
    e2 = dict(env)
    e2.pop("PM214_NATCOV_DIR", None)
    if pkg:
        e2["PM214_PAGE_JS_ROOT"] = pkg       # pages are driven only when they hold one of the package's own .js files
    try:
        p = subprocess.run([sys.executable, "-I", PAGE_DRIVER, pj, ncov, str(PAGE_LIMIT)], capture_output=True, text=True,
                           timeout=60 + 30 * PAGE_LIMIT, env=e2)
        return {"rc": p.returncode, "stdout": p.stdout[-400:], "stderr": p.stderr[-400:]}
    except Exception as e:      # noqa: BLE001
        return {"error": "%s: %s" % (type(e).__name__, str(e)[:200])}


# Package scripts that have a command line of their own taking audio files, documented by the package itself, and that no
# Python function of the package runs: the documented command line is their invocation contract. Each runs once per
# input, on a copy of the input in the one layout the script reads, under V8 precise coverage
# (tools/natcov214/cov_preload.cjs). Every change made to fit the script is declared in the records ("adaptation").
CLI_CONTRACTS = [
    {"file": "qa/finish212/dry213.cjs", "doc": "qa/finish212/arrange212_KO.md",
     "usage": "node qa/finish212/dry213.cjs X.wav response1.wav '[0,73846,147692]'",
     "rate": 48000, "max_channels": 2, "max_s": 200.0, "bar_s": 2.0},
]
# the package's own synthetic node test of those scripts (documented in the same place): constants only, no input, so
# what it runs is counted as input-independent
CLI_TESTS = [{"file": "qa/finish212/test_dry213.cjs", "doc": "qa/finish212/arrange212_KO.md"}]


def _pcm24_wav(path, y, rate):
    """24-bit WAVE_FORMAT_PCM (fmt chunk of 16 bytes), the layout dry213.cjs's own reader accepts (io213 writes 24-bit
    as WAVE_FORMAT_EXTENSIBLE, which that reader rejects)."""
    import struct
    y = np.asarray(y, dtype=np.float64)
    q = np.clip(np.round(y * 8388607.0), -8388608, 8388607).astype("<i4")
    data = q.reshape(-1).view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    ch = y.shape[1]
    pad = b"\x00" if len(data) & 1 else b""
    fmt = struct.pack("<HHIIHH", 1, ch, rate, rate * ch * 3, ch * 3, 24)
    with open(path, "wb") as fh:
        fh.write(b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(data) + len(pad)) + b"WAVE" + b"fmt " +
                 struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data)) + data + pad)


def _bar_edges(n, rate, bar_s=2.0):
    """Edges of an even number (2..200) of equal bars of 1-4 s over n frames, the grid dry213.cjs requires (question
    and response bars in pairs); None when the input is shorter than two 1 s bars."""
    m = min(200, 2 * max(1, int(round(n / (2.0 * bar_s * rate)))))
    while m > 2 and n / float(m) < rate:
        m -= 2
    while m < 200 and n / float(m) > 4 * rate:
        m += 2
    edges = [int(round(k * n / float(m))) for k in range(m + 1)]
    if any(not (rate <= b - a <= 4 * rate) for a, b in zip(edges, edges[1:])):
        return None
    return edges


def _cli_contracts(work, x, sr, ncov, env, sand):
    """Run CLI_CONTRACTS on this input (coverage into ncov) and CLI_TESTS once (coverage into a folder of its own).
    Returns (notes {source file: contract and declared adaptations}, folder of the tests' coverage or None, summary).
    Never raises; the summary is also written to ncov/cli_run.json."""
    notes, summary = {}, []
    node = shutil.which("node", path=env.get("PATH"))
    pre = os.path.join(HERE, "tools", "natcov214", "cov_preload.cjs")
    cdir = os.path.join(work, "cli")
    tdir = os.path.join(work, "natcov_cli_none")

    def nenv(d):
        e2 = dict(env)
        e2["NODE_OPTIONS"] = (e2.get("NODE_OPTIONS", "") + " --require " + pre).strip()
        e2["PM214_NATCOV_DIR"] = d
        return e2

    if not node:
        summary.append({"error": "node not found on PATH"})
    for c in (CLI_CONTRACTS if node else []):
        rec = {"file": c["file"], "usage": c["usage"], "doc": c["doc"]}
        wav = None
        try:
            os.makedirs(cdir, exist_ok=True)
            y = np.asarray(x, dtype=np.float64)
            parts = []
            if y.shape[1] > c["max_channels"]:
                from . import replay5 as R5
                y, how = R5.adapt_channels(y, c["max_channels"])
                parts.append("channels %d -> %d (%s)" % (x.shape[1], c["max_channels"], how))
            if int(sr) != c["rate"]:
                from math import gcd
                from scipy.signal import resample_poly
                g = gcd(int(c["rate"]), int(sr))
                y = resample_poly(y, c["rate"] // g, int(sr) // g, axis=0)
                parts.append("resampled %d -> %d Hz (polyphase)" % (int(sr), c["rate"]))
            cap = int(c["max_s"] * c["rate"])
            if len(y) > cap:
                y = y[:cap]
                parts.append("cut to the first %g s (the script's own size bound)" % c["max_s"])
            edges = _bar_edges(len(y), c["rate"], c["bar_s"])
            if edges is None:
                rec["refused"] = ("the input is shorter than two 1 s bars (the script compares a question bar with a "
                                  "response bar of 1-4 s each)")
                summary.append(rec)
                continue
            wav = os.path.join(cdir, os.path.basename(c["file"]) + ".input.wav")
            _pcm24_wav(wav, y, c["rate"])
            parts.append("24-bit WAVE_FORMAT_PCM copy (the layout the script's reader accepts)")
            parts.append("%d bars of %.3f s" % (len(edges) - 1, (edges[1] - edges[0]) / float(c["rate"])))
            parts.append("the response file is the input itself (no candidate edit), so response_texture_change is "
                         "zero by construction")
            p = subprocess.run([node, os.path.join(sand, c["file"]), wav, wav, json.dumps(edges)], capture_output=True,
                               text=True, timeout=600, env=nenv(ncov), cwd=cdir)
            rec.update(rc=p.returncode, stdout=p.stdout[:300], stderr=p.stderr[-300:], adaptation=parts,
                       bars=len(edges) - 1)
            if p.returncode == 0:
                try:
                    out = json.loads(p.stdout)
                    rec.update(scope=out.get("scope"), pairs=len(out.get("pairs") or []))
                except ValueError:
                    pass
                notes[c["file"]] = {"usage": c["usage"], "doc": c["doc"], "adaptation": "; ".join(parts)}
        except Exception as e:      # noqa: BLE001
            rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:300])
        finally:
            if wav and os.path.exists(wav):
                os.remove(wav)
        summary.append(rec)
    for t in (CLI_TESTS if node else []):
        rec = {"file": t["file"], "doc": t["doc"], "test": True}
        try:
            os.makedirs(tdir, exist_ok=True)
            os.makedirs(cdir, exist_ok=True)
            p = subprocess.run([node, os.path.join(sand, t["file"])], capture_output=True, text=True, timeout=600,
                               env=nenv(tdir), cwd=cdir)
            rec.update(rc=p.returncode, stdout=p.stdout[-300:], stderr=p.stderr[-300:])
        except Exception as e:      # noqa: BLE001
            rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:300])
        summary.append(rec)
    try:
        with open(os.path.join(ncov, "cli_run.json"), "w") as fh:
            json.dump(summary, fh, indent=1)
    except OSError:
        pass
    return notes, (tdir if os.path.isdir(os.path.join(tdir, "js")) else None), summary


# The package's documented command lines that take an audio file (214 phase 4): each runs on this input's copy, under
# the Python profile hook of tools/cli214 (every package function the command's processes enter is recorded), in the
# documented working folder of a sandbox copy of the package. "{...}" are the documented paths, adapted to this run:
# wav = the input's 24-bit WAV copy; wav48 / f64 = a 48 kHz mono/stereo copy (24-bit PCM / IEEE float64), the staging the
# v6 tools and store194 require ("48kHz mono or stereo staging required"); out = a new folder of this run. Every change
# made to fit a command is declared in the records. Commands marked "rights" store a copy of the input
# (store194 records rights_confirmed itself; platform194.md: "처리 권한이 있는 입력만 선택한다") and run only when the
# person running the engine states that they hold the rights to the input (PM214_INPUT_RIGHTS_CONFIRMED=1); commands
# marked "operator" verify that the operating system refuses writes to their read-only copies, which never holds for
# root, so they run as an unprivileged operator (the documented operator owning the replica folders).
DOC_INPUT_COMMANDS = [
    {"name": "measure", "cwd": "skills/precision-production", "script": "scripts/precision.py", "flags": [],
     "doc": "skills/precision-production/references/engine-v2.md:12, references/workflow.md:18",
     "usage": "python scripts/precision.py measure --wav /project/render-v2/mix.wav --out /project/measure.json",
     "argv": ["measure", "--wav", "{wav}", "--out", "{out}/measure.json"]},
    {"name": "v6_analyze", "cwd": "skills/precision-production", "script": "scripts/v6.py", "flags": [],
     "doc": "skills/precision-production/references/engine-v6.md:11",
     "usage": "python scripts/v6.py analyze --wav /project/working/lead.wav --out /project/analysis",
     "argv": ["analyze", "--wav", "{wav48}", "--out", "{out}/analysis"]},
    {"name": "v6_master", "cwd": "skills/precision-production", "script": "scripts/v6.py", "flags": [],
     "doc": "skills/precision-production/references/engine-v6.md:13",
     "usage": "python scripts/v6.py master --wav /project/dsp-output/mix-f64.wav --out /project/gain-master",
     "argv": ["master", "--wav", "{f64}", "--out", "{out}/gain-master"]},
    {"name": "v6_limit_master", "cwd": "skills/precision-production", "script": "scripts/v6.py", "flags": [],
     "doc": "skills/precision-production/references/engine-v6.md:14",
     "usage": "python scripts/v6.py limit_master --wav /project/dsp-output/mix-f64.wav --out /project/dynamic-master",
     "argv": ["limit_master", "--wav", "{f64}", "--out", "{out}/dynamic-master"]},
    {"name": "verify_inspect", "cwd": "skills/precision-production", "script": "scripts/verify_v6.py", "flags": [],
     "doc": "skills/precision-production/references/engine-v6.md:15",
     "usage": "python scripts/verify_v6.py inspect --wav /project/dsp-output/mix-f64.wav --out /project/metrics.json",
     "argv": ["inspect", "--wav", "{f64}", "--out", "{out}/metrics.json"]},
    {"name": "verify_translate", "cwd": "skills/precision-production", "script": "scripts/verify_v6.py", "flags": [],
     "doc": "skills/precision-production/references/engine-v6.md:16", "after": "v6_master",
     "usage": "python scripts/verify_v6.py translate --wav /project/gain-master/master-24.wav --out /project/translation",
     "argv": ["translate", "--wav", "{out}/gain-master/master-24.wav", "--out", "{out}/translation"]},
    {"name": "store_archive", "cwd": "skills/precision-production/scripts", "script": "store194.py", "flags": ["-B"],
     "doc": "skills/precision-production/scripts/platform194.md:128", "rights": True, "operator": True,
     "usage": 'python -B store194.py archive input.wav --pin "$WAV_SHA256" --replica "$FIRST" --replica "$SECOND"',
     "argv": ["archive", "{store_src}", "--pin", "{store_sha}", "--replica", "{out}/first", "--replica", "{out}/second"]},
    {"name": "store_restore", "cwd": "skills/precision-production/scripts", "script": "store194.py", "flags": ["-B"],
     "doc": "skills/precision-production/scripts/platform194.md:129", "rights": True, "operator": True,
     "after": "store_archive",
     "usage": 'python -B store194.py restore restored.wav --pin "$INDEX_SHA256" --replica "$FIRST" --replica "$SECOND"',
     "argv": ["restore", "{out}/restored.wav", "--pin", "{index_sha256}", "--replica", "{out}/first", "--replica",
              "{out}/second"]},
]
DOC_INPUT_TIMEOUT = 600
_STORE_LIMIT = 64 << 20          # platform194.LIMIT: the largest source the archive reads


def _reachable_by_others(path):
    """Whether an unprivileged user can reach path (every folder above it searchable by others)."""
    p = os.path.abspath(path)
    while True:
        try:
            if not os.stat(p).st_mode & 0o001:
                return False
        except OSError:
            return False
        if p == os.path.dirname(p):
            return True
        p = os.path.dirname(p)


def _doc_input_commands(work, inp, x, sr, sand):
    """Run DOC_INPUT_COMMANDS on this input. Returns ({entered key: command description}, summary list). Only commands
    that exit with status 0 contribute; never raises."""
    from . import io213
    summary, entered = [], {}
    d = os.path.join(work, "doc_input")
    try:
        if os.path.isdir(d):
            shutil.rmtree(d)
        out = os.path.join(d, "project")
        os.makedirs(out)
        sys.path.insert(0, os.path.join(HERE, "tools", "cli214"))
        try:
            import run_documented as RD
        finally:
            sys.path.pop(0)
        vpy = RD.make_venv(d)
        y = np.asarray(x, dtype=np.float64)
        adapt = []
        if y.shape[1] > 2:
            from . import replay5 as R5
            y, how = R5.adapt_channels(y, 2)
            adapt.append("channels %d -> 2 (%s)" % (x.shape[1], how))
        if int(sr) != 48000:
            from math import gcd
            from scipy.signal import resample_poly
            g = gcd(48000, int(sr))
            y = resample_poly(y, 48000 // g, int(sr) // g, axis=0)
            adapt.append("resampled %d -> 48000 Hz (polyphase)" % int(sr))
        peak = float(np.max(np.abs(y))) if y.size else 0.0
        if peak > 1.0:
            y = y / peak
            adapt.append("scaled by %.6g so the resampled peak %.6g fits full scale" % (1.0 / peak, peak))
        wav48 = os.path.join(out, "working", "lead.wav")
        f64 = os.path.join(out, "dsp-output", "mix-f64.wav")
        os.makedirs(os.path.dirname(wav48))
        os.makedirs(os.path.dirname(f64))
        io213.write_wav(wav48, y, 48000, 24, False)
        io213.write_wav(f64, y, 48000, 64, True)
        store_dir = os.path.join(out, "source")
        os.makedirs(store_dir)
        store_src = os.path.join(store_dir, "input.wav")
        ys, store_note = y, None
        per_s = 48000 * 3 * y.shape[1]
        if len(y) * 3 * y.shape[1] + 4096 > _STORE_LIMIT:
            ys = y[:int((_STORE_LIMIT - 4096) // per_s) * 48000]
            store_note = "cut to the first %.1f s (store194 reads at most 64 MiB)" % (len(ys) / 48000.0)
        io213.write_wav(store_src, ys, 48000, 24, False)
        vals = {"wav": inp["wav"], "wav48": wav48, "f64": f64, "out": out, "store_src": store_src,
                "store_sha": hashlib.sha256(open(store_src, "rb").read()).hexdigest()}
        rights = os.environ.get("PM214_INPUT_RIGHTS_CONFIRMED") == "1"
        root = os.geteuid() == 0
        nobody = None
        if root:
            try:
                import pwd
                pw = pwd.getpwnam("nobody")
                nobody = (pw.pw_uid, pw.pw_gid)
            except (KeyError, ImportError):
                nobody = None
        ok = set()
        home = os.path.join(d, "home")
        tmp = os.path.join(d, "tmp")
        os.makedirs(home)
        os.makedirs(tmp)
        for c in DOC_INPUT_COMMANDS:
            rec = {"name": c["name"], "doc": c["doc"], "usage": c["usage"]}
            summary.append(rec)
            if c.get("after") and c["after"] not in ok:
                rec["not_run"] = "needs the output of %s, which did not complete" % c["after"]
                continue
            if c.get("rights") and not rights:
                rec["not_run"] = ("stores a copy of the input and records rights_confirmed: runs only when the person "
                                  "running the engine states they hold the rights to this input "
                                  "(PM214_INPUT_RIGHTS_CONFIRMED=1)")
                continue
            for i, a0 in enumerate(c["argv"][:-1]):
                if a0 == "--replica":           # the documented replica folders are prepared beforehand, owner only
                    os.makedirs(c["argv"][i + 1].format(**vals), mode=0o700, exist_ok=True)
            prefix = []
            if c.get("operator") and root:
                if nobody is None or not _reachable_by_others(out) or not shutil.which("setpriv"):
                    rec["not_run"] = ("its write-protection checks need a non-root operator, and this run is root with no "
                                      "unprivileged user that can reach the run folder")
                    continue
                for p0 in (out, home, tmp):
                    for dd, ds, fs in os.walk(p0):
                        os.chown(dd, *nobody)
                        for f in fs:
                            os.chown(os.path.join(dd, f), *nobody)
                prefix = [shutil.which("setpriv"), "--reuid=%d" % nobody[0], "--regid=%d" % nobody[1], "--clear-groups"]
                rec["operator"] = "unprivileged uid %d (nobody)" % nobody[0]
            pdir = os.path.join(d, "prof", c["name"])
            os.makedirs(pdir)
            if prefix:
                os.chown(pdir, *nobody)
            argv = [a.format(**vals) for a in c["argv"]]
            env = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg", PYTHONDONTWRITEBYTECODE="1", HOME=home,
                       TMPDIR=tmp, PATH=os.path.join(d, "venv", "bin") + ":" + os.environ.get("PATH", ""),
                       PM214_CLIPROF_DIR=pdir, PM214_CLIPROF_PKG=sand)
            for k in [k for k in env if k.startswith(("PM5_", "PM214_LEGACY", "PM214_NATCOV", "PYTHONPATH"))]:
                env.pop(k)
            t1 = time.time()
            try:
                p = subprocess.run(prefix + [vpy] + c["flags"] + [os.path.join(sand, c["cwd"], c["script"])] + argv,
                                   cwd=os.path.join(sand, c["cwd"]), env=env, capture_output=True, text=True,
                                   timeout=DOC_INPUT_TIMEOUT, stdin=subprocess.DEVNULL)
                rc, so, se = p.returncode, p.stdout, p.stderr
            except subprocess.TimeoutExpired:
                rc, so, se = "timeout", "", ""
            ent = set()
            for pf in glob.glob(os.path.join(pdir, "*.json")):
                try:
                    ent.update(tuple(e) for e in json.load(open(pf)).get("entered", []))
                except ValueError:
                    pass
            parts = list(adapt) if any(v in c["argv"][i] for i in range(len(c["argv"]))
                                       for v in ("{wav48}", "{f64}", "{store_src}")) else []
            if "{f64}" in "".join(c["argv"]):
                parts.append("IEEE float64 WAV copy (the documented mix-f64.wav)")
            if "{store_src}" in "".join(c["argv"]) and store_note:
                parts.append(store_note)
            if "{wav}" in "".join(c["argv"]):
                parts.append("the input's 24-bit WAV copy at its own rate and channel count")
            if c.get("after"):
                parts.append("reads what %s wrote from this input's copy" % c["after"])
            rec.update(rc=rc, seconds=round(time.time() - t1, 1), entered=len(ent), stdout=so[-300:], stderr=se[-300:],
                       argv=[os.path.relpath(a, d) if a.startswith(d) else a for a in argv], adaptation=parts)
            if rc == 0:
                ok.add(c["name"])
                if c["name"] == "store_archive":
                    try:
                        vals["index_sha256"] = json.loads(so)["index_sha256"]
                    except (ValueError, KeyError, TypeError):
                        ok.discard(c["name"])
                desc = "the package's documented command line `%s` (%s) on this input's copy%s" % (
                    c["usage"], c["doc"], (" (" + "; ".join(parts) + ")") if parts else "")
                for k in ent:
                    entered.setdefault(k, (c["name"], desc, parts))
    except Exception as e:      # noqa: BLE001
        summary.append({"error": "%s: %s" % (type(e).__name__, str(e)[:300])})
    return entered, summary


def _rec(r, status, reason):
    return {"technology_id": r["technology_id"], "status": status, "reason": reason, "how": "none",
            "file": r["original_source_file"], "function": r["original_function"]}


def _tail(p, n=300):
    try:
        return open(p).read()[-n:].strip().replace("\n", " | ")
    except OSError:
        return ""


def _last_begun(rf):
    last = None
    if os.path.exists(rf):
        for line in open(rf):
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if j.get("kind") == "begin":
                last = j.get("begin")
            elif "technology_id" in j and j["technology_id"] == last:
                last = None
    return last


def _persist(res_dir, f, recs):
    """(215, test harness only) records the bridge itself sets for module f (time limit, crash, not evaluated) are
    also written to <module>.bridge.rec, so that a resumed run can reuse a module that needed several workers."""
    h = hashlib.sha1(f.encode()).hexdigest()[:12]
    with open(os.path.join(res_dir, h + ".bridge.rec"), "a") as fh:
        for r in recs:
            fh.write(json.dumps(r, default=str) + "\n")


def _prior_complete(prior_res, res_dir, f, plan):
    """(215, test harness only) records of module f from an interrupted run, reused only when its worker(s) and the
    bridge together left a complete record line for every function of the plan: either the first and only worker
    wrote them all, or the module needed further workers (.rN) and the bridge's own records (.bridge.rec, written
    from 12-25 on) fill the rest; the files are copied into res_dir."""
    h = hashlib.sha1(f.encode()).hexdigest()[:12]
    base = os.path.join(prior_res, h + ".jsonl")
    if not os.path.exists(base):
        return None
    retries = sorted(glob.glob(os.path.join(prior_res, h + ".r*.jsonl")),
                     key=lambda p: int(p.rsplit(".r", 1)[1].split(".")[0]))
    bridge = os.path.join(prior_res, h + ".bridge.rec")
    if retries and not os.path.exists(bridge):
        return None
    got = {}
    for rf in [base] + retries + ([bridge] if os.path.exists(bridge) else []):
        for line in open(rf, errors="replace"):
            try:
                j = json.loads(line)
            except ValueError:
                return None
            if "technology_id" in j:
                if rf == bridge:
                    got.setdefault(j["technology_id"], j)
                else:
                    got[j["technology_id"]] = j
    if any(it["technology_id"] not in got for it in plan):
        return None
    for src in glob.glob(os.path.join(prior_res, h + ".*")):
        shutil.copy2(src, os.path.join(res_dir, os.path.basename(src)))
    return got


DISK_CUT_REASON = ("disk space: the record line was cut short when the disk filled while this function ran "
                   "(environment limit, not a result of the function)")


def _read_results(rf):
    got = {}
    cut = []
    if os.path.exists(rf):
        for line in open(rf, errors="replace"):
            try:
                j = json.loads(line)
            except ValueError:
                # (215) a record line cut short when the disk filled (12-23): the function is a disk-space stop, to
                # be evaluated again, unless a complete record for it follows
                import re as _re
                m = _re.search(r'"technology_id": *"([^"]+)"', line)
                if m:
                    cut.append(m.group(1))
                continue
            if "technology_id" in j:
                got[j["technology_id"]] = j
    for t in cut:
        got.setdefault(t, {"technology_id": t, "status": "BLOCKED", "how": "none", "reason": DISK_CUT_REASON})
    return got


def summarize(recs, t0=None):
    c = {s: 0 for s in STATUSES}
    how = {}
    for r in recs:
        c[r["status"]] = c.get(r["status"], 0) + 1
        if r["status"] in ("EXECUTED", "ANALYSIS_ONLY"):
            how[r.get("how", "?")] = how.get(r.get("how", "?"), 0) + 1
    real = c["EXECUTED"] + c["ANALYSIS_ONLY"]
    s = {"technologies": len(recs), "status_counts": c, "really_ran_on_this_input": real,
         "really_ran_ratio": round(real / len(recs), 4) if recs else None, "ran_by": how,
         "every_technology_has_status_and_reason": all(r.get("status") in STATUSES and r.get("reason") for r in recs)}
    blk = {}
    for r in recs:
        if r["status"] == "BLOCKED":
            k = r["reason"].split(":")[0][:80]
            blk[k] = blk.get(k, 0) + 1
    s["blocked_reasons"] = dict(sorted(blk.items(), key=lambda kv: -kv[1])[:15])
    if t0 is not None:
        s["seconds"] = round(time.perf_counter() - t0, 1)
    return s


def trials(recs, x, sr, work, goal=None):
    """Measure every signal-shaped legacy output with the engine's candidate metrics (independent trial records)."""
    from . import candidates as C
    out = []
    for r in recs:
        p = r.get("output_file")
        if not p or not os.path.exists(p):
            continue
        try:
            y = np.load(p)
            y = y[:, None] if y.ndim == 1 else y
            if y.shape[1] != x.shape[1] and y.shape[0] in (1, 2) and y.shape[1] > 8:
                y = y.T
            y = y.astype(np.float64)
            m = C.measure(x, y, sr, {"ceiling_dbtp": (goal or {}).get("ceiling_dbtp")}, [], {})
            n = min(len(x), len(y))
            a = x[:n].mean(1); b = y[:n].mean(1)
            diff = float(10 * np.log10((np.mean((a - b) ** 2) + 1e-30) / (np.mean(a ** 2) + 1e-30)))
            out.append({"technology_id": r["technology_id"], "function": r.get("function"), "file": r.get("file"),
                        "metrics": dict({k: m.get(k) for k in ("finite", "length_samples", "lufs", "true_peak_dbtp", "clip_runs",
                                                                "lsd_db_vs_original", "transient_change", "snr_est_db")},
                                        input_length_samples=int(len(x)), difference_vs_input_db=diff,
                                        output_identical_to_input=bool(len(x) == len(y) and y.shape == x.shape and np.array_equal(x, y))),
                        "status": "EVALUATED"})
        except Exception as e:  # measurement failure is recorded, not hidden
            out.append({"technology_id": r["technology_id"], "status": "FAILED", "error": "%s: %s" % (type(e).__name__, str(e)[:200])})
    return out


def graph_lists(recs, summary):
    """Legacy part of the processing graph (spec 4.3) for this input."""
    def ids(*st):
        return sorted(r["technology_id"] for r in recs if r["status"] in st)
    via = {}
    for r in recs:
        if r.get("how") == "transitive":
            via.setdefault(r["via"], []).append(r["technology_id"])
    ext = {}
    for r in recs:
        if r["status"] == "BLOCKED":
            ext.setdefault(r["reason"].split(":")[0][:90], []).append(r["technology_id"])
    return {"rows": len(recs), "summary": {k: v for k, v in (summary or {}).items() if k != "blocked_reasons"},
            "1_applicable": ids("EXECUTED", "ANALYSIS_ONLY", "FAILED", "UNVERIFIED"),
            "2_prerequisites_observed": {k: sorted(v) for k, v in via.items()},
            "8_analysis_only": ids("ANALYSIS_ONLY"), "executed_signal_output": ids("EXECUTED"),
            "not_applicable": ids("NOT_APPLICABLE"), "unsupported": ids("UNSUPPORTED"), "failed": ids("FAILED"),
            "10_external_environment": {k: len(v) for k, v in sorted(ext.items(), key=lambda kv: -len(kv[1]))}}

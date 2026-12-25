"""Universal pipeline of spec 4.1. Every stage writes its input/output contract into the run ledger.

INPUT -> integrity/codec check -> input facts -> registry check -> applicability of all techs -> shared features
-> per-formula analysis -> dependency/conflict resolution -> candidate graph -> execution of applicable techs
-> candidate audio -> quantitative/protection verification -> comparison + (pending) user approval -> ledger/repro
"""
import hashlib
import json
import os
import platform
import sys
import time

import numpy as np

from . import io213, registry as R, applicability as AP, graph as G, candidates as C, auditor as AU, cache as CA
from . import native, streaming, k_loud as kl, legacy_bridge as LB

ENGINE_VERSION = "214.0.0"
LONG_FILE_S = 600.0
_HERE = os.path.dirname(os.path.abspath(__file__))
LEGACY_CONTRACTS = os.path.join(_HERE, "evidence", "legacy_contracts.json")
if not os.path.exists(LEGACY_CONTRACTS):  # the 213 contracts ship unchanged in the sibling 213 engine folder
    LEGACY_CONTRACTS = os.path.join(_HERE, "..", "..", "..", "Precision_Music_213_engine", "qa", "universal213", "evidence",
                                    "legacy_contracts.json")
LEGACY_V5 = os.path.join(_HERE, "evidence", "contracts5")
# 214 (metric 10, cause a): the plain sum of several stems can go past full scale (stems input: peak 1.0033 from 3 stems,
# one clipped sample), and the package's own guards take only audio within [-1, 1]. The legacy layer then gets the mix
# scaled by one static gain so its peak is LEGACY_PEAK (headroom below full scale). Declared on every legacy record
# whose run depended on the input, and in the legacy summary; the engine's own analysis keeps the unscaled sum.
LEGACY_PEAK = 0.999


def legacy_headroom(x, stems):
    """(x for the legacy layer, declared adaptation or None): a multistem mix whose peak passes full scale is scaled by
    LEGACY_PEAK / peak; anything else is passed unchanged."""
    if stems < 2 or not x.size:
        return x, None
    pk = float(np.max(np.abs(x)))
    if not np.isfinite(pk) or pk <= 1.0:
        return x, None
    g = LEGACY_PEAK / pk
    return x * g, ("legacy input: the sum of %d stems peaks at %.6f (above full scale), scaled by one static gain %.6f "
                   "(%.4f dB) to a peak of %.3f so the package's [-1, 1] guards take it; the stems' balance is kept"
                   % (stems, pk, g, 20.0 * np.log10(g), LEGACY_PEAK))


def mark_input_adaptation(recs, note):
    """Prepend the declared input adaptation to every legacy record whose evaluation depended on the input (not the
    input-independent runs, input_level "none"); returns the number of records marked."""
    n = 0
    for r in recs:
        if r.get("input_level") == "none" or r.get("how") in ("none", None) and r.get("status") not in ("EXECUTED", "ANALYSIS_ONLY"):
            continue
        a = r.get("adaptation")
        r["adaptation"] = [note] + (a if isinstance(a, list) else ([a] if a else []))
        n += 1
    return n


def _jdump(obj, path):
    with io213._open_new(path) as f:
        f.write(json.dumps(obj, indent=1, ensure_ascii=False, default=_default).encode())


def _default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist() if o.size <= 4096 else {"array_shape": list(o.shape), "sha256": hashlib.sha256(o.tobytes()).hexdigest()}
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, (set, tuple)):
        return list(o)
    return str(o)


def run_id(paths, goal, protect):
    h = hashlib.sha256()
    for p in paths:
        h.update(io213.sha256_file(p).encode())
    h.update(json.dumps([goal, protect, ENGINE_VERSION], sort_keys=True, default=str).encode())
    return h.hexdigest()[:16]


def run(paths, out_root, goal=None, protect=(), audit_dir=None, write_candidates=True, approve=None, legacy=True,
        legacy_workers=4, legacy_call_timeout=20.0, legacy_contracts=None, legacy_keep_sandbox=False, legacy_pkg=None,
        long_threshold_s=None, long_opts=None, resume=False):
    """``resume=True``: an interrupted long-mode run of the same input, goal and engine version continues from its
    manifest and pass checkpoints (normal-mode runs are short and are simply run again)."""
    paths = [os.path.abspath(p) for p in (paths if isinstance(paths, (list, tuple)) else [paths])]
    goal = dict(goal or {})
    from . import k_loud as _kl0
    _kl0.LAYOUT_OVERRIDE = None
    goal.setdefault("ceiling_dbtp", -1.0)
    rid = run_id(paths, goal, list(protect))
    out = os.path.join(out_root, "run_" + rid)
    stages = []
    T0 = time.perf_counter()

    def stage(name, inp, outp):
        stages.append({"stage": name, "input_contract": inp, "output_contract": outp, "t_s": round(time.perf_counter() - T0, 3)})

    lstate = os.path.join(out, "long", "run_state.json")
    if os.path.exists(out):
        if resume and os.path.exists(lstate) and not os.path.exists(os.path.join(out, "ledger.json")):
            with open(lstate) as fh:
                rs = json.load(fh)
            stages.extend(rs["stages"])
            stage("resume", "run directory with long-mode manifest", {"previous_stages": len(rs["stages"])})
            return _run_long(paths, rs["infos"], rs["backups"], out, rid, goal, stages, stage, T0, audit_dir, protect,
                             legacy, long_opts, dict(workers=legacy_workers, call_timeout=legacy_call_timeout,
                                                     contracts=legacy_contracts, keep=legacy_keep_sandbox, pkg=legacy_pkg))
        if os.environ.get("PM215_CORPUS_RESUME") == "1" and not os.path.exists(os.path.join(out, "ledger.json")):
            # (215, test harness only) the real-audio run was cut off by a reboot of its machine: the interrupted run
            # directory is kept aside and the legacy bridge reuses the records of modules whose single worker had
            # finished every function there (legacy_bridge._prior_complete); everything else is evaluated again
            import shutil as _sh215
            prior = out + ".prior"
            _sh215.rmtree(prior, ignore_errors=True)
            os.rename(out, prior)
            os.environ["PM215_PRIOR_LEGACY"] = os.path.join(prior, "legacy")
        else:
            raise FileExistsError("run directory exists (same input, goal and engine version): %s" % out)
    os.makedirs(out)

    # 1 integrity + backup
    vault = os.path.join(out, "vault")
    infos, backups = [], []
    for p in paths:
        info = io213.probe(p)
        infos.append(info)
        backups.append(io213.backup_original(p, vault))
    stage("integrity_and_codec", "file paths", {"probe": [{k: i.get(k) for k in ("codec", "container", "sr", "channels", "bits", "lossless", "reader", "status")} for i in infos],
                                                "vault_verified": [b["verified"] for b in backups]})
    bad = [i for i in infos if i.get("status") in ("UNSUPPORTED", "FAILED")]
    if bad:
        led = {"run_id": rid, "status": bad[0]["status"], "reason": bad[0].get("reason"), "stages": stages, "inputs": infos}
        _jdump(led, os.path.join(out, "ledger.json"))
        return led
    thr = LONG_FILE_S if long_threshold_s is None else float(long_threshold_s)
    long_mode = any((i.get("duration_s") or 0) > thr for i in infos)
    if long_mode:
        stage("long_mode", "input durations", {"durations_s": [i.get("duration_s") for i in infos], "threshold_s": thr})
        os.makedirs(os.path.join(out, "long"), exist_ok=True)
        with io213._open_new(lstate) as fh:
            fh.write(json.dumps({"infos": infos, "backups": backups, "stages": stages}, default=_default).encode())
        return _run_long(paths, infos, backups, out, rid, goal, stages, stage, T0, audit_dir, protect, legacy, long_opts,
                         dict(workers=legacy_workers, call_timeout=legacy_call_timeout, contracts=legacy_contracts,
                              keep=legacy_keep_sandbox, pkg=legacy_pkg))
    # 2 decode
    sigs = []
    adm_recs = []
    for p, info in zip(paths, infos):
        if info.get("adm"):
            from . import adm214
            x, mask, arec = adm214.engine_decode(p, info, goal, os.path.join(out, "adm", "work"))
            adm_recs.append(arec)
            if x is None:
                led = {"run_id": rid, "status": arec["status"], "reason": "ADM BWF render: " + str(arec.get("reason")),
                       "stages": stages, "inputs": infos, "adm": adm_recs}
                _jdump(led, os.path.join(out, "ledger.json"))
                return led
            sr = info["sr"]
            info.update(channel_mask=mask, decoded_frames=len(x), channels_rendered=x.shape[1],
                        information_loss=["object-based ADM rendered to %s (%s renderer) for analysis and channel-based "
                                          "processing; the original object metadata is kept in the vault copy and in any "
                                          "object-based output" % (arec["layout"], arec["path"])])
            sigs.append((x, sr))
            continue
        x, sr, inf2 = io213.decode(p, info)
        sigs.append((x, sr)); info.update(inf2)
    srs = {s for _, s in sigs}
    if len(srs) > 1:
        from . import k_process as kpr
        target = max(srs)
        conv = []
        for k, (x, s) in enumerate(sigs):
            if s != target:
                x = np.stack([kpr.resample(x[:, c], s, target) for c in range(x.shape[1])], 1)
                infos[k]["information_loss"].append("resampled %d -> %d Hz for joint stem analysis (band-limited)" % (s, target))
                conv.append(k)
            sigs[k] = (x, target)
    sr = sigs[0][1]
    stems = len(sigs)
    if stems == 1:
        x = sigs[0][0]
        cache = CA.FeatureCache(x, sr)
    else:
        cache = CA.StemCache([s for s, _ in sigs], sr)
        x = cache.x
    cache.channel_mask = infos[0].get("channel_mask") if stems == 1 else None
    from . import k_loud as _kl, k_spatial as _ksp
    _lay = _ksp.layout(x.shape[1], cache.channel_mask) if x.shape[1] > 2 else None
    _kl.LAYOUT_OVERRIDE = _kl.channel_weights_named(_lay["names"]) if (_lay and _lay["known"] and cache.channel_mask) else None
    stage("decode", "files", {"frames": [len(s) for s, _ in sigs], "sr": sr, "information_loss": [i.get("information_loss") for i in infos]})
    # 3 registry check
    problems = R.integrity()
    legacy_rows, legacy_facts = R.load_legacy(audit_dir) if audit_dir else ([], {"status": "UNVERIFIED", "reason": "no audit dir"})
    pre = AU.pre_audit(problems, legacy_rows, audit_dir)
    stage("registry_check", "registry", {"u213": len(R.T), "legacy": len(legacy_rows), "integrity_problems": problems})
    # 4 applicability + analysis (shared features through the cache)
    ctx = AP.context(cache, infos[0], stems)
    ctx["output_bits"] = goal.get("output_bits")
    records, tech_keys = [], {}
    for t in R.T:
        n0 = len(cache.log)
        rec = AP.evaluate_u(t, cache, ctx)
        tech_keys[t.id] = [(k, how) for k, how, _ in cache.log[n0:]]
        records.append(rec)
    stage("applicability_and_analysis", "signal + context", {"audio_type": ctx["audio_type"], "statuses": _count(records)})
    # 5 decisions for transforms
    if stems >= 2:
        decisions = _stem_decisions(cache, goal, protect)
    else:
        decisions = C.decide(goal, records, ctx, x, sr)
    # identity transforms: really call with identity parameters and verify equality
    by = {r["technology_id"]: r for r in records}
    regions = [tuple(map(float, r)) for r in protect]
    for tid, d in decisions.items():
        rec = by[tid]
        if rec["status"] == "NOT_APPLICABLE":
            continue
        conflict = regions and tid in ("U213.XFORM.TIME_STRETCH", "U213.XFORM.PITCH_SHIFT") and not d["identity"]
        if d["identity"] and tid == "U213.XFORM.DITHER":
            rec.update(status="NOT_APPLICABLE", reason="output stays float/24-bit; word-length reduction undefined", called=False)
            continue
        if d["identity"]:
            ident = _identity_params(tid)
            y, _ = R.BY_ID[tid].run(x, sr, **ident)
            same = bool(np.array_equal(np.asarray(y).reshape(x.shape) if np.size(y) == x.size else y, x))
            rec.update(status="IDENTITY_APPLIED" if same else "FAILED", called=True, decision=d["why"],
                       identity_params=ident, output_identical=same)
        elif conflict:
            rec.update(status="CONFLICT_RESOLVED", decision=d["why"],
                       reason="conflicts with protected regions; evaluated as a separate candidate without protection splice")
        else:
            rec.update(status="PENDING_CANDIDATE", decision=d["why"], params=C._jsonable(d["params"]))
    # 6 graph with measured order differences (on an excerpt of at most 10 s)
    ex = x[: min(len(x), 10 * sr)]
    orders = []
    for a, b in G.NONCOMMUTATIVE:
        pa = _probe_params(a, decisions); pb = _probe_params(b, decisions)
        if by[a]["status"] == "NOT_APPLICABLE" or by[b]["status"] == "NOT_APPLICABLE":
            orders.append({"pair": [a, b], "status": "NOT_APPLICABLE"})
            continue
        try:
            orders.append(G.measure_order(ex, sr, a, pa, b, pb))
        except Exception as e:
            orders.append({"pair": [a, b], "status": "FAILED", "error": str(e)})
    C.set_noncommutative([o["pair"] for o in orders if o.get("order_matters")])
    # 7 candidates
    cand_decisions = {k: v for k, v in decisions.items() if by[k]["status"] in ("PENDING_CANDIDATE", "CONFLICT_RESOLVED")}
    if stems >= 2:
        cands = _stem_candidates(cache, decisions, goal, sr)
    else:
        cands = C.build(x, sr, decisions, goal, regions, infos[0])
    required = C.required_transforms(goal, {k: v for k, v in decisions.items() if by.get(k, {}).get("status") != "CONFLICT_RESOLVED"}) if stems < 2 else []
    sel = C.select(cands, goal, regions, required=required)
    stage("candidates", "decisions", {"n": len(cands), "selection": {k: sel.get(k) for k in ("status", "recommended", "pareto_front")}})
    chosen = next((c for c in cands if c["id"] == sel.get("recommended")), None)
    for tid, rec in by.items():
        if rec["status"] in ("PENDING_CANDIDATE", "CONFLICT_RESOLVED"):
            ran = [c for c in cands if tid in c["chain"] and c["status"] == "EVALUATED"]
            if rec["status"] == "CONFLICT_RESOLVED":
                rec["candidates"] = [c["id"] for c in ran]
                continue
            if chosen is not None and tid in chosen["chain"]:
                rec.update(status="EXECUTED", called=True, validation_passed=chosen["metrics"]["finite"],
                           validation="finite output, hard constraints met", candidates=[c["id"] for c in ran])
            elif ran:
                rec.update(status="ANALYSIS_ONLY", called=True, candidates=[c["id"] for c in ran],
                           validation_passed=all(c["metrics"]["finite"] for c in ran),
                           reason="evaluated in candidates; not part of the recommended candidate")
            else:
                rec.update(status="FAILED", reason="candidate evaluation failed")
    # 7b legacy technologies of the original package, evaluated and (where bindable) called on this input
    legacy_recs, legacy_run, legacy_trials = [], None, []
    if legacy and legacy_rows:
        lwork = os.path.join(out, "legacy")
        contracts = LB.read_contracts(legacy_contracts or os.environ.get("PM214_LEGACY_CONTRACTS") or LEGACY_CONTRACTS)
        v5 = LB.load_v5(os.environ.get("PM214_LEGACY_V5") or LEGACY_V5)
        x_leg, leg_note = legacy_headroom(x, stems)
        legacy_recs, legacy_run = LB.run(x_leg, sr, paths[0] if (stems == 1 and not adm_recs) else None, lwork, legacy_rows, contracts,
                                         pkg=legacy_pkg, workers=legacy_workers, call_timeout=legacy_call_timeout, v5=v5)
        legacy_run["contracts_loaded"] = len(contracts)
        legacy_run["v5_store"] = {"files": len(v5["index"]), "built": v5.get("built")} if v5 else None
        if leg_note:
            legacy_run["input_adaptation"] = {"note": leg_note, "records_marked": mark_input_adaptation(legacy_recs, leg_note)}
        legacy_trials = LB.trials(legacy_recs, x_leg, sr, lwork, goal)
        with io213._open_new(os.path.join(out, "legacy_records.jsonl")) as fh:
            for r in legacy_recs:
                fh.write((json.dumps(r, default=_default, ensure_ascii=False) + "\n").encode())
        if not legacy_keep_sandbox:
            import shutil
            shutil.rmtree(os.path.join(lwork, "pkg"), ignore_errors=True)
            shutil.rmtree(os.path.join(lwork, "outputs"), ignore_errors=True)
            shutil.rmtree(os.path.join(lwork, "tmp"), ignore_errors=True)
            for f in ("input_frames.npy",):
                try:
                    os.remove(os.path.join(lwork, f))
                except OSError:
                    pass
        stage("legacy_execution", "input frames + legacy ledger + observed contracts",
              {"status_counts": legacy_run["status_counts"], "really_ran": legacy_run["really_ran_on_this_input"],
               "trials": len(legacy_trials)})
    graph = G.compile_graph(records, cache, decisions, orders, LB.graph_lists(legacy_recs, legacy_run) if legacy_recs else {"rows": len(legacy_rows), "status": "not run"}, tech_keys)
    # 8 outputs (separate files; originals untouched)
    outputs = []
    if write_candidates:
        cdir = os.path.join(out, "candidates"); os.makedirs(cdir)
        for c in cands:
            if c["status"] == "EVALUATED":
                p = os.path.join(cdir, c["id"] + ".wav")
                rep = io213.write_wav(p, c["signal"], sr, 32, True)
                c["file"] = rep["path"]; c["sha256"] = rep["sha256"]
                outputs.append({"candidate": c["id"], "path": p, "sha256": rep["sha256"]})
    if approve:
        appr = next((c for c in cands if c["id"] == approve and c["status"] == "EVALUATED"), None)
        if appr is None:
            sel["user_approval"] = "REJECTED_UNKNOWN_CANDIDATE"
        else:
            p = os.path.join(out, "approved_" + approve + ".wav")
            io213.write_wav(p, appr["signal"], sr, 32, True)
            sel["user_approval"] = {"approved": approve, "path": p}
    adm_out = None
    if adm_recs and stems == 1:
        from . import adm214
        adm_out = adm214.engine_outputs(paths[0], infos[0], goal, os.path.join(out, "adm"), _kl, _ksp, sr)
        adm_out["analysis_render"] = adm_recs[0]
        for r in adm_out["renders"]:
            if r.get("path") and r.get("status") == "OK":
                outputs.append({"adm_render": r["layout"], "path": r["path"], "sha256": io213.sha256_file(r["path"])})
        ob = adm_out.get("object_based_output") or {}
        if ob.get("path"):
            outputs.append({"adm_object_based": True, "path": ob["path"], "sha256": io213.sha256_file(ob["path"])})
        stage("adm_outputs", "ADM BWF input", {"renders": [r.get("layout") for r in adm_out["renders"]],
                                               "object_based": ob.get("path") or ob.get("status")})
    unchanged = [io213.verify_unchanged(b) for b in backups]
    stage("verification", "candidates", {"originals_unchanged": unchanged})
    for c in cands:
        c.pop("signal", None)
    legacy_summary = dict(legacy_run, functions=len(legacy_rows), records_file="legacy_records.jsonl", trials=legacy_trials) if legacy_run \
        else _legacy_summary(legacy_rows, legacy_facts)
    ledger = {
        "run_id": rid, "engine_version": ENGINE_VERSION, "inputs": infos, "backups": backups, "context": ctx,
        "goal": goal, "protected_regions_s": regions, "stages": stages, "records": records, "decisions": {k: {kk: vv for kk, vv in v.items() if kk != "precomputed"} for k, v in decisions.items()},
        "graph": graph, "candidates": cands, "selection": sel, "outputs": outputs, "originals_unchanged": unchanged,
        "cache": cache.summary(), "legacy": legacy_summary, "adm": adm_out,
        "reproducibility": {"python": sys.version.split()[0], "numpy": np.__version__, "platform": platform.platform(),
                            "native": native.state(), "seeds": {"dither": 213, "bootstrap": 213},
                            "input_sha256": [b["sha256"] for b in backups]},
    }
    ledger["audit"] = AU.post_audit(ledger, pre, audit_dir, legacy_recs)
    ledger["stages"].append({"stage": "ledger", "t_s": round(time.perf_counter() - T0, 3)})
    _jdump(ledger, os.path.join(out, "ledger.json"))
    ledger["out_dir"] = out
    _kl.LAYOUT_OVERRIDE = None
    return ledger


def _count(records):
    c = {}
    for r in records:
        c[r["status"]] = c.get(r["status"], 0) + 1
    return c


def _identity_params(tid):
    return {"U213.XFORM.GAIN": {"db": 0.0}, "U213.XFORM.PEQ": {"bands": ()}, "U213.XFORM.COMPRESSOR": {"ratio": 1.0},
            "U213.XFORM.LIMITER": {"ceiling_dbtp": 300.0}, "U213.XFORM.DENOISE": {"strength": 0.0},
            "U213.XFORM.TIME_STRETCH": {"rate": 1.0}, "U213.XFORM.PITCH_SHIFT": {"semitones": 0},
            "U213.XFORM.ALIGN": {"delay_samples": 0.0}, "U213.XFORM.WIDTH": {"side_gain": 1.0},
            "U213.XFORM.POLARITY": {"channels": ()}, "U213.XFORM.RESONANCE": {"thresh_db": 1e6},
            "U213.XFORM.DITHER": None}.get(tid) or {}


def _probe_params(tid, decisions):
    """Parameters for the order measurement: the decided ones, or a fixed non-identity probe setting."""
    d = decisions.get(tid)
    if d and not d["identity"] and "precomputed" not in d:
        return d["params"]
    return {"U213.XFORM.GAIN": {"db": 6.0}, "U213.XFORM.PEQ": {"bands": (("peak", 1000.0, 1.0, 6.0),)},
            "U213.XFORM.COMPRESSOR": {"ratio": 4.0, "threshold_db": -30.0}, "U213.XFORM.LIMITER": {"ceiling_dbtp": -6.0},
            "U213.XFORM.DENOISE": {"strength": 1.0}, "U213.XFORM.TIME_STRETCH": {"rate": 1.1},
            "U213.XFORM.PITCH_SHIFT": {"semitones": 2}, "U213.XFORM.ALIGN": {"delay_samples": 3.5},
            "U213.XFORM.WIDTH": {"side_gain": 1.5}, "U213.XFORM.RESONANCE": {}}[tid]


def _stem_decisions(cache, goal, protect):
    """Multistem: align each stem to stem 0 by the measured fractional delay unless the stem is protected."""
    D = {t: {"params": {}, "identity": True, "why": "not used for multistem mix candidates"} for t in C.CANON_ORDER}
    delays = cache.stem_delays()["delays"]
    prot = set(goal.get("protected_stems", []))
    D["U213.XFORM.ALIGN"] = {"params": {"delay_samples": 0.0}, "identity": False, "why": "stem delays %s" % [round(d["delay_samples"], 3) for d in delays],
                             "stem_delays": delays, "protected_stems": sorted(prot)}
    return D


def _stem_candidates(cache, decisions, goal, sr):
    """C0: plain sum of stems. C_align: each unprotected stem shifted by minus its measured delay, then summed.
    Residual delays are re-measured on the aligned stems (goal error = max |residual| in samples)."""
    from . import k_time as kt
    d = decisions["U213.XFORM.ALIGN"]
    prot = set(d.get("protected_stems", []))
    stems = cache.stems
    out = []
    ceil = (goal or {}).get("ceiling_dbtp", -1.0)
    for cid, do, trim in (("C0_identity", False, False), ("C_stem_align", True, False), ("C_stem_align_trim", True, True)):
        t0 = time.perf_counter()
        al = [stems[0]]; calls = []
        for k, s in enumerate(stems[1:], 1):
            dl = next(q["delay_samples"] for q in d["stem_delays"] if q["stem"] == k)
            if do and k not in prot:
                y, inf = R.BY_ID["U213.XFORM.ALIGN"].run(s, sr, delay_samples=-dl)
                calls.append({"tech": "U213.XFORM.ALIGN", "stem": k, "params": {"delay_samples": -dl}})
                al.append(y if y.ndim == 2 else y[:, None])
            else:
                al.append(s)
        resid = [kt.gcc_phat(al[0].mean(1), a.mean(1), sr, 0.05)["delay_samples"] for a in al[1:]]
        mix = sum(a.mean(1) for a in al)[:, None]
        x0 = sum(s.mean(1) for s in stems)[:, None]
        if trim:
            # one static gain on the summed mix keeps the stems' balance and brings the true peak to the ceiling
            tp_db = float(kl.db(kl.true_peak(mix, sr)[0]))
            if ceil is None or tp_db <= ceil:
                continue
            mix, inf = R.BY_ID["U213.XFORM.GAIN"].run(mix, sr, db=ceil - tp_db - 0.01)
            mix = mix if mix.ndim == 2 else mix[:, None]
            calls.append({"tech": "U213.XFORM.GAIN", "params": {"db": ceil - tp_db - 0.01}, "why": "mix true peak %.2f dBTP above ceiling %.1f" % (tp_db, ceil)})
        m = C.measure(x0, mix, sr, {"ceiling_dbtp": None}, [], {})
        m["residual_delays_samples"] = resid
        m["goal_error"] = float(max(abs(r) for k, r in enumerate(resid, 1) if k not in prot)) if any(k not in prot for k in range(1, len(stems))) else 0.0
        m["protected_stems_bit_identical"] = all(np.array_equal(al[k], stems[k]) for k in prot)
        m["runtime_s"] = round(time.perf_counter() - t0, 3)
        m["bytes"] = int(mix.nbytes)
        out.append({"id": cid, "chain": (["U213.XFORM.ALIGN"] if do else []) + (["U213.XFORM.GAIN"] if trim else []), "calls": calls, "metrics": m, "signal": mix,
                    "status": "EVALUATED"})
    return out


def _legacy_summary(rows, facts):
    c = {}
    for r in rows:
        s, _ = AP.legacy_status(r, facts)
        c[s] = c.get(s, 0) + 1
    return {"functions": len(rows), "status_counts": c, "mode": "environment_only",
            "note": "legacy execution was not run for this input (legacy=False or no ledger); statuses come from imports and legacy tests only"}


def _run_long(paths, infos, backups, out, rid, goal, stages, stage, T0, audit_dir=None, protect=(), legacy=True,
              long_opts=None, lkw=None):
    """Long input: bounded-memory pipeline of long214 (exact streaming analysis, segmented analysis of every
    technology, decisions, identity checks, streaming transform passes with checkpoints, output file) and the legacy
    functions on the analysis segments (long214.legacy_segments)."""
    from . import long214
    regions = [tuple(map(float, r)) for r in protect]
    _kl0 = kl.LAYOUT_OVERRIDE
    legacy_rows, legacy_facts = R.load_legacy(audit_dir) if audit_dir else ([], {"status": "UNVERIFIED", "reason": "no audit dir"})
    pre = AU.pre_audit(R.integrity(), legacy_rows, audit_dir)
    lkw = lkw or {}
    if len(paths) > 1:
        res = long214.run_multistem(paths, infos, os.path.join(out, "long"), goal, long_opts)
    else:
        job = long214.LongJob(os.path.join(out, "long"), paths[0], infos[0], goal, regions, long_opts)
        if legacy and legacy_rows:
            cpath = os.environ.get("PM214_LEGACY_CONTRACTS") or lkw.get("contracts") or LEGACY_CONTRACTS
            v5p = os.environ.get("PM214_LEGACY_V5") or LEGACY_V5
            which = (long_opts or {}).get("legacy_segments", "sample")
            job.legacy_fn = lambda j, src, ch, bounds: long214.legacy_segments(
                j, src, ch, bounds, os.path.join(out, "legacy"), legacy_rows, cpath, v5p, lkw, which)
        res = job.run()
    stage("long_pipeline", "input file(s)", {"seconds": res["seconds"], "resumes": res["manifest"]["resumes"],
                                             "recommended": res.get("recommended")})
    lrecs, lsum = res.pop("legacy", None) or ([], None)
    if lrecs:
        with io213._open_new(os.path.join(out, "legacy_records.jsonl")) as fh:
            for r in lrecs:
                fh.write((json.dumps(r, default=_default, ensure_ascii=False) + "\n").encode())
        stage("legacy_execution_long", "analysis segments", {"status_counts": lsum["status_counts"],
                                                              "segments": lsum["segments_run"]})
    elif legacy_rows:
        lsum = _legacy_summary(legacy_rows, legacy_facts)
        lsum["note"] = "legacy execution was not run (legacy=False)" if not legacy else \
            "multi-input long mode: run each stem as its own input to run the legacy functions on it"
    outputs = [{"candidate": c["id"], "path": c["file"], "sha256": c["sha256"]} for c in res["candidates"]]
    for r in (res.get("adm_outputs") or {}).get("renders", []):
        if r.get("path") and r.get("status") == "OK":
            outputs.append({"adm_render": r["layout"], "path": r["path"], "sha256": io213.sha256_file(r["path"])})
    ob = (res.get("adm_outputs") or {}).get("object_based_output") or {}
    if ob.get("path"):
        outputs.append({"adm_object_based": True, "path": ob["path"], "sha256": io213.sha256_file(ob["path"])})
    unchanged = [io213.verify_unchanged(b) for b in backups]
    stage("verification", "outputs", {"originals_unchanged": unchanged})
    sel = {"status": "OK", "recommended": res.get("recommended"),
           "reason": "long mode renders the canonical-order chain of all justified transforms (single-transform and "
                     "swapped-order candidates would each need full-file passes and are not rendered)"}
    led = {"run_id": rid, "engine_version": ENGINE_VERSION, "mode": "long_streaming", "inputs": infos, "backups": backups,
           "goal": goal, "protected_regions_s": regions, "stages": stages, "records": res["records"],
           "decisions": res.get("decisions"), "context": res.get("context"), "long": {k: v for k, v in res.items()
                                                                                    if k not in ("records", "decisions", "context", "candidates")},
           "candidates": res["candidates"], "selection": sel, "outputs": outputs, "originals_unchanged": unchanged,
           "legacy": dict(lsum, functions=len(legacy_rows), records_file="legacy_records.jsonl") if lrecs else (lsum or {}),
           "adm": res.get("adm_outputs"),
           "reproducibility": {"python": sys.version.split()[0], "numpy": np.__version__, "platform": platform.platform(),
                               "native": native.state(), "input_sha256": [b["sha256"] for b in backups]}}
    led["audit"] = AU.post_audit(led, pre, audit_dir, lrecs)
    led["stages"].append({"stage": "ledger", "t_s": round(time.perf_counter() - T0, 3)})
    _jdump(led, os.path.join(out, "ledger.json"))
    led["out_dir"] = out
    kl.LAYOUT_OVERRIDE = _kl0
    return led

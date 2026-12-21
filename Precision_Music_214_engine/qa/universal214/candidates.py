"""Goal-driven candidate generation, measurement, multi-objective comparison and exact selection
(spec 4.4, 7.2, 7.3, 8). No candidate ever modifies the input array; every metric is reported separately
and no fused quality score is computed."""
import itertools
import time

import numpy as np

from . import registry as R, k_loud as kl, k_spectral as ks, k_time as kt, k_numeric as kn, k_pitch as kp

CANON_ORDER = ["U213.XFORM.POLARITY", "U213.XFORM.ALIGN", "U213.XFORM.DENOISE", "U213.XFORM.RESONANCE", "U213.XFORM.PEQ",
               "U213.XFORM.PITCH_SHIFT", "U213.XFORM.TIME_STRETCH", "U213.XFORM.COMPRESSOR", "U213.XFORM.WIDTH",
               "U213.XFORM.GAIN", "U213.XFORM.LIMITER", "U213.XFORM.DITHER"]


def decide(goal, analysis, ctx, x, sr):
    """Parameters for each transform from the goal and the analysis. identity=True means no justified change."""
    g = goal or {}
    a = {r["technology_id"]: r.get("result") for r in analysis if r.get("status") == "EXECUTED"}
    D = {}
    nf = a.get("U213.LOUD.NOISE_FLOOR") or {}
    snr = nf.get("snr_est_db")
    want_dn = g.get("denoise") is True or (g.get("denoise") != False and snr is not None and snr < 15 and ctx["audio_type"] != "environmental")
    D["U213.XFORM.DENOISE"] = {"params": {"strength": 1.0 if want_dn else 0.0}, "identity": not want_dn,
                               "why": "estimated SNR %s dB %s 15 dB threshold%s" % (None if snr is None else round(snr, 1), "<" if want_dn else ">=",
                                                                                 "" if ctx["audio_type"] != "environmental" else "; environmental sound is the content, not noise")}
    ceil = g.get("ceiling_dbtp", -1.0)
    tp = (a.get("U213.LOUD.TRUE_PEAK") or {}).get("dbtp", -99)
    target = g.get("target_lufs")
    lufs = (a.get("U213.LOUD.INTEGRATED") or {}).get("lufs")
    gain = 0.0
    if target is not None and lufs is not None and np.isfinite(lufs):
        gain = float(target - lufs)
    D["U213.XFORM.GAIN"] = {"params": {"db": gain}, "identity": gain == 0.0,
                            "why": "target %s LUFS vs measured %s" % (target, None if lufs is None else round(lufs, 2)) if target is not None else "no loudness target requested"}
    need_lim = tp > ceil or gain > 0
    D["U213.XFORM.LIMITER"] = {"params": {"ceiling_dbtp": ceil}, "identity": not need_lim,
                               "why": "true peak %.2f dBTP vs ceiling %.1f%s" % (tp, ceil, " (+gain)" if gain > 0 else "")}
    f0t = a.get("U213.PITCH.F0") or {}
    f0m = f0t.get("median_f0") if isinstance(f0t, dict) and ctx["audio_type"] in ("vocal", "speech", "monophonic_pitched") else None
    res = R.BY_ID["U213.XFORM.RESONANCE"].run(x, sr, exclude_f0=f0m) if g.get("tone", False) and ctx["audio_type"] not in ("environmental", "percussion") else (x, {"cuts": []})
    cuts = res[1].get("cuts", [])
    D["U213.XFORM.RESONANCE"] = {"params": {"exclude_f0": f0m}, "identity": not cuts, "why": ("not requested (goal tone=true enables it)" if not g.get("tone", False) else "") or "%d fixed narrow resonances (>= 9 dB above local median in >= 90%% of frames, not harmonics of f0)" % len(cuts),
                                 "precomputed": res if cuts else None}
    st = g.get("pitch_semitones", 0)
    pf = g.get("preserve_formants")
    pf_auto = pf is None
    if pf_auto:
        pf = ctx["audio_type"] in ("vocal", "speech")
    D["U213.XFORM.PITCH_SHIFT"] = {"params": {"semitones": st, "preserve_formants": bool(pf)}, "identity": st == 0,
                                   "why": ("requested %s semitones; formants %s (%s)" % (
                                       st, "preserved" if pf else "move with pitch",
                                       ("auto: %s input" % ctx["audio_type"]) if pf_auto else "requested")) if st
                                   else "no pitch change requested; detected pitch kept"}
    rate = g.get("time_rate", 1.0)
    bpm_t = g.get("target_bpm")
    bpm = (a.get("U213.TIME.TEMPO") or {}).get("bpm")
    if bpm_t and bpm:
        rate = bpm / bpm_t
    D["U213.XFORM.TIME_STRETCH"] = {"params": {"rate": rate}, "identity": rate == 1.0,
                                    "why": ("tempo %.2f -> %.2f BPM" % (bpm, bpm_t)) if (bpm_t and bpm) else
                                    ("requested rate %s" % rate if rate != 1.0 else "no duration change requested" + ("" if bpm else "; no tempo defined, none invented"))}
    cr = g.get("compress_ratio", 1.0)
    D["U213.XFORM.COMPRESSOR"] = {"params": {"ratio": cr}, "identity": cr == 1.0, "why": "requested ratio %s" % cr if cr != 1.0 else "no dynamics change requested"}
    D["U213.XFORM.PEQ"] = {"params": {"bands": tuple(g.get("eq_bands", ()))}, "identity": not g.get("eq_bands"),
                           "why": "requested EQ bands" if g.get("eq_bands") else "no EQ requested"}
    pol = a.get("U213.SPACE.POLARITY") or {}
    inv = bool(pol.get("inverted")) and (pol.get("corr_after_delay", 0) < -0.5)
    D["U213.XFORM.POLARITY"] = {"params": {"channels": (1,) if inv else ()}, "identity": not inv,
                                "why": "channel 2 inverted (corr %.2f)" % pol.get("corr_after_delay", 0) if inv else "no inverted channel"}
    sg = g.get("width", 1.0)
    D["U213.XFORM.WIDTH"] = {"params": {"side_gain": sg}, "identity": sg == 1.0 or ctx["channels"] < 2,
                             "why": "requested side gain %s" % sg if sg != 1.0 else "no width change requested"}
    bits = g.get("output_bits")
    D["U213.XFORM.DITHER"] = {"params": {"bits": bits or 16, "seed": 213}, "identity": not bits or bits >= 24,
                              "why": "integer %s-bit output requested" % bits if bits and bits < 24 else "float/24-bit output: no word-length reduction"}
    D["U213.XFORM.ALIGN"] = {"params": {"delay_samples": 0.0}, "identity": True, "why": "single input"}
    return D


def protect_splice(y, x, regions, sr):
    """Copy the original samples back into protected regions (exact). Length-changing outputs cannot be spliced."""
    if not regions:
        return y, True
    if len(y) != len(x):
        return y, False
    y = np.array(y, copy=True)
    for a, b in regions:
        i, j = int(round(a * sr)), int(round(b * sr))
        y[i:j] = x[i:j]
    return y, True


def protected_exact(y, x, regions, sr):
    if not regions:
        return None
    if len(y) != len(x):
        return False
    return all(np.array_equal(y[int(round(a * sr)):int(round(b * sr))], x[int(round(a * sr)):int(round(b * sr))]) for a, b in regions)


def lsd_db(x, y, sr):
    """Log-spectral distance (dB) between equal-length mono mixes; 0 for identical signals. Bins below -90 dB re the loudest bin are floored."""
    if len(x) != len(y):
        return None
    a = x.mean(1) if x.ndim == 2 else x; b = y.mean(1) if y.ndim == 2 else y
    if np.array_equal(a, b):
        return 0.0
    n = min(len(a), sr * 60)
    A = np.abs(ks.stft(a[:n], 2048, 512)) ** 2; B = np.abs(ks.stft(b[:n], 2048, 512)) ** 2
    fl = max(float(A.max()), float(B.max()), 1e-30) * 1e-9   # -90 dB re the loudest bin: ignore inaudible bins
    A = np.maximum(A, fl); B = np.maximum(B, fl)
    return float(np.mean(np.sqrt(np.mean((10 * np.log10(A / B)) ** 2, 1))))


def transient_change(x, y, sr):
    if len(x) != len(y):
        return None
    a = x.mean(1) if x.ndim == 2 else x; b = y.mean(1) if y.ndim == 2 else y
    if np.array_equal(a, b):
        return 0.0
    n = min(len(a), sr * 60)
    ea, _ = kt.onset_strength(a[:n], sr); eb, _ = kt.onset_strength(b[:n], sr)
    if np.std(ea) == 0 or np.std(eb) == 0:
        return None
    return float(1 - np.corrcoef(ea, eb)[0, 1])


def measure(x, y, sr, goal, regions, info):
    y2 = y if y.ndim == 2 else y[:, None]
    m = {"length_samples": int(len(y2)), "finite": bool(np.all(np.isfinite(y2)))}
    m["true_peak_dbtp"] = float(kl.db(kl.true_peak(y2, sr)[0]))
    ceil = goal.get("ceiling_dbtp")
    if ceil is not None and np.isfinite(m["true_peak_dbtp"]) and m["true_peak_dbtp"] > ceil - 1.0:
        # only where it can change the ceiling verdict: the precise inter-sample peak (k_loud.true_peak_precise)
        m["true_peak_precise_dbtp"] = float(kl.db(kl.true_peak_precise(y2, sr)[0]))
        m["precise_peak_over_ceiling"] = bool(m["true_peak_precise_dbtp"] > ceil + 1e-9)
    L = kl.integrated_lufs(y2, sr)[0] if len(y2) >= 0.4 * sr else float("-inf")
    m["lufs"] = float(L)
    m["clip_runs"] = len(kl.clipping_runs(y2.mean(1)))
    m["lsd_db_vs_original"] = lsd_db(x, y2, sr)
    m["transient_change"] = transient_change(x, y2, sr)
    m["stereo_corr"] = float(np.corrcoef(y2[:, 0], y2[:, 1])[0, 1]) if y2.shape[1] >= 2 and np.std(y2[:, 0]) > 0 and np.std(y2[:, 1]) > 0 else None
    nf = R._noise_floor(y2.mean(1), sr)
    m["snr_est_db"] = nf.get("snr_est_db")
    m["protected_exact"] = protected_exact(y2, x, regions, sr)
    errs = []
    if goal.get("ceiling_dbtp") is not None:
        errs.append(max(0.0, m["true_peak_dbtp"] - goal["ceiling_dbtp"]))
    if goal.get("target_lufs") is not None and np.isfinite(m["lufs"]):
        errs.append(abs(m["lufs"] - goal["target_lufs"]))
    if goal.get("pitch_semitones"):
        try:
            # whole signal (<= 30 s of input and the matching span of output) so a duration change
            # does not compare different notes
            r = len(y2) / max(1, len(x))
            t0 = kp.yin(x.mean(1)[: sr * 30], sr); t1 = kp.yin(y2.mean(1)[: int(sr * 30 * r)], sr)
            f0a = np.median(t0["f0"][t0["voiced"]]); f0b = np.median(t1["f0"][t1["voiced"]])
            m["pitch_shift_cents_measured"] = float(1200 * np.log2(f0b / f0a))
            errs.append(abs(m["pitch_shift_cents_measured"] - 100 * goal["pitch_semitones"]) / 100)
        except Exception:
            m["pitch_shift_cents_measured"] = None
    if goal.get("target_bpm"):
        try:
            from .cache import FeatureCache
            tin = FeatureCache(x[: sr * 30], sr).tempo()
            fout = FeatureCache(y2[: int(sr * 30 * len(y2) / max(1, len(x)))], sr)
            tfree = fout.tempo()
            m["tempo_bpm_input"] = tin.get("bpm")
            m["tempo_bpm_free_estimate"] = tfree.get("bpm")
            if not tin.get("bpm"):
                m["tempo_bpm_measured"] = tfree.get("bpm")
                m["tempo_goal"] = "UNREACHABLE: the input has no defined tempo (weak periodicity), so target_bpm cannot be applied and no tempo is invented"
            else:
                # verify at the same metric level the input was read at (free estimates can jump an octave)
                ta = kt.tempo_at(*fout.onset(), goal["target_bpm"])
                if ta.get("bpm"):
                    m["tempo_bpm_measured"] = ta["bpm"]
                    m["tempo_measure_method"] = "autocorrelation peak within 8% of the target period (same metric level as the input reading)"
                else:
                    m["tempo_bpm_measured"] = tfree.get("bpm")
                    m["tempo_measure_method"] = "free estimate (%s)" % ta.get("reason")
                if m["tempo_bpm_measured"]:
                    errs.append(abs(m["tempo_bpm_measured"] - goal["target_bpm"]) / goal["target_bpm"] * 100.0)
        except Exception as e:
            m["tempo_bpm_measured"] = None
            m["tempo_measure_error"] = repr(e)[:200]
    if goal.get("time_rate", 1.0) != 1.0:
        errs.append(abs(len(y2) / len(x) - goal["time_rate"]))
    m["goal_error"] = float(sum(errs)) if errs else 0.0   # sum of: TP excess (dB) + |LUFS error| (LU) + |pitch error| (semitones) + tempo error (%) + rate error
    return m


def build(x, sr, decisions, goal, regions, info, order_pairs_measured=None):
    """Identity candidate + one per active transform + full chain in canonical order + swapped orders."""
    active = [t for t in CANON_ORDER if t in decisions and not decisions[t]["identity"]]
    plans = [("C0_identity", [])]
    for t in active:
        plans.append(("C_single_" + t.split(".")[-1].lower(), [t]))
    if len(active) >= 2:
        plans.append(("C_chain_canonical", active))
        for a, b in itertools.combinations(active, 2):
            if (a, b) in _NC or (b, a) in _NC:
                sw = list(active); i, j = sw.index(a), sw.index(b); sw[i], sw[j] = sw[j], sw[i]
                plans.append(("C_chain_swap_%s_%s" % (a.split(".")[-1].lower(), b.split(".")[-1].lower()), sw))
    out = []
    for cid, chain in plans:
        t0 = time.perf_counter()
        y = x.copy(); calls = []
        try:
            y, calls, loud = _run_chain(x, sr, chain, decisions, goal, regions)
            ys, spliced = protect_splice(y, x, regions, sr)
            m = measure(x, ys, sr, goal, regions, info)
            m["runtime_s"] = round(time.perf_counter() - t0, 3)
            if loud:
                m["loudness_stage"] = loud
            m["bytes"] = int(ys.nbytes)
            out.append({"id": cid, "chain": chain, "calls": calls, "metrics": m, "signal": ys,
                        "protection_spliced": spliced if regions else None, "status": "EVALUATED"})
        except Exception as e:
            out.append({"id": cid, "chain": chain, "calls": calls, "status": "FAILED", "error": "%s: %s" % (type(e).__name__, e)})
    return out



def _apply(y, sr, t, d, params, first_only=False):
    if d.get("precomputed") is not None and first_only:
        y2, inf = d["precomputed"]
    else:
        y2, inf = R.BY_ID[t].run(y, sr, **params)
    return (y2 if y2.ndim == 2 else y2[:, None]), inf


def _run_chain(x, sr, chain, decisions, goal, regions=()):
    """Run a chain. With a loudness target, the gain stage is computed from the signal that reaches it
    and, if a limiter follows it, refined by a secant search until the output is within 0.05 LU of the target (at most 12 passes)."""
    y = x.copy(); calls = []
    target = (goal or {}).get("target_lufs")
    gi = chain.index("U213.XFORM.GAIN") if "U213.XFORM.GAIN" in chain else None
    pre = chain if gi is None or target is None else chain[:gi]
    for t in pre:
        y, inf = _apply(y, sr, t, decisions[t], decisions[t]["params"], first_only=(len(chain) == 1))
        calls.append({"tech": t, "params": _jsonable(decisions[t]["params"]), "info": _jsonable(inf)})
    if gi is None or target is None:
        return y, calls, None
    post = chain[gi:]
    base = y
    lufs0 = kl.integrated_lufs(base, sr)[0]
    if not np.isfinite(lufs0):
        return y, calls, {"error": "signal reaching the gain stage has no measurable loudness"}
    db = float(target - lufs0); hist = []; prev = None
    for it in range(12):
        y = base; pc = []
        for t in post:
            p = dict(decisions[t]["params"])
            if t == "U213.XFORM.GAIN":
                p["db"] = db
            y, inf = _apply(y, sr, t, decisions[t], p)
            pc.append({"tech": t, "params": _jsonable(p), "info": _jsonable(inf)})
        ys = protect_splice(y, x, regions, sr)[0] if regions and len(y) == len(x) else y
        out = kl.integrated_lufs(ys, sr)[0]      # measured on what will be delivered (protected regions spliced back)
        hist.append({"gain_db": round(db, 4), "lufs_out": round(float(out), 4)})
        err = float(target - out)
        if abs(err) < 0.05 or len(post) == 1:
            break
        if prev is not None and abs(out - prev[1]) < 0.01:
            return y, calls + pc, {"target_lufs": target, "lufs_at_gain_input": float(lufs0), "passes": hist,
                                   "unreachable": "output loudness stopped rising at %.2f LUFS: the true-peak ceiling and limiter "
                                                  "release bound the loudness of this material" % out}
        if prev is not None and abs(out - prev[1]) > 1e-6:
            slope = (out - prev[1]) / (db - prev[0])          # secant: limiting makes d(out)/d(gain) < 1
            step = err / max(slope, 0.05)
        else:
            step = err
        prev = (db, out)
        db = float(min(db + np.clip(step, -12.0, 24.0), float(target - lufs0) + 40.0))
    return y, calls + pc, {"target_lufs": target, "lufs_at_gain_input": float(lufs0), "passes": hist}


_NC = set()


def set_noncommutative(pairs):
    _NC.clear(); _NC.update(map(tuple, pairs))


def _jsonable(v):
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items() if not isinstance(x, np.ndarray) or x.size < 64}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    if isinstance(v, np.ndarray):
        return v.tolist()
    return v


OBJECTIVES = ("goal_error", "lsd_db_vs_original", "transient_change", "clip_runs")


def select(cands, goal, regions, tol=0.05, required=()):
    """Hard constraints, Pareto front over separate objectives, then exact lexicographic choice by MILP.
    Returns the recommendation; final use still needs the user's approval.
    tol (LU) is the goal-error band treated as equal in stage 1 (loudness meters agree to about 0.1 LU).
    required: transforms the user explicitly asked for; a candidate without them does not fulfil the request."""
    ev = [c for c in cands if c["status"] == "EVALUATED"]
    feas, rej = [], []
    base_clip = next((c["metrics"]["clip_runs"] for c in ev if c["id"] == "C0_identity"), 0)
    for c in ev:
        m = c["metrics"]; why = []
        if not m["finite"]:
            why.append("non-finite output")
        if regions and m["protected_exact"] is not True:
            why.append("protected region not bit-identical")
        if goal.get("ceiling_dbtp") is not None and m["true_peak_dbtp"] > goal["ceiling_dbtp"] + 1e-9 and c["id"] != "C0_identity":
            why.append("true peak above ceiling")
        if m["clip_runs"] > base_clip:
            why.append("introduces clipping")
        miss = [t for t in required if t not in c["chain"]]
        if miss:
            why.append("does not include requested " + ", ".join(t.split(".")[-1].lower() for t in miss))
        (rej if why else feas).append((c, why))
    for c, why in rej:
        c["rejected"] = why
    if not feas:
        for c, why in rej:
            c["pareto_optimal"] = False
        return {"status": "INFEASIBLE", "reason": "no candidate meets the hard constraints", "rejected": [(c["id"], w) for c, w in rej]}
    vec = lambda c: [c["metrics"][k] if c["metrics"][k] is not None else 1e9 for k in OBJECTIVES]
    P = [vec(c) for c, _ in feas]
    front = kn.pareto_front(P)
    for i, (c, _) in enumerate(feas):
        c["pareto_optimal"] = i in front
    n = len(feas)
    # stage 1: minimise goal error  (max -goal_error), exactly one candidate
    c1 = -np.array([p[0] for p in P])
    A = np.vstack([np.ones(n), -np.ones(n)]); b = np.array([1.0, -1.0])
    s1 = kn.milp_max(c1, A, b, list(range(n)), [(0, 1)] * n)
    best = -s1["objective"]
    # stage 2: among goal_error <= best + tol, minimise spectral change from the original
    A2 = np.vstack([A, np.array([p[0] for p in P])]); b2 = np.r_[b, best + tol]
    c2 = -np.array([p[1] for p in P])
    s2 = kn.milp_max(c2, A2, b2, list(range(n)), [(0, 1)] * n)
    k = int(np.argmax(s2["x"]))
    chosen = feas[k][0]
    pool = [i for i in range(n) if P[i][0] <= best + tol]
    brute = min(pool, key=lambda i: P[i][1])
    brute_obj = (min(p[0] for p in P), P[brute][1])
    return {"status": "OPTIMAL" if s1["optimality_proven"] and s2["optimality_proven"] else "FEASIBLE_UNPROVEN",
            "recommended": chosen["id"], "objective_stage1_goal_error": best, "objective_stage2_lsd": -s2["objective"],
            "max_constraint_violation": max(s1["max_constraint_violation"], s2["max_constraint_violation"]),
            "solver": "built-in branch and bound over binary choice (k_numeric.milp_max)",
            "brute_force_agrees": abs(brute_obj[0] - best) <= 1e-12 and abs(brute_obj[1] - P[k][1]) <= 1e-12,
            "pareto_front": [feas[i][0]["id"] for i in front], "objectives": OBJECTIVES,
            "fused_score": None, "note": "objectives are compared separately; lexicographic order: goal error, then spectral change",
            "goal_error_tolerance": tol, "required_transforms": list(required),
            "unmet_goals": _unmet(chosen["metrics"]),
            "user_approval": "PENDING"}


def _unmet(m):
    """Parts of the goal the recommended candidate could not meet, stated with the reason (never hidden)."""
    out = []
    if m.get("tempo_goal"):
        out.append(m["tempo_goal"])
    ls = m.get("loudness_stage") or {}
    if isinstance(ls, dict) and ls.get("unreachable"):
        out.append("UNREACHABLE: " + ls["unreachable"])
    return out


REQUEST_KEYS = {"U213.XFORM.DENOISE": lambda g: g.get("denoise") is True,
                "U213.XFORM.PITCH_SHIFT": lambda g: bool(g.get("pitch_semitones")),
                "U213.XFORM.TIME_STRETCH": lambda g: bool(g.get("target_bpm")) or g.get("time_rate", 1.0) != 1.0,
                "U213.XFORM.PEQ": lambda g: bool(g.get("eq_bands")),
                "U213.XFORM.WIDTH": lambda g: g.get("width", 1.0) != 1.0,
                "U213.XFORM.DITHER": lambda g: bool(g.get("output_bits")) and g["output_bits"] < 24,
                "U213.XFORM.COMPRESSOR": lambda g: g.get("compress_ratio", 1.0) != 1.0,
                "U213.XFORM.RESONANCE": lambda g: g.get("tone") is True}


def required_transforms(goal, decisions):
    """Transforms the user explicitly asked for and that the analysis made meaningful (not identity)."""
    g = goal or {}
    return [t for t, f in REQUEST_KEYS.items() if f(g) and t in decisions and not decisions[t]["identity"]]

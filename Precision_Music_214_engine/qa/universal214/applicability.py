"""Per-input applicability of every registered technology (spec 2.2) and adaptive audio-type estimate (spec 6).

Every U213 technology receives exactly one of the nine statuses with evidence that answers the ten questions
of spec 2.2. Legacy functions receive a status derived from measured facts (import probe, legacy test runs);
they are never called by the engine because they have no generic invocation contract.
"""
import time
import traceback

import numpy as np

from . import registry as R, k_spectral as ks

QUESTIONS = ("defined_for_input", "required_signals_present", "external_dependencies_available", "property_measured",
             "overlaps_with", "conflicts_or_irreversible", "safe_analysis_mode", "identity_justified",
             "expected_error", "success_criterion")


def classify(cache, stems=1):
    """Heuristic audio-type estimate with the evidence used. Confidence is a rule margin, not a probability."""
    y, sr = cache.analysis_signal()
    if stems >= 2:
        return {"audio_type": "multistem", "evidence": {"stems": stems}, "pitched": True, "rhythmic": True,
                "voiced_fraction": None}
    tr = cache.f0()
    vf = float(tr["voiced"].mean()) if len(tr["voiced"]) else 0.0
    t = cache.tempo() if len(y) >= 2 * sr else {"bpm": None, "strength": 0.0}
    strength = float(t.get("strength") or 0.0)
    M, n_fft, _ = cache.magnitude()
    flat = float(np.median(ks.spectral_features(M, cache.sr, n_fft)["flatness"]))
    h, p, _ = cache.hpss()
    hshare = float(np.sum(h * h) / (np.sum(h * h) + np.sum(p * p) + 1e-30))
    n = int(0.05 * sr); k = len(y) // n
    if k >= 4:
        e = 10 * np.log10(np.mean(y[: k * n].reshape(k, n) ** 2, 1) + 1e-20)
        silence = float(np.mean(e < np.max(e) - 35))
    else:
        silence = 0.0
    f0v = tr["f0"][tr["voiced"]]
    f0v = f0v[np.isfinite(f0v) & (f0v > 0)]
    f0_spread = float(np.std(12 * np.log2(f0v / np.median(f0v)))) if len(f0v) > 5 else 0.0
    from . import k_pitch as kp
    voices = len(kp.poly_pitch(y[: sr * 4], sr, max_voices=4)) if vf > 0.2 else 0
    ev = dict(voiced_fraction=round(vf, 3), tempo_strength=round(strength, 3), median_flatness=round(flat, 4),
              harmonic_share=round(hshare, 3), silence_fraction=round(silence, 3), f0_spread_semitones=round(f0_spread, 2),
              simultaneous_voices=voices)
    vib = _vibrato_like(tr)
    ev["vibrato_like"] = vib
    if vf < 0.25 and hshare < 0.5 and strength >= 0.3:
        typ = "percussion"
    elif vf < 0.15 and (flat > 0.05 or hshare < 0.6):
        typ = "environmental"
    elif 0.2 <= vf <= 0.95 and silence >= 0.1 and hshare < 0.9 and f0_spread > 0.8:
        typ = "speech"
    elif vf >= 0.5 and vib and f0_spread < 2.0:
        typ = "vocal"
    elif vf >= 0.5 and voices <= 1:
        typ = "monophonic_pitched"
    else:
        typ = "music"
    pitched = vf >= 0.2 or voices >= 2
    rhythmic = t.get("bpm") is not None and strength >= 0.3 and typ in ("music", "percussion")
    return {"audio_type": typ, "evidence": ev, "pitched": bool(pitched), "rhythmic": bool(rhythmic),
            "voiced_fraction": vf, "note": "rule-based estimate; validated only on the synthetic corpus"}


def _vibrato_like(tr):
    v = R._vibrato(tr)
    return bool(v.get("rate_hz") and 4.0 <= v["rate_hz"] <= 8.0 and (v.get("extent_cents") or 0) > 10)


def context(cache, info, stems=1):
    c = classify(cache, stems)
    return dict(sr=cache.sr, channels=cache.x.shape[1], duration_s=len(cache.x) / cache.sr, stems=stems,
                lossy=bool(info.get("lossy")), native=R.native.available(),
                channel_mask=info.get("channel_mask"), **c)


def evaluate_u(tech, cache, ctx):
    """Run one U213 analysis technology (or record why not) with ten-question evidence."""
    rec = {"technology_id": tech.id, "kind": tech.d["kind"], "domain": tech.d["domain"]}
    ev = {q: None for q in QUESTIONS}
    lo, hi = tech.sr_range
    ev["external_dependencies_available"] = "none required" if not tech.d["external_requirements"] else tech.d["external_requirements"]
    ev["overlaps_with"] = tech.d["dependencies"]
    ev["conflicts_or_irreversible"] = tech.d["destructive_effects"]
    ev["safe_analysis_mode"] = "yes (read-only)" if tech.d["kind"] == "analysis" else "yes (runs on a copy as a candidate)"
    ev["identity_justified"] = tech.d["safe_identity_behavior"]
    ev["property_measured"] = tech.d["purpose"]
    ev["success_criterion"] = "validator: finite outputs plus tech-specific check; unit tests " + ", ".join(tech.d["unit_tests"])
    ev["expected_error"] = "see unit tests (measured tolerances) and report section on accuracy"
    if not (lo <= ctx["sr"] <= hi):
        rec.update(status="UNSUPPORTED", reason="sample rate %d outside %d..%d" % (ctx["sr"], lo, hi))
        ev["defined_for_input"] = False
        rec["evidence"] = ev
        return rec
    ok, why = tech.applies(ctx)
    ev["defined_for_input"] = ok
    ev["required_signals_present"] = why
    if not ok:
        rec.update(status="NOT_APPLICABLE", reason=why, called=False)
        rec["evidence"] = ev
        return rec
    if tech.d["kind"] == "transform":
        rec.update(status="PENDING_CANDIDATE", reason="transform is decided by the candidate stage", called=False)
        rec["evidence"] = ev
        return rec
    t0 = time.perf_counter()
    try:
        out = tech.run(cache)
        good, crit = tech.validate(out)
        rec.update(status="EXECUTED" if good else "FAILED", called=True, seconds=round(time.perf_counter() - t0, 4),
                   result=out, validation=crit, validation_passed=bool(good))
        if not good:
            rec["reason"] = "validation failed: " + crit
    except Exception as e:  # recorded, never hidden
        rec.update(status="FAILED", called=True, reason="%s: %s" % (type(e).__name__, e),
                   traceback=traceback.format_exc()[-1200:])
    rec["evidence"] = ev
    return rec


def legacy_status(row, facts):
    """Status of one legacy function for this run, from measured facts only."""
    f = row["original_source_file"]
    pr = facts.get("probe", {}).get(f)
    mod = f.rsplit("/", 1)[-1][:-3]
    if pr and pr["status"] == "BLOCKED":
        return "BLOCKED", "module import needs missing package '%s'" % pr.get("missing")
    if pr and pr["status"] not in ("IMPORT_OK",):
        return "FAILED", "module import failed: %s" % pr.get("status")
    if pr is None:
        if "/test_" in f or f.split("/")[-1].startswith("test_"):
            return "UNVERIFIED", "test helper; covered by the legacy test runner, not invoked as a technology"
        return "UNVERIFIED", "module not probed (non-Python source or outside the probe set)"
    outs = facts.get("tests", {}).get("test_" + mod, [])
    if outs and all(o == "PASS" for o in outs):
        return "UNVERIFIED", "module imports; its legacy test module passed %d/%d, but the function has no generic " \
                             "invocation contract and is not connected to the universal graph" % (len(outs), len(outs))
    return "UNVERIFIED", "module imports, but the function has no generic invocation contract in the universal graph"

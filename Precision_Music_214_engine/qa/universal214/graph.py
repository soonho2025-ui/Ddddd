"""Universal Processing Graph Compiler (spec 4.3).

Builds, for one input, the ten lists of spec 4.3 from the registry, the per-input applicability records,
the cache access log and real order-difference measurements of non-commutative transform pairs."""
import numpy as np

from . import registry as R, k_loud as kl, k_spectral as ks

# pairs whose order is expected to matter; the difference is MEASURED, not assumed
NONCOMMUTATIVE = [("U213.XFORM.DENOISE", "U213.XFORM.PITCH_SHIFT"), ("U213.XFORM.PITCH_SHIFT", "U213.XFORM.TIME_STRETCH"),
                  ("U213.XFORM.PEQ", "U213.XFORM.LIMITER"), ("U213.XFORM.COMPRESSOR", "U213.XFORM.LIMITER"),
                  ("U213.XFORM.ALIGN", "U213.XFORM.WIDTH"), ("U213.XFORM.GAIN", "U213.XFORM.LIMITER"),
                  ("U213.XFORM.DENOISE", "U213.XFORM.COMPRESSOR"), ("U213.XFORM.RESONANCE", "U213.XFORM.LIMITER")]

# transform conflicts with the reason; conflicting techs are evaluated in separate candidates
CONFLICTS = {
    ("U213.XFORM.TIME_STRETCH", "PROTECTED_REGIONS"): "length change moves protected samples; exact equality impossible",
    ("U213.XFORM.PITCH_SHIFT", "PROTECTED_REGIONS"): "phase-vocoder smearing crosses region borders",
    ("U213.XFORM.LIMITER", "U213.XFORM.GAIN_AFTER"): "gain after a limiter can re-violate the ceiling",
    ("U213.XFORM.DITHER", "FLOAT_OUTPUT"): "dither only applies to integer word length reduction",
}

EXTERNAL = {"decode_non_wav_aiff": "ffmpeg executable", "native_kernel": "C compiler + native213/build/libpmkernel.so",
            "android_runtime": "Android SDK/NDK + device", "server_bridge": "user-approved server",
            "legacy_scipy_modules": "scipy (not installed)", "legacy_qt_desktop": "PyQt5 (not installed)"}


def topo_levels(nodes, deps):
    nodes = list(nodes)
    indeg = {n: 0 for n in nodes}
    for n in nodes:
        for d in deps.get(n, []):
            if d in indeg:
                indeg[n] += 1
    levels = []
    done = set()
    while len(done) < len(nodes):
        lvl = [n for n in nodes if n not in done and all(d in done or d not in indeg for d in deps.get(n, []))]
        if not lvl:
            raise ValueError("dependency cycle among %s" % sorted(set(nodes) - done))
        levels.append(sorted(lvl)); done |= set(lvl)
    return levels


def measure_order(x, sr, a, pa, b, pb):
    """Run a then b and b then a on the same input copy; report measured differences."""
    A, B = R.BY_ID[a].run, R.BY_ID[b].run
    y1, _ = B(A(x, sr, **pa)[0], sr, **pb)
    y2, _ = A(B(x, sr, **pb)[0], sr, **pa)
    n = min(len(y1), len(y2))
    d = np.asarray(y1[:n], float) - np.asarray(y2[:n], float)
    ref = np.sqrt(np.mean(np.asarray(y1[:n], float) ** 2)) + 1e-30
    out = {"pair": [a, b], "status": "MEASURED", "params": [pa, pb], "length_ab": len(y1), "length_ba": len(y2),
           "rms_difference_db_rel": float(20 * np.log10(np.sqrt(np.mean(d * d)) / ref + 1e-30)),
           "true_peak_ab_dbtp": float(kl.db(kl.true_peak(y1, sr)[0])), "true_peak_ba_dbtp": float(kl.db(kl.true_peak(y2, sr)[0]))}
    if len(y1) >= 0.5 * sr:
        out["lufs_ab"] = kl.integrated_lufs(y1, sr)[0]; out["lufs_ba"] = kl.integrated_lufs(y2, sr)[0]
    out["order_matters"] = out["rms_difference_db_rel"] > -100.0 or len(y1) != len(y2)
    return out


OUTPUT_KEYS = ("1_applicable", "2_prerequisites", "3_shared_computation_reuse", "4_independent", "5_parallel_levels",
               "6_order_sensitive", "7_conflicts", "8_analysis_only", "9_identity", "10_external_environment")


def compile_graph(records, cache, decisions, order_measurements, legacy_counts=None, tech_cache_keys=None):
    by = {r["technology_id"]: r for r in records}
    applicable = sorted(k for k, r in by.items() if r["status"] not in ("NOT_APPLICABLE", "UNSUPPORTED", "BLOCKED"))
    deps = {t.id: t.d["dependencies"] for t in R.T}
    pre = {}
    for t in applicable:
        stack, seen = list(deps.get(t, [])), []
        while stack:
            d = stack.pop()
            if d not in seen:
                seen.append(d); stack += deps.get(d, [])
        pre[t] = seen
    dependents = {t: [u for u in applicable if t in deps.get(u, [])] for t in applicable}
    independent = sorted(t for t in applicable if not deps.get(t) and not dependents[t])
    levels = topo_levels(applicable, deps)
    reuse = {}
    for tid, keys in (tech_cache_keys or {}).items():
        for k, how in keys:
            reuse.setdefault(k, []).append((tid, how))
    shared = {k: v for k, v in reuse.items() if len(v) > 1}
    return {
        "1_applicable": applicable,
        "2_prerequisites": pre,
        "3_shared_computation_reuse": shared,
        "4_independent": independent,
        "5_parallel_levels": levels,
        "6_order_sensitive": order_measurements,
        "7_conflicts": [dict(pair=list(k), reason=v) for k, v in CONFLICTS.items()],
        "8_analysis_only": sorted(k for k, r in by.items() if R.BY_ID[k].d["kind"] == "analysis" and r["status"] == "EXECUTED"),
        "9_identity": sorted(k for k, d in decisions.items() if d.get("identity")),
        "10_external_environment": EXTERNAL,
        "cache": {"hits": cache.hits, "misses": cache.misses, "entries": len(cache.store)},
        "legacy": legacy_counts or {},
    }

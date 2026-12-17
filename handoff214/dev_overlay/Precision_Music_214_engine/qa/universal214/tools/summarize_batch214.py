"""Summarize the 214 batch: per-input legacy status counts, union over inputs, explanation check.
Usage: summarize_batch214.py BATCH_DIR OUT_PREFIX
"Explained" = a record has one of the nine statuses and a non-empty reason (or, for EXECUTED/ANALYSIS_ONLY, a
how/via). Union rank: a technology counts by its best status over all inputs."""
import collections
import glob
import gzip
import json
import os
import re
import sys

root, out = sys.argv[1], sys.argv[2]
NINE = {"EXECUTED", "ANALYSIS_ONLY", "IDENTITY_APPLIED", "NOT_APPLICABLE", "CONFLICT_RESOLVED", "BLOCKED", "UNSUPPORTED",
        "FAILED", "UNVERIFIED"}
RAN = {"EXECUTED", "ANALYSIS_ONLY"}
rank = {"EXECUTED": 0, "ANALYSIS_ONLY": 1, "IDENTITY_APPLIED": 2, "CONFLICT_RESOLVED": 3, "FAILED": 4, "UNVERIFIED": 5,
        "BLOCKED": 6, "NOT_APPLICABLE": 7, "UNSUPPORTED": 8}
# REAPER Lua rows do not depend on the input: the final machine-level result (evidence/lua214/status.json) is applied
# to every input the same way legacy_bridge does (EXECUTED -> an input-independent EXECUTED, how "reaper_lua_constant",
# input_level "none", with the input's own answer NOT_APPLICABLE kept as direct_attempt; otherwise that status), so
# inputs run before the last REAPER session was recorded use the same final evidence.
EV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "evidence")
LUA = {x["technology_id"]: x for x in json.load(open(os.path.join(EV, "lua214", "status.json")))["records"]}


def lua_final(r):
    x = LUA.get(r["technology_id"])
    if not x or not r.get("file", "").endswith(".lua"):
        return r
    if x["status"] == "EXECUTED":
        return dict(r, status="EXECUTED", how="reaper_lua_constant", input_level="none", via="REAPER (evidence/lua214)",
                    direct_attempt={"status": "NOT_APPLICABLE", "how": "machine_evidence",
                                    "reason": "REAPER session script function: it works on the package's fixed synthetic "
                                              "REAPER session (project/configuration files), never on the input audio"},
                    reason="input-independent execution: entered inside REAPER on this machine and the session passed "
                           "the package's own check (%s; evidence/lua214); it works on the package's fixed synthetic "
                           "REAPER session, no input-derived value reached it" % x["reason"],
                    lua_final_applied=True)
    else:
        st, why = x["status"], "machine-level result of this REAPER script function (not input-dependent): " + x["reason"]
    return dict(r, status=st, reason=why, how="machine_evidence", lua_final_applied=True)


TIER_ORDER = ["input_strong", "input_transitive", "input_native", "input_weak", "input_independent"]


def tier(r):
    """For a record that ran (EXECUTED / ANALYSIS_ONLY): what kind of input its run depended on. Counted separately:
    input_strong      the input's samples / audio file / audio bytes reached the call (replay or binding)
    input_transitive  entered inside a package call that processed the input, or inside one of the package's own
                      documented command lines that processed the input's copy (how "documented_cli")
    input_native      gcov / V8 counted this native or JS function while legacy functions processed the input
    input_weak        only the input's properties (sample rate, channel count, length) reached the call
    input_independent ran with constants only (no input-derived value): inside this input's run with the test's recorded
                      constants, or once on this machine in the package's own documented command lines (evidence/cli214,
                      how "documented_cli_constant"), with the package's native plug-ins, hosts and LV2 pair under
                      host214 / probe214 / shim214 (evidence/vst214, how "native_*214_constant", "native_lv2_pair_constant")
                      or in the package's own unit tests (evidence/tests214, how "package_test_constant"), or inside
                      REAPER in the package's synthetic session (evidence/lua214, how "reaper_lua_constant")
    A declared adaptation (channel mapping, resampling, sample format, fixture names/pins) is counted on its own as
    well ("adapted"): it overlaps the tiers above."""
    lvl = r.get("input_level")
    how = r.get("how") or ""
    if lvl == "none" or how in ("constant_replay", "constant_call", "transitive_none", "native_v8_constant_page"):
        return "input_independent"
    if lvl == "weak":
        return "input_weak"
    if how.startswith("native"):
        return "input_native"
    if how in ("transitive", "documented_cli"):
        return "input_transitive"
    return "input_strong"


def segment_integrity(d):
    """A long input runs the legacy layer once per chosen segment: the input-copy integrity of each segment, from the
    legacy_summary.json written next to the segment's run (None when there is none)."""
    out_ = {}
    for sp in sorted(glob.glob(os.path.join(d, "**", "legacy_summary.json"), recursive=True)):
        try:
            ii = json.load(open(sp)).get("input_integrity") or {}
        except ValueError:
            continue
        out_.update({os.path.relpath(sp, d) + ":" + k: v for k, v in ii.items()})
    return out_ or None


best, per, unexplained = {}, [], collections.Counter()
best_tier = {}
for led in sorted(glob.glob(os.path.join(root, "*", "run_*", "ledger.json"))):
    L = json.load(open(led))
    d = os.path.dirname(led)
    name = os.path.basename(os.path.dirname(d))
    lg = L.get("legacy") or {}
    rfs = [p for p in glob.glob(os.path.join(d, "**", "legacy_records.jsonl*"), recursive=True)]
    n = 0
    sc = collections.Counter()
    tc = collections.Counter()
    adapted = 0
    jsc = collections.Counter()
    for rf in rfs:
        op = gzip.open if rf.endswith(".gz") else open
        with op(rf, "rt") as f:
            for line in f:
                r = lua_final(json.loads(line))
                t, s = r["technology_id"], r["status"]
                n += 1
                sc[s] += 1
                if s not in NINE or not ((r.get("reason") or "").strip() or (s in RAN and (r.get("how") or r.get("via")))):
                    unexplained[name] += 1
                if t not in best or rank.get(s, 9) < rank.get(best[t]["status"], 9):
                    best[t] = dict(r, input=name)
                if s in RAN:
                    tr = tier(r)
                    tc[tr] += 1
                    adapted += bool(r.get("adaptation"))
                    if (r.get("file") or "").endswith((".js", ".cjs")):
                        jsc[r.get("how") or "?"] += 1
                    if t not in best_tier or TIER_ORDER.index(tr) < TIER_ORDER.index(best_tier[t]):
                        best_tier[t] = tr
    # the package's own HTML pages that legacy functions built in this run, driven in Chromium (tools/ui214/drive_pages.py
    # writes legacy/natcov/pages_run.json; a browser that could not start is written there as launch_error)
    pages = {"runs": 0, "driven": 0, "ok": 0, "launch_errors": []}
    for pr in sorted(glob.glob(os.path.join(d, "legacy", "**", "pages_run.json"), recursive=True)):
        try:
            pj = json.load(open(pr))
        except ValueError:
            continue
        pages["runs"] += 1
        for e in pj:
            if "launch_error" in e:
                pages["launch_errors"].append(str(e["launch_error"])[:200])
            else:
                pages["driven"] += 1
                pages["ok"] += "error" not in e
    per.append({"input": name, "audio_type": (L.get("context") or {}).get("audio_type"), "long": bool(L.get("long")),
                "records": n, "status_counts": dict(sc), "really_ran": sc["EXECUTED"] + sc["ANALYSIS_ONLY"],
                "ran_by_tier": {k: tc[k] for k in TIER_ORDER}, "ran_input_derived": sum(tc[k] for k in TIER_ORDER[:4]),
                "ran_on_input_samples": tc["input_strong"] + tc["input_transitive"] + tc["input_native"],
                "ran_with_declared_adaptation": adapted,
                "input_integrity": lg.get("input_integrity") or (segment_integrity(d) if L.get("long") else None),
                "seconds": lg.get("seconds"), "record_files": len(rfs), "pages": pages, "js_ran_by_how": dict(jsc)})


def key(reason):
    reason = re.sub(r"'[^']*'", "'X'", reason or "")
    return re.sub(r"\d+", "N", reason)[:110]


c = collections.Counter(r["status"] for r in best.values())
ut = collections.Counter(best_tier.values())
res = {"inputs": len(per), "technologies": len(best), "union_really_ran": sum(c[s] for s in RAN),
       "union_best_status_counts": dict(c),
       "union_ran_by_best_tier": {k: ut[k] for k in TIER_ORDER},
       "union_ran_input_derived": sum(ut[k] for k in TIER_ORDER[:4]),
       "union_ran_on_input_samples": ut["input_strong"] + ut["input_transitive"] + ut["input_native"],
       "unexplained_records": dict(unexplained),
       "unexplained_total": sum(unexplained.values()), "per_input": per}
for st in ("UNSUPPORTED", "FAILED", "BLOCKED", "UNVERIFIED", "NOT_APPLICABLE"):
    res["top_%s_reasons" % st.lower()] = collections.Counter(
        key(r.get("reason")) for r in best.values() if r["status"] == st).most_common(15)
json.dump(res, open(out + "_union.json", "w"), ensure_ascii=False, indent=1)
for p in per:
    print(p["input"], p["audio_type"], p["records"], p["really_ran"], p["ran_by_tier"], p["status_counts"], p["seconds"])
print(json.dumps({k: v for k, v in res.items() if k not in ("per_input",)}, ensure_ascii=False, indent=1)[:4000])

"""Remaining reasons for the technologies that do not meet metric 10 in the final batch (batch214d + Phase 4 evidence),
in three kinds: (1) not reachable by design (원래 불가능), (2) the original package's own failure (원본 자체 실패),
(3) a limit of this environment (이 환경 한계). Rules are applied to the reason texts the records carry, in the order
below; the rule that matched is kept per technology. usage: classify_m10_missing.py BATCH OUT_JSON LOST27_JSON"""
import collections, glob, json, re, sys
batch, out, lost27 = sys.argv[1:4]
RAN = {"EXECUTED", "ANALYSIS_ONLY"}; BAD = {"FAILED", "UNSUPPORTED", "BLOCKED", "UNVERIFIED"}
PRI = {"FAILED": 0, "BLOCKED": 1, "UNSUPPORTED": 2, "UNVERIFIED": 3, "NOT_APPLICABLE": 4}
store = {x["tech"]: x["cause"] for x in json.load(open(lost27))}
T = collections.defaultdict(dict)
for p in glob.glob(batch + "/*/run_*/legacy_records.jsonl"):
    inp = p.split("/")[-3]
    for l in open(p):
        r = json.loads(l); T[r["technology_id"]][inp] = r
RULES = [
    (3, "time", r"time budget|BudgetStop|_Timeout|timed out"),
    (3, "env_missing_program_module_memory", r"not available in the sandbox|missing package|out of memory|worker process died"),
    (1, "approval_pin", r"\bpin\b|approval|consent|REVIEWER|USER_HASH|reviewer hash|locked recording"),
    (1, "no_invocation_contract", r"no test call observed"),
    (1, "native_no_caller", r"source: no Python caller built or ran it"),
    (3, "trace_not_captured", r"contents were not captured|not JSON data|recorded as a hash only"),
    (2, "reaper_package_check", r"REAPER script function .*package's own check rejected"),
    (2, "package_guard_refusal", r"failed on this input \((ValueError|RuntimeError|AssertionError)[^)]*(unsupported|required|kHz|format|mono|stereo|channel|sample rate|length|empty|range|clip|peak)"),
    (2, "package_producer_error", r"producer .* failed on this input"),
    (2, "package_raised", r"raised [A-Za-z_]+|rejected by the function|returned an error|function rejected them"),
    (3, "native_not_counted", r"own code was not counted|was not counted"),
    (2, "constant_call_raised", r"constant call in this run raised"),
    (1, "no_input_and_no_constant_run", r"takes no audio-derived input"),
]
res = {}
cnt = collections.Counter(); sub = collections.Counter()
for t, v in T.items():
    sts = [r["status"] for r in v.values()]
    if any(s in RAN for s in sts) and not any(s in BAD for s in sts):
        continue
    recs = sorted(v.values(), key=lambda r: PRI.get(r["status"], 9))
    rep = recs[0]
    if t in store and "시간" not in store[t]:
        k, rule = 3, "store_trace_difference"
    else:
        k = rule = None
        for r in recs:
            why = r.get("reason") or ""
            for kk, rr, pat in RULES:
                if re.search(pat, why):
                    k, rule, rep = kk, rr, r
                    break
            if k:
                break
        if not k:
            k, rule = 2, "other_package_status"
    bad_inputs = sorted(i for i, r in v.items() if r["status"] in BAD)
    res[t] = {"kind": k, "rule": rule, "file": rep.get("file"), "function": rep.get("function"), "status": rep["status"],
              "reason": (rep.get("reason") or "")[:300], "bad_inputs": len(bad_inputs),
              "ran_on_some_input": any(s in RAN for s in sts)}
    cnt[k] += 1; sub[(k, rule)] += 1
summary = {"missing": len(res), "by_kind": {str(k): n for k, n in sorted(cnt.items())},
           "by_rule": {"%d:%s" % kr: n for kr, n in sorted(sub.items(), key=lambda x: (x[0][0], -x[1]))}}
json.dump({"summary": summary, "rules": [{"kind": k, "rule": r, "pattern": p} for k, r, p in RULES], "technologies": res},
          open(out, "w"), ensure_ascii=False, indent=1)
print(json.dumps(summary, indent=1, ensure_ascii=False))

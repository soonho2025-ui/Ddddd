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
best, per, unexplained = {}, [], collections.Counter()
for led in sorted(glob.glob(os.path.join(root, "*", "run_*", "ledger.json"))):
    L = json.load(open(led))
    d = os.path.dirname(led)
    name = os.path.basename(os.path.dirname(d))
    lg = L.get("legacy") or {}
    rfs = [p for p in glob.glob(os.path.join(d, "**", "legacy_records.jsonl*"), recursive=True)]
    n = 0
    sc = collections.Counter()
    for rf in rfs:
        op = gzip.open if rf.endswith(".gz") else open
        with op(rf, "rt") as f:
            for line in f:
                r = json.loads(line)
                t, s = r["technology_id"], r["status"]
                n += 1
                sc[s] += 1
                if s not in NINE or not ((r.get("reason") or "").strip() or (s in RAN and (r.get("how") or r.get("via")))):
                    unexplained[name] += 1
                if t not in best or rank.get(s, 9) < rank.get(best[t]["status"], 9):
                    best[t] = dict(r, input=name)
    per.append({"input": name, "audio_type": (L.get("context") or {}).get("audio_type"), "long": bool(L.get("long")),
                "records": n, "status_counts": dict(sc), "really_ran": sc["EXECUTED"] + sc["ANALYSIS_ONLY"],
                "seconds": lg.get("seconds"), "record_files": len(rfs)})


def key(reason):
    reason = re.sub(r"'[^']*'", "'X'", reason or "")
    return re.sub(r"\d+", "N", reason)[:110]


c = collections.Counter(r["status"] for r in best.values())
res = {"inputs": len(per), "technologies": len(best), "union_really_ran": sum(c[s] for s in RAN),
       "union_best_status_counts": dict(c), "unexplained_records": dict(unexplained),
       "unexplained_total": sum(unexplained.values()), "per_input": per}
for st in ("UNSUPPORTED", "FAILED", "BLOCKED", "UNVERIFIED", "NOT_APPLICABLE"):
    res["top_%s_reasons" % st.lower()] = collections.Counter(
        key(r.get("reason")) for r in best.values() if r["status"] == st).most_common(15)
json.dump(res, open(out + "_union.json", "w"), ensure_ascii=False, indent=1)
for p in per:
    print(p["input"], p["audio_type"], p["records"], p["really_ran"], p["status_counts"], p["seconds"])
print(json.dumps({k: v for k, v in res.items() if k not in ("per_input",)}, ensure_ascii=False, indent=1)[:4000])

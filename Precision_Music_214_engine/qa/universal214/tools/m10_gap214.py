"""List the technologies that ran on at least one input but miss metric 10 (some input FAILED/UNSUPPORTED/BLOCKED/
UNVERIFIED, or a missing input), from a batch's per-input legacy records, with technology, input, status and reason.
usage: m10_gap.py TOOLS_DIR BATCH_ROOT OUT_PREFIX   (BATCH_ROOT/<input>/**/legacy_records.jsonl[.gz])"""
import collections, glob, gzip, json, os, re, sys
tools, root, out = sys.argv[1:4]
p = os.path.join(tools, "summarize_batch214.py")
src = open(p).read().split("best, per, unexplained")[0]
ns = {"__file__": p}
exec(compile(src.replace("root, out = sys.argv[1], sys.argv[2]", ""), p, "exec"), ns)
lua_final, RAN = ns["lua_final"], ns["RAN"]
BAD = ("FAILED", "UNSUPPORTED", "BLOCKED", "UNVERIFIED")
by_tech, recs = collections.defaultdict(dict), collections.defaultdict(lambda: collections.defaultdict(list))
meta = {}
inputs = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
for name in inputs:
    for rf in glob.glob(os.path.join(root, name, "**", "legacy_records.jsonl*"), recursive=True):
        op = gzip.open if rf.endswith(".gz") else open
        with op(rf, "rt") as f:
            for line in f:
                r = lua_final(json.loads(line))
                t, s = r["technology_id"], r["status"]
                meta.setdefault(t, (r.get("file"), r.get("function")))
                recs[t][name].append({k: r.get(k) for k in ("status", "reason", "error", "at", "how", "segment")
                                      if r.get(k) is not None})
                prev = by_tech[t].get(name)
                if prev is None or (prev in RAN) < (s in RAN):
                    by_tech[t][name] = s
NIN = len(inputs)
full, gap = 0, []
for t, m in sorted(by_tech.items()):
    sts = list(m.values())
    if not any(s in RAN for s in sts):
        continue
    if len(m) == NIN and not any(s in BAD for s in sts):
        full += 1
        continue
    bad = {i: s for i, s in m.items() if s in BAD}
    missing = [i for i in inputs if i not in m]
    rows = []
    for i in sorted(bad):
        best = [x for x in recs[t][i] if x["status"] == bad[i]][:1] or recs[t][i][:1]
        rows.append({"input": i, "status": bad[i], "reason": (best[0].get("reason") or "")[:600],
                     "error": best[0].get("error"), "at": best[0].get("at")})
    gap.append({"technology_id": t, "file": meta[t][0], "function": meta[t][1], "bad_inputs": sorted(bad),
                "missing_inputs": missing, "statuses": dict(collections.Counter(bad.values())), "rows": rows})


def cause(g):
    bi = g["bad_inputs"]
    txt = " ".join((r["reason"] or "") + " " + (r["error"] or "") for r in g["rows"])
    if bi == ["stems"]:
        return "a_stems_only"
    if bi == ["long_20min"]:
        return "b_long_20min_only"
    if re.search(r"(defined in|local|<locals>|nested|closure|lambda)", txt) and "UNSUPPORTED" in g["statuses"]:
        return "d_nested_or_callback"
    if "ValueError" in txt or "guard" in txt or "require" in txt:
        return "c_guard_or_valueerror"
    return "other"


for g in gap:
    g["cause"] = cause(g)
summary = {"inputs": inputs, "ran_any": full + len(gap), "metric10_full": full, "gap": len(gap),
           "by_cause": dict(collections.Counter(g["cause"] for g in gap)),
           "by_status_records": dict(collections.Counter(s for g in gap for s in g["statuses"])),
           "by_bad_input_count": dict(collections.Counter(len(g["bad_inputs"]) for g in gap))}
json.dump({"summary": summary, "technologies": gap}, open(out + ".json", "w"), ensure_ascii=False, indent=1)
with open(out + ".tsv", "w") as f:
    f.write("technology_id\tfile\tfunction\tcause\tinput\tstatus\terror\treason\n")
    for g in gap:
        for r in g["rows"]:
            f.write("\t".join(str(x or "").replace("\t", " ").replace("\n", " ") for x in
                              (g["technology_id"], g["file"], g["function"], g["cause"], r["input"], r["status"],
                               r["error"], r["reason"])) + "\n")
print(json.dumps(summary, indent=1))

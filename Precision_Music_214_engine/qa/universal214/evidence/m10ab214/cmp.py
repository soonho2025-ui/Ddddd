import json, sys, collections
RAN = {"EXECUTED", "ANALYSIS_ONLY", "IDENTITY_APPLIED", "CONFLICT_RESOLVED"}
RANK = {s: i for i, s in enumerate(["EXECUTED", "ANALYSIS_ONLY", "IDENTITY_APPLIED", "CONFLICT_RESOLVED", "NOT_APPLICABLE", "UNVERIFIED", "UNSUPPORTED", "BLOCKED", "FAILED"])}
def load(p):
    return {r["technology_id"]: r for r in map(json.loads, open(p))}
a, b = load(sys.argv[1]), load(sys.argv[2])
c = collections.Counter(); worse = []; better = []
for t in [k for k in a if k in b]:
    sa, sb = a[t]["status"], b.get(t, {}).get("status")
    c[(sa, sb)] += 1
    if sa in RAN and sb not in RAN: worse.append(t)
    elif sa not in RAN and sb in RAN: better.append(t)
    elif sa != sb and sa not in RAN and sb not in RAN and sa == "NOT_APPLICABLE": worse.append(t)
print("changed:", {"%s->%s" % k: v for k, v in c.items() if k[0] != k[1]})
print("newly ran:", len(better), "lost:", len(worse), worse[:10])
for t in better[:40]:
    r = b[t]; print(" +", t, r.get("function") or r.get("qualname"), "|", "; ".join(r.get("adaptation") or [])[:160])
for t in worse[:20]:
    print(" -", t, a[t]["status"], "->", b[t]["status"], (b[t].get("reason") or "")[:200])

"""usage: trace_yield.py STORE STATIC_AUDIT PKG NOTRAN_JSON OUT_JSON
Functions with at least one traced call that returned normally in the package's own tests (store index + bundles),
mapped to registry technology ids; prints how many of the not-ran categories they cover."""
import gzip, json, os, sys, collections
store, static, pkg, notran, outp = sys.argv[1:6]
QA = "/home/user/work/r5/dev214b/Precision_Music_214_engine/qa"
sys.path.insert(0, QA)
from universal214 import registry as R
from universal214 import legacy_bridge as LB
rows, _ = R.load_legacy(static)
idx = json.load(open(os.path.join(store, "index.json")))["files"]
by_key = {}
pyidx = {}
for r in rows:
    f = r["original_source_file"]
    if not f.endswith(".py"):
        continue
    if f not in pyidx:
        pyidx[f] = LB.py_index(pkg, f)
    first, pq = pyidx[f].get((r["line"], r["original_function"]), (r["line"], r["original_function"]))
    by_key[(f, int(first), pq)] = r["technology_id"]
ran = {}
stat = collections.Counter()
for f, v in idx.items():
    b = json.load(gzip.open(os.path.join(store, "bundles", v["bundle"])))["records"]
    for key, uids in v["targets"].items():
        line, q = key.split("|", 1)
        tid = by_key.get((f, int(line), q))
        if not tid:
            stat["unmapped"] += 1
            continue
        recs = [b.get(u) for u in uids]
        ok = [x for x in recs if x and "ret" in x]
        tests = sorted({x.get("via_test") for x in recs if x and x.get("via_test")})
        if ok:
            ran[tid] = {"calls_kept": len(uids), "returned": len(ok), "via_tests": tests[:6],
                        "key": [f, int(line), q]}
            stat["returned"] += 1
        else:
            stat["no_return_kept"] += 1
nb = json.load(open(notran))
allnr = {r["tid"]: c for c, L in nb.items() for r in L}
cov = collections.Counter(allnr[t] for t in ran if t in allnr)
print("store functions mapped+returned", stat, "covered not-ran", sum(cov.values()), dict(cov))
json.dump({"functions": ran}, open(outp, "w"), indent=0, sort_keys=True)

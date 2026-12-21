"""Machine-level evidence from the traced run of the package's own unit tests (214 phase 4).

usage: tests_evidence.py STORE_DIR TRACE_OUT[,TRACE_OUT2] STATIC_AUDIT_DIR PKG EVIDENCE_DIR

run_traced.py ran every unittest module of the package (the package documents them as its own test commands, e.g.
`python -B -m unittest -v test_external192`) on this machine under tracer v5, and build_store5.py kept, for every
package function the tests called, up to six of those calls (STORE_DIR/index.json + bundles). A function counts here
when at least one kept call RETURNED normally (the record has a return value; calls that raised are not counted).
Every such execution is input-independent: the tests use the package's own fixtures, no input-derived value.

Writes EVIDENCE_DIR/functions.json {technology_id: {returned, calls_kept, via_tests, key}} and EVIDENCE_DIR/runs.json
(the trace runs used, the test outcomes per test file and in total, how the functions were mapped)."""
import collections
import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
QA = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))


def outcomes(trace_outs):
    """{test file: Counter(outcome)} and the module statuses of the trace runs (later runs override earlier ones for
    the same test file, the way a targeted re-trace replaces a module)."""
    per = {}
    for t in trace_outs:
        files = {}
        for name in sorted(os.listdir(t)):
            if not (name.startswith("outcomes") and name.endswith(".jsonl")):
                continue
            for line in open(os.path.join(t, name)):
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if "outcome" in o and o.get("file"):
                    files.setdefault(o["file"], collections.Counter())[o["outcome"]] += 1
        per.update(files)
    return per


def main():
    store, traces, static, pkg, evd = sys.argv[1], sys.argv[2].split(","), sys.argv[3], sys.argv[4], sys.argv[5]
    sys.path.insert(0, QA)
    from universal214 import registry as R
    from universal214 import legacy_bridge as LB
    rows, _ = R.load_legacy(static)
    by_key, pyidx = {}, {}
    for r in rows:
        f = r["original_source_file"]
        if not f.endswith(".py"):
            continue
        if f not in pyidx:
            pyidx[f] = LB.py_index(pkg, f)
        first, pq = pyidx[f].get((r["line"], r["original_function"]), (r["line"], r["original_function"]))
        by_key[(f, int(first), pq)] = r["technology_id"]
    idx = json.load(open(os.path.join(store, "index.json")))["files"]
    funcs, stat = {}, collections.Counter()
    for f, v in sorted(idx.items()):
        recs = json.load(gzip.open(os.path.join(store, "bundles", v["bundle"])))["records"]
        for key, uids in v["targets"].items():
            line, q = key.split("|", 1)
            tid = by_key.get((f, int(line), q))
            if not tid:
                stat["kept but not a registry function (module bodies, lambdas, ...)"] += 1
                continue
            kept = [recs.get(u) for u in uids]
            back = [x for x in kept if x and "ret" in x]
            if not back:
                stat["registry function, no kept call returned"] += 1
                continue
            stat["registry function with a returned call"] += 1
            funcs[tid] = {"returned": len(back), "calls_kept": len(uids),
                          "via_tests": sorted({x.get("via_test") for x in back if x.get("via_test")})[:8],
                          "key": [f, int(line), q]}
    per = outcomes(traces)
    total = collections.Counter()
    for c in per.values():
        total.update(c)
    os.makedirs(evd, exist_ok=True)
    with open(os.path.join(evd, "functions.json"), "w") as fh:
        json.dump({"functions": funcs}, fh, indent=0, sort_keys=True)
    with open(os.path.join(evd, "runs.json"), "w") as fh:
        json.dump({"store": os.path.basename(os.path.normpath(store)),
                   "trace_runs": [os.path.basename(os.path.normpath(t)) for t in traces],
                   "rule": "a registry function counts when at least one kept call of it in the package's own tests "
                           "returned normally",
                   "mapping": dict(stat), "test_files": len(per), "test_outcomes": dict(total),
                   "per_test_file": {k: dict(v) for k, v in sorted(per.items())}}, fh, indent=1, sort_keys=True)
    print("functions", len(funcs), dict(stat), "tests", dict(total))
    return 0


if __name__ == "__main__":
    sys.exit(main())

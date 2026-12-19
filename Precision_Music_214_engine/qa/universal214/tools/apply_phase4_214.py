"""Apply the input-independent Phase 4 evidence (evidence/cli214, evidence/vst214, evidence/tests214) to a finished
batch, with the legacy layer's own functions (legacy_bridge._apply_documented, _apply_vst, _apply_tests), exactly as a
legacy run applies them at its end when the evidence is present.

Why: batch214d ran before the final documented-command collection existed in this engine, so every input's legacy
summary says documented_commands / native_vst214 / package_tests {"evidence": false}. These three steps use nothing
from the input (they replace only NOT_APPLICABLE, UNSUPPORTED results that say nothing about the input, and native
UNVERIFIED results whose code was built but not counted; FAILED, BLOCKED and every result that says something about
the input are kept and only annotated), so applying them to the batch's records afterwards gives the records the same
legacy run would have written with the evidence present. Every replaced record keeps the input's own result in
direct_attempt and is marked applied_after_batch.

The input batch is not changed: ledgers, legacy records, summaries and logs are copied to OUT_BATCH and changed there.
long_20min: the three steps are applied to the aggregated per-function records (the segments' records are aggregated
by the batch; the steps are input-independent).

usage: apply_phase4_214.py IN_BATCH OUT_BATCH
"""
import glob
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from universal214 import legacy_bridge as LB  # noqa: E402

KEEP = ("ledger.json", "legacy_records.jsonl", "legacy_summary.json", "pages_run.json", "cli_run.json")


def main(src, dst):
    if os.path.exists(dst):
        raise SystemExit("output exists: %s" % dst)
    os.makedirs(dst)
    for f in glob.glob(os.path.join(src, "*.txt")) + glob.glob(os.path.join(src, "*.json")):
        shutil.copy2(f, dst)
    total = {}
    for led_p in sorted(glob.glob(os.path.join(src, "*", "run_*", "ledger.json"))):
        run = os.path.dirname(led_p)
        name = os.path.basename(os.path.dirname(run))
        orun = os.path.join(dst, os.path.relpath(run, src))
        for root, _ds, fs in os.walk(run):
            for f in fs:
                if f in KEEP:
                    o = os.path.join(orun, os.path.relpath(os.path.join(root, f), run))
                    os.makedirs(os.path.dirname(o), exist_ok=True)
                    shutil.copy2(os.path.join(root, f), o)
        rec_p = os.path.join(orun, "legacy_records.jsonl")
        recs = [json.loads(l) for l in open(rec_p) if l.strip()]
        done = {r["technology_id"]: r for r in recs}
        meta = {r["technology_id"]: (r.get("file"), r.get("function")) for r in recs}
        rows = [{"technology_id": r["technology_id"]} for r in recs]
        before = {t: r["status"] for t, r in done.items()}
        st = {"documented_commands": LB._apply_documented(done, rows), "native_vst214": LB._apply_vst(done, rows),
              "package_tests": LB._apply_tests(done, rows)}
        out = []
        changed = 0
        for r in rows:
            d = done[r["technology_id"]]
            f, fn = meta[r["technology_id"]]
            d.setdefault("file", f)
            d.setdefault("function", fn)
            if before[r["technology_id"]] != d["status"]:
                d["applied_after_batch"] = "tools/apply_phase4_214.py (same legacy_bridge functions as in a legacy run)"
                changed += 1
            out.append(d)
        with open(rec_p, "w") as fh:
            for d in out:
                fh.write(json.dumps(d, sort_keys=False) + "\n")
        led = json.load(open(os.path.join(orun, "ledger.json")))
        lg = led.get("legacy") or {}
        summ = LB.summarize(out)
        for k in ("status_counts", "really_ran_on_this_input", "really_ran_ratio", "ran_by",
                  "every_technology_has_status_and_reason", "blocked_reasons"):
            lg["batch_" + k] = lg.get(k)
            lg[k] = summ[k]
        lg.update(st)
        lg["phase4_applied_after_batch"] = {"tool": "tools/apply_phase4_214.py", "records_changed": changed}
        led["legacy"] = lg
        json.dump(led, open(os.path.join(orun, "ledger.json"), "w"), indent=1)
        total[name] = {"changed": changed, "really_ran_before": lg["batch_really_ran_on_this_input"],
                       "really_ran_after": summ["really_ran_on_this_input"],
                       **{k: v.get("replaced") for k, v in st.items()}}
        print(name, total[name])
    json.dump(total, open(os.path.join(dst, "phase4_applied.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])

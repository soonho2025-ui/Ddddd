"""Developer harness: run the legacy layer only (no engine stages) for one input, optionally limited to some files.

Usage: legacy_dev_run.py INPUT.wav WORK_DIR STORE_DIR|- [--files substr,substr] [--workers N] [--timeout s]
Prints status counts and writes WORK_DIR/legacy_records.jsonl.  The original package is found as the sibling
Precision_Music_212.0.12 folder and copied into WORK_DIR (never modified).
"""
import collections
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
QA = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, QA)
from universal214 import legacy_bridge as LB, registry as R, io213  # noqa: E402

inp, work, store = sys.argv[1], sys.argv[2], sys.argv[3]
files = None
workers, tmo = 4, 20.0
a = sys.argv[4:]
while a:
    if a[0] == "--files":
        files = a[1].split(","); a = a[2:]
    elif a[0] == "--workers":
        workers = int(a[1]); a = a[2:]
    elif a[0] == "--timeout":
        tmo = float(a[1]); a = a[2:]
    else:
        raise SystemExit("unknown " + a[0])
audit = os.path.join(QA, "universal214", "evidence", "static_audit")
rows, _ = R.load_legacy(audit)
if files:
    rows = [r for r in rows if any(f in r["original_source_file"] for f in files)]
x, sr = io213.decode(inp)[:2]
contracts = LB.read_contracts(os.path.join(QA, "..", "..", "Precision_Music_213_engine", "qa", "universal213", "evidence",
                                           "legacy_contracts.json"))
v5 = LB.load_v5(store) if store != "-" else None
t0 = time.time()
recs, summ = LB.run(x, sr, inp, work, rows, contracts, workers=workers, call_timeout=tmo, v5=v5)
with open(os.path.join(work, "legacy_records.jsonl"), "w") as fh:
    for r in recs:
        fh.write(json.dumps(r, default=str) + "\n")
print(json.dumps({k: summ[k] for k in ("technologies", "status_counts", "really_ran_on_this_input", "ran_by")}))
print("seconds", round(time.time() - t0, 1))

"""Dev bridge run on a file subset; writes every record to WORK/../records.jsonl and compares with a production ledger.

usage: python3 -B sub_bridge_dev3.py WAV WORK PROD_RECORDS_JSONL WORKERS TIDS_FILE (one technology id per line)
"""
import sys, os, json, collections, time
sys.path.insert(0, "/home/user/work/r5/dev214b/Precision_Music_214_engine/qa")
from universal214 import registry as R, legacy_bridge as LB, engine as E
import soundfile as sf
wav, work, prod, workers = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
tids = set(open(sys.argv[5]).read().split())
rows, _ = R.load_legacy("/home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/evidence/static_audit")
rows = [r for r in rows if r["technology_id"] in tids]
x, sr = sf.read(wav, always_2d=True, dtype="float64")
contracts = LB.read_contracts(E.LEGACY_CONTRACTS if os.path.exists(E.LEGACY_CONTRACTS) else os.environ["PM214_LEGACY_CONTRACTS"])
v5 = LB.load_v5(os.environ["PM214_LEGACY_V5"])
t = time.time()
recs, summ = LB.run(x, sr, wav, work, rows, contracts, v5=v5, workers=workers)
out = os.path.join(os.path.dirname(os.path.abspath(work)), "records.jsonl")
with open(out, "w") as fh:
    for r in recs:
        fh.write(json.dumps(r, default=str) + "\n")
print("input_integrity", json.dumps(summ.get("input_integrity")))
c = collections.Counter(r["status"] for r in recs)
print("dev", len(rows), dict(c), round(time.time() - t, 1), "s")
P = {}
for line in open(prod):
    j = json.loads(line)
    P[j["technology_id"]] = j
pc = collections.Counter(P[r["technology_id"]]["status"] for r in recs if r["technology_id"] in P)
print("prod", dict(pc))
tiers = collections.Counter((r["status"], r.get("how"), r.get("input_level")) for r in recs
                            if r["status"] in ("EXECUTED", "ANALYSIS_ONLY"))
for k, v in tiers.most_common():
    print("  tier", v, k)
moves = collections.Counter((P.get(r["technology_id"], {}).get("status"), r["status"]) for r in recs)
for k, v in sorted(moves.items(), key=lambda kv: -kv[1]):
    print("  move", v, k)
na = collections.Counter((r.get("reason") or "")[:110] for r in recs if r["status"] == "NOT_APPLICABLE")
for k, v in na.most_common(12):
    print("  NA", v, k)
worse = [r for r in recs if P.get(r["technology_id"], {}).get("status") in ("EXECUTED", "ANALYSIS_ONLY")
         and r["status"] not in ("EXECUTED", "ANALYSIS_ONLY")]
for r in worse[:30]:
    print("  WORSE", r["status"], r["file"], r["function"], "|", (r.get("reason") or "")[:200])
import resource
print("children max RSS GB", round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1048576, 2))

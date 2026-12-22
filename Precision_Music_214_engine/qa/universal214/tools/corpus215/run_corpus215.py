"""215 real-audio run: every audio file of the public corpus (corpus215_manifest.json, user decision 6) through the
whole engine, all 6,322 legacy functions included, one file at a time, with no goal beyond analysis (the engine's
default). Results per file under OUT/<file stem>/ (same layout as tools/run_batch214.py); a file whose ledger is
already there is skipped, so the run can be resumed after an interruption.

usage: python3 -B run_corpus215.py CORPUS_DIR OUT AUDIT_DIR [FILE ...]"""
import glob
import json
import os
import re
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(HERE))))   # qa/
from universal214 import engine  # noqa: E402

AUDIO = {".wav", ".flac", ".mp3", ".ogg", ".opus", ".m4a", ".aac", ".aif", ".aiff", ".w64", ".caf", ".wv", ".mka"}
corpus, out, audit = sys.argv[1:4]
only = set(sys.argv[4:])
files = sorted(f for f in os.listdir(corpus) if os.path.splitext(f)[1].lower() in AUDIO and (not only or f in only))
os.makedirs(out, exist_ok=True)
summ_path = os.path.join(out, "corpus_summary.jsonl")
for f in files:
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", f)
    dst = os.path.join(out, name)
    if os.path.isdir(dst) and any(os.path.exists(os.path.join(dst, d, "ledger.json")) for d in os.listdir(dst)
                                  if os.path.isdir(os.path.join(dst, d))):
        continue
    t = time.time()
    rec = {"file": f}
    try:
        L = engine.run([os.path.join(corpus, f)], dst, goal={}, protect=[], audit_dir=audit)
        lg = L.get("legacy") or {}
        rec.update(seconds=round(time.time() - t, 1), status=L.get("status"), audio_type=(L.get("context") or {}).get("audio_type"),
                   legacy_status=lg.get("status_counts"), long=bool(L.get("long")))
    except Exception as e:      # noqa: BLE001
        rec.update(seconds=round(time.time() - t, 1), crash=repr(e)[:300], trace=traceback.format_exc()[-1500:])
    # (215) records that failed because the disk was full are an environment fault, not a result of the function:
    # their ids are listed so they are evaluated again (see the disk guard in legacy_bridge.run)
    full = set()
    for rp in glob.glob(os.path.join(dst, "run_*", "legacy_records.jsonl")):
        for line in open(rp, errors="replace"):
            if "No space left on device" in line or "Errno 28" in line:
                m = re.search(r'"technology_id": *"([^"]+)"', line)
                full.add(m.group(1) if m else "?")
    if full:
        rec["disk_full_ids"] = sorted(full)
    # large intermediate signal arrays are removed after each file (records and outputs kept), as batch215.sh does
    for root_, _, fs in os.walk(dst):
        for x in fs:
            fp = os.path.join(root_, x)
            if x.endswith(".npy") and os.path.getsize(fp) > 1 << 20:
                os.remove(fp)
    with open(summ_path, "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    print(json.dumps(rec), flush=True)

"""Finalize 214 (phase 4, batch214d; adapted from finalize2.py): batch evidence, first-batch defect evidence, originals check, metrics, report, package
integrity list. usage: finalize2.py PYTEST_SUMMARY_JSON TESTS_MD"""
import glob
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys

ENG = "/home/user/work/r5/Precision_Music_214_engine"
U = ENG + "/qa/universal214"
BATCH = "/home/user/work/r5/batch214d_p4"   # batch214d + Phase 4 evidence applied (tools/apply_phase4_214.py)
RAW = "/home/user/work/r5/batch214d"
SP = "/home/user/work/r5/final"
pytest_json, tests_md = sys.argv[1:3]


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def run(args):
    out = subprocess.run([sys.executable, "-B"] + args, capture_output=True, text=True, cwd=ENG)
    print(out.stdout[-2500:], out.stderr[-1500:])
    if out.returncode:
        raise SystemExit("step failed: %s" % args[0])


# 1. batch evidence (no sandboxes, no audio outputs): ledger + gzipped legacy records + page/CLI run notes + logs +
# union summary; the same for the 4 inputs of the stopped second batch (batch214b, kept unchanged, superseded)
SUPER = "/home/user/work/r5/batch214b"


def copy_batch(batch, ev, prefix):
    if os.path.isdir(ev):
        shutil.rmtree(ev)
    os.makedirs(ev)
    for led in sorted(glob.glob(batch + "/*/run_*/ledger.json")):
        d = os.path.dirname(led)
        name = os.path.basename(os.path.dirname(d))
        o = os.path.join(ev, name)
        os.makedirs(o, exist_ok=True)
        shutil.copyfile(led, os.path.join(o, "ledger.json"))
        for rf in glob.glob(os.path.join(d, "**", "legacy_records.jsonl"), recursive=True):
            rel = os.path.relpath(rf, d).replace(os.sep, "__")
            with open(rf, "rb") as fi, gzip.open(os.path.join(o, rel + ".gz"), "wb") as fo:
                shutil.copyfileobj(fi, fo)
        for pat in ("legacy_summary.json", "pages_run.json", "cli_run.json"):
            for sf_ in glob.glob(os.path.join(d, "**", pat), recursive=True):
                shutil.copyfile(sf_, os.path.join(o, os.path.relpath(sf_, d).replace(os.sep, "__")))
    for lg in sorted(glob.glob(batch + "/log_*.txt")) + [batch + "/chain_log.txt"]:
        if not os.path.exists(lg):
            continue
        with open(lg, "rb") as fi:
            lines = [x for x in fi.read().split(b"\n") if x.startswith(b"{") or x.startswith(b"EXIT=") or x.startswith(b"START")]
        open(os.path.join(ev, os.path.basename(lg)), "wb").write(b"\n".join(lines) + b"\n")
    run([U + "/tools/summarize_batch214.py", batch, ev + "/" + prefix])


ev = U + "/evidence/batch214"
evc = U + "/evidence/batch214c_superseded"
if not os.path.isdir(evc):
    shutil.copytree(ev, evc)          # the third batch (batch214c), exactly as it was reported, kept as superseded
copy_batch(BATCH, ev, "batch214")     # the fourth batch (batch214d), Phase 4 evidence applied: the final one
copy_batch(RAW, U + "/evidence/batch214d_before_phase4", "batch214d_before_phase4")   # the same batch as it ran
evs = U + "/evidence/batch214_superseded"   # second batch (batch214b): kept unchanged

# 2. first-batch defect evidence: already in evidence/ (unchanged)

# 3. originals: restored ZIP and the 1,560 extracted files
man = json.load(open("/home/user/work/restored_manifest.json"))
files = man.get("files") or man
items = files.items() if isinstance(files, dict) else [(x["path"], x["sha256"]) for x in files]
ok = bad = miss = 0
for rel, h in items:
    h = h if isinstance(h, str) else h.get("sha256")
    p = os.path.join("/home/user/work/extracted", rel)
    if not os.path.isfile(p):
        miss += 1
    elif sha(p) == h:
        ok += 1
    else:
        bad += 1
zsha = sha("/home/user/work/PM212_restored.zip")
zsize = os.path.getsize("/home/user/work/PM212_restored.zip")
integ = {"restored_zip": {"size": zsize, "sha256": zsha,
                          "matches_given": zsize == 43014787 and zsha == "abbfd67501e5b5b7df9021e838690964004a03c0b274971c4ec543173fef1849"},
         "extracted_files": {"ok": ok, "changed": bad, "missing": miss, "total": ok + bad + miss}}
json.dump({"originals": integ}, open(SP + "/originals.json", "w"), indent=1)

# 4. metrics (10.2), from the batch evidence copied above
run([U + "/tools/metrics214.py", BATCH, U + "/evidence", SP + "/originals.json", U + "/evidence/metrics214", pytest_json])

# 5. report: the integrity paragraph only (the report section for this run is written by report_section214d.py)
md = f"""- 복원 ZIP: {zsize:,}바이트, SHA-256 `{zsha}` → 주어진 값과 {'**일치**' if integ['restored_zip']['matches_given'] else '**불일치**'}.
- 압축 해제한 원본 1,560개 파일을 다시 대조했습니다: 일치 {ok:,}, 바뀜 {bad}, 없음 {miss}."""
open(SP + "/integrity.md", "w").write(md)

# 6. engine package integrity (every file of the 214 engine except caches)
pkg = {}
for root, ds, fs in os.walk(ENG):
    ds[:] = [d for d in ds if d not in ("__pycache__", ".pytest_cache")]
    for f in fs:
        p = os.path.join(root, f)
        rel = os.path.relpath(p, ENG)
        if rel == "package_integrity_214.json" or f.endswith(".pyc"):
            continue
        pkg[rel] = sha(p)
integ["engine_files"] = len(pkg)
json.dump({"schema": "pm214.package-integrity.1", "files": dict(sorted(pkg.items())), "originals": integ},
          open(ENG + "/package_integrity_214.json", "w"), indent=1)
print("engine files", len(pkg), integ)

#!/bin/sh
# Apply the Phase-4 DEV overlay onto a COPY of Precision_Music_214_engine (commit 107c45e).
# usage: sh apply_overlay.sh /path/to/copy/of/Precision_Music_214_engine
# Every modified file is overwritten only if the target still has the base SHA-256 recorded in
# dev_overlay_manifest.json; new files are added. Nothing outside the target folder is touched.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
T=${1:?target engine folder}
python3 -I - "$HERE" "$T" <<'PY'
import hashlib, json, os, shutil, sys
here, t = sys.argv[1:3]
man = json.load(open(os.path.join(here, "dev_overlay_manifest.json")))
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
bad = [r for r, v in man["files"].items() if v["kind"] == "modified" and sha(os.path.join(t, r)) != v["base_sha256"]]
if bad:
    sys.exit("target is not the 107c45e engine (base hash differs): %s" % bad[:5])
for r, v in man["files"].items():
    s = os.path.join(here, "dev_overlay", "Precision_Music_214_engine", r); d = os.path.join(t, r)
    os.makedirs(os.path.dirname(d), exist_ok=True); shutil.copy2(s, d)
    assert sha(d) == v["sha256"], r
print("applied", len(man["files"]), "files")
PY

"""Recompute package_integrity_214.json (step 6 of finalize3.py) after report/evidence edits."""
import hashlib, json, os
ENG = "/home/user/work/r5/Precision_Music_214_engine"
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()
integ = json.load(open("/home/user/work/r5/final/originals.json"))["originals"]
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
print("engine files", len(pkg))

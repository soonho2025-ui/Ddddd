"""Make the 215 copy of the legacy package: copy, apply patches215/*.patch, update the copy's own integrity entries.
Usage: make_pkg215.py ORIGINAL_PKG_DIR DEST_DIR   (DEST_DIR must not exist)"""
import glob, hashlib, json, os, shutil, subprocess, sys

src, dst = sys.argv[1], sys.argv[2]
here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
patches = sorted(glob.glob(os.path.join(here, "patches215", "*.patch")))
shutil.copytree(src, dst, symlinks=False)
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
changes = []
for p in patches:
    files = [l[6:].strip() for l in open(p) if l.startswith("+++ b/")]
    before = {f: sha(os.path.join(dst, f)) for f in files}
    subprocess.run(["patch", "-p1", "--forward", "--no-backup-if-mismatch", "-i", p], cwd=dst, check=True,
                   stdout=subprocess.DEVNULL)
    for f in files:
        changes.append({"patch": os.path.basename(p), "file": f, "sha256_original": before[f],
                        "sha256_215": sha(os.path.join(dst, f))})
ip = os.path.join(dst, "package-integrity.json")
if os.path.exists(ip):
    raw = open(ip, encoding="utf-8").read()
    for c in changes:
        raw = raw.replace('"%s": "%s"' % (c["file"], c["sha256_original"]), '"%s": "%s"' % (c["file"], c["sha256_215"]))
    open(ip, "w", encoding="utf-8").write(raw)
json.dump({"label": "215 copy: original package with declared defect fixes (patches215/PATCHES.md); not the original",
           "changes": changes}, open(os.path.join(dst, "PKG215_CHANGES.json"), "w"), indent=1)
print(json.dumps(changes, indent=1))

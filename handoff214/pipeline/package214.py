"""Build the final 214 ZIP: every entry of the restored original ZIP copied unchanged (same bytes, name, date,
attributes), plus the 214 engine (no caches) and a top-level README_214_KO.md; then re-open it and verify every entry.
usage: package214.py OUT_ZIP README_214_KO_MD"""
import hashlib
import json
import os
import sys
import zipfile

out_zip, readme = sys.argv[1:3]
SRC = "/home/user/work/PM212_restored.zip"
ENG = "/home/user/work/r5/Precision_Music_214_engine"
man = json.load(open("/home/user/work/restored_manifest.json"))
files = man.get("files") or man
orig = {k: (v if isinstance(v, str) else v.get("sha256")) for k, v in (files.items() if isinstance(files, dict) else
                                                                      ((x["path"], x["sha256"]) for x in files))}
pkg = json.load(open(ENG + "/package_integrity_214.json"))["files"]


def h(b):
    return hashlib.sha256(b).hexdigest()


os.makedirs(os.path.dirname(os.path.abspath(out_zip)), exist_ok=True)
tmp = out_zip + ".part"
with zipfile.ZipFile(SRC) as zs, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zo:
    names = set()
    for zi in zs.infolist():
        data = zs.read(zi)
        zo.writestr(zi, data, compress_type=zi.compress_type)     # same ZipInfo: name, date, attributes
        names.add(zi.filename)
    for rel in sorted(pkg):
        arc = "Precision_Music_214_engine/" + rel.replace(os.sep, "/")
        assert arc not in names, arc
        zo.write(os.path.join(ENG, rel), arc)
        names.add(arc)
    zo.write(readme, "README_214_KO.md")

# verify by reading the finished archive back
res = {"zip": os.path.basename(out_zip), "original_entries": 0, "original_ok": 0, "original_missing": [], "original_changed": [],
       "engine_entries": 0, "engine_ok": 0, "engine_changed": [], "other_entries": []}
with zipfile.ZipFile(tmp) as z:
    bad = z.testzip()
    res["crc_check"] = "OK" if bad is None else "BAD: " + bad
    present = {zi.filename: zi for zi in z.infolist()}
    for name, want in orig.items():
        if name not in present:
            res["original_missing"].append(name)
            continue
        res["original_entries"] += 1
        if h(z.read(name)) == want:
            res["original_ok"] += 1
        else:
            res["original_changed"].append(name)
    for rel, want in pkg.items():
        arc = "Precision_Music_214_engine/" + rel.replace(os.sep, "/")
        res["engine_entries"] += arc in present
        if arc in present and h(z.read(arc)) == want:
            res["engine_ok"] += 1
        else:
            res["engine_changed"].append(rel)
    known = set(orig) | {"Precision_Music_214_engine/" + r.replace(os.sep, "/") for r in pkg} | {"README_214_KO.md"}
    res["other_entries"] = sorted(n for n in present if n not in known and not n.endswith("/"))
    res["entries_total"] = len(present)
    with zipfile.ZipFile(SRC) as zs:
        same_meta = all((present[zi.filename].date_time, present[zi.filename].external_attr) == (zi.date_time, zi.external_attr)
                        for zi in zs.infolist())
    res["original_dates_and_attributes_kept"] = same_meta
os.replace(tmp, out_zip)
with open(out_zip, "rb") as f:
    res["zip_sha256"] = h(f.read())
res["zip_bytes"] = os.path.getsize(out_zip)
res["verdict"] = "PASS" if (res["crc_check"] == "OK" and res["original_ok"] == len(orig) and not res["original_missing"]
                            and res["engine_ok"] == len(pkg) and not res["other_entries"] and same_meta) else "FAIL"
json.dump(res, open(os.path.join(os.path.dirname(os.path.abspath(out_zip)), "ZIP_VERIFY_214.json"), "w"), indent=1)
print(json.dumps({k: v for k, v in res.items() if not isinstance(v, list) or v}, indent=1))

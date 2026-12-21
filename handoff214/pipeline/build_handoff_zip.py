"""Build the handoff ZIP: every entry of the final 214 ZIP copied with the same name, bytes, date and attributes
(README_214_KO.md replaced by the repository's current one), plus HANDOFF_214_KO.md and the handoff214/ folder
(without the verification file written afterwards); then re-open it and check every original entry against the
restored original ZIP (name, size, CRC-32, SHA-256, date, attributes) and every engine entry against the final ZIP.

usage: python3 -I build_handoff_zip.py FINAL_ZIP ORIGINAL_ZIP REPO_DIR OUT_ZIP VERIFY_JSON
"""
import hashlib
import json
import os
import sys
import zipfile

final_zip, original_zip, repo, out_zip, verify_json = sys.argv[1:6]
SKIP_IN_HANDOFF = {"handoff214/HANDOFF_ZIP_VERIFY.json"}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def no_zip64(extra):
    """The entry's extra fields without a ZIP64 field (0x0001): zipfile writes its own when one is needed."""
    out, i = b"", 0
    while i + 4 <= len(extra):
        hid, ln = int.from_bytes(extra[i:i + 2], "little"), int.from_bytes(extra[i + 2:i + 4], "little")
        if hid != 1:
            out += extra[i:i + 4 + ln]
        i += 4 + ln
    return out


def add_file(z, path, arc):
    st = os.stat(path)
    zi = zipfile.ZipInfo.from_file(path, arc)
    zi.compress_type = zipfile.ZIP_DEFLATED
    with open(path, "rb") as fh:
        z.writestr(zi, fh.read(), compresslevel=9)
    return st.st_size


tmp = out_zip + ".part"
added = []
with zipfile.ZipFile(final_zip) as src, zipfile.ZipFile(tmp, "w", allowZip64=True) as dst:
    for info in src.infolist():
        if info.filename == "README_214_KO.md":
            add_file(dst, os.path.join(repo, "README_214_KO.md"), "README_214_KO.md")
            added.append("README_214_KO.md (replaced)")
            continue
        data = src.read(info)                      # CRC-checked by zipfile
        zi = zipfile.ZipInfo(info.filename, info.date_time)
        zi.external_attr, zi.create_system, zi.compress_type = info.external_attr, info.create_system, info.compress_type
        zi.comment, zi.extra = info.comment, no_zip64(info.extra)
        dst.writestr(zi, data)
    add_file(dst, os.path.join(repo, "HANDOFF_214_KO.md"), "HANDOFF_214_KO.md")
    added.append("HANDOFF_214_KO.md")
    for d, ds, fs in os.walk(os.path.join(repo, "handoff214")):
        ds.sort()
        for f in sorted(fs):
            p = os.path.join(d, f)
            arc = os.path.relpath(p, repo).replace(os.sep, "/")
            if arc in SKIP_IN_HANDOFF or "__pycache__" in arc:
                continue
            add_file(dst, p, arc)
            added.append(arc)
os.replace(tmp, out_zip)

# verification
res = {"zip": os.path.basename(out_zip), "zip_bytes": os.path.getsize(out_zip)}
with open(out_zip, "rb") as fh:
    res["zip_sha256"] = sha(fh.read())
with zipfile.ZipFile(original_zip) as o, zipfile.ZipFile(final_zip) as f, zipfile.ZipFile(out_zip) as h:
    res["crc_check"] = "OK" if h.testzip() is None else "BAD"
    H = {i.filename: i for i in h.infolist()}
    names = [i.filename for i in h.infolist()]
    res["duplicate_names"] = sorted({n for n in names if names.count(n) > 1})
    ok, changed, missing = 0, [], []
    for i in o.infolist():
        j = H.get(i.filename)
        if j is None:
            missing.append(i.filename)
            continue
        same = (i.file_size == j.file_size and i.CRC == j.CRC and i.date_time == j.date_time
                and i.external_attr == j.external_attr and sha(o.read(i)) == sha(h.read(j)))
        (changed.append(i.filename) if not same else None)
        ok += same
    res.update(original_entries=len(o.infolist()), original_ok=ok, original_changed=changed, original_missing=missing)
    onames = set(o.namelist())
    eng = [i for i in f.infolist() if i.filename not in onames and i.filename != "README_214_KO.md"]
    eok = sum(1 for i in eng if i.filename in H and H[i.filename].CRC == i.CRC and H[i.filename].file_size == i.file_size
              and H[i.filename].date_time == i.date_time)
    res.update(engine_entries=len(eng), engine_ok=eok)
    res["added_entries"] = len(added)
    res["entries_total"] = len(h.infolist())
    res["verdict"] = ("PASS" if res["crc_check"] == "OK" and not changed and not missing and ok == len(o.infolist())
                      and eok == len(eng) and not res["duplicate_names"] else "FAIL")
with open(verify_json, "w") as fh:
    json.dump(res, fh, indent=1, ensure_ascii=False)
print(json.dumps({k: v for k, v in res.items() if k not in ("original_changed", "original_missing")}, ensure_ascii=False))
sys.exit(0 if res["verdict"] == "PASS" else 1)

"""Restore the original Precision Music 212.0.12 ZIP from the two CSV files (PM212_Claude_01.csv, then
PM212_Claude_02.csv) and check it, without changing any byte.

usage: python3 -I restore_from_csv.py PM212_Claude_01.csv PM212_Claude_02.csv OUT.zip [EXTRACT_DIR]

Each CSV row holds one piece of the ZIP: an offset column and a base64 column (the column names are found by
name: one containing "offset", one containing "base64"/"b64"/"data"). Rows are read in file order, 01 first; every
row's offset must equal the number of bytes restored so far (no gap, no overlap), every base64 value must decode
strictly. The result must have the size and SHA-256 the person stated:
    43,014,787 bytes, SHA-256 abbfd67501e5b5b7df9021e838690964004a03c0b274971c4ec543173fef1849
Only when both match is the ZIP written (and, if EXTRACT_DIR is given, extracted after the ZIP's own CRC check;
1,560 entries are expected). On any mismatch nothing is written and the exit code is 1.
"""
import base64
import binascii
import csv
import hashlib
import os
import sys
import zipfile

EXPECTED_SIZE = 43014787
EXPECTED_SHA256 = "abbfd67501e5b5b7df9021e838690964004a03c0b274971c4ec543173fef1849"
EXPECTED_ENTRIES = 1560

csv.field_size_limit(1 << 30)


def columns(header):
    low = [h.strip().lower() for h in header]
    off = next((i for i, h in enumerate(low) if "offset" in h), None)
    b64 = next((i for i, h in enumerate(low) if "base64" in h or "b64" in h), None)
    if b64 is None:
        b64 = next((i for i, h in enumerate(low) if "data" in h), None)
    if off is None or b64 is None:
        sys.exit("no offset/base64 columns in header %r" % header)
    return off, b64


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    parts, out_zip = sys.argv[1:3], sys.argv[3]
    extract = sys.argv[4] if len(sys.argv) > 4 else None
    buf = bytearray()
    for path in parts:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rd = csv.reader(fh)
            off_i, b64_i = columns(next(rd))
            rows = 0
            for line_no, row in enumerate(rd, start=2):
                if not row or all(not c.strip() for c in row):
                    continue
                off = int(row[off_i].strip())
                if off != len(buf):
                    sys.exit("%s line %d: offset %d, expected %d (gap or overlap)" % (path, line_no, off, len(buf)))
                try:
                    buf += base64.b64decode(row[b64_i].strip(), validate=True)
                except binascii.Error as e:
                    sys.exit("%s line %d: base64 does not decode: %s" % (path, line_no, e))
                rows += 1
        print("%s: %d rows, %d bytes so far" % (path, rows, len(buf)))
    digest = hashlib.sha256(buf).hexdigest()
    print("size", len(buf), "sha256", digest)
    if len(buf) != EXPECTED_SIZE or digest != EXPECTED_SHA256:
        print("MISMATCH: expected %d bytes, sha256 %s; nothing written" % (EXPECTED_SIZE, EXPECTED_SHA256))
        return 1
    with open(out_zip + ".part", "wb") as fh:
        fh.write(buf)
    os.replace(out_zip + ".part", out_zip)
    print("written", out_zip, "(hash matches)")
    if extract:
        with zipfile.ZipFile(out_zip) as z:
            bad = z.testzip()
            if bad is not None:
                print("CRC error in", bad)
                return 1
            names = z.namelist()
            for n in names:
                if n.startswith("/") or ".." in n.split("/"):
                    print("unsafe entry name", n)
                    return 1
            z.extractall(extract)
        print("extracted %d entries to %s (expected %d)" % (len(names), extract, EXPECTED_ENTRIES))
        if len(names) != EXPECTED_ENTRIES:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

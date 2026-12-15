"""Merge several Lua hook directories (luahook.py and reaperhook.py output) into one for map_calls.py.
Usage: merge_hooks.py OUT_DIR HOOK_DIR [HOOK_DIR ...]   (files are linked, calls.tsv/bufs.tsv concatenated)"""
import os
import shutil
import sys

out, srcs = sys.argv[1], sys.argv[2:]
os.makedirs(out, exist_ok=True)
for name in ("calls.tsv", "bufs.tsv"):
    with open(os.path.join(out, name), "w") as o:
        for d in srcs:
            p = os.path.join(d, name)
            if os.path.exists(p):
                o.write(open(p).read())
n = 0
for d in srcs:
    for f in os.listdir(d):
        if f.startswith(("src_", "buf_")):
            dst = os.path.join(out, f)
            if not os.path.exists(dst):
                try:
                    os.link(os.path.join(d, f), dst)
                except OSError:
                    shutil.copyfile(os.path.join(d, f), dst)
                n += 1
print("merged", len(srcs), "dirs,", n, "files")

"""Per-function analysis of the legacy REAPER Lua scripts from the Lua 5.4 bytecode listing (luac5.4 -l -l -p).

For each function prototype: its line range, its upvalue names and the globals it reads (_ENV). A function needs
the REAPER host when it reads the global `reaper`, the upvalue that holds it (`local r = reaper`), or calls a
local function that does (transitive closure over upvalues naming local functions)."""
import json
import re
import subprocess
import sys

HDR = re.compile(r"^(main|function) <(.+):(\d+),(\d+)> \((\d+) instructions? at (0x[0-9a-f]+)\)")
UPH = re.compile(r"^upvalues \((\d+)\) for (0x[0-9a-f]+):")
GENV = re.compile(r'GETTABUP\s+\d+ \d+ \d+(?:k)?\s+; _ENV "([^"]+)"')


def listing(path):
    r = subprocess.run(["luac5.4", "-l", "-l", "-p", path], capture_output=True, text=True, check=True)
    return r.stdout.splitlines()


def protos(path):
    out, cur, mode, by_addr = [], None, None, {}
    for line in listing(path):
        m = HDR.match(line)
        if m:
            cur = {"kind": m.group(1), "line": int(m.group(3)), "last": int(m.group(4)), "addr": m.group(6),
                   "globals": set(), "upvalues": []}
            out.append(cur); by_addr[cur["addr"]] = cur; mode = "code"
            continue
        m = UPH.match(line)
        if m:
            mode = ("up", by_addr[m.group(2)]); continue
        if line.startswith(("constants (", "locals (")):
            mode = "skip"; continue
        if mode == "code" and cur is not None:
            g = GENV.search(line)
            if g:
                cur["globals"].add(g.group(1))
        elif isinstance(mode, tuple) and mode[0] == "up":
            p = line.strip().split()
            if len(p) >= 2 and p[0].isdigit():
                mode[1]["upvalues"].append(p[1])
    return out


def analyse(path, rows):
    """rows: ledger rows of this file (technology_id, line, original_function)."""
    ps = protos(path)
    src = open(path, encoding="utf-8", errors="replace").read().splitlines()
    # name of the local that holds the reaper table, e.g. `local r=assert(reaper, ...)`
    holders = set()
    for s in src:
        m = re.match(r"\s*local\s+(\w+)\s*=\s*(?:assert\()?\s*reaper\b", s)
        if m:
            holders.add(m.group(1))
    by_line = {}
    for p in ps:
        if p["kind"] == "function":
            by_line.setdefault(p["line"], p)
    names = {r["original_function"]: r for r in rows}
    fn_of_name = {}
    for r in rows:
        p = by_line.get(r["line"])
        if p is None:       # the static scan may name the line above the definition (a comment or blank line)
            near = [q for q in by_line if abs(q - r["line"]) <= 2]
            p = by_line[min(near, key=lambda q: abs(q - r["line"]))] if near else None
        if p:
            fn_of_name[r["original_function"]] = p
    # nested prototypes inside a function's line range belong to it (their upvalues pass through the parent)
    def direct(p):
        return "reaper" in p["globals"] or bool(holders & set(p["upvalues"]))
    need = {n: direct(p) for n, p in fn_of_name.items()}
    changed = True
    while changed:
        changed = False
        for n, p in fn_of_name.items():
            if not need[n] and any(need.get(u) for u in p["upvalues"] if u in fn_of_name and u != n):
                need[n] = True; changed = True
    res = []
    for r in rows:
        p = fn_of_name.get(r["original_function"])
        if p is None:
            res.append(dict(r, analysed=False)); continue
        calls = sorted(u for u in p["upvalues"] if u in fn_of_name and u != r["original_function"])
        res.append({"technology_id": r["technology_id"], "file": r["original_source_file"], "line": r["line"],
                    "function": r["original_function"], "last_line": p["last"], "globals": sorted(p["globals"]),
                    "upvalues": p["upvalues"], "calls_local": calls, "needs_reaper": need[r["original_function"]],
                    "direct_reaper": direct(p), "uses_io": bool({"io", "os"} & p["globals"]),
                    "uses_job": "job" in p["upvalues"]})
    return res


if __name__ == "__main__":
    pkg, ledger, out = sys.argv[1:4]
    import os
    rows = [r for r in json.load(open(ledger)) if r["original_source_file"].endswith(".lua")]
    files = sorted({r["original_source_file"] for r in rows})
    allr = []
    for f in files:
        allr += analyse(os.path.join(pkg, f), [r for r in rows if r["original_source_file"] == f])
    json.dump(allr, open(out, "w"), indent=1)
    n = len(allr)
    print("functions", n, "analysed", sum(1 for r in allr if r.get("analysed", True)),
          "needs_reaper", sum(1 for r in allr if r.get("needs_reaper")),
          "pure", sum(1 for r in allr if r.get("analysed", True) and not r.get("needs_reaper")))

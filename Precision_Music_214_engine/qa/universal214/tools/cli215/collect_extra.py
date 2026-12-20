"""Collect the 215 supplementary documented-command runs into evidence/cli215 (same layout as evidence/cli214).

usage: python3 -I -B collect_extra.py COMMANDS_JSON PKG STATIC OUT_DIR

COMMANDS_JSON is a list of command descriptors (the cli214 runs.json fields: n, kind, block, docs, interp, flags,
script, script_rel, args, cwd, rc, success, evidence, seconds, adaptation) each with "entered_json": the cliprof.py
output of that command. Every registry function whose code object was entered (same key as collect_documented.py:
file, first line, qualname) is listed with the command number. Commands numbered 9001 and up so they never collide
with cli214's numbers."""
import json
import os
import sys

QA = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, QA)
from universal214 import registry as R, legacy_bridge as LB  # noqa: E402


def main():
    cmds_json, pkg, static, out = sys.argv[1:5]
    cmds = json.load(open(cmds_json))
    rows, _ = R.load_legacy(static)
    by_key, idx = {}, {}
    for r in rows:
        f = r["original_source_file"]
        if not f.endswith(".py"):
            continue
        if f not in idx:
            idx[f] = LB.py_index(pkg, f)
        first, pq = idx[f].get((r["line"], r["original_function"]), (r["line"], r["original_function"]))
        by_key[(f, first, pq)] = r["technology_id"]
    funcs, runs = {}, []
    # an "error_path" command is a documented line whose documented outcome on this machine is the program's own
    # error path (expected_rc); it counts only the functions that no successful command here entered
    for c in sorted(cmds, key=lambda c: c.get("evidence") == "error_path"):
        d = json.load(open(c.pop("entered_json")))
        c["rc"] = d["rc"]
        c.setdefault("seconds", d["seconds"])
        c["success"] = d["rc"] == c.get("expected_rc", 0)
        c["entered"] = len(d["entered"])
        runs.append(c)
        if not c["success"]:
            continue
        hit = 0
        for e in d["entered"]:
            tid = by_key.get(tuple(e))
            if tid and c.get("evidence") == "error_path" and tid in funcs:
                continue
            if tid:
                hit += 1
                fe = funcs.setdefault(tid, {"how": "python", "commands": [], "calls": 0})
                if c["n"] not in fe["commands"]:
                    fe["commands"].append(c["n"])
        c["registry_functions"] = hit
    os.makedirs(out, exist_ok=True)
    json.dump({"functions": funcs}, open(os.path.join(out, "functions.json"), "w"), indent=1, sort_keys=True)
    json.dump({"commands": runs}, open(os.path.join(out, "runs.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps({"functions": len(funcs), "commands": [(c["n"], c.get("registry_functions")) for c in runs]}))


if __name__ == "__main__":
    main()

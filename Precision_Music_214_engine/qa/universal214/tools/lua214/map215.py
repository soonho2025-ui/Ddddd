"""(215) Map REAPER function entries recorded on the 215 copy (tools/reaper214/run_reaper_hosts.py with natcov) back to
the original package's Lua functions, for the functions that 214 found entered only in sessions the package's own
check rejected. Function prototypes of the original file and of the session's script are listed with luac5.4 and
paired by their order (the 215 patches add no function), so a patched file's shifted lines still map.
Usage: map215.py ORIGINAL_PKG STATUS214_JSON HOOK_LUA_DIR RUNS_JSON OUT_JSON
RUNS_JSON: run_reaper_hosts.py output (step results); a session counts when its step returned ok and the package's
own check did not reject (inspect state/status not REJECT*)."""
import json, os, re, subprocess, sys, tempfile

orig, st214, hook, runs, out = sys.argv[1:6]
HDR = re.compile(r"^(?:main|function) <(.+):(\d+),(\d+)> ")
STEP_FILE = {"host190": "skills/precision-production/scripts/host190.lua", "daw212": "qa/finish212/daw212.lua",
             "native192": "skills/precision-production/scripts/native192/reaper.lua",
             "hosts193": "skills/precision-production/scripts/native192/reaper.lua"}


def protos(path):
    r = subprocess.run(["luac5.4", "-l", "-p", path], capture_output=True, text=True)
    return [int(m.group(2)) for m in (HDR.match(l) for l in r.stdout.splitlines()) if m and int(m.group(2)) > 0]


def verdict(step, res):
    s = res.get("steps", {}).get(step) or {}
    if not s.get("ok"):
        return None, "step failed: " + str(s.get("error"))[:160]
    blob = json.dumps(s.get("inspect") or s.get("result") or {})
    st = (s.get("inspect") or {}).get("state") or (s.get("inspect") or {}).get("status") or (s.get("result") or {}).get("status")
    if st and str(st).startswith("REJECT"):
        return None, "package check %s" % st
    return st, None


res = json.load(open(runs))
sessions = {}
for line in open(os.path.join(hook, "reaper_runs.tsv")):
    sid, src, _mod, step = (line.rstrip("\n").split("\t") + ["", "", "", ""])[:4]
    sessions[sid] = step
entered = {}
for line in open(os.path.join(hook, "calls.tsv")):
    sid, a, b, host = line.rstrip("\n").split("\t")[:4]
    if host.startswith("REAPER "):
        entered.setdefault(sid, set()).add(int(a))
recs = json.load(open(st214))["records"]
outrecs = []
for step, rel in STEP_FILE.items():
    st, why = verdict(step, res)
    sids = [s for s, stp in sessions.items() if stp == step]
    if not sids:
        continue
    po = protos(os.path.join(orig, rel))
    for sid in sids:
        ps = protos(os.path.join(hook, "src_%s.txt" % sid)) if os.path.exists(os.path.join(hook, "src_%s.txt" % sid)) else []
        if len(ps) != len(po):
            outrecs.append({"session": sid, "step": step, "file": rel, "error": "prototype count %d vs %d" % (len(ps), len(po))})
            continue
        m = dict(zip(ps, po))
        for ln in sorted(entered.get(sid, ())):
            if ln in m:
                outrecs.append({"session": sid, "step": step, "file": rel, "line_original": m[ln], "line_session": ln,
                                "check": st, "rejected_or_failed": why})
by = {}
for o in outrecs:
    if "line_original" in o and not o["rejected_or_failed"]:
        by.setdefault((o["file"], o["line_original"]), []).append(o)
upd = []
for r in recs:
    # the ledger line of a function is its 'function' keyword line; luac's linedefined can be the next line
    key = next((k for k in ((r["file"], r["line"]), (r["file"], r["line"] + 1)) if k in by), None)
    if r.get("status") in ("FAILED", "BLOCKED") and key:
        e = by[key]
        upd.append({"technology_id": r["technology_id"], "file": r["file"], "line": r["line"], "function": r.get("function"),
                    "status_214": r.get("status"), "status_215": "EXECUTED",
                    "sessions": ["%s %s (%s)" % (x["session"], x["step"], x["check"]) for x in e]})
json.dump({"label": "REAPER 7.86 sessions run on the 215 copy (patches215: declared fixes of the package's REAPER 7.86 "
                    "defects); machine-level, input-independent", "entries": outrecs, "upgrades": upd},
          open(out, "w"), indent=1)
print(len(outrecs), "entries;", len(upd), "FAILED -> EXECUTED")
for step in ("host190", "daw212", "native192", "hosts193"):
    print(step, verdict(step, res))

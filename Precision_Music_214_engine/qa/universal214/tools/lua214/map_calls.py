"""Map Lua function entries recorded by luahook to the legacy ledger rows of the 7 .lua files and classify them.

Usage: map_calls.py PKG LEDGER HOOK_DIR OUTCOMES ANALYSIS OUT_JSON [SESSIONS_JSON]
SESSIONS_JSON: {session id: {"step": name, "check": "passed" | "<why the package's own check rejected it>"}}
for REAPER sessions; a function entered only in rejected sessions is FAILED, not EXECUTED.

Classification (the 9-status scheme; a simulated host never counts as REAPER):
  EXECUTED   the function was entered inside REAPER itself (host recorded by tools/reaper214/reaperhook.py as
             "REAPER <GetAppVersion()>"), or
  EXECUTED   the function ran in Lua 5.4 through the package's own code or tests and it does not touch the
             REAPER API, directly or through the local functions it calls (bytecode analysis), so the host the
             test supplied cannot affect it
  UNVERIFIED it ran, but it uses the REAPER API and only a simulated `reaper` table written by the package's own
             tests was present: behaviour inside REAPER is not shown
  BLOCKED    it did not run: it needs REAPER's ReaScript host, or it is only called from code that does"""
import hashlib
import json
import os
import re
import sys

DEF = re.compile(r"^\s*(?:local\s+)?function\s+([\w.:]+)\s*\(|^\s*(?:local\s+)?([\w.]+)\s*=\s*function\s*\(")


def load_chunks(hook):
    names = {}
    p = os.path.join(hook, "bufs.tsv")
    if os.path.exists(p):
        for line in open(p):
            hn, hd = line.split()
            names.setdefault(hn, [])
            if hd not in names[hn]:
                names[hn].append(hd)
    return names


def texts_for(src, hook, names):
    if src[:1] in ("@", "="):
        hn = hashlib.sha256(src.encode("utf-8", "surrogateescape")).hexdigest()[:24]
        return [open(os.path.join(hook, "buf_%s.bin" % hd), "rb").read().decode("utf-8", "replace") for hd in names.get(hn, [])]
    return [src]


def main(pkg, ledger, hook, outcomes, analysis, out, sessions_path=None):
    sessions = json.load(open(sessions_path)) if sessions_path else {}
    rows = [r for r in json.load(open(ledger)) if r["original_source_file"].endswith(".lua")]
    an = {a["technology_id"]: a for a in json.load(open(analysis)) if "technology_id" in a}
    files = sorted({r["original_source_file"] for r in rows})
    orig = {f: open(os.path.join(pkg, f), encoding="utf-8", errors="replace").read().split("\n") for f in files}
    oset = {f: set(l for l in ls if l.strip()) for f, ls in orig.items()}
    names = load_chunks(hook)
    seen = {}     # technology_id -> set of reaper types seen at entry
    unmapped = 0
    calls = os.path.join(hook, "calls.tsv")
    cache = {}
    for line in (open(calls) if os.path.exists(calls) else []):
        sid, ld, ll, rp = line.rstrip("\n").split("\t")
        ld, ll = int(ld), int(ll)
        src = open(os.path.join(hook, "src_%s.txt" % sid), encoding="utf-8", errors="replace").read()
        hit = None
        for text in texts_for(src, hook, names):
            key = hashlib.sha256(text.encode()).hexdigest()
            if key not in cache:
                tl = text.split("\n")
                sc = {f: sum(1 for l in tl if l.strip() and l in oset[f]) for f in files}
                best = max(sc, key=sc.get)
                cache[key] = (tl, best if sc[best] >= 10 else None)
            tl, f = cache[key]
            if f is None or ld < 1 or ll > len(tl):
                continue
            block = tl[ld - 1:ll]
            ol = orig[f]
            pos = [i for i in range(len(ol) - len(block) + 1) if ol[i:i + len(block)] == block]
            if not pos:
                continue
            p = min(pos, key=lambda i: abs(i + 1 - ld))
            m = DEF.match(block[0])
            name = (m.group(1) or m.group(2)) if m else None
            cand = [r for r in rows if r["original_source_file"] == f and abs(r["line"] - (p + 1)) <= 2
                    and (name is None or r["original_function"] == name.split(".")[-1].split(":")[-1])]
            if cand:
                hit = min(cand, key=lambda r: abs(r["line"] - (p + 1)))
                break
        if hit is None:
            unmapped += 1
            continue
        if rp.startswith("REAPER "):
            chk = sessions.get(sid, {}).get("check", "passed" if not sessions else "unlabeled session (no package check recorded)")
            rp = rp if chk == "passed" else "REJECTED " + rp + " (" + sessions.get(sid, {}).get("step", "?") + ": " + chk + ")"
        seen.setdefault(hit["technology_id"], set()).add(rp)
    # scripts that REAPER ran but whose every session was rejected (functions not entered there were not reached)
    file_rejected, file_ok = {}, set()
    for tid0, ss in seen.items():
        f0 = next((r["original_source_file"] for r in rows if r["technology_id"] == tid0), None)
        for x in ss:
            if x.startswith("REJECTED "):
                file_rejected.setdefault(f0, set()).add(x[len("REJECTED "):])
            elif x.startswith("REAPER "):
                file_ok.add(f0)
    for f0 in file_ok:
        file_rejected.pop(f0, None)
    callers = {}
    for a in an.values():
        for c in a.get("calls_local", []):
            callers.setdefault((a["file"], c), []).append(a["function"])
    res = []
    for r in rows:
        tid = r["technology_id"]
        a = an.get(tid, {})
        need = a.get("needs_reaper", True)
        s = seen.get(tid)
        real = sorted(x for x in s if x.startswith("REAPER ")) if s else []
        rejected = sorted(x for x in s if x.startswith("REJECTED ")) if s else []
        if rejected and not real and all(": blocked:" in x for x in rejected):
            st, why = "BLOCKED", "entered inside REAPER, but every session that ran it stopped on something this machine " \
                                 "does not have: " + "; ".join(x[len("REJECTED "):] for x in rejected)
        elif rejected and not real:
            st, why = "FAILED", "entered inside REAPER, but the package's own check rejected every session that ran it: " + \
                      "; ".join(x[len("REJECTED "):] for x in rejected)
        elif real:
            st, why = "EXECUTED", "entered inside %s (binary SHA-256 equal to the package's pin) through the package's " \
                                  "own REAPER path%s" % (", ".join(real), "" if need else "; pure Lua")
        elif s and not need:
            st, why = "EXECUTED", "ran in Lua 5.4 (liblua5.4 via the package's ctypes path); does not use the REAPER API " \
                                  "directly or through the local functions it calls; host at entry: %s" % sorted(s)
        elif s and "nil" in s and need:
            st, why = "UNVERIFIED", "entered in standalone Lua 5.4 although it reaches the REAPER API (an error path); not run in REAPER"
        elif s:
            st, why = "UNVERIFIED", "ran only against a simulated `reaper` table written by the package's own tests; " \
                                    "no REAPER session run here entered it"
        elif need and file_rejected.get(r["original_source_file"]):
            st, why = "BLOCKED", "not reached: this script did run inside REAPER, but every session stopped before entering " \
                                 "this function: " + "; ".join(sorted(file_rejected[r["original_source_file"]]))
        elif need:
            st, why = "BLOCKED", "needs REAPER's ReaScript host (calls the REAPER API%s); not entered in any REAPER session run here" % (
                "" if a.get("direct_reaper") else " through " + ", ".join(c for c in a.get("calls_local", [])))
        else:
            cl = callers.get((r["original_source_file"], r["original_function"]), [])
            st, why = "BLOCKED", "pure Lua, but only called from REAPER-dependent code (%s); no package path runs it outside REAPER" % (
                ", ".join(sorted(set(cl))) or "main chunk after the first REAPER call")
        res.append({"technology_id": tid, "file": r["original_source_file"], "line": r["line"], "function": r["original_function"],
                    "status": st, "reason": why, "needs_reaper": need, "hosts_at_entry": sorted(s) if s else []})
    summ = {}
    for x in res:
        summ[x["status"]] = summ.get(x["status"], 0) + 1
    tests = {}
    if os.path.exists(outcomes):
        for line in open(outcomes):
            j = json.loads(line)
            if "outcome" in j:
                tests[j["outcome"]] = tests.get(j["outcome"], 0) + 1
    doc = {"summary": summ, "functions": len(res), "unmapped_entries": unmapped, "test_outcomes": tests,
           "lua": "Lua 5.4 (Debian liblua5.4.so.0) and REAPER's embedded Lua", "records": res}
    json.dump(doc, open(out, "w"), indent=1)
    print(summ, "unmapped", unmapped, "tests", tests)


if __name__ == "__main__":
    main(*sys.argv[1:8])

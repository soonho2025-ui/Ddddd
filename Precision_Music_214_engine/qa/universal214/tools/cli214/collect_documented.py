"""Turn a run of the package's documented command lines (run_documented.py) into per-technology execution evidence.

usage: collect_documented.py RUN_OUT[,RUN_OUT2,...] PKG STATIC_AUDIT_DIR EVIDENCE_DIR [--pages N] [--no-pages]

Several run folders (run_documented.py runs of the same package, e.g. the script commands and later the module,
inline and example commands) are read together: the commands share one numbering; each run's evidence counts on its
own, and the command list shows the last run of each command (earlier runs listed with it).

Commands that completed (exit status 0 or a status their documentation names as a completed result) count whole.
A command that did not complete counts only through its units that passed (evidence "passed_tests": the unit tests
or example fences or route calls that passed, with the processes started inside them; pm214_cliprof_hook.py) - never its native or
JS coverage, which is not kept per unit.
Python: every registry function whose code object was entered in one of the command's (counted) processes.
C/C++/JS: gcov / V8 call counts of the package sources the commands built or ran (natcov214), and of the package's own
HTML pages the commands wrote (driven in Chromium by tools/ui214/drive_pages.py, the reviewer's controls operated).
All of it is input-independent: the documented commands run on the package's own examples and synthetic fixtures.

Writes EVIDENCE_DIR/runs.json (what ran, exit status, document lines) and EVIDENCE_DIR/functions.json
{technology_id: {"how": "python"|"gcov"|"v8"|"v8_page", "commands": [n, ...], "calls": k}}."""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
QA = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, QA)
from universal214 import registry as R, legacy_bridge as LB  # noqa: E402

NC = LB.NC
PAGE_DRIVER = os.path.join(os.path.dirname(HERE), "ui214", "drive_pages.py")
SKIP_DIRS = {"venv", "natcov", "prof", "entered", "pagecov", "pagecov_collect", "pages"}


def _roots(run_out):
    """The folders the commands wrote into: OUT_DIR/blocks/<k> (one fresh package copy per documented block) or, for a
    run made in one shared copy, OUT_DIR itself."""
    bd = os.path.join(run_out, "blocks")
    if os.path.isdir(bd):
        return [os.path.join(bd, k) for k in sorted(os.listdir(bd))]
    return [run_out]


def page_files(run_out, pkg):
    """HTML pages the documented commands wrote: new or changed .html files in the run's folders (outside the copies'
    unchanged package files) and .html members of the ZIP files they wrote (extracted with their sibling files)."""
    pages, zips = [], []
    for root in _roots(run_out):
        for d, ds, fs in os.walk(root):
            rel_d = os.path.relpath(d, root)
            if rel_d.split(os.sep)[0] in SKIP_DIRS or (root == run_out and rel_d.split(os.sep)[0] == "blocks"):
                ds[:] = []
                continue
            for f in fs:
                p = os.path.join(d, f)
                rel_pkg = os.path.relpath(p, os.path.join(root, "pkg"))
                orig = os.path.join(pkg, rel_pkg)
                if not rel_pkg.startswith("..") and os.path.isfile(orig) and os.path.getsize(orig) == os.path.getsize(p):
                    with open(p, "rb") as fh:
                        h = hashlib.sha256(fh.read()).hexdigest()
                    with open(orig, "rb") as fh:
                        if hashlib.sha256(fh.read()).hexdigest() == h:
                            continue
                if f.lower().endswith((".html", ".htm")):
                    pages.append(p)
                elif f.lower().endswith(".zip"):
                    zips.append(p)
    xdir = os.path.join(run_out, "pages")
    for z in sorted(zips):
        try:
            with zipfile.ZipFile(z) as zf:
                names = zf.namelist()
                if not any(n.lower().endswith((".html", ".htm")) for n in names):
                    continue
                dst = os.path.join(xdir, hashlib.sha1(z.encode()).hexdigest()[:12])
                if not os.path.isdir(dst):
                    os.makedirs(dst)
                    for n in names:
                        if n.endswith("/") or ".." in n.split("/") or n.startswith("/"):
                            continue
                        zf.extract(n, dst)
                for n in names:
                    if n.lower().endswith((".html", ".htm")) and ".." not in n.split("/"):
                        pages.append(os.path.join(dst, n))
        except (zipfile.BadZipFile, OSError, RuntimeError):
            continue
    return sorted(set(pages))


def counted(c):
    """How a run's command counts: "all" (completed), "passed_tests" (only its passed units) or None."""
    if c.get("success"):
        return "all"
    if c.get("evidence") == "passed_tests":
        return "passed_tests"
    return None


def main():
    a = sys.argv[1:]
    run_outs = [os.path.realpath(x) for x in a[0].split(",") if x]
    pkg, static, evd = (os.path.realpath(x) for x in a[1:4])
    max_pages = int(a[a.index("--pages") + 1]) if "--pages" in a else 60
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
    funcs = {}

    def add(tid, how, n, calls=None):
        e = funcs.setdefault(tid, {"how": how, "commands": [], "calls": 0})
        if n not in e["commands"]:
            e["commands"].append(n)
        if calls:
            e["calls"] += int(calls)
        if how != "python" and e["how"] == "python":
            e["how"] = how
    final, n_counted = {}, {"all": 0, "passed_tests": 0}
    for ri, run_out in enumerate(run_outs):
        label = os.path.basename(os.path.dirname(run_out)) + "/" + os.path.basename(run_out)
        runs = json.load(open(os.path.join(run_out, "runs.json")))
        smap = json.load(open(os.path.join(run_out, "natcov_sources.json")))
        for c in runs:
            n = c["n"]
            if "rc" in c:
                rec = dict(c, run=label)
                if n in final and "rc" in final[n]:
                    rec["earlier_runs"] = final[n].get("earlier_runs", []) + [
                        {k: final[n].get(k) for k in ("run", "rc", "success", "evidence", "entered", "seconds")}]
                final[n] = rec
            elif n not in final:
                final[n] = c
            mode = counted(c)
            if not mode:
                continue
            n_counted[mode] += 1
            ep = os.path.join(run_out, "entered", "%03d.json" % n)
            if os.path.exists(ep):
                for e in json.load(open(ep)):
                    tid = by_key.get(tuple(e))
                    if tid:
                        add(tid, "python", n)
            nd = os.path.join(run_out, "natcov", "%03d" % n)
            if mode == "all" and os.path.isdir(nd):
                try:
                    for tid, ev in NC.collect(rows, nd, smap, pkg)["functions"].items():
                        if ev.get("ran"):
                            add(tid, ev["how"], n, ev.get("count"))
                except Exception as e:      # noqa: BLE001
                    sys.stderr.write("natcov collect failed for command %d (%s): %r\n" % (n, label, e))
    run_out = run_outs[0]
    smap = json.load(open(os.path.join(run_out, "natcov_sources.json")))
    # the package's own pages written by the documented commands, driven like a reviewer would
    pages = [] if "--no-pages" in a else sorted({p for ro in run_outs for p in page_files(ro, pkg)})
    pj = os.path.join(run_out, "pages.jsonl")
    with open(pj, "w") as fh:
        for p in pages:
            with open(p, "rb") as ph:
                h = hashlib.sha256(ph.read()).hexdigest()
            fh.write(json.dumps({"page": p, "via": "documented commands", "input_level": "none", "sha256": h}) + "\n")
    pcov = os.path.join(run_out, "pagecov")
    page_run = None
    if pages:
        if os.path.isdir(pcov):
            shutil.rmtree(pcov)
        os.makedirs(pcov)
        env = dict(os.environ, PM214_PAGE_JS_ROOT=pkg)
        p = subprocess.run([sys.executable, "-I", PAGE_DRIVER, pj, pcov, str(max_pages)], capture_output=True, text=True,
                           timeout=120 + 40 * max_pages, env=env)
        page_run = {"rc": p.returncode, "pages_found": len(pages), "stdout": p.stdout[-600:], "stderr": p.stderr[-600:]}
        sub = os.path.join(pcov, "js_none")
        if os.path.isdir(sub):
            sdir = os.path.join(run_out, "pagecov_collect")
            os.makedirs(sdir, exist_ok=True)
            if not os.path.lexists(os.path.join(sdir, "js")):
                os.symlink(sub, os.path.join(sdir, "js"))
            for tid, ev in NC.collect(rows, sdir, smap, pkg)["functions"].items():
                if ev.get("ran"):
                    add(tid, "v8_page", "pages", ev.get("count"))
    os.makedirs(evd, exist_ok=True)
    keep = ("n", "kind", "block", "block_dir", "interp", "flags", "script", "script_rel", "module", "code", "args", "cwd",
            "cwd_note", "adaptation", "env_documented", "docs", "same_as", "same_cmd", "skip", "rc", "success",
            "status_doc", "evidence", "units", "seconds", "timeout_s", "entered", "entered_all", "processes",
            "fences_ok", "fences_failed", "fences_not_run", "routes_passed", "routes_not_passed", "route_calls",
            "script_error", "report_not_pass", "stderr_tail", "run", "earlier_runs", "derived_values", "derive_error",
            "prerequisites", "alias_files", "argv", "argv_run", "late_key", "natcov_off", "natcov_first", "natcov_trigger")
    cmds = [final[n] for n in sorted(final)]
    with open(os.path.join(evd, "runs.json"), "w") as fh:
        json.dump({"runs": [os.path.relpath(r, os.path.dirname(os.path.dirname(r))) for r in run_outs],
                   "commands": [{k: c[k] for k in keep if k in c} for c in cmds], "pages": page_run,
                   "pages_written": [os.path.relpath(p, run_out) if p.startswith(run_out) else p for p in pages]},
                  fh, ensure_ascii=False, indent=0)
    with open(os.path.join(evd, "functions.json"), "w") as fh:
        json.dump({"functions": funcs}, fh, indent=0, sort_keys=True)
    from collections import Counter
    print("commands", len(cmds), "counted", n_counted, "functions", len(funcs),
          dict(Counter(e["how"] for e in funcs.values())))
    return 0


if __name__ == "__main__":
    sys.exit(main())

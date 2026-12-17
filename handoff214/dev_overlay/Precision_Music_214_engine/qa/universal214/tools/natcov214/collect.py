"""Turn natcov output into per-function execution evidence for the ledger's C/C++/JS rows.

Usage: collect.py LEDGER NATCOV_COV_DIR SOURCES_JSON OUT_JSON

C/C++: for each instrumented compile, gcov (JSON) on its notes (.gcno) and the counts (.gcda) the programs wrote
when they exited; functions are matched to ledger rows by original file and start line (+-2) and name. A function
that has no out-of-line copy (inlined into all its callers at -O2, e.g. one-line members, constructors, small
helpers) has no gcov function record: it is credited from gcov's line counts instead ("gcov_lines") when a line of
its own body (from its start line to its matching closing brace) executed. A constexpr function evaluated only at
compile time has no executed line and is not credited.
JS: V8 precise call counts with the script source; a script is attributed to the original .js/.cjs file whose text
it contains (scripts are often wrapped: html pages, node -e drivers, vm contexts), and a function by name and the
line of its first character mapped back to the original file."""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile


def source_map(root):
    """SHA-256 of every C/C++/JS/Lua source of the package -> its path relative to the package."""
    m = {}
    for d, ds, fs in os.walk(root):
        for f in fs:
            if f.endswith((".c", ".cpp", ".cc", ".h", ".hpp", ".js", ".cjs", ".lua")):
                p = os.path.join(d, f)
                with open(p, "rb") as fh:
                    m.setdefault(hashlib.sha256(fh.read()).hexdigest(), os.path.relpath(p, root))
    return m


def gcov_functions(cov, lines_out=None):
    out = []          # (original, func dict)
    comp = os.path.join(cov, "compiles.jsonl")
    if not os.path.exists(comp):
        return out, 0, 0
    recs = [json.loads(l) for l in open(comp)]
    n_run = 0
    for r in recs:
        gdir = os.path.join(cov, "gcov", r["id"])
        notes = glob.glob(os.path.join(gdir, "*.gcno"))
        datas = [p for p in glob.glob(os.path.join(cov, "gcda", "**", "*.gcda"), recursive=True) if "/%s/" % r["id"] in p]
        for gn in notes:
            stem = os.path.basename(gn)[:-5]
            gd = [p for p in datas if os.path.basename(p) == stem + ".gcda"]
            with tempfile.TemporaryDirectory() as td:
                shutil.copy(gn, td)
                if gd:
                    shutil.copy(gd[0], td)
                    n_run += 1
                p = subprocess.run(["gcov", "--json-format", "--stdout", "--demangled-names", "-o", td, os.path.join(td, stem + ".gcno")],
                                   capture_output=True, text=True, cwd=td)
                for line in p.stdout.splitlines():
                    try:
                        j = json.loads(line)
                    except ValueError:
                        continue
                    for f in j.get("files", []):
                        base = os.path.basename(f["file"])
                        if lines_out is not None and gd:
                            acc = lines_out.setdefault((base, tuple(sorted(s["original"] for s in r["sources"]))), {})
                            for ln in f.get("lines", []):
                                acc[ln["line_number"]] = acc.get(ln["line_number"], 0) + ln["count"]
                        for fn in f.get("functions", []):
                            out.append({"compile": r["id"], "file_base": base, "sources": r["sources"], "ran": bool(gd),
                                        "name": fn.get("demangled_name") or fn["name"], "line": fn["start_line"],
                                        "count": fn["execution_count"] if gd else 0})
    return out, len(recs), n_run


def body_span(lines, start, limit=4000):
    """(first, last) line numbers of the C/C++ function that starts at line `start` (1-based): from its start line to
    the line of the brace that closes its body (comments, strings and character literals skipped). A declaration (a
    ';' before any '{') or no body within 6 lines gives (start, start)."""
    depth, opened, i = 0, False, start - 1
    in_block = False
    while i < len(lines) and i < start - 1 + limit:
        text, k = lines[i], 0
        while k < len(text):
            c = text[k]
            if in_block:
                if text.startswith("*/", k):
                    in_block, k = False, k + 2
                    continue
                k += 1
                continue
            if text.startswith("//", k):
                break
            if text.startswith("/*", k):
                in_block, k = True, k + 2
                continue
            if c in "\"'":
                q, k = c, k + 1
                while k < len(text) and text[k] != q:
                    k += 2 if text[k] == "\\" else 1
                k += 1
                continue
            if c == "{":
                depth, opened = depth + 1, True
            elif c == "}" and opened:
                depth -= 1
                if depth == 0:
                    return start, i + 1
            elif c == ";" and not opened:
                return start, start          # a declaration: no body follows
            k += 1
        if not opened and i >= start - 1 + 6:
            return start, start
        i += 1
    return start, start


def js_functions(cov):
    out = []
    for p in glob.glob(os.path.join(cov, "js", "*.json")):
        try:
            d = json.load(open(p))
        except ValueError:
            continue
        for s in d.get("scripts", []):
            src = s.get("source") or ""
            if not src:
                continue
            for fn in s.get("functions", []):
                rg = fn["ranges"][0]
                out.append({"url": s.get("url"), "source_sha": hashlib.sha256(src.encode()).hexdigest(), "source": src,
                            "name": fn["functionName"], "start": rg["startOffset"], "end": rg["endOffset"], "count": rg["count"]})
    return out


def main(ledger, cov, sources, out):
    doc = collect(json.load(open(ledger)), cov, json.load(open(sources)), os.environ.get("PM214_ORIG"))
    json.dump(doc, open(out, "w"), indent=1)
    from collections import Counter
    c = Counter((os.path.splitext(e["file"])[1], e["ran"]) for e in doc["functions"].values())
    print("compiles", doc["gcov_compiles"], "runs", doc["gcov_runs_with_counts"], "js fn", doc["js_functions_seen"], dict(c))


def collect(rows, cov, smap, orig_root):
    by_file = {}
    for r in rows:
        by_file.setdefault(r["original_source_file"], []).append(r)
    base_to_orig = {}
    for sha, rel in smap.items():
        base_to_orig.setdefault(os.path.basename(rel), set()).add(rel)
    ev = {}        # technology_id -> evidence

    def credit(rel, name, line, count, how, ran):
        cands = [r for r in by_file.get(rel, []) if abs(r["line"] - line) <= 2]
        # gcov names functions in an unnamed namespace "(anonymous namespace)::f(args)": drop that prefix first, or the
        # split at the first "(" leaves an empty name and the function is never matched to its registry row
        nm = re.sub(r"\(anonymous namespace\)::", "", name or "")
        short = re.split(r"::|\.", nm.split("(")[0])[-1].strip() if nm else ""
        named = [r for r in cands if r["original_function"].split("::")[-1].split(".")[-1] == short]
        pick = named or ([cands[0]] if len(cands) == 1 and not short else [])
        for r in pick[:1]:
            e = ev.setdefault(r["technology_id"], {"file": rel, "function": r["original_function"], "count": 0, "how": how,
                                                   "compiled": False, "ran": False})
            e["compiled"] = True
            e["ran"] = e["ran"] or (ran and count > 0)
            e["count"] += count
    line_counts = {}
    g, ncomp, nrun = gcov_functions(cov, line_counts)
    for f in g:
        origs = {s["original"] for s in f["sources"] if os.path.basename(s["original"]) == f["file_base"]} or \
            base_to_orig.get(f["file_base"], set())
        for rel in origs:
            credit(rel, f["name"], f["line"], f["count"], "gcov", f["ran"])
    # functions without an out-of-line copy: their own lines' counts (see the module docstring)
    per_file = {}
    for (base, srcs), counts in line_counts.items():
        origs = {o for o in srcs if os.path.basename(o) == base} or base_to_orig.get(base, set())
        for rel in origs:
            acc = per_file.setdefault(rel, {})
            for ln, c in counts.items():
                acc[ln] = acc.get(ln, 0) + c
    for rel, counts in per_file.items():
        if not orig_root or not os.path.exists(os.path.join(orig_root, rel)):
            continue
        text = None
        for r in by_file.get(rel, []):
            e = ev.get(r["technology_id"])
            if e and e["ran"]:
                continue
            if text is None:
                text = open(os.path.join(orig_root, rel), encoding="utf-8", errors="replace").read().splitlines()
            a, b = body_span(text, r["line"])
            hit = max((counts.get(ln, 0) for ln in range(a, b + 1)), default=0)
            if hit > 0:
                e = ev.setdefault(r["technology_id"], {"file": rel, "function": r["original_function"], "count": 0,
                                                       "how": "gcov_lines", "compiled": True, "ran": False})
                e.update(compiled=True, ran=True, how="gcov_lines", count=hit, lines=[a, b])
            elif r["technology_id"] not in ev and any(ln in counts for ln in range(a, b + 1)):
                ev[r["technology_id"]] = {"file": rel, "function": r["original_function"], "count": 0,
                                          "how": "gcov_lines", "compiled": True, "ran": False, "lines": [a, b]}
    js = js_functions(cov)
    texts = {}
    for rel in set(smap.values()):
        if rel.endswith((".js", ".cjs")):
            texts[rel] = None
    for rel in list(texts):
        texts[rel] = open(os.path.join(orig_root, rel), encoding="utf-8", errors="replace").read()
    seen_src = {}
    for f in js:
        k = f["source_sha"]
        if k not in seen_src:
            hits = [(rel, f["source"].find(t)) for rel, t in texts.items() if t and f["source"].find(t) >= 0]
            seen_src[k] = hits
        for rel, off in seen_src[k]:
            t = texts[rel]
            if not (off <= f["start"] < off + len(t)):
                continue
            line = t.count("\n", 0, f["start"] - off) + 1
            credit(rel, f["name"], line, f["count"], "v8", True)
    return {"gcov_compiles": ncomp, "gcov_runs_with_counts": nrun, "js_functions_seen": len(js), "functions": ev}


if __name__ == "__main__":
    main(*sys.argv[1:5])

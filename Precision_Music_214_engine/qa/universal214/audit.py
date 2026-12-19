"""Precision Music 213 — PHASE A/B full-package audit.

Reads every file of the package (read-only), recounts the specification units,
extracts every function of every source language, classifies mathematical
content, links functions to tests and to the static import graph, detects
duplicate implementations, and writes evidence ledgers.  Nothing in the
package is modified.  All counts are measured, not copied from earlier notes.
"""
from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

VERSION = "214.0.0"
# the 782-line specification of 213; set from the command line when the engine sits beside the package
SPEC213 = None

# ---------------------------------------------------------------- helpers

def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


EXCLUDE_DIRS = {"__pycache__", "universal214_out"}


def iter_files(root: Path):
    for dp, dn, fn in os.walk(root):
        dn[:] = sorted(d for d in dn if d not in EXCLUDE_DIRS)
        for f in sorted(fn):
            p = Path(dp) / f
            if p.is_symlink():
                continue
            yield p


# ---------------------------------------------------------------- inventory

def inventory(root: Path, skip_prefixes=()):
    rows = []
    for p in iter_files(root):
        rel = p.relative_to(root).as_posix()
        if any(rel.startswith(s) for s in skip_prefixes):
            continue
        b = p.read_bytes()
        try:
            text = b.decode("utf-8")
            lines = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
        except UnicodeDecodeError:
            lines = None
        rows.append({"path": rel, "bytes": len(b), "sha256": sha256_bytes(b),
                     "ext": p.suffix.lower().lstrip(".") or "(none)", "lines": lines})
    return rows


# ---------------------------------------------------------------- specification

def _top_sections(t):
    """Top-level section headings: 'N. title' with blank lines around it and N following the previous heading."""
    ls = t.split("\n"); want = 1; n = 0
    for i, l in enumerate(ls):
        m = re.match(r"^(\d{1,2})\. \S", l)
        if m and int(m.group(1)) == want and (i == 0 or not ls[i - 1].strip()) and (i + 1 >= len(ls) or not ls[i + 1].strip()):
            n += 1; want += 1
    return n


def spec_counts(root: Path):
    ref = root / "skills/precision-production/references"
    master = (ref / "master.txt").read_bytes()
    text = master.decode("utf-8")
    lines = text.split("\n")
    out = {}
    r_items = [l for l in lines if re.match(r"^R\d{5} \|", l)]
    out["part_a_fragments_R"] = len(r_items)
    blank_frag = sum(1 for l in r_items if re.search(r'\| "(\\n|\s*)"$', l))
    out["part_a_fragments_blank_or_format"] = blank_frag
    out["part_a_fragments_content"] = len(r_items) - blank_frag
    # PART C exact bytes
    b0 = text.index("=== PART C | AUTHORITATIVE SOURCE BEGIN (exact original bytes) ===\n")
    b0 += len("=== PART C | AUTHORITATIVE SOURCE BEGIN (exact original bytes) ===\n")
    b1 = text.index("=== PART C | AUTHORITATIVE SOURCE END ===")
    partc = text[b0:b1]
    declared = "bca013d80e19ef1cd16041ded40fd8bab0e9f78eb9c27c29caac0f649c026464"
    variants = {}
    for name, cand in {
        "as_is": partc,
        "strip_one_trailing_newline": partc[:-1] if partc.endswith("\n") else partc,
        "strip_two_trailing_newlines": partc[:-2] if partc.endswith("\n\n") else partc,
    }.items():
        for crlf in (False, True):
            c = cand.replace("\n", "\r\n") if crlf else cand
            bb = c.encode("utf-8")
            variants[f"{name}{'_crlf' if crlf else ''}"] = (sha256_bytes(bb), len(bb))
    match = [k for k, (h, _) in variants.items() if h == declared]
    out["part_c"] = {
        "declared_sha256": declared,
        "declared_bytes_with_bom": 171943,
        "declared_physical_lines": 610,
        "variants_checked": {k: {"sha256": h, "bytes": n} for k, (h, n) in variants.items()},
        "exact_match_variant": match[0] if match else None,
        "status": "PASS" if match else "FAIL_NO_EXACT_BYTE_MATCH",
    }
    pc_lines = partc.split("\n")
    if match and "strip" in match[0]:
        pass
    out["part_c_physical_lines_measured"] = len(partc.rstrip("\n").split("\n"))
    out["u_rules_distinct"] = len(set(re.findall(r"\[U(\d{3})\]", partc)))
    out["part_c_sections_numbered"] = len(set(re.findall(r"(?m)^(\d{2})\. ", partc)))
    clauses = json.loads((ref / "clause_spans197.json").read_text("utf-8"))
    out["clauses"] = len(clauses)
    out["clause_ids_unique"] = len({c[0] for c in clauses})
    out["clause_kinds"] = dict(Counter(c[1] for c in clauses).most_common())
    out["clause_dispositions"] = dict(Counter(c[2] for c in clauses).most_common())
    reqs = {}
    for f in sorted(ref.glob("requirements*.json")):
        d = json.loads(f.read_text("utf-8"))
        reqs[f.name] = len(d)
    out["requirements_files"] = reqs
    out["requirements_latest"] = {"file": "requirements201.json", "count": reqs.get("requirements201.json")}
    claims = json.loads((ref / "claims191.json").read_text("utf-8"))
    out["universal_claims"] = len(claims)
    out["claim_assessments"] = dict(Counter(c.get("assessment") for c in claims))
    # second specification (pasted 782-line text)
    sp = SPEC213 or (root / "spec213/universal_audio_spec_KO.txt")
    if sp.exists():
        t = sp.read_text("utf-8")
        out["spec213"] = {
            "path": "spec213/universal_audio_spec_KO.txt",
            "sha256": sha256_file(sp),
            "physical_lines": t.count("\n"),
            "nonblank_lines": sum(1 for l in t.split("\n") if l.strip()),
            "top_sections": _top_sections(t),
            "numbered_lines_all": len(re.findall(r"(?m)^\d{1,2}\. ", t)),
            "subsections": len(re.findall(r"(?m)^\d{1,2}\.\d ", t)),
            "status_labels": re.findall(r'- "([A-Z_]+)":', t),
            "registry_fields": re.findall(r"(?m)^([a-z_]+):(?: \[\])?$", t),
            "coverage_metrics": len(re.findall(r"(?m)^\d{1,2}\. [^\n]+: ", t.split("10.2 최종 커버리지 지표")[1].split("---")[0])),
            "phases": re.findall(r"(?m)^PHASE ([A-J]) — ", t),
            "deliverables": len(re.findall(r"(?m)^\d{1,2}\. .+\.$", t.split("15. 최종 제출물")[1].split("---")[0])),
            "forbidden_items": len(re.findall(r"(?m)^- .+것$", t)),
        }
    return out, partc


# ---------------------------------------------------------------- formula extraction from spec

FORMULA_RX = re.compile(r"[=≤≥≈×÷·√Σ∑∫]|\b(?:log|exp|sqrt|sin|cos|mod|floor|ceil|round)\s*\(|\d\s*/\s*\d|\^|\bdB\b|LUFS|BPM")


def spec_formulas(partc: str, spec213_text: str | None):
    out = []
    for i, line in enumerate(partc.split("\n"), 1):
        s = line.strip()
        if not s:
            continue
        hits = FORMULA_RX.findall(s)
        if ("=" in s or "≤" in s or "≥" in s or "·" in s) and len(hits) >= 1 and re.search(r"\d", s):
            out.append({"id": f"SF-C{i:03d}", "source": "master.txt PART C", "line": i,
                        "text": s[:600], "symbols": sorted(set(hits))})
    return out


# ---------------------------------------------------------------- python function extraction

MATH_CALL_RX = re.compile(
    r"\b(np|numpy|math|scipy|signal|sf|cmath|mpmath|Fraction|F|Q)\.(\w+)")
MATH_NAMES = {
    "fft", "rfft", "irfft", "ifft", "stft", "istft", "log10", "log", "log2", "exp", "sqrt", "sin", "cos",
    "tan", "arctan2", "atan2", "hypot", "convolve", "correlate", "lfilter", "sosfilt", "sosfiltfilt",
    "filtfilt", "butter", "resample_poly", "resample", "hilbert", "welch", "spectrogram", "dot", "matmul",
    "linalg", "lstsq", "solve", "svd", "eig", "polyfit", "interp", "cumsum", "diff", "mean", "std", "var",
    "median", "percentile", "quantile", "argmax", "argmin", "corrcoef", "histogram", "unwrap", "angle",
    "abs", "floor", "ceil", "pi", "hann", "hanning", "kaiser", "get_window", "freqz", "sosfreqz",
    "group_delay", "find_peaks", "medfilt", "fftconvolve", "upfirdn", "bilinear", "tf2sos", "zpk2sos",
}
DOMAIN_RULES = [
    ("loudness_dynamics", r"lufs|loud|rms|peak|crest|gain|db\b|_db|dbfs|compress|limit|clip|dither|quant|lra|k.?weight|true_?peak|level|headroom|envelope"),
    ("pitch_harmony", r"pitch|f0|yin|midi|note|cent|chord|key|scale|harmon|formant|chroma|semitone|tuning|partial|vowel|interval|transpos"),
    ("time_rhythm", r"tempo|bpm|beat|bar|grid|onset|transient|swing|tick|warp|align|delay|lag|phase|stretch|retime|time|clock|meter|pulse|groove|rhythm|offset|sample_?off"),
    ("spectral", r"fft|stft|spectr|band|filter|freq|cqt|wavelet|mel|bark|octave|centroid|flux|flat|rolloff|mask|eq\b|_eq|eq_|bandwidth|resonan|notch|biquad|sos"),
    ("spatial_channel", r"stereo|mono|mid|side|width|corr|polarity|pan|channel|downmix|spatial|imag"),
    ("numeric_optimization", r"optim|solve|solver|lp\b|milp|cp.?sat|dynamic|dp\b|pareto|constraint|lstsq|matrix|rational|fraction|error|bound|uncert|sensitiv|robust|stab|interp|fit|regress|search|knapsack|score|cost"),
]
NONMATH_RULES = [
    ("codec_io", r"decode|encode|read|write|wav|flac|mp3|m4a|aac|ogg|opus|ffmpeg|ffprobe|pcm|riff|header|codec|audio_file|load|save"),
    ("integrity_security", r"sha|hash|digest|sign|verify|lock|integrity|hmac|crypt|seal|seccomp|sandbox|receipt|attest|manifest"),
    ("stems_multitrack", r"stem|track|multitrack|mixdown|bus|session"),
    ("history_recovery", r"history|undo|restore|recover|vault|backup|checkpoint|journal|resume|rollback"),
    ("candidates_review", r"candidate|review|approve|approval|veto|reject|accept|compare|ab\b|listen|audition|vote|decision|judge"),
    ("render_automation", r"render|bounce|automation|export|mix"),
    ("host_daw", r"reaper|daw|lua|vst|lv2|au\b|jsfx|host|plugin|clap|rpp"),
    ("gui_web", r"html|gui|qt|tk|widget|window|page|web|ui\b|_ui|button|browser|studio|desktop|render_html"),
    ("report_logging", r"report|log|ledger|summary|csv|json|table|markdown|record|trace|inventory|catalog"),
    ("state_filesystem", r"path|file|dir|zip|tmp|temp|state|cache|config|setting|env"),
    ("errors_validation", r"error|fail|raise|check|valid|assert|require|guard|need|contract|policy|schema"),
    ("testing", r"test|fixture|demo|synth|example|mock"),
]


def classify(name: str, doc: str, src: str, math_calls: list[str]):
    hay = f"{name} {doc}".lower()
    domains = [d for d, rx in DOMAIN_RULES if re.search(rx, hay)]
    if not domains and math_calls:
        hay2 = (hay + " " + " ".join(math_calls)).lower()
        domains = [d for d, rx in DOMAIN_RULES if re.search(rx, hay2)]
    nonmath = [d for d, rx in NONMATH_RULES if re.search(rx, hay)]
    return domains, nonmath


def py_functions(root: Path, rel: str, text: str):
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return [], f"SyntaxError: {e}"
    lines = text.split("\n")
    out = []

    def walk(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qn = f"{prefix}{ch.name}"
                seg = "\n".join(lines[ch.lineno - 1: (ch.end_lineno or ch.lineno)])
                doc = (ast.get_docstring(ch) or "").split("\n")[0][:200]
                calls = sorted({f"{m.group(1)}.{m.group(2)}" for m in MATH_CALL_RX.finditer(seg)
                                if m.group(2) in MATH_NAMES or m.group(1) in ("math", "cmath", "mpmath")})
                ops = len(re.findall(r"\*\*|(?<![=!<>])[*/](?!=)|%(?![sdfr(])", seg))
                expr = []
                for ln_no in range(ch.lineno, (ch.end_lineno or ch.lineno) + 1):
                    l = lines[ln_no - 1].strip()
                    if (MATH_CALL_RX.search(l) and re.search(r"[=+\-*/]", l)) or re.search(r"\*\*|10\s*\*\*|20\s*\*\s*np\.log10|np\.log10", l):
                        expr.append({"line": ln_no, "code": l[:240]})
                is_math = bool(calls) or ops >= 3
                dump = ast.dump(ch, annotate_fields=False, include_attributes=False)
                norm = re.sub(r"'[^']*'", "'_'", dump)
                domains, nonmath = classify(ch.name, doc, seg, calls)
                args = [a.arg for a in ch.args.args]
                out.append({
                    "file": rel, "line": ch.lineno, "end_line": ch.end_lineno, "name": ch.name,
                    "qualname": qn, "doc": doc, "args": args, "math_calls": calls, "arith_ops": ops,
                    "is_math": is_math, "math_lines": expr[:25], "domains": domains, "nonmath": nonmath,
                    "body_sha256": sha256_bytes(norm.encode()), "size_lines": (ch.end_lineno or ch.lineno) - ch.lineno + 1,
                })
                walk(ch, qn + ".")
            elif isinstance(ch, ast.ClassDef):
                walk(ch, f"{prefix}{ch.name}.")
    walk(tree, "")
    return out, None


def py_imports(text: str):
    mods = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return mods
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            mods.add(n.module.split(".")[0])
    return mods


def name_refs(text: str):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return Counter()
    c = Counter()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            c[n.id] += 1
        elif isinstance(n, ast.Attribute):
            c[n.attr] += 1
    return c


# ---------------------------------------------------------------- other languages

OTHER_RX = {
    "c": re.compile(r"(?m)^[A-Za-z_][\w\s\*:<>,]*?\b([A-Za-z_]\w*)\s*\([^;{}]*\)\s*(?:const\s*)?\{"),
    "cpp": re.compile(r"(?m)^\s*(?:static\s+|inline\s+|constexpr\s+|virtual\s+)*[A-Za-z_][\w\s\*&:<>,]*?\b([A-Za-z_~]\w*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept\s*)?(?:override\s*)?\{"),
    "hpp": re.compile(r"(?m)^\s*(?:static\s+|inline\s+|constexpr\s+)*[A-Za-z_][\w\s\*&:<>,]*?\b([A-Za-z_~]\w*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept\s*)?\{"),
    "lua": re.compile(r"(?m)^\s*(?:local\s+)?function\s+([\w\.:]+)\s*\("),
    "js": re.compile(r"(?m)(?:function\s+([A-Za-z_$][\w$]*)\s*\(|(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>)"),
}
OTHER_RX["cjs"] = OTHER_RX["js"]
KEYWORDS = {"if", "for", "while", "switch", "return", "catch", "sizeof", "else"}


def other_functions(rel: str, ext: str, text: str):
    rx = OTHER_RX.get(ext)
    if not rx:
        return []
    out = []
    for m in rx.finditer(text):
        name = next((g for g in m.groups() if g), None)
        if not name or name in KEYWORDS:
            continue
        line = text.count("\n", 0, m.start()) + 1
        tail = text[m.end(): m.end() + 1500]
        is_math = bool(re.search(r"\b(sin|cos|log10|log|exp|sqrt|pow|fabs|atan2|M_PI|Math\.\w+)\s*\(|\*\s*[0-9.]+|/\s*[0-9.]+", tail))
        domains, nonmath = classify(name, "", tail, [])
        out.append({"file": rel, "line": line, "name": name, "qualname": name, "language": ext,
                    "is_math": is_math, "domains": domains, "nonmath": nonmath})
    return out


# ---------------------------------------------------------------- main audit

def run(root: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    inv = inventory(root, skip_prefixes=("qa/universal214/", "spec213/", "precision214.py", "native213/", "android213/"))
    original_inv = [r for r in inv]
    counts, partc = spec_counts(root)
    ext_counts = Counter(r["ext"] for r in original_inv)
    line_counts = defaultdict(int)
    for r in original_inv:
        if r["lines"]:
            line_counts[r["ext"]] += r["lines"]

    funcs, other, syntax_errors, imports, refs_all = [], [], [], {}, Counter()
    test_text = []
    module_files = {}
    for r in original_inv:
        p = root / r["path"]
        if r["ext"] == "py":
            t = p.read_text("utf-8", errors="replace")
            fs, err = py_functions(root, r["path"], t)
            if err:
                syntax_errors.append({"file": r["path"], "error": err})
            funcs.extend(fs)
            imports[r["path"]] = sorted(py_imports(t))
            module_files[Path(r["path"]).stem] = r["path"]
            rc = name_refs(t)
            if Path(r["path"]).name.startswith("test_"):
                test_text.append((r["path"], rc))
            refs_all.update(rc)
        elif r["ext"] in OTHER_RX:
            other.extend(other_functions(r["path"], r["ext"], p.read_text("utf-8", errors="replace")))

    # static import reachability from documented entry points
    entry = [r["path"] for r in original_inv if re.match(r"^precision(\d+|_studio)?\.py$", r["path"])]
    entry += ["skills/precision-production/scripts/precision.py"]
    graph = {}
    for path, mods in imports.items():
        graph[path] = sorted({module_files[m] for m in mods if m in module_files and module_files[m] != path})
    # entry scripts insert qa/ and scripts/ on sys.path and import top modules by name
    for e in list(entry):
        t = (root / e).read_text("utf-8", errors="replace") if (root / e).exists() else ""
        for m in re.findall(r"from\s+(\w+)\s+import|import\s+(\w+)", t):
            name = m[0] or m[1]
            if name in module_files:
                graph.setdefault(e, []).append(module_files[name])
    # package-relative 'from finish212 import session212'
    for path in list(graph):
        t = (root / path).read_text("utf-8", errors="replace")
        for pkg, mod in re.findall(r"from\s+(\w+)\s+import\s+(\w+)", t):
            cand = f"qa/{pkg}/{mod}.py"
            if (root / cand).exists():
                graph[path].append(cand)
    reach = set()
    stack = [e for e in entry if (root / e).exists()]
    while stack:
        n = stack.pop()
        if n in reach:
            continue
        reach.add(n)
        stack.extend(graph.get(n, []))

    # test linkage + reference count
    test_index = defaultdict(list)
    for tp, rc in test_text:
        for name in rc:
            test_index[name].append(tp)
    by_hash = defaultdict(list)
    for f in funcs:
        f["referenced_elsewhere"] = refs_all.get(f["name"], 0) > 1 or f["name"].startswith("test")
        f["tests"] = sorted(set(test_index.get(f["name"], [])))[:12]
        f["module_reachable_from_entrypoint"] = f["file"] in reach
        f["is_test"] = Path(f["file"]).name.startswith("test_") or f["name"].startswith("test")
        if f["size_lines"] >= 3:
            by_hash[f["body_sha256"]].append(f"{f['file']}:{f['line']}:{f['qualname']}")
    dup_groups = [v for v in by_hash.values() if len(v) > 1]
    dup_of = {}
    for g in dup_groups:
        for m in g:
            dup_of[m] = g[0]

    # formula registry: every non-test math function -> formula/technology IDs
    formulas = []
    techs = []
    k = 0
    for f in funcs:
        if f["is_test"]:
            continue
        k += 1
        key = f"{f['file']}:{f['line']}:{f['qualname']}"
        entry_row = {
            "technology_id": f"LT{k:05d}",
            "original_source_file": f["file"], "line": f["line"], "original_function": f["qualname"],
            "purpose": f["doc"] or None,
            "kind": "MATH" if f["is_math"] else "NON_MATH",
            "domains": f["domains"] if f["is_math"] else [],
            "non_math_categories": f["nonmath"],
            "mathematical_expressions": f["math_lines"] if f["is_math"] else [],
            "math_calls": f["math_calls"],
            "module_reachable_from_entrypoint": f["module_reachable_from_entrypoint"],
            "name_referenced_elsewhere": f["referenced_elsewhere"],
            "unused_code_path_static": not f["referenced_elsewhere"],
            "tests_referencing_name": f["tests"],
            "duplicate_of": dup_of.get(key) if dup_of.get(key) != key else None,
            "body_sha256": f["body_sha256"],
        }
        techs.append(entry_row)
        if f["is_math"]:
            formulas.append({"formula_id": f"FX{len(formulas)+1:05d}", "technology_id": entry_row["technology_id"],
                             "file": f["file"], "line": f["line"], "function": f["qualname"],
                             "expressions": f["math_lines"], "math_calls": f["math_calls"],
                             "domains": f["domains"], "reachable": f["module_reachable_from_entrypoint"],
                             "tests": f["tests"]})
    for o in other:
        k += 1
        techs.append({"technology_id": f"LT{k:05d}", "original_source_file": o["file"], "line": o["line"],
                      "original_function": o["qualname"], "language": o["language"],
                      "kind": "MATH" if o["is_math"] else "NON_MATH", "domains": o["domains"] if o["is_math"] else [],
                      "non_math_categories": o["nonmath"], "module_reachable_from_entrypoint": None,
                      "tests_referencing_name": [], "duplicate_of": None})
        if o["is_math"]:
            formulas.append({"formula_id": f"FX{len(formulas)+1:05d}", "technology_id": f"LT{k:05d}",
                             "file": o["file"], "line": o["line"], "function": o["qualname"], "expressions": [],
                             "domains": o["domains"], "reachable": None, "tests": []})

    _sp = SPEC213 or (root / "spec213/universal_audio_spec_KO.txt")
    spec_t = _sp.read_text("utf-8") if _sp.exists() else None
    sformulas = spec_formulas(partc, spec_t)

    summary = {
        "version": VERSION,
        "scope": "MEASURED_FROM_PACKAGE_FILES; static analysis — reachability and reference counts are approximate (name-based) and are NOT execution evidence",
        "files_total": len(original_inv),
        "files_by_extension": dict(ext_counts.most_common()),
        "lines_by_extension": dict(sorted(line_counts.items(), key=lambda kv: -kv[1])),
        "android_sources_found": sum(1 for r in original_inv if re.search(r"android|\.kt$|\.java$|gradle|AndroidManifest", r["path"], re.I)),
        "spec": counts,
        "python_functions_total": len(funcs),
        "python_functions_non_test": sum(1 for f in funcs if not f["is_test"]),
        "python_test_functions": sum(1 for f in funcs if f["is_test"]),
        "python_syntax_errors": syntax_errors,
        "other_language_functions": dict(Counter(o["language"] for o in other)),
        "technologies_registered_legacy": len(techs),
        "math_technologies": sum(1 for t in techs if t["kind"] == "MATH"),
        "non_math_technologies": sum(1 for t in techs if t["kind"] == "NON_MATH"),
        "formulas_from_source": len(formulas),
        "formulas_from_spec_partc": len(sformulas),
        "math_by_domain": dict(Counter(d for t in techs if t["kind"] == "MATH" for d in (t["domains"] or ["unclassified"]))),
        "non_math_by_category": dict(Counter(d for t in techs if t["kind"] == "NON_MATH" for d in (t["non_math_categories"] or ["unclassified"]))),
        "modules_reachable_from_entrypoints": len(reach),
        "python_modules": len(imports),
        "entrypoints": sorted(e for e in entry if (root / e).exists()),
        "functions_in_unreachable_modules_non_test": sum(1 for f in funcs if not f["is_test"] and not f["module_reachable_from_entrypoint"]),
        "functions_never_referenced_non_test": sum(1 for f in funcs if not f["is_test"] and not f["referenced_elsewhere"]),
        "functions_without_any_test_reference_non_test": sum(1 for f in funcs if not f["is_test"] and not f["tests"]),
        "duplicate_implementation_groups": len(dup_groups),
        "functions_in_duplicate_groups": sum(len(g) for g in dup_groups),
        "third_party_imports": dict(Counter(m for mods in imports.values() for m in mods
                                            if m in {"numpy", "scipy", "soundfile", "mido", "cryptography", "pyloudnorm",
                                                     "sklearn", "mpmath", "ortools", "PyQt5", "librosa", "packaging", "pedalboard", "tkinter"}).most_common()),
    }
    (out / "inventory.json").write_text(json.dumps(original_inv, ensure_ascii=False, indent=0), "utf-8")
    (out / "audit_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), "utf-8")
    (out / "legacy_technology_ledger.json").write_text(json.dumps(techs, ensure_ascii=False), "utf-8")
    (out / "formula_ledger_source.json").write_text(json.dumps(formulas, ensure_ascii=False), "utf-8")
    (out / "formula_ledger_spec.json").write_text(json.dumps(sformulas, ensure_ascii=False, indent=1), "utf-8")
    (out / "duplicate_groups.json").write_text(json.dumps(dup_groups, ensure_ascii=False, indent=1), "utf-8")
    (out / "import_graph.json").write_text(json.dumps({"entrypoints": entry, "reachable": sorted(reach), "imports": imports}, ensure_ascii=False), "utf-8")
    with open(out / "legacy_technology_ledger.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["technology_id", "kind", "file", "line", "function", "domains", "non_math", "reachable_module", "referenced", "tests", "duplicate_of"])
        for t in techs:
            w.writerow([t["technology_id"], t["kind"], t["original_source_file"], t["line"], t["original_function"],
                        ";".join(t.get("domains") or []), ";".join(t.get("non_math_categories") or []),
                        t.get("module_reachable_from_entrypoint"), t.get("name_referenced_elsewhere"),
                        len(t.get("tests_referencing_name") or []), t.get("duplicate_of") or ""])
    return summary


if __name__ == "__main__":
    # usage: audit.py PACKAGE_ROOT OUT_DIR [SPEC213_TEXT]
    root = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]).resolve()
    if len(sys.argv) > 3:
        SPEC213 = Path(sys.argv[3]).resolve()
    s = run(root, out)
    print(json.dumps({k: v for k, v in s.items() if k not in ("spec",)}, ensure_ascii=False, indent=1))
    print(json.dumps(s["spec"], ensure_ascii=False, indent=1)[:4000])

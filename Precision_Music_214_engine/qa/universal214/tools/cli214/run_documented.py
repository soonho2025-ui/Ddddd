"""Run the legacy package's own documented command lines on this machine and record, per command, every package
function it entered (Python profile hook) and the native/JS code it built or ran (gcov / V8, natcov214).

usage: run_documented.py PKG OUT_DIR [--timeout S] [--jobs N] [--only N,N,...] [--list]
                         [--kinds script,module,inline,example,smoke,late] [--also N,N,...] [--rerun-timeout S]
                         [--discover-timeout S]

PKG is the original package folder (read only). The documentation's commands are run block by block: a block is one
fenced code block of a Markdown file (or, for commands written in running text, one paragraph), the unit a person
runs in order. Every block runs in its own fresh copy of PKG (OUT_DIR/blocks/<k>/pkg), as the documentation asks
("예제를 실행하려면 새 폴더 이름을 사용한다", "압축을 풀고 최상위 폴더에서 실행한다"), so chains such as "make the
example, then run it" stay in order and no block sees another block's files. HOME and TMPDIR are inside the block's
folder. A command is run exactly as documented: the documented interpreter flags (-I -B), the documented working
folder (the document's own folder or the package root, whichever holds the script) and the documented arguments.
Commands whose arguments are placeholders (HASH, PIN, $VAR, /absolute/..., <file>, non-ASCII names, ...) are listed
with the placeholder and not run. Nothing in PKG is changed. Blocks run N at a time (--jobs, default 1).

Output: OUT_DIR/runs.json  [{n, block, docs, same_as, interp, flags, script, args, cwd, rc, success, seconds, ...}]
        OUT_DIR/entered/<n>.json  [[file, co_firstlineno, co_qualname], ...]  (package-relative)
        OUT_DIR/natcov/<n>/       natcov214 output of that command (compiles, gcda, V8 coverage)
        OUT_DIR/blocks/<k>/       what the block's commands wrote (files equal to the package's are removed after the
                                  block, so only new or changed files stay)
A command counts as completed when its exit status is 0 or a status its documentation names as a completed result
(DOCUMENTED_STATUS below, with the document lines that say so); argparse usage errors never count.

Command kinds (numbered in this order: the script commands keep their numbers 0..k-1 whatever else is parsed):
  script   python/node SCRIPT.py|.js|.cjs ARGS        (the first kind; the default --kinds)
  module   [VAR=value ...] python [flags] -m MODULE ARGS   (unittest runs of the package's own test modules, and
           package modules run as programs); the working folder is the fence's documented `cd` folder, otherwise the
           document's folder or the first parent from which every named module (and unittest discover folder)
           resolves, with the documented PYTHONPATH ($PWD is that folder); identical commands run once
  inline   [VAR=value ...] python [flags] -c CODE      (code given in the documentation; folder chosen the same way
           from the package modules the code imports; code that imports no package module is not run)
  example  the fenced ```python blocks of one document, run in document order in one interpreter (tools/cli214/
           run_example.py; folder chosen from the imports of all of them, with the PYTHONPATH the document exports)
  smoke    the request-example scripts the documents name without a command line ("Examples in `scripts/
           test_batch51_smoke.py`", "See `scripts/test_batch52_smoke.py`", "실행 예시는 `scripts/test_batch49_smoke.py`"),
           one block each, run from the package root as `python -B SCRIPT OUT` (OUT, the route report the scripts write,
           is a file of the command's profile folder) by tools/cli214/run_routes.py, which keeps every route call
           (review_cli.run / desktop_session.run) as a unit judged by the script's own verdicts; a script that a
           documented command line already runs is listed with that command's number and not run again
  late     the command lines whose program an earlier documented command writes (the installer archive of
           install201.md, the installed launcher of platform194.md): tools/cli214/late214.py, numbered after every
           other kind, one block per document, values derived and declared, never-run lines kept with the reason
A block selected by --kinds (it has a command of a selected kind) or by --also (one of its command numbers) runs
whole, every runnable command of it in document order. Unit evidence: when a command does not complete, the
functions entered inside the unit tests (or example fences, or route calls) that passed still count (evidence "passed_tests"; see
pm214_cliprof_hook.py); a completed command counts everything its processes entered (evidence "all")."""
import collections
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import derive214
import late214

HERE = os.path.dirname(os.path.abspath(__file__))
NATCOV_LIB = os.path.join(os.path.dirname(HERE), "natcov214")

# exit statuses the package documents as completed results (besides 0), per script
DOCUMENTED_STATUS = {
    "precision212.py": ({3}, "START_HERE_KO.md:13, qa/README.md:11, qa/finish212/README_KO.md:14 (정상 보류는 종료 코드 3)"),
    "precision211.py": ({2, 3}, "START_HERE_KO.md:20 (합성 세션의 정상 보류 코드는 3); qa/research/README_KO.md:24-27 "
                                "(2 기각, 3 정상적으로 검토 자료를 생성)"),
    "precision_studio.py": ({2, 3}, "START_HERE_KO.md:35/53; qa/revision/README_KO.md:13, 21-24 (2 기각 조건 발견, 3 검토 "
                                    "기록을 만들고 근거가 남음)"),
    "precision205.py": ({2, 3}, "START_HERE_KO.md:65; qa/contract205/README_KO.md:13 (3 보류된 정상 보고서, 2 위반을 "
                                "찾아 보고서를 저장)"),
    "daw212.py": ({3}, "qa/finish212/daw212_KO.md:9-12, 80-84 (--demo kit은 합성 진단 준비; PREPARED·HOLD는 종료 "
                       "코드 3, REJECT는 2)"),
    "stems212.py": ({2, 3}, "qa/finish212/stems212_KO.md:21 (일반 실행의 정상 종료 코드는 후보 기각 시 2, 보류 또는 "
                            "검토 전용 시 3); --verify는 19줄대로 0만 성공"),
    "audition210.py": ({2, 3}, "qa/revision/README_KO.md:19-24 (같은 문서 51줄의 --out 생성 명령: 2 기각 조건 또는 추가 "
                               "효과 검사 문제, 3 검토 기록을 만들고 근거가 남음; qa/audition210.py:201도 원래 검토의 "
                               "HOLD가 남으면 3); --verify는 53줄의 재현성 확인이라 0만 성공"),
}
# documented codes that do not apply to some argument of the same script (the document gives that mode its own code)
DOCUMENTED_STATUS_NOT_FOR = {"stems212.py": ("--verify", "qa/finish212/stems212_KO.md:19 (--verify는 재현에 성공한 "
                                                         "경우만 종료 코드 0)"),
                             "audition210.py": ("--verify", "qa/revision/README_KO.md:53 (--verify는 이전 Listen210.zip의 "
                                                            "재현성 확인, REPLAY MATCH는 종료 코드 0)")}


def documented_status(script, args):
    """(codes, why) the documents give the script's command as a normal end; none for an argument they exclude."""
    base = os.path.basename(script)
    codes, why = DOCUMENTED_STATUS.get(base, (set(), None))
    nf = DOCUMENTED_STATUS_NOT_FOR.get(base)
    if nf and nf[0] in (args or "").split():
        return set(), None
    return codes, why
# documented commands that open an interactive window and wait for the person (no completion without them)
INTERACTIVE = {("qa/studio204.py", ""): "opens the desktop window of the synthetic lab and waits for the person "
                                        "(qa/studio204.md: 예제를 선택하고 예제 실행)",
               ("qa/finish212/desktop212.py", ""): "opens the local review window and waits for the person "
                                                   "(qa/finish212/README_KO.md:14)"}
PLACEHOLDER = re.compile(
    r"(^|[^A-Za-z])(HASH|PIN|SHA256|REQUEST|REVIEW|RECEIPT|SESSION|ORIGINAL_WAV|SOURCE_PIN|BASE_PIN|BASE_HASH|USER_HASH|"
    r"REVIEWER_HASH|RESULT_HASH|REQUEST_HASH|REQUEST_SHA256|PLAN_PIN|INSTALL_DIR|PROJECT_ROOT|PRIVATE_PROJECT|NEW_RESULT|"
    r"INDEX_SHA256|ORIGINAL_SHA256|MANIFEST_SHA256|CONTRACT_SHA256|HISTORICAL_HASH|H0|H1|H2)($|[^A-Za-z])")
CMD = re.compile(r"(?:^|[\s`(;&|>$])(python3?|node)((?:\s+-[A-Za-z]+)*)\s+(\"[^\"]+\"|'[^']+'|[^\s`|;&]+\.(?:py|cjs|js)\b)"
                 r"([^`\n|;&]*)")
RUN_EXAMPLE = os.path.join(HERE, "run_example.py")
RUN_ROUTES = os.path.join(HERE, "run_routes.py")
# a request-example script named in running text: `scripts/test_batch52_smoke.py`, `test_batch59_transaction.py`
SMOKE_REF = re.compile(r"`(?:[^`\s]*/)?(test_batch\d+_\w+\.py)`")
SMOKE_ADAPTATION = ("the documents name the script as the routes' examples without a command line: it runs as "
                    "`python -B SCRIPT OUT` from the package root (OUT, the route report that the scripts which write one "
                    "take as their only argument, is a file of the command's profile folder; the other scripts ignore it)")
ENV_ASSIGN = r"[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"]*\"|'[^']*'|[^\s`\"';&|]+)"
# a Korean particle attached to the last argument of a command written in running text ("python -B qa/run197.py
# cases.json으로 신규 시험을, python -B qa/regress197.py prior.json으로 ... 실행한다"): the command ends before it
PARTICLE = re.compile(r"(?<=[A-Za-z0-9_.)\]\"'/])(?:으로|로|를|을|에서|에|의|와|과|는|은|이|가|도|만|까지|부터)(?=[\s,.;:)]|$)")
# the VAR=value assignments written right before a command's interpreter (`A=1 B="$PWD/x" python ...`)
ENV_PREFIX = re.compile(r"(?:^|(?<=[\s`(;&|]))((?:" + ENV_ASSIGN + r"\s+)+)$")
PYCMD = re.compile(r"(?:^|(?<=[\s`(;&|]))((?:" + ENV_ASSIGN + r"\s+)*)(python3?)((?:\s+-[A-Za-z]+)*?)\s+-(m|c)(?=\s)")
FENCE_PY = {"python", "py", "python3"}
# documented interpreter flags kept for module / inline commands
PY_FLAGS = {"-B", "-I", "-E", "-s", "-u", "-O"}
# environment a documented command may not set (the run's own folders, interpreter and loader, the engine's hooks)
ENV_DENY = {"PATH", "HOME", "TMPDIR", "TMP", "TEMP", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONEXECUTABLE", "PYTHONUSERBASE",
            "PYTHONINSPECT", "PYTHONSAFEPATH", "DISPLAY", "XAUTHORITY", "SHELL"}
ENV_DENY_PREFIX = ("LD_", "DYLD_", "PM214_", "PM5_")
UT_VALUE_OPTS = {"-k", "--durations"}


def parse_docs(pkg, late=None):
    """Documented command instances of every Markdown file of the package, in document order (START_HERE_KO.md first).
    Each has the block it belongs to (its fenced code block, or its paragraph for commands in running text) and the
    other document lines that give the same command (same_as). In running text a command ends at a Korean particle
    attached to its last argument (PARTICLE); the commands written after it on the same line are appended to `late`
    (numbered after every other kind, so that the numbers of the commands read before stay the same)."""
    mds = []
    for d, ds, fs in os.walk(pkg):
        ds.sort()
        for f in sorted(fs):
            if f.endswith(".md"):
                mds.append(os.path.relpath(os.path.join(d, f), pkg))
    mds.sort(key=lambda p: (p != "START_HERE_KO.md", p.count("/"), p))
    out = []
    for md in mds:
        try:
            lines = open(os.path.join(pkg, md), encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        fence = para = None
        fence_cd, fence_env = None, {}
        for ln, line in enumerate(lines, 1):
            st = line.strip()
            if st.startswith(("```", "~~~")):
                fence = None if fence else ln
                para = None
                fence_cd, fence_env = None, {}
                continue
            if fence is None:
                if not st:
                    para = None
                    continue
                if para is None:
                    para = ln
            else:
                # a fence is one shell session: its `cd` and `export` lines hold for the commands written after them
                mcd = re.match(r"cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)\s*(?:&&|;|$)", st)
                if mcd:
                    fence_cd = mcd.group(1).strip("\"'")
                if st.startswith("export "):
                    for w in shell_words(st[len("export "):]) or []:
                        if "=" in w:
                            k, v = w.split("=", 1)
                            fence_env[k] = v
            for m in CMD.finditer(line):
                interp, flags, script, rest = m.group(1), m.group(2).split(), m.group(3).strip("\"'"), m.group(4)
                rest = rest.split(" #")[0].strip()
                tail = None
                mp = PARTICLE.search(rest) if fence is None else None
                if mp:
                    rest, tail = rest[:mp.start()].strip(), rest[mp.start():]
                env = {}
                pre = ENV_PREFIX.search(line[:m.start(1)])
                for w in (shell_words(pre.group(1)) or []) if pre else []:
                    if "=" in w:
                        k, v = w.split("=", 1)
                        env[k] = v
                out.append({"interp": interp, "flags": flags, "script": script, "args": rest,
                            "docs": ["%s:%d" % (md, ln)], "block": "%s:%d" % (md, fence or para),
                            "kind": "script", "line": ln, "pos": m.start(), "fence_cd": fence_cd,
                            "fence_env": dict(fence_env), "env": env})
                while tail and late is not None:
                    m2 = CMD.search(tail)
                    if not m2:
                        break
                    rest2 = m2.group(4).split(" #")[0].strip()
                    mp2 = PARTICLE.search(rest2)
                    tail = rest2[mp2.start():] if mp2 else None
                    late.append({"interp": m2.group(1), "flags": m2.group(2).split(), "args":
                                 rest2[:mp2.start()].strip() if mp2 else rest2,
                                 "script": m2.group(3).strip("\"'"), "docs": ["%s:%d" % (md, ln)],
                                 "block": "%s:%d" % (md, para), "kind": "script", "line": ln,
                                 "pos": m.start() + 1 + len(late), "fence_cd": None, "fence_env": {}, "env": {},
                                 "late": True})
    where = {}
    for c in out:
        where.setdefault((c["interp"], c["script"], c["args"]), []).append(c["docs"][0])
    for c in out:
        c["same_as"] = [d for d in where[(c["interp"], c["script"], c["args"])] if d != c["docs"][0]]
    return out


def resolve(pkg, cmd):
    """(working folder relative to pkg, script path) or None: the documented script, relative to the document's own
    folder or one of its parents up to the package root."""
    s = cmd["script"]
    if s.startswith("$") or "\\" in s:
        return None
    if cmd.get("fence_cd"):
        # after the fence's `cd` the script is relative to that folder (from the package root, else the document's)
        for b in ("", os.path.dirname(cmd["docs"][0].rsplit(":", 1)[0])):
            base = os.path.normpath(os.path.join(b, cmd["fence_cd"]))
            base = "" if base == "." else base
            p = os.path.normpath(os.path.join(pkg, base, s))
            if (not base.startswith("..") and os.path.isdir(os.path.join(pkg, base)) and p.startswith(pkg + os.sep)
                    and os.path.isfile(p)):
                return base, p
        return None
    for d in cmd["docs"]:
        base = os.path.dirname(d.rsplit(":", 1)[0])
        while True:
            p = os.path.normpath(os.path.join(pkg, base, s))
            if p.startswith(pkg + os.sep) and os.path.isfile(p):
                return base, p
            if not base:
                break
            base = os.path.dirname(base)
    return None


def placeholders(toks):
    return [t for t in toks if t.startswith(("$", "/", "<", "~")) or t == "..." or PLACEHOLDER.search(t)
            or re.search(r"[^\x00-\x7f]", t)]


def doc_files(pkg):
    """The package's Markdown files in the order the commands are numbered (START_HERE_KO.md first)."""
    mds = []
    for d, ds, fs in os.walk(pkg):
        ds.sort()
        for f in sorted(fs):
            if f.endswith(".md"):
                mds.append(os.path.relpath(os.path.join(d, f), pkg))
    mds.sort(key=lambda p: (p != "START_HERE_KO.md", p.count("/"), p))
    return mds


def shell_words(s):
    """The words of a shell command line up to its first unquoted control operator (; & | < > ( )), quotes removed,
    comments dropped; None when its quoting is unbalanced."""
    lx = shlex.shlex(s, posix=True, punctuation_chars=";&|<>()")
    lx.whitespace_split = True
    out = []
    try:
        for t in lx:
            if t and all(ch in ";&|<>()" for ch in t):
                break
            out.append(t)
    except ValueError:
        return None
    return out


def _logical_lines(lines, a, b):
    """(1-based number of the first line, text) for lines a..b-1 (0-based), backslash continuations joined."""
    out, buf, first = [], "", None
    for i in range(a, b):
        t = lines[i].rstrip()
        if first is None:
            first = i + 1
        if t.endswith("\\"):
            buf += t[:-1] + " "
            continue
        out.append((first, buf + t))
        buf, first = "", None
    if buf:
        out.append((first, buf))
    return out


def _py_commands(text):
    """module / inline commands in one command line: [VAR=value ...] python [flags] -m MODULE ARGS | -c CODE ARGS."""
    out = []
    for m in PYCMD.finditer(text):
        kind = "module" if m.group(4) == "m" else "inline"
        envw = shell_words(m.group(1)) if m.group(1).strip() else []
        c = {"kind": kind, "interp": m.group(2), "flags": m.group(3).split(), "pos": m.start(),
             "text": text[m.start():].strip()[:400],
             "env": dict(w.split("=", 1) for w in (envw or []) if "=" in w)}
        rest = shell_words(text[m.end():])
        if not rest:
            c["skip"] = "arguments could not be split"
            rest = [text[m.end():].strip()[:200]]
        if kind == "module":
            c["module"], c["argv_args"] = rest[0], rest[1:]
        else:
            c["code"], c["argv_args"] = rest[0], rest[1:]
        c["args"] = " ".join(shlex.quote(a) for a in c["argv_args"])
        out.append(c)
    return out


def parse_extras(pkg):
    """The module, inline and example commands of every Markdown file, in document order (module docstring). Block
    keys are the ones parse_docs uses (the fence's first line, or the paragraph's), so a fence's module command runs
    in the same block as its script commands; a document's fenced Python examples form one block of their own."""
    out = []
    for md in doc_files(pkg):
        try:
            lines = open(os.path.join(pkg, md), encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        doc_env, doc_cd, pyf = {}, None, []
        i, n, para = 0, len(lines), None
        while i < n:
            st = lines[i].strip()
            if st.startswith(("```", "~~~")):
                info = st[3:].strip().lower()
                j = i + 1
                while j < n and not lines[j].strip().startswith(("```", "~~~")):
                    j += 1
                if info in FENCE_PY:
                    pyf.append({"line": i + 1, "code": "\n".join(lines[i + 1:j]), "env": dict(doc_env), "cd": doc_cd})
                else:
                    fence_env, fence_cd = {}, None
                    for ln, text in _logical_lines(lines, i + 1, j):
                        t = text.strip()
                        if not t or t.startswith("#"):
                            continue
                        mcd = re.match(r"cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)\s*(?:&&|;)?\s*", t)
                        if mcd:
                            fence_cd = doc_cd = mcd.group(1).strip("\"'")
                            t = t[mcd.end():]
                            if not t:
                                continue
                        if t.startswith("export "):
                            for w in shell_words(t[len("export "):]) or []:
                                if "=" in w:
                                    k, v = w.split("=", 1)
                                    fence_env[k] = doc_env[k] = v
                            continue
                        for c in _py_commands(t):
                            c.update(docs=["%s:%d" % (md, ln)], block="%s:%d" % (md, i + 1), fence_cd=fence_cd,
                                     fence_env=dict(fence_env), line=ln)
                            out.append(c)
                i, para = j + 1, None
                continue
            if not st:
                i, para = i + 1, None
                continue
            if para is None:
                para = i + 1
            line = lines[i]
            texts = [line.strip()] if re.match(r"( {4,}|\t)", line) else re.findall(r"`([^`]+)`", line)
            for text in texts:
                for c in _py_commands(text):
                    c.update(docs=["%s:%d" % (md, i + 1)], block="%s:%d" % (md, para), fence_cd=None, fence_env={},
                             line=i + 1)
                    out.append(c)
            i += 1
        if pyf:
            out.append({"kind": "example", "interp": "python", "flags": ["-B"], "docs": ["%s:%d" % (md, f["line"])
                                                                                         for f in pyf],
                        "block": "%s:examples" % md, "line": pyf[0]["line"], "pos": 0,
                        "fences": [{"line": f["line"], "code": f["code"]} for f in pyf],
                        "fence_env": pyf[-1]["env"], "fence_cd": pyf[0]["cd"],
                        "args": "%d fenced Python example(s)" % len(pyf), "text": "examples of %s" % md})
    return out


def parse_smoke(pkg):
    """The request-example scripts the documents name in running text (SMOKE_REF), one command each, in the order of
    their first mention (every mention listed in docs); a script found more than once in the package is not run."""
    found, order = {}, []
    for md in doc_files(pkg):
        try:
            lines = open(os.path.join(pkg, md), encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            for m in SMOKE_REF.finditer(line):
                if m.group(1) not in found:
                    found[m.group(1)] = []
                    order.append(m.group(1))
                if "%s:%d" % (md, i + 1) not in found[m.group(1)]:
                    found[m.group(1)].append("%s:%d" % (md, i + 1))
    files = {}
    for d, ds, fs in os.walk(pkg):
        ds[:] = sorted(x for x in ds if x not in ("__pycache__", ".git"))
        for f in fs:
            if f in found:
                files.setdefault(f, []).append(os.path.relpath(os.path.join(d, f), pkg))
    out = []
    for name in order:
        hits = sorted(files.get(name, []))
        c = {"kind": "smoke", "interp": "python", "flags": ["-B"], "docs": found[name], "block": "smoke:" + name,
             "line": 0, "pos": 0, "script": name, "script_rel": hits[0] if len(hits) == 1 else name, "cwd": "",
             "args": "", "adaptation": SMOKE_ADAPTATION, "text": "request examples of " + name}
        if len(hits) != 1:
            c["skip"] = "example script %s" % ("not in the package" if not hits else
                                               "found %d times in the package: %s" % (len(hits), ", ".join(hits)))
        out.append(c)
    return out


def _system_names():
    """found(name): whether this interpreter finds the top-level module name outside the engine's own folder (built in,
    frozen, standard library, installed packages): an import of such a name is not a package import."""
    import importlib.machinery
    paths = [p for p in sys.path if p and os.path.realpath(p) != HERE]
    cache = {}

    def found(name):
        if name not in cache:
            try:
                cache[name] = (name in sys.builtin_module_names
                               or importlib.machinery.FrozenImporter.find_spec(name) is not None
                               or importlib.machinery.PathFinder.find_spec(name, paths) is not None)
            except (ImportError, ValueError):
                cache[name] = False
        return cache[name]
    return found


def package_modules(pkg):
    """Top-level module names that the package itself provides (a .py file or a folder of .py files)."""
    names = set()
    for d, ds, fs in os.walk(pkg):
        for f in fs:
            if f.endswith(".py"):
                names.add(f[:-3])
                rel = os.path.relpath(d, pkg)
                if rel != ".":
                    names.add(os.path.basename(d))
    return {x for x in names if x.isidentifier()}


def imported_names(code):
    """Dotted module names imported by code (import a.b as c, d / from a.b import c), statement by statement."""
    out = []
    for stmt in re.split(r"[;\n]", code):
        stmt = stmt.strip()
        m = re.match(r"from\s+([\w.]+)\s+import\b", stmt)
        if m and not m.group(1).startswith("."):
            out.append(m.group(1))
            continue
        m = re.match(r"import\s+([\w.,\s]+?)\s*(?:#.*)?$", stmt) or re.match(r"import\s+([\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*)", stmt)
        if m:
            for part in m.group(1).split(","):
                w = part.strip().split()
                if w:
                    out.append(w[0])
    return out


def env_problem(env):
    """Why a documented environment cannot be given to the command as written, or None."""
    for k, v in env.items():
        if k in ENV_DENY or k.startswith(ENV_DENY_PREFIX):
            return "the documented command sets %s (the run keeps its own)" % k
        if "$(" in v or "`" in v:
            return "the documented value of %s is computed by a shell command" % k
        for ref in re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", v):
            if ref != "PWD" and ref not in env:
                return "the documented value of %s refers to $%s, which the documentation does not set" % (k, ref)
        ph = placeholders([re.sub(r"\$\{?PWD\}?", "PWD", v)])
        if ph:
            return "the documented value of %s is a placeholder the person fills in (%s)" % (k, ph[0][:80])
    return None


def expand_env(env, cwd_abs):
    """The documented environment with $PWD (and the documentation's own variables) expanded for this folder."""
    out = {}
    for k, v in env.items():
        v = v.replace("${PWD}", cwd_abs).replace("$PWD", cwd_abs)
        for k2 in sorted(env, key=len, reverse=True):
            if k2 != k:
                v = v.replace("${%s}" % k2, env[k2]).replace("$" + k2, env[k2])
        out[k] = v
    return out


def _roots(pkg, cwd_rel, env, extra=()):
    cwd_abs = os.path.join(pkg, cwd_rel)
    roots = [cwd_abs]
    pp = expand_env(env, cwd_abs).get("PYTHONPATH")
    for e in (pp.split(":") if pp else []) + list(extra):
        if e:
            roots.append(os.path.normpath(os.path.join(cwd_abs, e)))
    return roots


def resolves(roots, dotted, as_program=False):
    """Whether a dotted module name (or a unittest name such as module.Class.test) is a module of the package under
    one of roots: a module file for the name or one of its prefixes, or a folder for the whole name (a package; to be
    run as a program it needs a __main__.py)."""
    parts = dotted.split(".")
    for r in roots:
        for k in range(len(parts), 0, -1):
            base = os.path.join(r, *parts[:k])
            if os.path.isfile(base + ".py"):
                return True
            if k == len(parts) and os.path.isdir(base) and (
                    not as_program or os.path.isfile(os.path.join(base, "__main__.py"))):
                return True
    return False


def unittest_targets(args):
    """(discover start folder or None, test names) of `python -m unittest ARGS`."""
    if args and args[0] == "discover":
        pos, start, k = [], None, 1
        while k < len(args):
            a = args[k]
            if a in ("-s", "--start-directory"):
                start, k = args[k + 1] if k + 1 < len(args) else ".", k + 2
                continue
            if a in ("-p", "--pattern", "-t", "--top-level-directory"):
                k += 2
                continue
            if not a.startswith("-"):
                pos.append(a)
            k += 1
        return (start or (pos[0] if pos else ".")), []
    names, k = [], 0
    while k < len(args):
        a = args[k]
        if a in UT_VALUE_OPTS:
            k += 2
            continue
        if not a.startswith("-"):
            names.append(a)
        k += 1
    return (None if names else "."), names


def cwd_candidates(pkg, c):
    """Working folders to try, in order: the fence's documented cd folder (from the package root, then from the
    document's folder) when there is one, else the document's folder and its parents up to the package root."""
    base = os.path.dirname(c["docs"][0].rsplit(":", 1)[0])
    if c.get("fence_cd"):
        for b in ("", base):
            p = os.path.normpath(os.path.join(b, c["fence_cd"]))
            p = "" if p == "." else p
            if not p.startswith("..") and os.path.isdir(os.path.join(pkg, p)):
                return [p]
        return []
    out = []
    while True:
        out.append(base)
        if not base:
            break
        base = os.path.dirname(base)
    return out


# the PYTHONPATH the package's qa documents give for qa modules, from the package root
QA_PYTHONPATH = ("qa:skills/precision-production/scripts:qa/compat",
                 "qa/revision/intent210.md:63, qa/revision/vst210.md:68, qa/finish212/pulse212_KO.md:86, "
                 "qa/finish212/web212_KO.md:52")


def _py_folders(pkg):
    out = []
    for d, ds, fs in os.walk(pkg):
        ds.sort()
        if any(f.endswith(".py") for f in fs):
            out.append(os.path.relpath(d, pkg))
    return ["" if x == "." else x for x in out]


def resolve_extra(pkg, c, pkg_names, system_found):
    """Set c["cwd"] and c["script_rel"] (and, when the folder or the path is not written next to the command,
    c["cwd_note"] / c["adaptation"]), or c["skip"] with the reason."""
    env = dict(c.get("fence_env") or {})
    env.update(c.get("env") or {})
    c["env_documented"] = env
    if "skip" in c:
        return
    why = env_problem(env)
    if why:
        c["skip"] = why
        return
    kind = c["kind"]
    extra = []
    if kind == "module":
        c["script_rel"] = "-m " + c["module"]
        ph = placeholders(c["argv_args"])
        if ph:
            c["skip"] = "documented placeholder argument(s): " + " ".join(ph)[:200]
            return
    else:
        if kind == "inline":
            c["script_rel"] = "-c"
            codes = [c["code"]]
        else:
            c["script_rel"] = "examples:" + c["docs"][0].rsplit(":", 1)[0]
            keep, dropped = [], []
            for f in c["fences"]:
                miss = [v for v in re.findall(r"os\.environ\[\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']\s*\]", f["code"])
                        if v not in env]
                if miss:
                    dropped.append({"line": f["line"], "why": "needs the environment variable %s, which the person "
                                                              "sets (no documented value)" % ", ".join(miss)})
                else:
                    keep.append(f)
            c["fences"], c["fences_not_run"] = keep, dropped
            if not keep:
                c["skip"] = "every fenced example needs environment values the person sets: " + \
                            "; ".join("line %d %s" % (d["line"], d["why"]) for d in dropped)
                return
            c["docs"] = ["%s:%d" % (c["docs"][0].rsplit(":", 1)[0], f["line"]) for f in keep]
            codes = [f["code"] for f in keep]
        names = sorted({x for code in codes for x in imported_names(code)
                        if x.split(".")[0] in pkg_names and not system_found(x.split(".")[0])})
        extra = sorted({e for code in codes for e in re.findall(
            r"sys\.path\.(?:insert\(\s*-?\d+\s*,|append\()\s*[\"']([^\"']+)[\"']", code)})
        if not names:
            c["skip"] = "imports no module of the package (nothing of the package can run in it)"
            return
        if kind == "inline":
            miss = [v for v in re.findall(r"os\.environ\[\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']\s*\]", c["code"])
                    if v not in env]
            if miss:
                c["skip"] = "the code needs the environment variable %s, which the person sets (no documented " \
                            "value)" % ", ".join(miss)
                return
        need = sorted({x.split(".")[0] for x in names})

    def paths_ok(cw, env_):
        cwd_abs = os.path.join(pkg, cw)
        pp = expand_env(env_, cwd_abs).get("PYTHONPATH") or ""
        return all(os.path.isdir(os.path.normpath(os.path.join(cwd_abs, e))) for e in pp.split(":") + extra if e)

    def works(cw, env_):
        roots = _roots(pkg, cw, env_, extra)
        if kind == "module":
            if c["module"] == "unittest":
                start, tnames = unittest_targets(c["argv_args"])
                return (start is None or os.path.isdir(os.path.join(pkg, cw, start))) and all(
                    resolves(roots, t) or (t.endswith(".py") and os.path.isfile(os.path.join(pkg, cw, t)))
                    for t in tnames)
            return resolves(roots, c["module"], as_program=True)
        return all(resolves(roots, x) for x in need)

    cands = cwd_candidates(pkg, c)
    if not cands:
        c["skip"] = "the documented folder (cd %s) is not in the package" % c.get("fence_cd")
        return
    for cw in [x for x in cands if paths_ok(x, env)] + [x for x in cands if not paths_ok(x, env)]:
        if works(cw, env):
            c["cwd"] = cw
            return
    if c.get("fence_cd"):
        c["skip"] = "the named module(s) do not resolve from the documented folder (cd %s)" % c["fence_cd"]
        return
    if kind == "module" and c["module"] != "unittest":
        c["skip"] = "module %s is not a module of the package that runs as a program" % c["module"]
        return
    # the folder is not written next to the command: the one package folder from which everything named resolves
    hits = [cw for cw in _py_folders(pkg) if paths_ok(cw, env) and works(cw, env)]
    if len(hits) == 1:
        c["cwd"] = hits[0]
        c["cwd_note"] = "run from %s: the only folder of the package from which every module the command names " \
                        "resolves (the document gives the folder in its text, not next to the command)" % (hits[0] or ".")
        return
    if not env.get("PYTHONPATH"):
        env2 = dict(env, PYTHONPATH=QA_PYTHONPATH[0])
        if works("", env2):
            c["cwd"], c["env_documented"] = "", env2
            c["adaptation"] = "PYTHONPATH=%s from the package root, the path the package's qa documents give for " \
                              "these modules (%s); this document's code imports them without restating it" \
                              % QA_PYTHONPATH
            return
    c["skip"] = "the named module(s) do not resolve from the document's folder, its parents or any single package " \
                "folder with the documented PYTHONPATH" + (" (%d folders fit)" % len(hits) if hits else "")


def dedupe_extras(cmds):
    """Identical module / inline commands (same folder, environment, flags, code or module and arguments) run once."""
    seen = {}
    for c in cmds:
        if c.get("kind") not in ("module", "inline") or "skip" in c:
            continue
        key = (c["kind"], c["cwd"], tuple(sorted(c["env_documented"].items())),
               tuple(f for f in c["flags"] if f in PY_FLAGS), c.get("module") or c.get("code"), tuple(c["argv_args"]))
        if key in seen:
            c["skip"] = "same command as #%d (same folder, environment, flags and arguments)" % seen[key]
            c["same_cmd"] = seen[key]
        else:
            seen[key] = c["n"]


def make_venv(out):
    """A private virtual environment (system site packages visible) whose .pth hook profiles every Python process
    started from it; the documented commands run with its interpreter and with its bin folder first on PATH."""
    venv = os.path.join(out, "venv")
    if not os.path.exists(os.path.join(venv, "bin", "python3")):
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", venv], check=True)
    sp = glob.glob(os.path.join(venv, "lib", "python3*", "site-packages"))[0]
    shutil.copyfile(os.path.join(HERE, "pm214_cliprof_hook.py"), os.path.join(sp, "pm214_cliprof_hook.py"))
    with open(os.path.join(sp, "zz_pm214_cliprof.pth"), "w") as fh:
        fh.write("import pm214_cliprof_hook\n")
    return os.path.join(venv, "bin", "python3")


def writable_copy(copy):
    """The package's ZIP stores every file as 0644 (folders are made 0755 when it is unpacked). A read-only unpacked
    original (kept so to protect it) would hand its read-only modes to the block copy, and a command that writes next
    to its script (store194 restore, run as nobody) would fail for that alone: the copy gets the owner's write bit
    back on every folder and file, as in the ZIP. The original is never touched."""
    for root, dirs, files in os.walk(copy):
        for n in dirs + files:
            p = os.path.join(root, n)
            if not os.path.islink(p):
                os.chmod(p, os.stat(p).st_mode | (0o700 if os.path.isdir(p) else 0o200))
    os.chmod(copy, os.stat(copy).st_mode | 0o700)


SYSTEM_HOOK_FILES = ("pm214_cliprof_hook.py", "zz_pm214_cliprof.pth")


def system_hook(python):
    """--system-hook (opt-in, declared in selection.json): put the profile hook and its .pth into the site-packages of
    the system interpreter PYTHON, for installed copies that an installer of the package starts with that interpreter
    (not with the run's virtual environment). The hook is inert in every process whose environment lacks
    PM214_CLIPROF_DIR / PM214_CLIPROF_PKG. Files of the same name that are already there are never replaced.
    Returns (folder, [paths written]); remove_system_hook() takes exactly those paths away at the end of the run."""
    r = subprocess.run([python, "-I", "-c", "import site, sys; print(site.getsitepackages()[0])"],
                       capture_output=True, text=True, check=True)
    sp = r.stdout.strip()
    for f in SYSTEM_HOOK_FILES:
        if os.path.lexists(os.path.join(sp, f)):
            raise SystemExit("--system-hook: %s already exists; not replaced" % os.path.join(sp, f))
    os.makedirs(sp, exist_ok=True)
    written = []
    shutil.copyfile(os.path.join(HERE, "pm214_cliprof_hook.py"), os.path.join(sp, SYSTEM_HOOK_FILES[0]))
    written.append(os.path.join(sp, SYSTEM_HOOK_FILES[0]))
    with open(os.path.join(sp, SYSTEM_HOOK_FILES[1]), "w") as fh:
        fh.write("import pm214_cliprof_hook\n")
    written.append(os.path.join(sp, SYSTEM_HOOK_FILES[1]))
    for w in written:
        os.chmod(w, 0o644)
    return sp, written


def remove_system_hook(written):
    for w in reversed(written):
        try:
            os.remove(w)
        except FileNotFoundError:
            pass


def source_map(pkg):
    sys.path.insert(0, NATCOV_LIB)
    try:
        import collect as NC
    finally:
        sys.path.pop(0)
    return NC.source_map(pkg)


def unit_evidence(pdir):
    """What one command's processes entered (pm214_cliprof_hook files in its profile folder): (everything entered,
    entered inside units that passed - with the processes started inside such a unit -, process count, unit counts)."""
    procs = []
    for pf in glob.glob(os.path.join(pdir, "*.json")):
        if not re.fullmatch(r"\d+\.json", os.path.basename(pf)):
            continue
        try:
            procs.append(json.load(open(pf)))
        except ValueError:
            continue
    passed, ent_passed = {}, set()
    for pf in glob.glob(os.path.join(pdir, "*.passed.jsonl")):
        pid = int(os.path.basename(pf).split(".")[0])
        with open(pf) as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:          # a line cut off when the process was stopped
                    continue
                passed.setdefault(pid, set()).add(d["test"])
                ent_passed.update(tuple(e) for e in d["entered"])
    ent_all, other = set(), collections.Counter()
    for j in procs:
        ent_all.update(tuple(e) for e in j.get("entered", []))
        t = j.get("tests") or {}
        passed.setdefault(j["pid"], set()).update(k for k, v in t.items() if v == "passed")
        other.update(v for v in t.values() if v != "passed")
        ent_passed.update(tuple(e) for e in j.get("passed_entered", []))
    for j in procs:
        pt = j.get("parent_test")
        if pt and "|" in pt:
            ppid, unit = pt.split("|", 1)
            if ppid.isdigit() and unit in passed.get(int(ppid), ()):
                ent_passed.update(tuple(e) for e in j.get("entered", []))
    units = dict(other, passed=sum(len(v) for v in passed.values()))
    return ent_all, ent_passed, len(procs), units


def alias_shas(pdir):
    """{installed copy's absolute path: its SHA-256 when the profile hook first entered it} from a command's records"""
    out = {}
    for pf in glob.glob(os.path.join(pdir, "*.json")):
        if re.fullmatch(r"\d+\.json", os.path.basename(pf)):
            try:
                out.update(json.load(open(pf)).get("alias_sha256") or {})
            except (ValueError, OSError, AttributeError):
                continue
    return out


_PKG_INDEX = {}


def package_index(pkg):
    """Content index of the package's Python sources: SHA-256 -> [package-relative paths] for every .py file, and for
    every member .py of a .pyz/.zip archive of the package ("archive.pyz/member.py", the file name Python gives code
    imported from an archive). Built once per package."""
    import zipfile
    if pkg in _PKG_INDEX:
        return _PKG_INDEX[pkg]
    idx, arch = collections.defaultdict(list), {}
    for d, ds, fs in os.walk(pkg):
        ds[:] = sorted(x for x in ds if x not in ("__pycache__", ".git"))
        for f in sorted(fs):
            p = os.path.join(d, f)
            rel = os.path.relpath(p, pkg)
            if f.endswith(".py"):
                idx[_sha(p)].append(rel)
            elif f.endswith((".pyz", ".zip")):
                arch.setdefault(_sha(p), []).append(rel)
                try:
                    with zipfile.ZipFile(p) as z:
                        for m in z.namelist():
                            if m.endswith(".py"):
                                idx[hashlib.sha256(z.read(m)).hexdigest()].append(rel + "/" + m)
                except (zipfile.BadZipFile, OSError, RuntimeError):
                    pass
    _PKG_INDEX[pkg] = (idx, arch)
    return idx, arch


def _alias_bytes(path):
    """Bytes of the file a recorded "@" path names: a file, or a member of an archive ("x.pyz/m.py")."""
    import zipfile
    if os.path.isfile(path):
        with open(path, "rb") as fh:
            return fh.read(), None
    parts = path.split(os.sep)
    for i in range(len(parts) - 1, 0, -1):
        a = os.sep.join(parts[:i])
        if os.path.isfile(a):
            try:
                with zipfile.ZipFile(a) as z:
                    return z.read("/".join(parts[i:])), a
            except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
                return None, a
    return None, None


def map_alias(ent, pkg, shas=None):
    """Entries recorded under installed copies ("@" + absolute path, line, qualname; PM214_CLIPROF_ALIAS) are kept
    only for a file whose bytes equal a package file's, and then counted for that package file (same bytes: same
    first lines and qualified names). An archive member is matched by its own bytes, or, when the whole installed
    archive equals an archive of the package, as that archive's member. Several package files with the same bytes:
    the one with the same file name, otherwise the first in path order. Returns (entries, {absolute path: package
    path or None}). shas: SHA-256 the hook recorded for copies (alias_shas), used when a copy is gone."""
    idx, arch = package_index(pkg)
    files, outp = {}, set()
    for e in ent:
        if not (isinstance(e[0], str) and e[0].startswith("@")):
            outp.add(e)
            continue
        ap = e[0][1:]
        if ap not in files:
            b, archive = _alias_bytes(ap)
            rel = None
            if archive is not None:
                cand = arch.get(_sha(archive)) if os.path.isfile(archive) else None
                if cand:
                    rel = sorted(cand)[0] + "/" + os.path.relpath(ap, archive).replace(os.sep, "/")
            digest = hashlib.sha256(b).hexdigest() if b is not None else (shas or {}).get(ap)
            if rel is None and digest:
                # a copy that no longer exists is matched by the SHA-256 the hook took when it was first entered
                cand = idx.get(digest) or []
                same = [r for r in cand if os.path.basename(r) == os.path.basename(ap)]
                rel = (same or sorted(cand) or [None])[0]
            files[ap] = rel
        if files[ap] is not None:
            outp.add((files[ap], e[1], e[2]))
    return outp, files


NO_NATCOV = "PM214_BLOCK_NO_NATCOV"
NATCOV_OFF_WHY = ("the block ran again without native coverage: a command of the block compiled a package source under "
                  "natcov214's --coverage flags and a command of the block did not succeed (natcov_trigger names them), "
                  "so the instrumentation could have changed what a command built or compared; the Python profile is "
                  "kept, native evidence of the block is not taken from this run")


def natcov_changed_build(ndir):
    """True when natcov214 instrumented a compile of a package source during the command (compiles.jsonl)."""
    try:
        return os.path.getsize(os.path.join(ndir, "compiles.jsonl")) > 0
    except OSError:
        return False


def run_one(c, n, vpy, pkg_copy, out, timeout, env0):
    kind = c.get("kind", "script")
    cwd = os.path.join(pkg_copy, c["cwd"])
    pdir = os.path.join(out, "prof", "%03d" % n)
    ndir = os.path.join(out, "natcov", "%03d" % n)
    for d in (pdir, ndir):
        if os.path.isdir(d):
            shutil.rmtree(d)
        os.makedirs(d)
    env = dict(env0, PM214_CLIPROF_DIR=pdir, PM214_CLIPROF_PKG=pkg_copy, PM214_NATCOV_DIR=ndir,
               PM214_CLIPROF_NATCOV_LIB=NATCOV_LIB,
               # the block's folder (HOME, TMPDIR and what the commands write): copies an installer of the package
               # writes there are recorded too, and kept only when byte-identical to a package file (map_alias)
               PM214_CLIPROF_ALIAS=os.path.dirname(pkg_copy))
    env.pop("PM214_CLIPROF_TEST", None)
    if env0.get(NO_NATCOV):
        for k in ("PM214_NATCOV_DIR", "PM214_CLIPROF_NATCOV_LIB", NO_NATCOV):
            env.pop(k, None)
    if kind == "late":
        # late214.py: the whole argument vector is derived; "PY" is the run's virtual environment Python
        cwd = c["cwd_abs"]
        argv = [vpy if t == "PY" else t for t in c["argv_full"]]
    elif kind == "script":
        env.update(expand_env(c.get("env_documented") or {}, cwd))
        if c.get("args_tokens") is not None:
            toks = list(c["args_tokens"])
        else:
            toks = shlex.split(c["args"]) if c["args"] else []
        if ">" in toks:
            toks = toks[:toks.index(">")]
        if c["interp"] == "node":
            argv = [shutil.which("node", path=env["PATH"]) or "node", c["path"]] + toks
            env["NODE_OPTIONS"] = (env.get("NODE_OPTIONS", "") + " --require " +
                                   os.path.join(NATCOV_LIB, "cov_preload.cjs")).strip()
        else:
            argv = [vpy] + [f for f in c["flags"] if f in ("-I", "-B")] + [c["path"]] + toks
    else:
        env.update(expand_env(c.get("env_documented") or {}, cwd))
        flags = [f for f in c["flags"] if f in PY_FLAGS]
        if kind == "module":
            argv = [vpy] + flags + ["-m", c["module"]] + c["argv_args"]
        elif kind == "inline":
            argv = [vpy] + flags + ["-c", c["code"]] + c["argv_args"]
        elif kind == "smoke":
            argv = [vpy, "-B", RUN_ROUTES, os.path.join(pkg_copy, c["script_rel"]), os.path.join(pdir, "smoke_out.json"),
                    os.path.join(pdir, "smoke_result.json")]
        else:
            spec_p = os.path.join(pdir, "example_spec.json")
            with open(spec_p, "w") as fh:
                json.dump({"doc": c["docs"][0].rsplit(":", 1)[0], "fences": c["fences"]}, fh)
            argv = [vpy, "-B", RUN_EXAMPLE, spec_p, os.path.join(pdir, "example_result.json")]
    if c.get("as_user"):
        # the command checks that file permissions refuse a write, which root bypasses: it runs as nobody, owner of the
        # block's folder and of the command's profile folders
        for d in (os.path.dirname(pkg_copy), pdir, ndir):
            subprocess.run(["chown", "-R", "65534:65534", d], check=True)
        argv = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "--"] + argv
    if c.get("readonly"):
        # declared adaptation (derive214): the folders standing in for read-only media are bind-mounted read-only in
        # a user mount namespace of this command only (unshare -Urm); a failed mount ends the command with 97
        argv = ["unshare", "-Urm", "sh", "-c", 'while [ "$1" != "--" ]; do mount --bind "$1" "$1" && '
                'mount -o remount,bind,ro "$1" || exit 97; shift; done; shift; exec "$@"', "sh"] + \
            list(c["readonly"]) + ["--"] + argv
    if c.get("display"):
        # the documented command asks for a real window: a virtual X display (Xvfb) stands in for the screen
        env.pop("QT_QPA_PLATFORM", None)
        argv = ["xvfb-run", "-a", "-s", "-screen 0 1600x1200x24"] + argv
    t0 = time.time()

    def launch(env_):
        rc_ = None
        with open(os.path.join(pdir, "stdout.txt"), "w") as fo, open(os.path.join(pdir, "stderr.txt"), "w") as fe:
            p = subprocess.Popen(argv, cwd=cwd, env=env_, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe,
                                 start_new_session=True)
            try:
                rc_ = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                rc_ = "timeout"
            finally:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                p.wait()
        return rc_

    ok_codes, why = (documented_status(c["script"], c.get("args")) if kind == "script" else (set(), None))
    if c.get("ok_codes"):
        ok_codes, why = c["ok_codes"]
    rc = launch(env)
    natcov_built = "PM214_NATCOV_DIR" in env and natcov_changed_build(ndir)
    so = open(os.path.join(pdir, "stdout.txt"), errors="replace").read()
    se = open(os.path.join(pdir, "stderr.txt"), errors="replace").read()
    ent_all, ent_passed, procs, units = unit_evidence(pdir)
    pkg_orig = c.get("pkg_orig") or pkg_copy
    shas = alias_shas(pdir)
    ent_all, alias_all = map_alias(ent_all, pkg_orig, shas)
    ent_passed, alias_passed = map_alias(ent_passed, pkg_orig, shas)
    alias_files = dict(alias_all, **alias_passed)
    if c.get("redirect"):
        shutil.copyfile(os.path.join(pdir, "stdout.txt"), c["redirect"])
    usage = "usage:" in se[-3000:]
    success = rc == 0 or (isinstance(rc, int) and rc in ok_codes and not usage)
    if success:
        ent, mode = ent_all, "all"
    elif ent_passed:
        ent, mode = ent_passed, "passed_tests"
    else:
        ent, mode = set(), None
    with open(os.path.join(out, "entered", "%03d.json" % n), "w") as fh:
        json.dump(sorted(ent), fh)
    res = {"rc": rc, "success": success, "status_doc": why if (isinstance(rc, int) and rc in ok_codes) else None,
           "seconds": round(time.time() - t0, 1), "entered": len(ent), "entered_all": len(ent_all), "evidence": mode,
           "units": units, "processes": procs, "timeout_s": timeout, "stdout_tail": so[-400:], "stderr_tail": se[-600:],
           "argv_run": [os.path.relpath(a, pkg_copy) if a.startswith(pkg_copy) else a for a in argv[1:]]}
    if natcov_built:
        res["natcov_built"] = True
    if env0.get(NO_NATCOV):
        res["natcov_off"] = NATCOV_OFF_WHY
    if alias_files:
        res["alias_files"] = {os.path.relpath(k, os.path.dirname(pkg_copy)) if k.startswith(os.path.dirname(pkg_copy))
                              else k: v for k, v in sorted(alias_files.items())}
    if c.get("derived"):
        res["derived_values"] = c.get("derived_values") or {}
    if kind == "smoke":
        try:
            sr = json.load(open(os.path.join(pdir, "smoke_result.json")))
            res["routes_passed"] = sorted({u["feature"] for u in sr["units"] if u["passed"]})
            res["routes_not_passed"] = sorted({u["feature"] for u in sr["units"] if not u["passed"]}
                                              - set(res["routes_passed"]))
            res["route_calls"] = len(sr["units"])
            res["script_error"] = sr["error"]
            res["report_not_pass"] = sr["report_not_pass"]
        except (OSError, ValueError, KeyError):
            res["routes_passed"], res["routes_not_passed"], res["route_calls"] = [], [], 0
            res["script_error"] = "no result from run_routes.py"
    if kind == "example":
        try:
            fr = json.load(open(os.path.join(pdir, "example_result.json")))["fences"]
            res["fences_ok"] = [f["line"] for f in fr if f["ok"]]
            res["fences_failed"] = [{"line": f["line"], "error": f["error"]} for f in fr if not f["ok"]]
        except (OSError, ValueError, KeyError):
            res["fences_ok"], res["fences_failed"] = [], []
    return res


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def prune_unchanged(copy, pkg):
    """Remove the files of a block's package copy that are byte-identical to the package (and folders left empty), so
    the block's folder keeps only what its commands wrote or changed."""
    for d, ds, fs in os.walk(copy, topdown=False):
        for f in fs:
            p = os.path.join(d, f)
            o = os.path.join(pkg, os.path.relpath(p, copy))
            try:
                if (not os.path.islink(p) and os.path.isfile(o) and os.path.getsize(o) == os.path.getsize(p)
                        and _sha(o) == _sha(p)):
                    os.remove(p)
            except OSError:
                pass
        if d != copy:
            try:
                os.rmdir(d)
            except OSError:
                pass


def _resolve_script(pkg, c):
    """Set a script command's working folder, package path and documented environment, or its skip reason."""
    r = resolve(pkg, c)
    toks = None
    try:
        toks = shlex.split(c["args"]) if c["args"] else []
    except ValueError:
        c["skip"] = "arguments could not be split"
    if r is None:
        c["skip"] = c.get("skip") or "script not in the package (%s)" % c["script"]
        return
    c["cwd"], c["script_rel"] = r[0], os.path.relpath(r[1], pkg)
    c["env_documented"] = dict(c.get("fence_env") or {}, **(c.get("env") or {}))
    why = env_problem(c["env_documented"])
    if why and "skip" not in c:
        c["skip"] = why
    ph = placeholders(toks or [])
    if (c["script_rel"], c["args"].strip()) in INTERACTIVE and "skip" not in c:
        c["skip"] = "interactive: " + INTERACTIVE[(c["script_rel"], c["args"].strip())]
    r = derive214.recipe(c)
    if r is not None and "skip" not in c:
        # the documents say where the placeholder's value comes from and that source is here (derive214.py)
        c["derived"] = True
        c["adaptation"] = "documented placeholder value(s) derived: " + r["why"]
        return
    if ph and "skip" not in c:
        c["skip"] = "documented placeholder argument(s): " + " ".join(ph)[:200]
        why = derive214.never(c)
        if why:
            c["skip"] += " (not derived: %s)" % why


def build_commands(pkg):
    """Every documented command (script commands first, numbered as before; then module, inline, example and smoke
    commands, then the script commands read after another one on a line of running text), resolved, with its block.
    Returns (commands, blocks {block: [commands in document order]}, block order)."""
    late = []
    cmds = parse_docs(pkg, late)
    nscript = len(cmds)
    extras = parse_extras(pkg)
    for n, c in enumerate(cmds):
        c["n"] = n
        _resolve_script(pkg, c)
    pkg_names, found = package_modules(pkg), _system_names()
    for k, c in enumerate(extras):
        c["n"] = nscript + k
        resolve_extra(pkg, c, pkg_names, found)
        c.setdefault("script", c.get("script_rel") or c["kind"])
        c.setdefault("script_rel", c["script"])
        c["same_as"] = []
    dedupe_extras(extras)
    # the script pattern also reads `python -c "CODE"` (the quoted code as a script name, which is never a file of the
    # package): those entries point to the inline command parsed from the same document line
    inline_at = {}
    for c in extras:
        if c["kind"] == "inline":
            inline_at.setdefault(c["docs"][0], c["n"])
    for c in cmds:
        if "-c" in c["flags"] and c["docs"][0] in inline_at:
            c["skip"] = "python -c code written in the documentation: run as the inline command #%d" \
                        % inline_at[c["docs"][0]]
    cmds += extras
    # the request-example scripts named without a command line (numbered after every other kind)
    ran_by = {}
    for c in cmds:
        if c["kind"] == "script" and "skip" not in c and c["interp"] == "python":
            ran_by.setdefault(c["script_rel"], c["n"])
    for c in parse_smoke(pkg):
        c["n"] = len(cmds)
        c["same_as"] = []
        if "skip" not in c and c["script_rel"] in ran_by:
            c["skip"] = "the documented command line #%d runs this script" % ran_by[c["script_rel"]]
            c["same_cmd"] = ran_by[c["script_rel"]]
        cmds.append(c)
    # script commands written after another one on the same line of running text (parse_docs: PARTICLE)
    for c in late:
        c["n"] = len(cmds)
        c["same_as"] = []
        _resolve_script(pkg, c)
        cmds.append(c)
    # documented command lines whose program an earlier documented command writes (late214.py), numbered last
    cmds += late214.commands(pkg, len(cmds))
    blocks, order = {}, []
    for c in cmds:
        if c["block"] not in blocks:
            blocks[c["block"]] = []
            order.append(c["block"])
        blocks[c["block"]].append(c)
    for b in order:
        blocks[b].sort(key=lambda c: (c.get("line") or 0, c.get("pos") or 0, c["n"]))
    for k, b in enumerate(order):
        for c in blocks[b]:
            c["block_dir"] = "blocks/%03d" % k
    return cmds, blocks, order


def main():
    a = sys.argv[1:]
    pkg, out = os.path.realpath(a[0]), os.path.realpath(a[1])
    timeout = int(a[a.index("--timeout") + 1]) if "--timeout" in a else 900
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    only = {int(x) for x in a[a.index("--only") + 1].split(",")} if "--only" in a else None
    kinds = set(a[a.index("--kinds") + 1].split(",")) if "--kinds" in a else {"script"}
    also = {int(x) for x in a[a.index("--also") + 1].split(",") if x} if "--also" in a else set()
    rerun_timeout = int(a[a.index("--rerun-timeout") + 1]) if "--rerun-timeout" in a else 2700
    discover_timeout = int(a[a.index("--discover-timeout") + 1]) if "--discover-timeout" in a else 18000
    cmds, blocks, order = build_commands(pkg)

    def selected(b):
        todo = [c for c in blocks[b] if "skip" not in c]
        return bool(todo) and (any(c["kind"] in kinds for c in todo) or any(c["n"] in also for c in blocks[b]))

    def time_limit(c):
        if c["kind"] == "module" and c["module"] == "unittest" and c["argv_args"][:1] == ["discover"]:
            return discover_timeout
        return rerun_timeout if c["n"] in also else timeout
    if "--list" in a:
        for c in cmds:
            print(c["n"], c["block_dir"], c["kind"], c["interp"], c.get("cwd", "?"), c.get("script_rel", c["script"]),
                  c["args"][:70], "|", c.get("skip", "RUN" if selected(c["block"]) else "run (block not selected)"))
        return 0
    os.makedirs(os.path.join(out, "entered"), exist_ok=True)
    vpy = make_venv(out)
    sys_hook = None
    if "--system-hook" in a:
        i = a.index("--system-hook")
        target = a[i + 1] if i + 1 < len(a) and not a[i + 1].startswith("--") else \
            os.path.realpath(getattr(sys, "_base_executable", None) or sys.executable)
        sys_hook = (target,) + system_hook(target)
    try:
        return _main_run(a, pkg, out, timeout, jobs, only, kinds, also, rerun_timeout, discover_timeout, cmds, blocks,
                         order, selected, time_limit, vpy, sys_hook)
    finally:
        if sys_hook:
            remove_system_hook(sys_hook[2])


def _main_run(a, pkg, out, timeout, jobs, only, kinds, also, rerun_timeout, discover_timeout, cmds, blocks, order,
              selected, time_limit, vpy, sys_hook):
    # inputs of the derived placeholder values (derive214.py): the synthetic corpus, the restored ZIP whose SHA-256 the
    # person stated, a folder of PyQt5 wheels for the documented --wheelhouse commands
    corpus = a[a.index("--corpus") + 1] if "--corpus" in a else "/home/user/work/corpus214"
    original_zip = a[a.index("--original-zip") + 1] if "--original-zip" in a else "/home/user/work/PM212_restored.zip"
    wheels_src = a[a.index("--wheels") + 1] if "--wheels" in a else None
    synth_cache = os.path.join(out, "synthetic48k")
    wheel = derive214.wheelhouse(os.path.join(out, "wheelhouse"), vpy, wheels_src)
    with open(os.path.join(out, "natcov_sources.json"), "w") as fh:
        json.dump(source_map(pkg), fh)
    env_base = dict(os.environ, PYTHONHASHSEED="0", MPLBACKEND="Agg", QT_QPA_PLATFORM="offscreen",
                    PYTHONDONTWRITEBYTECODE="1", PATH=os.path.join(out, "venv", "bin") + ":" + os.environ.get("PATH", ""),
                    PM214_NATCOV_SOURCES=os.path.join(out, "natcov_sources.json"))
    for k in [k for k in env_base if k.startswith(("PM5_", "PM214_LEGACY", "PYTHONPATH", "PM214_CLIPROF_TEST"))]:
        env_base.pop(k)
    runs_p = os.path.join(out, "runs.json")
    prev = {r["n"]: r for r in json.load(open(runs_p))} if os.path.exists(runs_p) else {}
    lock = threading.RLock()       # every change of a command entry and every write of runs.json happens under it
    with open(os.path.join(out, "selection.json"), "w") as fh:
        json.dump({"kinds": sorted(kinds), "also": sorted(also), "timeout": timeout, "rerun_timeout": rerun_timeout,
                   "discover_timeout": discover_timeout, "only": sorted(only) if only else None, "corpus": corpus,
                   "original_zip": original_zip, "wheels": wheels_src,
                   "wheelhouse_pin": wheel[1] if wheel else None,
                   "system_hook": ({"interpreter": sys_hook[0], "site_packages": sys_hook[1], "files": sys_hook[2],
                                    "declared": "opt-in --system-hook: the profile hook (inert without PM214_CLIPROF_DIR"
                                                " and PM214_CLIPROF_PKG) was placed in the system interpreter's "
                                                "site-packages for the run and removed at its end"}
                                   if sys_hook else None)}, fh)

    def save():
        with lock:
            with open(runs_p + ".tmp", "w") as fh:
                json.dump(cmds, fh, ensure_ascii=False, indent=0)
            os.replace(runs_p + ".tmp", runs_p)

    def run_block(b, natcov=True):
        todo = [c for c in blocks[b] if "skip" not in c]
        same = [prev.get(c["n"]) for c in todo]
        if natcov and same and all(p and p.get("natcov_off") for p in same if p and "rc" in p) and \
                any(p and "rc" in p for p in same):
            natcov = False          # an earlier run of this folder already needed the block without native coverage
        if not natcov:
            same = [None] * len(todo)
        if not selected(b) or (only is not None and not any(c["n"] in only for c in todo)):
            # not run now: what an earlier run in this folder recorded for the block's commands stays in runs.json
            with lock:
                for c, p in zip(todo, same):
                    if p and "rc" in p and p.get("block") == b:
                        c.update({k: v for k, v in p.items() if k not in c})
            return
        if only is None and all(p and "rc" in p and p.get("block") == b for p in same):
            with lock:
                for c, p in zip(todo, same):
                    c.update({k: v for k, v in p.items() if k not in c})
            return
        bdir = os.path.join(out, todo[0]["block_dir"])
        if os.path.isdir(bdir):
            shutil.rmtree(bdir)
        copy = os.path.join(bdir, "pkg")
        shutil.copytree(pkg, copy, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        writable_copy(copy)
        home, tmp = os.path.join(bdir, "home"), os.path.join(bdir, "tmp")
        os.makedirs(home)
        os.makedirs(tmp)
        env0 = dict(env_base, HOME=home, TMPDIR=tmp)
        if not natcov:
            env0[NO_NATCOV] = "1"
        done, pre_out, pre_log, prepared = [], {}, [], []

        def same(d, script, args):
            return os.path.basename(d.get("script_rel") or "") == script and d["args"].strip().startswith(args)

        def stdout_of(script, args):
            for d, so in reversed(done):
                if same(d, script, args):
                    return so
            if (script, args) in pre_out:
                return pre_out[(script, args)]
            raise derive214.Underivable("the documented command `%s %s` did not run before in this block"
                                        % (script, args))

        def run_pre(script, args, owner):
            # a documented command of another block that the derived command needs: run it first in this copy,
            # without the profile hook (its entries are not the derived command's)
            doc = owner["docs"][0].rsplit(":", 1)[0]
            found = [d for d in cmds if d.get("kind") == "script" and "skip" not in d and same(d, script, args)]
            found.sort(key=lambda d: (d["block"] != owner["block"], d["docs"][0].rsplit(":", 1)[0] != doc, d["n"]))
            if not found:
                raise derive214.Underivable("no documented command `%s %s` to run first" % (script, args))
            pc = found[0]
            toks, _, _ = derive(pc) if pc.get("derived") else (shlex.split(pc["args"]), {}, None)
            argv = [vpy] + [f for f in pc["flags"] if f in ("-I", "-B")] + [os.path.join(copy, pc["script_rel"])] + toks
            envp = {k: v for k, v in env0.items() if not k.startswith("PM214_CLIPROF")}
            envp.update(expand_env(pc.get("env_documented") or {}, os.path.join(copy, pc["cwd"])))
            os.makedirs(os.path.join(bdir, "pre"), exist_ok=True)
            so_p = os.path.join(bdir, "pre", "%03d.stdout.txt" % pc["n"])
            t0 = time.time()
            with open(so_p, "w") as fo, open(so_p[:-10] + "stderr.txt", "w") as fe:
                pr = subprocess.Popen(argv, cwd=os.path.join(copy, pc["cwd"]), env=envp, stdin=subprocess.DEVNULL,
                                      stdout=fo, stderr=fe, start_new_session=True)
                try:
                    rc = pr.wait(timeout=time_limit(pc))
                except subprocess.TimeoutExpired:
                    rc = "timeout"
                finally:
                    try:
                        os.killpg(pr.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
                    pr.wait()
            rp = derive214.recipe(pc) or {}
            okc = (rp.get("ok_codes") or documented_status(pc["script_rel"], pc.get("args")))[0]
            pre_log.append({"n": pc["n"], "rc": rc, "seconds": round(time.time() - t0, 1)})
            if not (rc == 0 or (isinstance(rc, int) and rc in okc)):
                raise derive214.Underivable("the documented command #%d `%s %s` run first ended with %s"
                                            % (pc["n"], script, pc["args"][:60], rc))
            pre_out[(script, args)] = open(so_p, errors="replace").read()

        def run_plain(argv, label):
            # a step the documents describe in words (a documented example with another task name put in): run from
            # the package copy root without the profile hook, kept with the prerequisites
            envp = {k: v for k, v in env0.items() if not k.startswith("PM214_CLIPROF")}
            os.makedirs(os.path.join(bdir, "pre"), exist_ok=True)
            k = len([p for p in pre_log if "step" in p])
            so_p = os.path.join(bdir, "pre", "step%02d.stdout.txt" % k)
            t0 = time.time()
            with open(so_p, "w") as fo, open(so_p[:-10] + "stderr.txt", "w") as fe:
                pr = subprocess.run(argv, cwd=copy, env=envp, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe,
                                    timeout=1800)
            pre_log.append({"step": label, "rc": pr.returncode, "seconds": round(time.time() - t0, 1)})
            if pr.returncode != 0:
                raise derive214.Underivable("the step `%s` run first ended with %s" % (label, pr.returncode))

        def derive(c):
            r = derive214.recipe(c)
            for script, args in r.get("pre") or []:
                if not any(same(d, script, args) for d, _ in done) and (script, args) not in pre_out:
                    run_pre(script, args, c)
            ctx = derive214.Ctx(pkg=pkg, copy=copy, bdir=bdir, home=home, tmp=tmp,
                                cwd=os.path.join(copy, c["cwd"]), corpus=corpus, cache=synth_cache,
                                original_zip=original_zip, wheelhouse=wheel, printed=stdout_of, prepared=prepared,
                                vpy=vpy, run_plain=run_plain)
            return derive214.materialize(c, r, ctx)

        def late_pre(script, args, owner):
            # the documented command that writes a late command's program: run once in this block, its output kept
            if (script, args) not in pre_out:
                run_pre(script, args, owner)
            return pre_out[(script, args)]

        def late_printed(key):
            for d, so in reversed(done):
                if d.get("late_key") == key:
                    return so
            raise late214.Underivable("the late command %s did not run before in this block" % key)

        for c in todo:
            path = os.path.join(copy, c["script_rel"]) if c["kind"] == "script" else None
            extra = {}
            if c["kind"] == "late":
                try:
                    lctx = derive214.Ctx(pkg=pkg, copy=copy, bdir=bdir, home=home, tmp=tmp, vpy=vpy,
                                         run_pre=late_pre, printed=late_printed, system_hook=bool(sys_hook))
                    argv_full, cwd_abs, declared, disp = late214.materialize(c, lctx)
                except (derive214.Underivable, OSError, ValueError, KeyError) as e:
                    with lock:
                        c.update({"rc": None, "success": False, "derive_error": str(e)[:600], "evidence": None,
                                  "entered": 0, "entered_all": 0, "seconds": 0.0, "prerequisites": list(pre_log)})
                    save()
                    print("%3d %s derive: %s" % (c["n"], c["block_dir"], str(e)[:200]), flush=True)
                    continue
                extra = {"argv_full": argv_full, "cwd_abs": cwd_abs, "derived_values": declared, "display": disp}
                c["argv"] = [os.path.relpath(t, bdir) if os.path.isabs(t) and t.startswith(bdir + os.sep) else t
                             for t in argv_full]
            elif c.get("derived"):
                try:
                    toks, declared, redirect = derive(c)
                except (derive214.Underivable, OSError, ValueError, KeyError) as e:
                    with lock:
                        c.update({"rc": None, "success": False, "derive_error": str(e)[:600], "evidence": None,
                                  "entered": 0, "entered_all": 0, "seconds": 0.0, "prerequisites": list(pre_log)})
                    save()
                    print("%3d %s derive: %s" % (c["n"], c["block_dir"], str(e)[:200]), flush=True)
                    continue
                r0 = derive214.recipe(c)
                extra = {"args_tokens": toks, "derived_values": declared, "redirect": redirect,
                         "display": bool(r0.get("display")), "ok_codes": r0.get("ok_codes"),
                         "as_user": bool(r0.get("as_user")), "readonly": declared.get("readonly_binds")}
            r = run_one(dict(c, path=path, pkg_orig=pkg, **extra), c["n"], vpy, copy, out, time_limit(c), env0)
            if c.get("derived") or c["kind"] == "late":
                r["prerequisites"] = list(pre_log)
                if c["kind"] == "late":
                    r["derived_values"] = extra["derived_values"]
            with lock:
                c.update(r)
            save()
            try:
                done.append((c, open(os.path.join(out, "prof", "%03d" % c["n"], "stdout.txt"),
                                     errors="replace").read()))
            except OSError:
                done.append((c, ""))
            print("%3d %s %-7s rc=%-7s %5.0fs ent=%-5d %-12s %s %s" % (
                c["n"], c["block_dir"], c["kind"], c["rc"], c["seconds"], c["entered"], c["evidence"],
                c["script_rel"], c["args"][:60]), flush=True)
        prune_unchanged(copy, pkg)
        if natcov and any(c.get("natcov_built") and not c.get("success") for c in todo):
            trig = {"built": [c["n"] for c in todo if c.get("natcov_built")],
                    "failed": [c["n"] for c in todo if "rc" in c and not c.get("success")]}
            with lock:
                for c in todo:
                    if "rc" in c:
                        c["natcov_trigger"] = trig
                        c["natcov_first"] = {k: c.get(k) for k in ("rc", "success", "evidence", "entered",
                                                                    "stderr_tail") if k in c}
                        c.pop("natcov_built", None)
            print("    block %s: native coverage changed a build and a command failed; block runs again without it"
                  % todo[0]["block_dir"], flush=True)
            run_block(b, natcov=False)

    t_all = time.time()
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        for f in [ex.submit(run_block, b) for b in order]:
            f.result()
    save()
    print("done in %.0f s" % (time.time() - t_all))
    return 0


if __name__ == "__main__":
    sys.exit(main())

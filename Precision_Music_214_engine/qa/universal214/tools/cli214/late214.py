"""Documented command lines that run_documented.py's script pattern cannot read (Phase 4, late commands).

Two documents give command lines whose program is not a package script:

  install201.md  `python -I -B PrecisionMusic201.pyz verify|install|audit ...`: the program is the installer archive
                 that the documented `install201.py pack OUTPUT.pyz --sha256 PIN` writes (a .pyz, not a .py);
  platform194.md `/usr/bin/python3.13 -I -B -X utf8 "$HOME/Precision194/desktop194.py" --selftest ...`: the program is
                 the launcher that the documented `platform194.py install "$HOME/Precision194" --pin ...` writes, run
                 with the interpreter the install answer names (`desktop_command`, `review_command`).

They are numbered after every other documented command (late commands: the numbers 0..654 of the earlier kinds stay as
they were). Each document's late commands form one block, run in order in one fresh package copy; the command that
writes their program runs first in that copy as a prerequisite (without the profile hook, like derive214.py's
prerequisites). Values are derived the way derive214.py derives them, and every value is declared with its source:

  PIN      SHA-256 of the package's package-integrity.json (the package is the ZIP whose SHA-256 the person stated)
  ARCHIVE  the archive_sha256 the documented pack command printed, checked equal to the SHA-256 of the written .pyz
           before it runs ("실행 전 아래 결과와 비교한다. 일치해야 실행한다", install201.md:15-17)
  OS       Linux (the document's value for this system)
  NEW      a new folder in the run's home folder (its parent exists, as the document asks)
  RECEIPT  the receipt_sha256 the documented install command printed (install201.md:13)
  $HOME    the run's own home folder

Never run (kept with the reason): the macOS Audio Unit commands (au needs AudioToolbox and a consent digest only the
person gives; audit-au needs that run's RESULT) and the two interactive windows (--open, --review wait for a person).

The installed programs are not the package's files: what they run is recorded under PM214_CLIPROF_ALIAS and counted
only for the package files whose bytes the installed copies (or the archive's members) equal (run_documented.py
map_alias). desktop194.py starts the interpreter the install answer names (the system Python, not the run's virtual
environment), so its processes are recorded only when run_documented.py runs with the opt-in --system-hook; without
it the command still runs and its result says that its processes were not recorded."""
import hashlib
import json
import os
import re

import derive214

S = "skills/precision-production/scripts/"
PACK = ("install201.py", "pack OUTPUT.pyz --sha256 PIN")
INSTALL194 = ("platform194.py", 'install "$HOME/Precision194" --pin "$PM194_PACKAGE_SHA256"')
PYZ = "PrecisionMusic201.pyz"


def _l(key, doc, text, **kw):
    d = dict(key=key, doc=doc, text=text)
    d.update(kw)
    return d


LATE = [
    _l("install201.verify", S + "install201.md:18",
       "python -I -B PrecisionMusic201.pyz verify --system OS --sha256 PIN --archive-sha256 ARCHIVE"),
    _l("install201.install", S + "install201.md:24",
       "python -I -B PrecisionMusic201.pyz install NEW --system OS --sha256 PIN --archive-sha256 ARCHIVE --display",
       display=True),
    _l("install201.audit", S + "install201.md:25",
       "python -I -B PrecisionMusic201.pyz audit NEW --system OS --sha256 PIN --archive-sha256 ARCHIVE --receipt RECEIPT"),
    _l("install201.au", S + "install201.md:45",
       "python -I -B PrecisionMusic201.pyz au EMPTY --system Darwin --sha256 PIN --archive-sha256 ARCHIVE "
       "--consent-sha256 46a00a43...",
       never="macOS only (xcrun, AudioToolbox and two Apple filters), with a consent digest that only the person gives"),
    _l("install201.audit-au", S + "install201.md:46",
       "python -I -B PrecisionMusic201.pyz audit-au EMPTY --system OS --sha256 PIN --archive-sha256 ARCHIVE "
       "--receipt RESULT",
       never="RESULT is the result_sha256 of the macOS au run above, which cannot run here"),
    _l("platform194.open", S + "platform194.md:19",
       '/usr/bin/python3.13 -I -B -X utf8 "$HOME/Precision194/desktop194.py" --open',
       never="interactive: opens the desktop window and waits for the person"),
    _l("platform194.selftest", S + "platform194.md:20",
       '/usr/bin/python3.13 -I -B -X utf8 "$HOME/Precision194/desktop194.py" --selftest "$HOME/PM194-qt-check"'),
    _l("platform194.portable", S + "platform194.md:21",
       '/usr/bin/python3.13 -I -B -X utf8 "$HOME/Precision194/desktop194.py" --portable --selftest '
       '"$HOME/PM194-portable-check"'),
    _l("platform194.review", S + "platform194.md:114",
       '/usr/bin/python3.13 -I -B -X utf8 "$HOME/Precision194/desktop194.py" --review',
       never="interactive: opens the eleven-task review window and waits for the person"),
    _l("platform194.review-test", S + "platform194.md:115",
       '/usr/bin/python3.13 -I -B -X utf8 "$HOME/Precision194/desktop194.py" --review-test "$HOME/PM194-review-check"'),
]


class Underivable(derive214.Underivable):
    pass


def commands(pkg, first_n):
    """The late commands as run_documented.py command entries, numbered from first_n, one block per document."""
    out = []
    for k, d in enumerate(LATE):
        doc = d["doc"].rsplit(":", 1)[0]
        if not os.path.isfile(os.path.join(pkg, doc)):
            continue
        c = {"n": first_n + len(out), "kind": "late", "late_key": d["key"], "interp": "python",
             "flags": ["-I", "-B"], "script": d["key"], "script_rel": d["key"], "args": d["text"],
             "docs": [d["doc"]], "line": int(d["doc"].rsplit(":", 1)[1]), "block": "late:" + doc,
             "same_as": [], "cwd": os.path.dirname(doc)}
        if d.get("never"):
            c["skip"] = "documented command line not run: " + d["never"]
        else:
            c["derived"] = True
            c["adaptation"] = ("late documented command (program written by an earlier documented command; "
                               "values derived and declared, tools/cli214/late214.py)")
        out.append(c)
    return out


def _printed_json(text, key):
    """the key's value (as JSON gives it: a string, a list, ...) in the last JSON document of the output that has it"""
    found = None
    for m in re.finditer(r"^[\[{]", text or "", re.M):
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[m.start():])
        except ValueError:
            continue
        v = obj
        for k in key.split("."):
            v = v.get(k) if isinstance(v, dict) else None
        if v is not None:
            found = v
    if found is None:
        raise Underivable("the documented command's output has no %s" % key)
    return found


def materialize(c, ctx):
    """(argv, working folder, declared values, display) of late command c. ctx: pkg, copy, bdir, home, vpy,
    run_pre(script, args, owner) -> stdout, printed(key) -> stdout of an earlier late command of this block,
    system_hook (bool)."""
    key = c["late_key"]
    scripts = os.path.join(ctx.copy, S)
    pin = derive214._sha(os.path.join(ctx.pkg, "package-integrity.json"))
    declared = {}
    if key.startswith("install201."):
        so = ctx.run_pre(PACK[0], PACK[1], c)
        pyz = os.path.normpath(os.path.join(scripts, "../../../..", PYZ))
        if not os.path.isfile(pyz):
            raise Underivable("the documented pack command did not write %s" % PYZ)
        printed = str(_printed_json(so, "archive_sha256"))
        actual = derive214._sha(pyz)
        if printed != actual:
            raise Underivable("ARCHIVE: the pack command printed %s but the written file's SHA-256 is %s"
                              % (printed, actual))
        new = os.path.join(ctx.home, "PrecisionMusic201")
        declared.update({
            "PIN": {"value": pin, "how": derive214.PIN_WHY},
            "ARCHIVE": {"value": printed, "how": "archive_sha256 printed by the documented `install201.py pack "
                        "OUTPUT.pyz --sha256 PIN` (install201.md:35), checked equal to the SHA-256 of the written "
                        "PrecisionMusic201.pyz before running (install201.md:15-17)"},
            "OS": {"value": "Linux", "how": "the document's value on Linux (install201.md:11)"},
            "PrecisionMusic201.pyz": {"value": os.path.relpath(pyz, ctx.bdir),
                                      "how": "the file the documented pack command wrote (a new path outside the "
                                             "package)"}})
        base = ["PY", "-I", "-B", pyz]
        common = ["--system", "Linux", "--sha256", pin, "--archive-sha256", printed]
        if key == "install201.verify":
            argv = base + ["verify"] + common
        elif key == "install201.install":
            declared["NEW"] = {"value": os.path.relpath(new, ctx.bdir),
                               "how": "a new folder in the run's home folder, whose parent exists (install201.md:12)"}
            argv = base + ["install", new] + common + ["--display"]
        elif key == "install201.audit":
            receipt = str(_printed_json(ctx.printed("install201.install"), "receipt_sha256"))
            declared["NEW"] = {"value": os.path.relpath(new, ctx.bdir), "how": "the folder the install above made"}
            declared["RECEIPT"] = {"value": receipt, "how": "receipt_sha256 printed by the documented install "
                                   "command above (install201.md:13)"}
            argv = base + ["audit", new] + common + ["--receipt", receipt]
        else:
            raise Underivable("no recipe for " + key)
        return argv, ctx.bdir, declared, key == "install201.install"
    if key.startswith("platform194."):
        so = ctx.run_pre(INSTALL194[0], INSTALL194[1], c)
        desk, review = _printed_json(so, "desktop_command"), _printed_json(so, "review_command")
        if not (isinstance(desk, list) and isinstance(review, list) and desk and review
                and all(isinstance(t, str) for t in desk + review)):
            raise Underivable("the install answer's desktop_command / review_command are not lists of strings")
        declared["desktop_command"] = {"value": desk, "how": "the desktop_command array of the documented install's "
                                       "answer (platform194.md:16: 설치 응답의 desktop_command 문자열 배열을 순서대로 "
                                       "사용한다)"}
        declared["$HOME"] = {"value": os.path.relpath(ctx.home, ctx.bdir), "how": "the run's own home folder"}
        declared["recorded"] = {"value": bool(ctx.system_hook),
                                "how": "desktop194.py starts the interpreter the install answer names; its processes "
                                       "are recorded only with the opt-in --system-hook"}
        if key == "platform194.selftest":
            argv = desk + ["--selftest", os.path.join(ctx.home, "PM194-qt-check")]
        elif key == "platform194.portable":
            argv = desk + ["--portable", "--selftest", os.path.join(ctx.home, "PM194-portable-check")]
        elif key == "platform194.review-test":
            if review[-1:] != ["--review"]:
                raise Underivable("review_command does not end with --review")
            declared["review_command"] = {"value": review, "how": "the review_command array of the install answer "
                                          "(platform194.md:110)"}
            argv = review[:-1] + ["--review-test", os.path.join(ctx.home, "PM194-review-check")]
        else:
            raise Underivable("no recipe for " + key)
        return argv, scripts, declared, False
    raise Underivable("no recipe for " + key)

"""Declared values for the documented commands whose arguments are placeholders (Phase 4, M14).

The documents write some command lines with words the person replaces before running them (PIN, HASH, REQUEST,
"$review", /project/..., ...). run_documented.py lists such a command with its placeholders and does not run it.
For the commands below the documents themselves say where the value comes from, and that source is available
here, so the command runs with that value. Each value is one of:

  pkg_sha256 FILE     the SHA-256 of a file of the package. The package is the ZIP whose SHA-256 the person stated
                      (USER_ZIP_SHA256, checked when the ZIP was restored), so the pin is derived from the person's
                      own value - it is NOT an independently published pin, and the run says so;
  printed REF KEY     a value an earlier documented command printed (a key of its JSON output, or the 64-digit
                      digest it printed last), the way the documents tell the person to keep it ("첫 명령이 출력한
                      SHA-256", "최초 출력에서 보관한 request_sha256");
  sha256 / cat / zip_json PATH
                      computed from a file an earlier documented command wrote, or from a declared synthetic input,
                      with the shell forms the documents use (sha256sum FILE | cut -d' ' -f1, $(cat FILE));
  sandbox paths       /project, /absolute/..., $HOME/..., /tmp/... become new folders of the command's own run folder;
  synthetic WAVs      48 kHz copies of this engine's synthetic corpus (corpus214, "synthetic signals with known ground
                      truth; not real recordings"), resampled here (scipy.signal.resample_poly 160/147, PCM 24-bit),
                      for the commands that take the person's 48 kHz WAV;
  documented values   values the documents name (OS = Linux on this machine; the known SHA-256 of another file where a
                      document allows "다른 파일은 해당 파일의 알려진 해시를 사용합니다").

A command may first need other documented commands of the same document (the demo that writes the request it
verifies, ...). When those are not in its own block they run first in the block's package copy as prerequisites,
without the profile hook, so their entries are not counted for the derived command.

Values that only a person can give are never derived, and those commands keep their skip reason: approval, consent
and trust files (approval.json, approved/reviewed plans, trust digests, PM196/PM194 request consents), listening
notes and reviewer hashes, receipts of a host run, and archives that are not in the package (PM204/PM209/PM210
distributions, the locked original recording that precision.py check --audio compares against, the 204 audit
ledger). NEVER lists them with the reason the run records.
"""
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import zipfile

USER_ZIP_SHA256 = "abbfd67501e5b5b7df9021e838690964004a03c0b274971c4ec543173fef1849"
HEX64 = re.compile(r"\b[0-9a-f]{64}\b")
S = "skills/precision-production/scripts/"
R_ = "skills/precision-production/references/"


class Underivable(Exception):
    pass


# ---------------------------------------------------------------- value expressions
def PKG(rel):
    return ("pkg_sha256", rel)


def OUT(script, args, key=None):
    """a value printed by the documented command (script basename, exact documented args): JSON key, or the last
    64-digit digest it printed"""
    return ("printed", (script, args), key)


def SHA(path):
    return ("sha256", path)


def CAT(path):
    return ("cat", path)


def ZJ(zpath, member, key):
    return ("zip_json", zpath, member, key)


def LIT(v):
    return ("lit", v)


def HOME(rel):
    return ("home", rel)


def BOX(rel):
    return ("box", rel)


def TMP(rel):
    return ("tmp", rel)


PKGPIN = PKG("package-integrity.json")
PIN_WHY = ("PIN = SHA-256 of package-integrity.json of this package; the package is the ZIP whose SHA-256 the person "
           "stated (" + USER_ZIP_SHA256[:16] + "...), so the pin comes from the person's own value, not from an "
           "independent distribution record (the documents ask for one)")
WAV_WHY = ("a 48 kHz copy of the engine's synthetic corpus (synthetic signals with known ground truth, not a recording "
           "of the person), so the rights confirmation the command asks for is true")


def R(block, script, args, why, **kw):
    d = dict(block=block, script=script, args=args, why=why)
    d.update(kw)
    return d


RECIPES = [
    # --- installs pinned to package-integrity.json
    R(S + "install197.md:9", "install197.py", 'install "../../../../Studio197" --sha256 PIN', PIN_WHY,
      tokens={"PIN": PKGPIN}),
    R(S + "install199.md:9", "install199.py", 'install "../../../../Studio199" --sha256 PIN --display',
      PIN_WHY + "; --display runs on a virtual X display (Xvfb), not a physical screen", tokens={"PIN": PKGPIN},
      display=True),
    R(S + "install199.md:31", "install199.py",
      'install "../../../../Studio199" --sha256 PIN --wheelhouse WHEEL_FOLDER --wheel-pin WHEEL_PIN',
      PIN_WHY + "; WHEEL_FOLDER holds PyQt5 wheels downloaded here from PyPI (their SHA-256 equal PyPI's published "
      "digests) with the wheels.json the document describes, and WHEEL_PIN is the SHA-256 of that wheels.json - an "
      "integrity lock written here for files chosen here, not a third party's approval",
      tokens={"PIN": PKGPIN, "WHEEL_FOLDER": ("wheelhouse", "dir"), "WHEEL_PIN": ("wheelhouse", "pin")}),
    R(S + "install201.md:35", "install201.py", "pack OUTPUT.pyz --sha256 PIN",
      PIN_WHY + "; OUTPUT.pyz (a new path outside the package) is ../../../../PrecisionMusic201.pyz",
      tokens={"PIN": PKGPIN, "OUTPUT.pyz": LIT("../../../../PrecisionMusic201.pyz")}),
    R(S + "install201.md:39", "install201.py", "pack OUTPUT.pyz --sha256 PIN --wheelhouse WHEELS --wheel-pin LOCK",
      PIN_WHY + "; WHEELS/LOCK as for install199 (PyPI wheels, wheels.json written here and its SHA-256)",
      tokens={"PIN": PKGPIN, "OUTPUT.pyz": LIT("../../../../PrecisionMusic201-qt.pyz"),
              "WHEELS": ("wheelhouse", "dir"), "LOCK": ("wheelhouse", "pin")}),
    R(S + "host190.md:9", "host190.py", "install ../PM190-runtime --pin MANIFEST_SHA256", PIN_WHY,
      tokens={"MANIFEST_SHA256": PKGPIN}),
    R(S + "platform194.md:11", "platform194.py", 'install "$HOME/Precision194" --pin "$PM194_PACKAGE_SHA256"',
      PIN_WHY + "; $HOME is the run's own home folder", vars={"PM194_PACKAGE_SHA256": PKGPIN}),
    R(S + "setup191.md:27", "setup191.py", "install INSTALL_DIR --pin PIN --out installed.json",
      PIN_WHY + "; INSTALL_DIR (a new folder outside the package) is ../../../../PM191",
      tokens={"PIN": PKGPIN, "INSTALL_DIR": LIT("../../../../PM191")}),
    # --- values the same document's earlier command printed
    R("qa/finish212/desktop212_KO.md:61", "desktop212.py", '--self-test --archive "$PM_ZIP" --sha256 "$PM_SHA256"',
      "PM_ZIP / PM_SHA256 are the review ZIP and the SHA-256 that the documented synthetic run (--self-test --demo-dir "
      ".) printed (desktop212_KO.md:20: 프로그램이 반환한 SHA-256과 새 review212.zip)",
      vars={"PM_ZIP": OUT("desktop212.py", "--self-test --demo-dir .", "generated"),
            "PM_SHA256": OUT("desktop212.py", "--self-test --demo-dir .", "zip_sha256")},
      verify=[("PM_ZIP", "PM_SHA256")]),
    R("qa/finish212/formant212_KO.md:9", "formant212.py", "verify demo.json HASH",
      "HASH is the SHA-256 the documented demo command printed (formant212_KO.md:7)",
      tokens={"HASH": OUT("formant212.py", "demo demo.json", "sha256")}),
    R("qa/finish212/formant212_KO.md:9", "formant212.py", "verify-study study.json HASH",
      "HASH is the SHA-256 the documented study command printed (formant212_KO.md:7)",
      tokens={"HASH": OUT("formant212.py", "study study.json", "sha256")}),
    R("qa/expansion/README_KO.md:15", "precision_studio.py", "--verify check209.zip SHA256",
      "SHA256 is the digest the documented --demo command printed for check209.zip",
      tokens={"SHA256": OUT("precision_studio.py", "--demo --compare --listen --out check209.zip")},
      verify=[("check209.zip", "SHA256")]),
    R("qa/finish212/README_KO.md:16", "precision212.py", "--demo --verify ../check212.zip PIN",
      "PIN is the SHA-256 the documented --demo --out ../check212.zip printed (README_KO.md:14: 새 ZIP을 만들 때 출력된 "
      "64자리 SHA-256)",
      pre=[("precision212.py", "--demo --out ../check212.zip")],
      tokens={"PIN": OUT("precision212.py", "--demo --out ../check212.zip", "sha256")},
      verify=[("../check212.zip", "PIN")]),
    R("qa/research/README_KO.md:15", "precision211.py", "--demo --units --verify ../native211.zip HASH",
      "HASH is the result SHA-256 the documented first run printed (README_KO.md:22)",
      tokens={"HASH": OUT("precision211.py", "--demo --units --out ../native211.zip", "sha256")},
      verify=[("../native211.zip", "HASH")]),
    R("qa/research/vowel211.md:9", "vowel211.py", "verify ../vowel211.json HASH",
      "HASH is the SHA-256 the documented demo command printed (vowel211.md:7)",
      tokens={"HASH": OUT("vowel211.py", "demo ../vowel211.json", "sha256")}),
    R("qa/revision/README_KO.md:15", "check210.py", "../Demo210.zip HASH",
      "HASH is the digest the documented --demo command printed for ../Demo210.zip (run first: it is in another block)",
      pre=[("precision_studio.py", "--demo --compare --listen --out ../Demo210.zip")],
      tokens={"HASH": OUT("precision_studio.py", "--demo --compare --listen --out ../Demo210.zip")},
      verify=[("../Demo210.zip", "HASH")]),
    R("qa/revision/README_KO.md:32", "precision_studio.py", '--folder "$t/work" --receipt "$receipt"',
      "the shell variables are the document's own assignments in the same block (t=../lab210, "
      "receipt=$(cat \"$t/receipt.txt\"), source/intent = sha256sum of the files qa/lab210.py wrote)", docvars=True),
    R("qa/revision/README_KO.md:48", "check210.py", '../Stereo210.zip "$review"',
      "review=$(sha256sum ../Stereo210.zip | cut -d' ' -f1) as the document assigns it; ../Stereo210.zip comes from the "
      "documented commands of the block before (run first)", docvars=True,
      pre=[("lab210.py", "../lab210"), ("precision_studio.py", '--folder "$t/work" --receipt "$receipt"')]),
    R("qa/revision/README_KO.md:48", "audition210.py", '--review ../Stereo210.zip "$review"',
      "the shell variables are the document's own assignments (t, receipt, source from the block before; review from "
      "this block); ../lab210 and ../Stereo210.zip come from the documented commands of the block before (run first)",
      docvars=True,
      pre=[("lab210.py", "../lab210"), ("precision_studio.py", '--folder "$t/work" --receipt "$receipt"')]),
    R("qa/research/README_KO.md:33", "precision_studio.py", '--folder "$t/work" --receipt "$receipt"',
      "the shell variables are the document's own assignments in the same block (t=../fixture, receipt=$(cat ...), "
      "source/options = sha256sum of the files qa/lab210.py wrote)", docvars=True),
    R("qa/research/README_KO.md:44", "precision211.py", "--review ../base.zip BASE_HASH",
      "BASE_HASH is the digest the documented base run printed for ../base.zip; t, receipt, source are the document's "
      "own assignments; ../fixture and ../base.zip come from the documented commands of the block before (run first)",
      docvars=True,
      pre=[("lab210.py", "../fixture --bars 90 --bits 24"),
           ("precision_studio.py", '--folder "$t/work" --receipt "$receipt"')],
      tokens={"BASE_HASH": OUT("precision_studio.py", '--folder "$t/work" --receipt "$receipt"')},
      verify=[("../base.zip", "BASE_HASH")]),
    R("qa/finish212/README_KO.md:33", "precision_studio.py", "--folder SESSION --receipt RECEIPT",
      "SESSION, RECEIPT and ORIGINAL_WAV are the session folder, receipt and original that the package's own session "
      "generator writes (qa/lab210.py ../lab210, documented in qa/revision/README_KO.md:32; run first), SOURCE_PIN "
      "their sha256sum (as qa/revision/README_KO.md:35 computes it)",
      pre=[("lab210.py", "../lab210")],
      tokens={"SESSION": LIT("../lab210/work"), "RECEIPT": CAT("../lab210/receipt.txt"),
              "ORIGINAL_WAV": LIT("../lab210/original.wav"), "SOURCE_PIN": SHA("../lab210/original.wav")}),
    R("qa/finish212/README_KO.md:33", "precision212.py", "--review ../base.zip BASE_PIN",
      "as the command before; BASE_PIN is the digest that command printed for ../base.zip",
      pre=[("lab210.py", "../lab210")],
      tokens={"SESSION": LIT("../lab210/work"), "RECEIPT": CAT("../lab210/receipt.txt"),
              "ORIGINAL_WAV": LIT("../lab210/original.wav"), "SOURCE_PIN": SHA("../lab210/original.wav"),
              "BASE_PIN": OUT("precision_studio.py", "--folder SESSION --receipt RECEIPT")},
      verify=[("../base.zip", "BASE_PIN")]),
    R("qa/finish212/arrange212_KO.md:41", "arrange212.py", "verify ../pair90/request.json REQUEST",
      "REQUEST / REVIEW are the request_sha256 / review_sha256 the documented demo printed (arrange212_KO.md:39; run "
      "first: it is in another block)",
      pre=[("arrange212.py", "demo ../pair90 --bars 90")],
      tokens={"REQUEST": OUT("arrange212.py", "demo ../pair90 --bars 90", "request_sha256"),
              "REVIEW": OUT("arrange212.py", "demo ../pair90 --bars 90", "review_sha256")},
      verify=[("../pair90/request.json", "REQUEST"), ("../pair90/review.zip", "REVIEW")]),
    R("qa/finish212/arrange212_KO.md:41", "arrange212.py", "run ../local/request.json REQUEST",
      "the person's local request is not available: the documented demo's request (../pair20, run first) stands in "
      "for ../local/request.json, and REQUEST is the request_sha256 that demo printed",
      pre=[("arrange212.py", "demo ../pair20")],
      tokens={"../local/request.json": LIT("../pair20/request.json"),
              "REQUEST": OUT("arrange212.py", "demo ../pair20", "request_sha256")}),
    R("qa/finish212/alignment212_KO.md:17", "alignment212.py", "run ../captures/request.json REQUEST",
      "captured files of the person are not available: the documented demo's folder (../delay_plain, run first) stands "
      "in for ../captures, and REQUEST is the request_sha256 that demo printed (alignment212_KO.md:15)",
      pre=[("alignment212.py", "demo ../delay_plain")],
      tokens={"../captures/request.json": LIT("../delay_plain/request.json"),
              "REQUEST": OUT("alignment212.py", "demo ../delay_plain", "request_sha256")}),
    R("qa/finish212/alignment212_KO.md:17", "alignment212.py", "verify ../captures/request.json REQUEST",
      "as the command before; REVIEW is the review_sha256 the documented run command printed for ../delay_check.zip",
      pre=[("alignment212.py", "demo ../delay_plain")],
      tokens={"../captures/request.json": LIT("../delay_plain/request.json"),
              "REQUEST": OUT("alignment212.py", "demo ../delay_plain", "request_sha256"),
              "REVIEW": OUT("alignment212.py", "run ../captures/request.json REQUEST ../delay_check.zip",
                            "review_sha256")},
      verify=[("../delay_check.zip", "REVIEW")]),
    R("qa/finish212/separation212_KO.md:18", "separation212.py", "run ../room_stereo/request.json REQUEST",
      "REQUEST is the request_sha256 the documented demo ../room_stereo printed (separation212_KO.md:15; run first)",
      pre=[("separation212.py", "demo ../room_stereo")],
      tokens={"REQUEST": OUT("separation212.py", "demo ../room_stereo", "request_sha256")}),
    R("qa/finish212/separation212_KO.md:18", "separation212.py", "verify ../room_stereo/request.json REQUEST",
      "REQUEST / REVIEW are the request_sha256 / review_sha256 the documented demo printed (run first)",
      pre=[("separation212.py", "demo ../room_stereo")],
      tokens={"REQUEST": OUT("separation212.py", "demo ../room_stereo", "request_sha256"),
              "REVIEW": OUT("separation212.py", "demo ../room_stereo", "review_sha256")},
      verify=[("../room_stereo/request.json", "REQUEST"), ("../room_stereo/review.zip", "REVIEW")]),
    R("qa/research/velocity211.md:16", "velocity211.py", "verify ../velocity_demo/request.json REQUEST",
      "REQUEST / REVIEW are the request_sha256 / review_sha256 the documented demo printed (velocity211.md:14; run "
      "first)",
      pre=[("velocity211.py", "demo ../velocity_demo")],
      tokens={"REQUEST": OUT("velocity211.py", "demo ../velocity_demo", "request_sha256"),
              "REVIEW": OUT("velocity211.py", "demo ../velocity_demo", "review_sha256")},
      verify=[("../velocity_demo/request.json", "REQUEST"), ("../velocity_demo/review.zip", "REVIEW")]),
    R("qa/research/velocity211.md:35", "velocity211.py", "run ../captures/request.json REQUEST",
      "files the person measured are not available: the documented demo's folder (../velocity_demo, run first) stands "
      "in for ../captures, and REQUEST is the request_sha256 that demo printed",
      pre=[("velocity211.py", "demo ../velocity_demo")],
      tokens={"../captures/request.json": LIT("../velocity_demo/request.json"),
              "REQUEST": OUT("velocity211.py", "demo ../velocity_demo", "request_sha256")}),
    R("qa/finish212/stems212_KO.md:27", "stems212.py", "request.json SHA256 review.zip",
      "the person's own files are not available: the inputs the documented demo ZIP provides for reproducing the test "
      "(stems212_KO.md:17, inputs/request.json and inputs/*.wav of stems-demo.zip, run first) stand in, and SHA256 is "
      "the SHA-256 of that request file",
      pre=[("stems212.py", "--demo stems-demo.zip")], prep=[("unzip_dir", "stems-demo.zip", "inputs/", "inputs")],
      tokens={"request.json": LIT("inputs/request.json"), "SHA256": SHA("inputs/request.json")},
      ok_codes=({2, 3}, "qa/finish212/stems212_KO.md:20 (일반 실행: 2 후보 기각, 3 보류 또는 검토 전용)")),
    R("qa/finish212/stems212_KO.md:27", "stems212.py", "--verify request.json SHA256 review.zip",
      "as the command before (the demo ZIP's inputs, the SHA-256 of their request file)",
      pre=[("stems212.py", "--demo stems-demo.zip")], prep=[("unzip_dir", "stems-demo.zip", "inputs/", "inputs")],
      tokens={"request.json": LIT("inputs/request.json"), "SHA256": SHA("inputs/request.json")}),
    R("qa/finish212/styles212_KO.md:5", "styles212.py", "--request examples/request.json SHA256",
      "SHA256 is the SHA-256 of examples/request.json, which the documented --example examples wrote",
      tokens={"SHA256": SHA("examples/request.json")}),
    R("qa/contract205/README_KO.md:17", "precision205.py", "--request 입력.json 입력의SHA256",
      "the person's request is not available: the package's own session204 request example (examples204/"
      "session204.json, the format README_KO.md:17 names) stands in, and the hash is its SHA-256",
      tokens={"입력.json": LIT("examples204/session204.json"), "입력의SHA256": SHA("examples204/session204.json")}),
    R("qa/contract205/README_KO.md:17", "precision205.py", "--archive 작업.zip --sha256 ZIP해시",
      "작업.zip is the session204 review ZIP the documented lab command writes (session204.md:7, run first); ZIP해시 is "
      "the SHA-256 it printed and 세션영수증 the result.receipt of its review.json, as README_KO.md:18 says to keep",
      pre=[("precision.py", "lab --request examples204/session204.json --out ../pm204.zip")],
      tokens={"작업.zip": LIT("../pm204.zip"),
              "ZIP해시": OUT("precision.py", "lab --request examples204/session204.json --out ../pm204.zip", "sha256"),
              "세션영수증": ZJ("../pm204.zip", "review.json", "result.receipt")},
      verify=[("../pm204.zip", "ZIP해시")]),
    R(S + "session204.md:21", "adjudicate204.py", '../pm204.zip --sha256 "$ZIP_SHA256" --receipt "$RECEIPT"',
      "ZIP_SHA256 / RECEIPT are the ZIP's SHA-256 printed by the documented lab command (session204.md:7, run first) "
      "and the result.receipt of its review.json, the two values session204.md:13 says to keep",
      pre=[("precision.py", "lab --request examples204/session204.json --out ../pm204.zip")],
      vars={"ZIP_SHA256": OUT("precision.py", "lab --request examples204/session204.json --out ../pm204.zip",
                              "sha256"),
            "RECEIPT": ZJ("../pm204.zip", "review.json", "result.receipt")},
      verify=[("../pm204.zip", "ZIP_SHA256")]),
    R(S + "draft195.md:17", "copy195.py", "copy preview.zip RECEIPT",
      "RECEIPT is result.receipt of review.json in preview.zip, which the documented lab command writes (draft195.md:"
      "13-16, run first)",
      pre=[("examples195.py", "cases draft195"),
           ("precision.py", "lab --request cases/draft195/request.json --out preview.zip")],
      tokens={"RECEIPT": ZJ("preview.zip", "review.json", "result.receipt")}),
    R(S + "draft195.md:17", "copy195.py", "restore preview.zip RECEIPT",
      "as the command before",
      pre=[("examples195.py", "cases draft195"),
           ("precision.py", "lab --request cases/draft195/request.json --out preview.zip")],
      tokens={"RECEIPT": ZJ("preview.zip", "review.json", "result.receipt")}),
    R("qa/finish212/pulse212_KO.md:9", "pulse212.py", "session work original.wav pulse.json",
      "the paths are examples (pulse212_KO.md:7): the session folder, original and receipt that the package's own "
      "session generator writes (qa/lab210.py ../lab210, run first) stand in for work, original.wav and receipt.txt",
      pre=[("lab210.py", "../lab210")],
      tokens={"work": LIT("../lab210/work"), "original.wav": LIT("../lab210/original.wav")},
      raw={'"$(cat receipt.txt)"': CAT("../lab210/receipt.txt")}),
    R("qa/finish212/daw212_KO.md:33", "daw212.py", "--preflight kit PLAN_PIN",
      "PLAN_PIN is the plan_sha256 the documented synthetic preparation (--demo kit) printed (daw212_KO.md:29; run "
      "first)", pre=[("daw212.py", "--demo kit")],
      tokens={"PLAN_PIN": OUT("daw212.py", "--demo kit", "plan_sha256")},
      ok_codes=({3}, "qa/finish212/daw212_KO.md:83-85 (PREPARED/HOLD는 종료 코드 3)")),
    R("qa/finish212/daw212_KO.md:58", "daw212.py", "--inspect kit PLAN_PIN inspected.json",
      "PLAN_PIN as for --preflight; the host captures the inspection reads come from REAPER, which was not run, so a "
      "rejection is the expected result", pre=[("daw212.py", "--demo kit")],
      tokens={"PLAN_PIN": OUT("daw212.py", "--demo kit", "plan_sha256")},
      ok_codes=({3}, "qa/finish212/daw212_KO.md:83-85 (HOLD는 종료 코드 3)")),
    R("qa/finish212/jsfx212_KO.md:37", "install_jsfx212.py", '--install "$effects"',
      "effects=\"/path/to/REAPER/Effects\" is a placeholder path: REAPER's Linux resource folder of the run's own home "
      "($HOME/.config/REAPER/Effects, created empty) stands in", vars={"effects": HOME(".config/REAPER/Effects")},
      prep=[("mkdir", HOME(".config/REAPER/Effects"))]),
    R("qa/finish212/jsfx212_KO.md:37", "install_jsfx212.py", '--check "$effects"',
      "as the command before", vars={"effects": HOME(".config/REAPER/Effects")},
      prep=[("mkdir", HOME(".config/REAPER/Effects"))]),
    R("qa/revision/vault210.md:11", "vault210.py", "inspect ../PM209_Plugin.zip",
      "PM209_Plugin.zip is not available; vault210.md:20 allows another file with that file's known hash: a copy of "
      "the restored PM212 ZIP (SHA-256 stated by the person) stands in",
      prep=[("orig_zip", "../PM212_Plugin.zip")], tokens={"../PM209_Plugin.zip": LIT("../PM212_Plugin.zip")}),
    R("qa/revision/vault210.md:11", "vault210.py", "append ../PMVault ../PM209_Plugin.zip --head H0",
      "as inspect: the PM212 ZIP copy with its known SHA-256 (stated by the person) in place of PM209's; H0 is the "
      "head the documented init printed",
      prep=[("orig_zip", "../PM212_Plugin.zip")],
      tokens={"../PM209_Plugin.zip": LIT("../PM212_Plugin.zip"),
              "74a69c09691f8ca4d753527d09e5b6957d9a237911545668400b3fb4083a1385": LIT(USER_ZIP_SHA256),
              "H0": OUT("vault210.py", "init ../PMVault", "head")}),
] + [
    R("qa/revision/vault210.md:11", "vault210.py", a,
      "H1 is the head the documented append printed (vault210.md: 새 세대마다 head를 별도로 보관)",
      tokens={"H1": OUT("vault210.py", "append ../PMVault ../PM209_Plugin.zip --head H0 --expect "
                        "74a69c09691f8ca4d753527d09e5b6957d9a237911545668400b3fb4083a1385", "head")})
    for a in ("verify ../PMVault --head H1", "manifest ../PMVault ../commit1.json --head H1",
              "replica ../PMVault ../PMReplica --head H1", "restore ../PMReplica ../restored209 --head H1")
] + [
    R(S + "peak204.md:56", "test_peak204.py", "--benchmark > /tmp/peak204-check.json",
      "/tmp/peak204-check.json is written in the run's own temporary folder", redirect=TMP("peak204-check.json")),
    R("START_HERE_KO.md:457", "preedit183.py", "--root /absolute/project",
      "/absolute/... is a new folder of the run; the manifest is the package's example (requests/preedit-manifest-"
      "example.json, issue-register-v183.0.md:17: 예시만 제공), so the expected result is the documented "
      "PRE_EDIT_BLOCKED hold", prefix={"/absolute": BOX("absolute")},
      prep=[("mkdir", BOX("absolute/project")),
            ("pkg_copy", "requests/preedit-manifest-example.json", BOX("absolute/project/preedit-manifest.json"))]),
    R(R_ + "issue-register-v183.0.md:15", "preedit183.py", "--root /absolute/project",
      "as START_HERE_KO.md:457", prefix={"/absolute": BOX("absolute")},
      prep=[("mkdir", BOX("absolute/project")),
            ("pkg_copy", "requests/preedit-manifest-example.json", BOX("absolute/project/preedit-manifest.json"))]),
] + [
    R(R_ + "engine-v2.md:7", "audit.py", "bootstrap --out /project/registry.json",
      "/project is a new folder of the run", prefix={"/project": BOX("project")}, prep=[("mkdir", BOX("project"))]),
    R(R_ + "engine-v2.md:7", "engine.py", "analyze --wav /project/working/lead.wav",
      "/project is a new folder of the run; working/lead.wav is " + WAV_WHY, prefix={"/project": BOX("project")},
      prep=[("wav48", "music_mono", BOX("project/working/lead.wav"))]),
    R(R_ + "engine-v2.md:7", "precision.py", "measure --wav /project/render-v2/mix.wav",
      "the approved mix render needs an approved plan (never made here): " + WAV_WHY + " stands in for "
      "/project/render-v2/mix.wav", prefix={"/project": BOX("project")},
      prep=[("wav48", "music_stereo", BOX("project/render-v2/mix.wav"))]),
    R(R_ + "engine-v15.md:5", "v15.py", "registry --scope NEON_ORBIT_PARTIAL --out /project/registry.json",
      "/project is a new folder of the run", prefix={"/project": BOX("project")}, prep=[("mkdir", BOX("project"))]),
    R(R_ + "engine-v6.md:7", "verify_v6.py", "registry --out /project/source-inventory.json",
      "/project is a new folder of the run", prefix={"/project": BOX("project")}, prep=[("mkdir", BOX("project"))]),
    R(R_ + "engine-v6.md:7", "v6.py", "timeline --out /project/timeline.json",
      "/project is a new folder of the run", prefix={"/project": BOX("project")}, prep=[("mkdir", BOX("project"))]),
    R(R_ + "engine-v6.md:7", "v6.py", "analyze --wav /project/working/lead.wav",
      "/project is a new folder of the run; working/lead.wav is " + WAV_WHY, prefix={"/project": BOX("project")},
      prep=[("wav48", "music_mono", BOX("project/working/lead.wav"))]),
] + [
    R(R_ + "engine-v6.md:7", s, a,
      "the DSP output needs a reviewed plan (never made here): a float64 WAV made from " + WAV_WHY + " stands in for "
      "/project/dsp-output/mix-f64.wav", prefix={"/project": BOX("project")},
      prep=[("wav48_f64", "music_stereo", BOX("project/dsp-output/mix-f64.wav"))])
    for s, a in (("v6.py", "master --wav /project/dsp-output/mix-f64.wav"),
                 ("v6.py", "limit_master --wav /project/dsp-output/mix-f64.wav"),
                 ("verify_v6.py", "inspect --wav /project/dsp-output/mix-f64.wav"))
] + [
    R(R_ + "engine-v6.md:7", "verify_v6.py", "translate --wav /project/gain-master/master-24.wav",
      "master-24.wav is what the documented master command of this block wrote from the stand-in mix",
      prefix={"/project": BOX("project")}),
    R(R_ + "workflow.md:13", "precision.py", "ledger --out /absolute/project/source-lines.jsonl",
      "/absolute/project is a new folder of the run", prefix={"/absolute": BOX("absolute")},
      prep=[("mkdir", BOX("absolute/project"))]),
    R(R_ + "workflow.md:13", "precision.py", "grid --out /absolute/project/grid.csv",
      "/absolute/project is a new folder of the run", prefix={"/absolute": BOX("absolute")},
      prep=[("mkdir", BOX("absolute/project"))]),
    R(R_ + "workflow.md:13", "precision.py", "measure --wav /absolute/project/render.wav",
      "the person's render is not available: " + WAV_WHY + " stands in", prefix={"/absolute": BOX("absolute")},
      prep=[("wav48", "music_stereo", BOX("absolute/project/render.wav"))]),
] + [
    R(R_ + doc, "review_cli.py", args,
      "the request is the example JSON the document gives next to the command (%s), written to %s; %s is a new empty "
      "folder of the run" % (doc.rsplit(":", 1)[0], spec, root),
      prep=[("doc_json", R_ + doc.rsplit(":", 1)[0], int(doc.rsplit(":", 1)[1]), spec), ("mkdir", BOX("project_root"))],
      tokens={root: BOX("project_root")} if root == "PRIVATE_PROJECT" else {}, prefix={root: BOX("project_root")})
    for doc, args, spec, root in (
        ("540-task-report-v106.0.md:720", "--spec request.json --out new-result.json --root PROJECT_ROOT",
         "request.json", "PROJECT_ROOT"),
        ("540-task-report-v107.0.md:740", "--spec request.json --out new-result.json --root PROJECT_ROOT",
         "request.json", "PROJECT_ROOT"),
        ("remaining-task-report-v108.0.md:579", "--spec request.json --out PROJECT_ROOT/new-result.json",
         "request.json", "PROJECT_ROOT"),
        ("remaining-task-report-v109.0.md:489", "--spec request.json --out PROJECT_ROOT/new-result.json",
         "request.json", "PROJECT_ROOT"),
        ("remaining-task-report-v113.0.md:99", "--spec REQUEST.json --out NEW_RESULT.json --root PRIVATE_PROJECT",
         "REQUEST.json", "PRIVATE_PROJECT"))
] + [
    # --- synthetic inputs and values of the same block
    R(S + "platform194.md:127", "store194.py", 'archive input.wav --pin "$WAV_SHA256"',
      "input.wav is " + WAV_WHY + "; WAV_SHA256 its SHA-256; FIRST / SECOND are two new folders of the run owned by "
      "the operator and not writable by others (platform194.md:122); the command runs as an unprivileged user "
      "(nobody), because store194 checks that a read-only object refuses writing, which root bypasses",
      prep=[("wav48", "music_stereo", "input.wav"), ("mkdir700", BOX("replica_first")),
            ("mkdir700", BOX("replica_second"))],
      vars={"WAV_SHA256": SHA("input.wav"), "FIRST": BOX("replica_first"), "SECOND": BOX("replica_second")},
      as_user=True),
    R(S + "platform194.md:127", "store194.py", 'restore restored.wav --pin "$INDEX_SHA256"',
      "INDEX_SHA256 is the index_sha256 the documented archive command printed (platform194.md:131); FIRST / SECOND "
      "as there", vars={"INDEX_SHA256": OUT("store194.py", 'archive input.wav --pin "$WAV_SHA256" --replica "$FIRST" '
                                                          '--replica "$SECOND"', "index_sha256"),
                        "FIRST": BOX("replica_first"), "SECOND": BOX("replica_second")}, as_user=True),
    R(S + "install197.md:33", "install197.py", "store input.wav d0 d1 d2 d3 d4 d5 d6 --sha256 ORIGINAL_SHA256",
      "input.wav is " + WAV_WHY + "; ORIGINAL_SHA256 is its SHA-256 (install197.md:37); d0-d6 are seven new folders "
      "of the run", prep=[("wav48", "music_stereo", "input.wav")] + [("mkdir", "d%d" % i) for i in range(7)],
      tokens={"ORIGINAL_SHA256": SHA("input.wav")}),
    R(S + "install197.md:33", "install197.py", "recover copy.wav d0 - d2 - d4 - d6 --sha256 INDEX_SHA256",
      "INDEX_SHA256 is the index_sha256 the documented store command printed (install197.md:37)",
      tokens={"INDEX_SHA256": OUT("install197.py", "store input.wav d0 d1 d2 d3 d4 d5 d6 --sha256 ORIGINAL_SHA256 "
                                                   "--rights-confirmed", "index_sha256")}),
    R(S + "install201.md:54", "install201.py", "snapshot SOURCE.wav --sha256 SOURCE_HASH",
      "SOURCE.wav is " + WAV_WHY + "; SOURCE_HASH is its SHA-256; VAULT is a new folder of the run",
      prep=[("wav48", "music_stereo", "SOURCE.wav"), ("mkdir", "VAULT")], tokens={"SOURCE_HASH": SHA("SOURCE.wav")}),
    R(S + "install201.md:54", "install201.py", "snapshot NEXT.wav --sha256 NEXT_HASH",
      "NEXT.wav is another 48 kHz synthetic corpus copy; NEXT_HASH its SHA-256; COUNT / HEAD are the count and head the "
      "documented first snapshot printed (install201.md:50)",
      prep=[("wav48", "melody_stereo", "NEXT.wav")],
      tokens={"NEXT_HASH": SHA("NEXT.wav"),
              "COUNT": OUT("install201.py", "snapshot SOURCE.wav --sha256 SOURCE_HASH --history VAULT --count 0 "
                                            "--rights-confirmed", "count"),
              "HEAD": OUT("install201.py", "snapshot SOURCE.wav --sha256 SOURCE_HASH --history VAULT --count 0 "
                                           "--rights-confirmed", "head")}),
    R(S + "install201.md:54", "install201.py", "recover COPY.wav --history VAULT --count COUNT --head HEAD",
      "COUNT / HEAD are the latest count and head, printed by the documented second snapshot (install201.md:50)",
      tokens={"COUNT": OUT("install201.py", "snapshot NEXT.wav --sha256 NEXT_HASH --history VAULT --count COUNT "
                                            "--head HEAD --rights-confirmed", "count"),
              "HEAD": OUT("install201.py", "snapshot NEXT.wav --sha256 NEXT_HASH --history VAULT --count COUNT --head "
                                           "HEAD --rights-confirmed", "head")}),
    R(S + "install199.md:50", "install199.py",
      "readback catalog.json restored.wav d0 d1 d2 d3 d4 d5 d6 --sha256 CATALOG_PIN",
      "catalog.json and the seven images PM199_0.iso..PM199_6.iso come from the install199 archive example the "
      "documents give (install199.md:45 '예제 생성 시 qa/examples199.py의 작업 이름으로 install199를 사용한다'; "
      "START_HERE_KO.md:174-177 `examples199.py cases199 TASK` then `precision.py lab --request "
      "cases199/TASK/request.json --out review199.zip`, run first without the profile hook); CATALOG_PIN is the SHA-256 "
      "of that catalog.json, equal to the catalog_sha256 of the archive's restore.json; restored.wav is a new path. "
      "Declared adaptation for the media: each ISO image is not written to a separate disc - its files are extracted "
      "with pycdlib into folder dN (a library installed here from PyPI with the person's yes, outside the package and "
      "the system Python) and the seven folders are bind-mounted read-only in a user mount namespace (unshare -Urm) "
      "for this command only, so --require-readonly reads seven read-only file systems on one device "
      "(distinct_device_ids 1), not seven physical media",
      prep=[("doc_example_task", "199", "install199", "cases199", "review199.zip"),
            ("iso_folders", "review199.zip", "media199", 7)],
      tokens={"catalog.json": BOX("media199/catalog.json"), "restored.wav": BOX("media199/restored.wav"),
              "CATALOG_PIN": ("sha256", BOX("media199/catalog.json")),
              **{"d%d" % i: BOX("media199/d%d" % i) for i in range(7)}},
      readonly=["d%d" % i for i in range(7)],
      check_equal=[(("sha256", BOX("media199/catalog.json")),
                    ("json_file", BOX("media199/restore.json"), "spec.catalog_sha256"))]),
]

# commands that keep their skip reason, with the reason recorded (block, script, args prefix) -> why
NEVER = [
    ("qa/finish212/arrange212_KO.md:55", "arrange212.py", "run ../pair90/request.json REQUEST ../next.zip --notes",
     "USER_HASH / REVIEWER_HASH pin the listening notes of the person and of an independent reviewer: never written "
     "here"),
    ("qa/contract205/README_KO.md:17", "review_legacy205.py", "", "needs the previous PM204_Plugin.zip distribution, "
     "which is not in the package"),
    ("qa/revision/README_KO.md:101", "replay209.py", "", "needs the PM209_Plugin.zip distribution, which is not in the "
     "package"),
    ("qa/research/README_KO.md:63", "replay210.py", "", "needs the PM210_Plugin.zip distribution and a historical "
     "result, which are not in the package"),
    ("qa/revision/vault210.md:39", "vault210.py", "impact", "needs ledger118019.csv.gz (the preserved 204 audit "
     "ledger), which is not in the package"),
    (R_ + "engine-v2.md:7", "engine.py", "mix --plan /project/approved-plan.json", "needs a plan the person approved"),
    (R_ + "engine-v2.md:7", "audit.py", "verify", "needs the person's approval file and a reviewed registry"),
    (R_ + "engine-v6.md:7", "v6.py", "process --plan /project/reviewed-plan.json", "needs a reviewed plan"),
    (R_ + "engine-v6.md:7", "v6.py", "daw --render /project/dsp-output", "needs the output of the reviewed plan's "
     "process step"),
    (R_ + "engine-v15.md:5", "v15.py", "", "needs approval and trust files of the person"),
    (R_ + "engine-v25.md:7", "v25.py", "build", "needs approval and trust files and an externally verified trust "
     "digest"),
    (R_ + "engine-v100.2.md:11", "v25.py", "recover_lock", "the lock is written by the approval-gated build"),
    (S + "host202.md", "host202.py", "", "the commands are for Windows and macOS (a logged-in desktop of that system; "
     "AudioToolbox for au)"),
    (S + "host190.md:53", "host190.py", "inspect", "CONTRACT_SHA256 pins a REAPER run of the person (run.lua with a "
     "chosen trusted effect), which was not made"),
    ("qa/finish212/daw212_KO.md:71", "daw212.py", "--link", "RECEIPT is the receipt of a REAPER capture of the person"),
    ("qa/finish212/daw212_KO.md:27", "daw212.py", "--prepare", "request.json is the person's own request for their "
     "WAV with their rights and clock confirmations"),
    ("qa/finish212/formant212_KO.md:20", "formant212.py", "", "request.json is the person's voice206 request with "
     "their permissions for an auxiliary track"),
]
NEVER += [
    ("qa/finish212/desktop212_KO.md:30", "desktop212.py", "--archive", "opens the local review window and waits for the "
     "person (the same archive check runs in the documented --self-test --archive command)"),
    ("qa/revision/vault210.md:39", "vault210.py", "changes", "H2 is the head after two extracted plugin roots are "
     "added (vault210.md:36), which the document describes without the command lines"),
    (R_ + "engine-v100.4.md", "review_cli.py", "", "spec.json is the person's request; the document gives no example "
     "next to the command"),
    (R_ + "engine-v101.0.md", "review_cli.py", "", "request.json is the person's request; the document gives no "
     "complete example next to the command"),
    (R_ + "engine-v102.0.md", "review_cli.py", "", "REQUEST.json is the person's request; the document gives no "
     "example next to the command"),
    (R_ + "remaining-task-report-v111.0.md", "review_cli.py", "", "request.json is the person's request; the document "
     "gives no example next to the command"),
    (R_ + "remaining-task-report-v114.0.md", "review_cli.py", "", "request.json is the person's request; the document "
     "gives no example next to the command"),
    (R_ + "remaining-task-report-v115.0.md", "review_cli.py", "", "the document's example leaves the parameters "
     "out ({...})"),
    (R_ + "remaining-task-report-v116.0.md", "review_cli.py", "", "the document's example needs the SHA-256 of the "
     "person's vocal.wav (<actual SHA256>)"),
    (R_ + "engine-v25.md:7", "v25.py", "inspect_plan", "plan.json is the person's production plan"),
    (S + "platform194.md:79", "platform194.py", "freeze", "applies fs-verity, which this machine's file system does "
     "not support (the document records the same block)"),
    (S + "stems191.md", "precision.py", "lab --request /path/to/input/request.json", "the request is written by the "
     "document's example code for the person's own stems"),
]
NEVER_PREFIX = [
    (R_ + "engine-v", "precision.py", "check --audio", "precision.py check --audio compares the ZIP with the locked "
     "original recording (references/source-lock.json) and refuses a substitute; the recording is not in the package"),
    (R_ + "workflow.md", "precision.py", "check --audio", "precision.py check --audio compares the ZIP with the locked "
     "original recording and refuses a substitute; the recording is not in the package"),
    (R_ + "workflow.md", "precision.py", "stage --audio", "stage reads the locked original recording, which is not in "
     "the package"),
]


def _match(c, block, script, args):
    """block: a block id (document:line), or a prefix of document paths when it has no line number"""
    exact = re.search(r":\d+$", block) is not None
    return (c.get("block") == block if exact else c.get("block", "").startswith(block)) and \
        os.path.basename(c.get("script_rel") or c.get("script") or "") == script and \
        (c.get("args") or "").strip().startswith(args)


def recipe(c):
    for r in RECIPES:
        if _match(c, r["block"], r["script"], r["args"]):
            return r
    return None


def never(c):
    for b, s, a, why in NEVER + NEVER_PREFIX:
        if _match(c, b, s, a):
            return why
    return None


# ---------------------------------------------------------------- doc shell variables
ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def doc_assignments(pkg, doc_line):
    """The plain shell assignments (name=value) of the document's fenced blocks before the command's line."""
    path, line = doc_line.rsplit(":", 1)
    line = int(line)
    out, fence = [], False
    with open(os.path.join(pkg, path), encoding="utf-8", errors="replace") as fh:
        for i, s in enumerate(fh, 1):
            if i >= line:
                break
            st = s.strip()
            if st.startswith("```"):
                fence = not fence
                continue
            m = ASSIGN.match(st) if fence else None
            if m:
                out.append((m.group(1), m.group(2), i))
    return out


VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def expand(s, env, strict=True):
    def sub(m):
        k = m.group(1) or m.group(2)
        if k not in env:
            if strict:
                raise Underivable("variable $%s has no value" % k)
            return m.group(0)
        return env[k]
    return VAR.sub(sub, s)


def eval_rhs(rhs, env, cwd):
    """The documents' assignment forms: literal / "..." with $var, $(cat FILE), $(sha256sum FILE | cut -d' ' -f1)."""
    rhs = rhs.strip()
    m = re.fullmatch(r'\$\(cat\s+("[^"]*"|\S+)\)', rhs)
    if m:
        p = expand(m.group(1).strip('"'), env)
        with open(os.path.join(cwd, p), encoding="utf-8") as fh:
            return fh.read().rstrip("\n")
    m = re.fullmatch(r"""\$\(sha256sum\s+("[^"]*"|\S+)\s*\|\s*cut\s+-d\s*(?:' '|" ")\s+-f\s*1\)""", rhs)
    if m:
        return _sha(os.path.join(cwd, expand(m.group(1).strip('"'), env)))
    if "$(" in rhs or "`" in rhs:
        raise Underivable("assignment form not supported: " + rhs[:80])
    if len(rhs) >= 2 and rhs[0] == rhs[-1] == "'":
        return rhs[1:-1]
    if len(rhs) >= 2 and rhs[0] == rhs[-1] == '"':
        rhs = rhs[1:-1]
    return expand(rhs, env)


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------- synthetic 48 kHz inputs
SYNTH = {"music_mono": ("music_drums.wav", 1), "music_stereo": ("music_drums.wav", 2),
         "melody_stereo": ("mono_melody.wav", 2)}


def synth48(corpus, name, cache):
    """48 kHz PCM24 copy of a corpus214 signal (polyphase 160/147; dual mono for stereo), cached per run."""
    src, ch = SYNTH[name]
    out = os.path.join(cache, name + "_48k.wav")
    if os.path.exists(out):
        return out
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    x, sr = sf.read(os.path.join(corpus, src), always_2d=True)
    if sr != 44100:
        raise Underivable("corpus file %s is %d Hz" % (src, sr))
    y = resample_poly(x[:, :1], 160, 147, axis=0)
    y = np.clip(y, -1.0, 1.0 - 2.0 ** -23)
    if ch == 2:
        y = np.concatenate([y, y], axis=1)
    os.makedirs(cache, exist_ok=True)
    sf.write(out + ".tmp.wav", y, 48000, subtype="PCM_24")
    os.replace(out + ".tmp.wav", out)
    return out


def f64_copy(src, dst):
    import soundfile as sf
    x, sr = sf.read(src, always_2d=True)
    sf.write(dst, x, sr, subtype="DOUBLE")


# ---------------------------------------------------------------- materialize
PYCDLIB_DIR = os.environ.get("PM214_PYCDLIB", "/home/user/work/tools214_pycdlib/lib")


def iso_extract(iso_path, dst):
    """Every file of the root folder of an ISO 9660 image into the new folder dst (pycdlib 1.23.0 installed outside
    the package and the system Python, PM214_PYCDLIB)."""
    import sys
    if PYCDLIB_DIR not in sys.path:
        sys.path.insert(0, PYCDLIB_DIR)
    try:
        import pycdlib
    except ImportError:
        raise Underivable("pycdlib is not available (" + PYCDLIB_DIR + ")")
    os.makedirs(dst)
    iso = pycdlib.PyCdlib()
    iso.open(iso_path)
    try:
        for child in iso.list_children(iso_path="/"):
            name = child.file_identifier().decode()
            if name in (".", "..") or child.is_dir():
                continue
            base = name.split(";")[0]
            if "/" in base or base in ("", ".", ".."):
                raise Underivable("unsafe name in " + iso_path)
            iso.get_file_from_iso(os.path.join(dst, base), iso_path="/" + name)
    finally:
        iso.close()


class Ctx:
    """What a recipe needs at run time: pkg (read-only package), copy (block package copy), bdir (block folder),
    home, tmp, cwd (absolute), corpus, cache (synthetic copies), original_zip, wheelhouse (dir, pin),
    printed(script, args) -> stdout text of that documented command in this block (running it first if needed)."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


def _path(ctx, v):
    kind, rel = v
    base = {"home": ctx.home, "box": os.path.join(ctx.bdir, "box"), "tmp": ctx.tmp}[kind]
    return os.path.join(base, rel)


def _json_key(text, key):
    """the key's value in the last JSON document of the output that has it (dotted keys go down objects)"""
    found = None
    for m in re.finditer(r"^[\[{]", text, re.M):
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
    return str(found)


def value(ctx, v):
    kind = v[0]
    if kind == "pkg_sha256":
        return _sha(os.path.join(ctx.pkg, v[1]))
    if kind == "printed":
        text = ctx.printed(*v[1])
        if v[2] is None:
            hx = HEX64.findall(text)
            if not hx:
                raise Underivable("the documented command printed no SHA-256")
            return hx[-1]
        return _json_key(text, v[2])
    if kind == "sha256":
        return _sha(_path(ctx, v[1]) if isinstance(v[1], tuple) else os.path.join(ctx.cwd, v[1]))
    if kind == "json_file":
        with open(_path(ctx, v[1]) if isinstance(v[1], tuple) else os.path.join(ctx.cwd, v[1]), encoding="utf-8") as fh:
            obj = json.load(fh)
        for k in v[2].split("."):
            obj = obj[k]
        return str(obj)
    if kind == "cat":
        with open(os.path.join(ctx.cwd, v[1]), encoding="utf-8") as fh:
            return fh.read().rstrip("\n")
    if kind == "zip_json":
        with zipfile.ZipFile(os.path.join(ctx.cwd, v[1])) as z:
            obj = json.loads(z.read(v[2]))
        for k in v[3].split("."):
            obj = obj[k]
        return str(obj)
    if kind == "lit":
        return v[1]
    if kind in ("home", "box", "tmp"):
        return _path(ctx, v)
    if kind == "wheelhouse":
        if not ctx.wheelhouse:
            raise Underivable("no wheelhouse was prepared for this run")
        return ctx.wheelhouse[0] if v[1] == "dir" else ctx.wheelhouse[1]
    raise Underivable("unknown value kind " + kind)


def prepare(ctx, steps):
    for st in steps:
        op = st[0]
        # a step an earlier command of the same block already made (the same stand-in file for several commands)
        if st in ctx.prepared:
            continue
        ctx.prepared.append(st)
        if op in ("mkdir", "mkdir700"):
            p = _path(ctx, st[1]) if isinstance(st[1], tuple) else os.path.join(ctx.cwd, st[1])
            os.makedirs(p, exist_ok=True)
            if op == "mkdir700":
                os.chmod(p, 0o700)
        elif op in ("wav48", "wav48_f64"):
            src = synth48(ctx.corpus, st[1], ctx.cache)
            dst = _path(ctx, st[2]) if isinstance(st[2], tuple) else os.path.join(ctx.cwd, st[2])
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                raise Underivable("%s exists already" % dst)
            if op == "wav48":
                shutil.copyfile(src, dst)
            else:
                f64_copy(src, dst)
        elif op == "orig_zip":
            dst = os.path.join(ctx.cwd, st[1])
            if not os.path.exists(dst):
                if not ctx.original_zip or _sha(ctx.original_zip) != USER_ZIP_SHA256:
                    raise Underivable("the restored ZIP with the person's SHA-256 is not available")
                shutil.copyfile(ctx.original_zip, dst)
        elif op == "pkg_copy":
            dst = _path(ctx, st[2]) if isinstance(st[2], tuple) else os.path.join(ctx.cwd, st[2])
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(ctx.pkg, st[1]), dst)
        elif op == "unzip_dir":
            zpath, prefix, dst = os.path.join(ctx.cwd, st[1]), st[2], os.path.join(ctx.cwd, st[3])
            with zipfile.ZipFile(zpath) as z:
                for i in z.infolist():
                    if not i.filename.startswith(prefix) or i.is_dir():
                        continue
                    rel = i.filename[len(prefix):]
                    if not rel or rel.startswith("/") or ".." in rel.split("/"):
                        raise Underivable("unsafe member name " + i.filename)
                    out = os.path.join(dst, rel)
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    with open(out, "xb") as fh:
                        fh.write(z.read(i))
        elif op == "doc_json":
            doc, line, spec = st[1], st[2], st[3]
            with open(os.path.join(ctx.pkg, doc), encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            js = None
            for s in lines[line - 1:line + 5]:
                m = re.search(r"`(\{.*\})`", s)
                if m:
                    js = m.group(1)
                    break
            if js is None:
                raise Underivable("no example JSON next to %s:%d" % (doc, line))
            json.loads(js)
            with open(os.path.join(ctx.cwd, spec), "x", encoding="utf-8") as fh:
                fh.write(js)
        elif op == "doc_example_task":
            # the documents' generic example pair with the task name put in, as they say to do (START_HERE_KO.md:
            # "다른 작업은 예제 이름과 요청 경로를 함께 바꾼다"); run from the package copy without the profile hook
            ver, task, cases, out_zip = st[1], st[2], st[3], st[4]
            dst = os.path.join(ctx.bdir, "box", out_zip)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            ctx.run_plain([ctx.vpy, "-B", "qa/examples%s.py" % ver, os.path.join(ctx.bdir, "box", cases), task],
                          "examples%s.py %s %s" % (ver, cases, task))
            ctx.run_plain([ctx.vpy, "-B", "skills/precision-production/scripts/precision.py", "lab", "--request",
                           os.path.join(ctx.bdir, "box", cases, task, "request.json"), "--out", dst],
                          "precision.py lab --request %s/%s/request.json --out %s" % (cases, task, out_zip))
        elif op == "iso_folders":
            zpath = os.path.join(ctx.bdir, "box", st[1])
            mdir = os.path.join(ctx.bdir, "box", st[2])
            os.makedirs(mdir)
            with zipfile.ZipFile(zpath) as z:
                for name in ["PM199_%d.iso" % i for i in range(st[3])] + ["catalog.json", "restore.json"]:
                    with open(os.path.join(mdir, name), "xb") as fh:
                        fh.write(z.read(name))
            for i in range(st[3]):
                iso_extract(os.path.join(mdir, "PM199_%d.iso" % i), os.path.join(mdir, "d%d" % i))
        else:
            raise Underivable("unknown preparation " + op)


def materialize(c, r, ctx):
    """argv tokens, extra environment, declared values and notes for the command c under recipe r"""
    declared = {}
    if r.get("prep"):
        prepare(ctx, r["prep"])
    env = {}
    if r.get("docvars"):
        for name, rhs, line in doc_assignments(ctx.pkg, c["docs"][0]):
            env[name] = eval_rhs(rhs, dict(env, HOME=ctx.home, PWD=ctx.cwd), ctx.cwd)
            declared["$" + name] = {"value": env[name], "from": "%s:%d" % (c["docs"][0].rsplit(":", 1)[0], line)}
    for k, v in (r.get("vars") or {}).items():
        env[k] = value(ctx, v)
        declared["$" + k] = {"value": env[k], "from": _describe(v)}
    args = c["args"]
    for k, v in (r.get("raw") or {}).items():
        if k not in args:
            raise Underivable("documented text %s not found" % k)
        val = value(ctx, v)
        args = args.replace(k, shlex.quote(val))
        declared[k] = {"value": val, "from": _describe(v)}
    redirect = None
    if r.get("redirect"):
        args = args.split(">")[0]
        redirect = _path(ctx, r["redirect"])
        os.makedirs(os.path.dirname(redirect), exist_ok=True)
    args = expand(args, dict(env, HOME=ctx.home, PWD=ctx.cwd))
    toks = shlex.split(args)
    tok_map = {}
    for k, v in (r.get("tokens") or {}).items():
        tok_map[k] = value(ctx, v)
        declared[k] = {"value": tok_map[k], "from": _describe(v)}
    pre_map = {}
    for k, v in (r.get("prefix") or {}).items():
        pre_map[k] = value(ctx, v)
        declared[k + "/..."] = {"value": pre_map[k] + "/...", "from": _describe(v)}
    out = []
    for t in toks:
        if t in tok_map:
            t = tok_map[t]
        else:
            for k, v in pre_map.items():
                if t == k or t.startswith(k + "/"):
                    t = v + t[len(k):]
                    break
        out.append(t)
    for a, b in r.get("check_equal") or []:
        va, vb = value(ctx, a), value(ctx, b)
        if va != vb:
            raise Underivable("%s (%s) differs from %s (%s)" % (_describe(a), va, _describe(b), vb))
        declared.setdefault("checks", []).append("%s equals %s" % (_describe(a), _describe(b)))
    if r.get("readonly"):
        declared["readonly_binds"] = [tok_map[t] for t in r["readonly"]]
    for p, h in r.get("verify") or []:
        pv = env.get(p) or tok_map.get(p) or p
        hv = env.get(h) or tok_map.get(h)
        got = _sha(os.path.join(ctx.cwd, pv))
        if got != hv:
            raise Underivable("the printed SHA-256 of %s is %s but the file's is %s" % (p, hv, got))
        declared.setdefault("checks", []).append("%s: printed SHA-256 equals the file's" % p)
    return out, declared, redirect


def _describe(v):
    k = v[0]
    if k == "pkg_sha256":
        return "SHA-256 of the package file %s (package verified by the person's ZIP SHA-256)" % v[1]
    if k == "printed":
        return "printed by the documented command `%s %s`%s" % (v[1][0], v[1][1], (" (%s)" % v[2]) if v[2] else
                                                                  " (its last 64-digit digest)")
    if k == "sha256":
        return "sha256 of %s" % ("/".join(v[1]) if isinstance(v[1], tuple) else v[1])
    if k == "json_file":
        return "%s of %s" % (v[2], "/".join(v[1]) if isinstance(v[1], tuple) else v[1])
    if k == "cat":
        return "content of %s" % v[1]
    if k == "zip_json":
        return "%s of %s in %s" % (v[3], v[2], v[1])
    if k == "lit":
        return "declared value"
    if k in ("home", "box", "tmp"):
        return "new folder of the run (%s: %s)" % (k, v[1])
    if k == "wheelhouse":
        return "wheelhouse prepared for the run (%s)" % v[1]
    return k


# ---------------------------------------------------------------- the wheelhouse for --wheelhouse commands
def wheelhouse(dst, python, wheels_src):
    """dst/wheels.json mapping file name -> SHA-256 of the wheels copied from wheels_src (downloaded from PyPI by the
    operator, see the report); returns (dst, sha256 of wheels.json)"""
    if not wheels_src or not os.path.isdir(wheels_src):
        return None
    os.makedirs(dst, exist_ok=True)
    m = {}
    for p in sorted(glob.glob(os.path.join(wheels_src, "*.whl"))):
        shutil.copyfile(p, os.path.join(dst, os.path.basename(p)))
        m[os.path.basename(p)] = _sha(p)
    with open(os.path.join(dst, "wheels.json"), "w") as fh:
        json.dump(m, fh, sort_keys=True)
    return dst, _sha(os.path.join(dst, "wheels.json"))

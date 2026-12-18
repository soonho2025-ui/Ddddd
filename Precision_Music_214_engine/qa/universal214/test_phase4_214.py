"""214 phase 4 tests: the package's own documented command lines as invocation contracts (tools/cli214) and how their
input-independent evidence is applied to an input's results.

Run:  python3 -m pytest -q qa/universal214/test_phase4_214.py
"""
import json
import os
import subprocess
import sys
import textwrap
import zipfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
CLI = os.path.join(HERE, "tools", "cli214")
sys.path.insert(0, CLI)

from universal214 import legacy_bridge as LB  # noqa: E402
import run_documented as RD  # noqa: E402
import collect_documented as CD  # noqa: E402


def _write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write(textwrap.dedent(text))
    return p


@pytest.fixture()
def pkg(tmp_path):
    """A small package with documentation, a CLI that imports a module and starts a second package script as a
    subprocess, a script with a documented completed exit status, and an argparse script."""
    root = str(tmp_path / "pkg")
    _write(root, "START_HERE_KO.md", """
        # 시작
        ```
        python3 -I -B tool.py --demo --out ../demo.json
        python3 precision212.py --demo
        python3 tool.py --bad
        python3 tool.py --with HASH
        ```
    """)
    _write(root, "qa/README_KO.md", """
        `python3 tool.py --demo --out ../demo.json` (같은 명령)
        `python3 helper_cli.py` 은 qa 폴더 기준
        `node missing.cjs` 없음
    """)
    _write(root, "tool.py", """
        import argparse, json, subprocess, sys, os
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # the package's scripts run with -I
        import lib

        def main():
            ap = argparse.ArgumentParser()
            ap.add_argument("--demo", action="store_true")
            ap.add_argument("--out")
            a = ap.parse_args()
            v = lib.measure([1.0, -2.0, 3.0])
            sub = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "child.py")], capture_output=True, text=True, check=True)
            if a.out:
                with open(a.out, "w") as fh:
                    json.dump({"peak": v, "child": sub.stdout.strip()}, fh)
            return 0

        if __name__ == "__main__":
            sys.exit(main())
    """)
    _write(root, "lib.py", """
        def _abs_max(xs):
            return max(abs(x) for x in xs)

        def measure(xs):
            return _abs_max(xs)

        def never_called():
            return 1
    """)
    _write(root, "child.py", """
        def child_work():
            return "child-ok"

        print(child_work())
    """)
    _write(root, "precision212.py", """
        import sys

        def hold():
            return 3

        sys.exit(hold())
    """)
    _write(root, "qa/helper_cli.py", """
        def helper():
            return 0

        raise SystemExit(helper())
    """)
    return root


def test_documented_commands_are_parsed_in_document_order_by_block(pkg):
    cmds = RD.parse_docs(pkg)
    keys = [(c["script"], c["args"]) for c in cmds]
    assert keys[0] == ("tool.py", "--demo --out ../demo.json")      # START_HERE_KO.md first
    first = cmds[0]
    assert first["flags"] == ["-I", "-B"] and first["docs"] == ["START_HERE_KO.md:4"]
    assert first["block"] == "START_HERE_KO.md:3"                    # the fenced code block it is written in
    assert first["same_as"] == ["qa/README_KO.md:2"]                 # the same command in another document
    assert [c["block"] for c in cmds[:4]] == ["START_HERE_KO.md:3"] * 4
    assert ("precision212.py", "--demo") in keys and ("tool.py", "--bad") in keys
    # commands in running text: one block per paragraph, each instance kept (a block runs as a whole)
    rd = [c for c in cmds if c["docs"][0].startswith("qa/README_KO.md")]
    assert [(c["script"], c["block"]) for c in rd] == [("tool.py", "qa/README_KO.md:2"), ("helper_cli.py", "qa/README_KO.md:2"),
                                                      ("missing.cjs", "qa/README_KO.md:2")]


def test_scripts_resolve_from_the_documents_folder_upwards(pkg):
    cmds = {(c["script"], c["args"]): c for c in RD.parse_docs(pkg)}
    assert RD.resolve(pkg, cmds[("helper_cli.py", "")]) == ("qa", os.path.join(pkg, "qa", "helper_cli.py"))
    assert RD.resolve(pkg, cmds[("tool.py", "--demo --out ../demo.json")]) == ("", os.path.join(pkg, "tool.py"))
    assert RD.resolve(pkg, cmds[("missing.cjs", "")]) is None


def test_placeholders_are_never_run():
    assert RD.placeholders(["--pin", "HASH"]) == ["HASH"]
    assert RD.placeholders(["$WAV_SHA256", "/project/a.wav", "<file>", "~/x", "...", "원본.wav"]) == \
        ["$WAV_SHA256", "/project/a.wav", "<file>", "~/x", "...", "원본.wav"]
    assert RD.placeholders(["--demo", "--out", "../review212.zip", "16", "cases201", "H2O.json"]) == []


@pytest.mark.timeout(600)
def test_documented_run_profiles_every_python_process(pkg, tmp_path):
    out = str(tmp_path / "out")
    p = subprocess.run([sys.executable, "-B", os.path.join(CLI, "run_documented.py"), pkg, out, "--timeout", "120"],
                       capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-2000:]
    runs = {(c["script"], c["args"]): c for c in json.load(open(os.path.join(out, "runs.json")))}
    demo = runs[("tool.py", "--demo --out ../demo.json")]
    assert demo["rc"] == 0 and demo["success"] and demo["processes"] == 2
    ent = {tuple(e) for e in json.load(open(os.path.join(out, "entered", "%03d.json" % demo["n"])))}
    names = {(e[0], e[2]) for e in ent}
    # the CLI's own functions, the module it imports (nested helper included) and the subprocess's functions
    assert {("tool.py", "main"), ("lib.py", "measure"), ("lib.py", "_abs_max"), ("child.py", "child_work")} <= names
    assert ("lib.py", "never_called") not in names
    # each block ran in its own fresh copy, never in the package; files equal to the package's were removed afterwards
    assert demo["block_dir"] == "blocks/001"
    first = [c for c in json.load(open(os.path.join(out, "runs.json"))) if c["n"] == 0][0]
    assert first["block_dir"] == "blocks/000" and first["success"]
    for b in ("000", "001"):
        assert os.path.exists(os.path.join(out, "blocks", b, "demo.json"))
        assert not os.path.exists(os.path.join(out, "blocks", b, "pkg", "lib.py"))
    assert not os.path.exists(os.path.join(tmp_path, "demo.json"))
    # a documented completed status counts, an argparse usage error never does, a placeholder is not run
    hold = runs[("precision212.py", "--demo")]
    assert hold["rc"] == 3 and hold["success"] and hold["status_doc"]
    bad = runs[("tool.py", "--bad")]
    assert bad["rc"] == 2 and not bad["success"]
    assert "rc" not in runs[("tool.py", "--with HASH")] and "placeholder" in runs[("tool.py", "--with HASH")]["skip"]
    assert "not in the package" in runs[("missing.cjs", "")]["skip"]
    assert runs[("helper_cli.py", "")]["cwd"] == "qa" and runs[("helper_cli.py", "")]["success"]
    # the package itself is unchanged
    assert sorted(os.listdir(pkg)) == ["START_HERE_KO.md", "child.py", "lib.py", "precision212.py", "qa", "tool.py"]


def test_pages_written_by_commands_are_found_and_unchanged_package_pages_are_not(tmp_path):
    pkg = str(tmp_path / "pkg")
    _write(pkg, "ui/page.html", "<html>orig</html>")
    _write(pkg, "ui/same.html", "<html>same</html>")
    run_out = str(tmp_path / "run")
    _write(run_out, "pkg/ui/page.html", "<html>changed by a command</html>")
    _write(run_out, "pkg/ui/same.html", "<html>same</html>")
    _write(run_out, "review.html", "<html>new</html>")
    _write(run_out, "venv/lib/x.html", "<html>ignored</html>")
    with zipfile.ZipFile(os.path.join(run_out, "review.zip"), "w") as z:
        z.writestr("review/index.html", "<html>zip</html>")
        z.writestr("review/app.js", "1")
    with zipfile.ZipFile(os.path.join(run_out, "data.zip"), "w") as z:
        z.writestr("data.json", "{}")
    pages = CD.page_files(run_out, pkg)
    rel = sorted(os.path.relpath(p, run_out) for p in pages)
    assert "pkg/ui/page.html" in rel and "review.html" in rel
    assert "pkg/ui/same.html" not in rel and not any(r.startswith("venv") for r in rel)
    z = [p for p in pages if p.endswith("review/index.html")]
    assert z and os.path.exists(os.path.join(os.path.dirname(z[0]), "app.js"))   # extracted with its sibling files


def _rec(tid, status, reason, how="none"):
    return {"technology_id": tid, "status": status, "reason": reason, "how": how}


def test_only_results_without_input_evidence_are_replaced():
    ok = LB._doc_replaceable
    assert ok(None)
    assert ok(_rec("a", "NOT_APPLICABLE", "takes no audio-derived input"))
    assert ok(_rec("a", "NOT_APPLICABLE", "outside the function's domain: its own precondition guard rejected this input"))
    assert ok(_rec("a", "UNSUPPORTED", "replay of m1.2: argument 'x' (ndarray) was recorded as a hash only (..)"))
    assert ok(_rec("a", "UNSUPPORTED", "nested function: no test call observed, and its enclosing function did not run it"))
    assert ok(_rec("a", "UNSUPPORTED", "instance of Result could not be constructed: required parameter(s) stream"))
    assert ok(_rec("a", "UNSUPPORTED", "js source: no Python caller built or ran it for this input, and no invocation "
                                       "contract binds it to audio directly"))
    assert ok(_rec("a", "UNVERIFIED", "this source was built or run on this input (x) but this function's own code was "
                                      "not counted (gcov/V8 recorded no call of it)", how="native"))
    # results that say something about this input are kept
    assert not ok(_rec("a", "UNSUPPORTED", "replay of m1.2: producer read_wav failed on this input (ValueError: x)"))
    assert not ok(_rec("a", "UNSUPPORTED", "binding by parameter names was rejected by the function (TypeError)"))
    assert not ok(_rec("a", "UNSUPPORTED", "argument(s) raw were bound by a guess (x) and the function rejected them"))
    assert not ok(_rec("a", "UNSUPPORTED", "replay of m1.2: producer result has no ['k'] (KeyError)"))
    assert not ok(_rec("a", "FAILED", "raised ValueError on this input"))
    assert not ok(_rec("a", "BLOCKED", "module time budget of 240 s exceeded"))
    assert not ok(_rec("a", "UNVERIFIED", "no result recorded"))


def test_documented_evidence_is_applied_as_input_independent(monkeypatch):
    funcs = {"T1": {"how": "python", "commands": [0, 5], "calls": 0},
             "T2": {"how": "python", "commands": [5], "calls": 0},
             "T3": {"how": "gcov", "commands": [7], "calls": 12},
             "T4": {"how": "python", "commands": [0], "calls": 0},
             "T5": {"how": "v8_page", "commands": ["pages"], "calls": 3}}
    runs = {0: {"n": 0, "interp": "python3", "script": "precision212.py", "script_rel": "precision212.py",
                "args": "--demo --out ../review212.zip", "docs": ["START_HERE_KO.md:13"], "rc": 3},
            5: {"n": 5, "interp": "python", "script": "x.py", "script_rel": "skills/x.py", "args": "lab",
                "docs": ["a.md:4"], "rc": 0},
            7: {"n": 7, "interp": "python", "script": "y.py", "script_rel": "y.py", "args": "", "docs": ["b.md:9"], "rc": 0}}
    monkeypatch.setattr(LB, "_DOCEV", (funcs, runs))
    rows = [{"technology_id": t} for t in ("T1", "T2", "T3", "T4", "T5", "T6")]
    done = {"T1": _rec("T1", "NOT_APPLICABLE", "takes no audio-derived input"),
            "T2": _rec("T2", "UNSUPPORTED", "replay of m1.2: producer read_wav failed on this input (ValueError)"),
            "T3": _rec("T3", "UNVERIFIED", "this source was built or run on this input (b) but this function's own code "
                                           "was not counted (gcov)", how="native"),
            "T4": dict(_rec("T4", "EXECUTED", "ran", how="replay"), input_level="strong"),
            "T5": _rec("T5", "UNSUPPORTED", "js source: no Python caller built or ran it for this input"),
            "T6": _rec("T6", "UNSUPPORTED", "nested function: no test call observed")}
    st = LB._apply_documented(done, rows)
    t1 = done["T1"]
    assert t1["status"] == "EXECUTED" and t1["input_level"] == "none" and t1["how"] == "documented_cli_constant"
    assert t1["direct_attempt"]["status"] == "NOT_APPLICABLE" and t1["direct_attempt"]["reason"].startswith("takes no")
    assert "precision212.py --demo" in t1["reason"] and "START_HERE_KO.md:13" in t1["reason"]
    assert "documented as a completed result" in t1["reason"] and "input-independent" in t1["reason"]
    assert done["T2"]["status"] == "UNSUPPORTED" and done["T2"]["also_ran_in_documented_commands"] == [5]
    assert done["T3"]["status"] == "EXECUTED" and done["T3"]["calls"] == 12 and "gcov" in done["T3"]["counted_by"]
    assert done["T4"]["how"] == "replay" and done["T4"]["input_level"] == "strong"      # an input run is never replaced
    assert done["T5"]["status"] == "EXECUTED" and "Chromium" in done["T5"]["reason"]
    assert done["T6"]["status"] == "UNSUPPORTED"                                         # no documented evidence
    assert st["replaced"] == {"NOT_APPLICABLE": 1, "UNVERIFIED": 1, "UNSUPPORTED": 1}
    assert st["annotated"] == {"UNSUPPORTED": 1}


def test_documented_executions_are_counted_in_the_input_independent_tier():
    src = open(os.path.join(HERE, "tools", "summarize_batch214.py")).read().split("best, per, unexplained")[0]
    ns = {"__file__": os.path.join(HERE, "tools", "summarize_batch214.py")}
    exec(compile(src.replace("root, out = sys.argv[1], sys.argv[2]", ""), ns["__file__"], "exec"), ns)
    assert ns["tier"]({"status": "EXECUTED", "how": "documented_cli_constant", "input_level": "none"}) == \
        "input_independent"


def test_pages_are_found_in_every_blocks_copy(tmp_path):
    pkg = str(tmp_path / "pkg")
    _write(pkg, "ui/page.html", "<html>orig</html>")
    run_out = str(tmp_path / "run")
    _write(run_out, "blocks/000/pkg/ui/page.html", "<html>orig</html>")          # unchanged: not a written page
    _write(run_out, "blocks/000/review.html", "<html>block 0</html>")
    _write(run_out, "blocks/001/pkg/ui/page.html", "<html>changed in block 1</html>")
    _write(run_out, "venv/x.html", "<html>ignored</html>")
    rel = sorted(os.path.relpath(p, run_out) for p in CD.page_files(run_out, pkg))
    assert rel == ["blocks/000/review.html", "blocks/001/pkg/ui/page.html"]


def test_documented_input_commands_count_as_transitive():
    src = open(os.path.join(HERE, "tools", "summarize_batch214.py")).read().split("best, per, unexplained")[0]
    ns = {"__file__": os.path.join(HERE, "tools", "summarize_batch214.py")}
    exec(compile(src.replace("root, out = sys.argv[1], sys.argv[2]", ""), ns["__file__"], "exec"), ns)
    assert ns["tier"]({"status": "EXECUTED", "how": "documented_cli"}) == "input_transitive"


def test_documented_input_command_table_is_consistent():
    names = [c["name"] for c in LB.DOC_INPUT_COMMANDS]
    assert len(names) == len(set(names))
    for c in LB.DOC_INPUT_COMMANDS:
        assert c.get("after") is None or names.index(c["after"]) < names.index(c["name"])
        assert os.path.basename(c["script"]) in c["usage"] and c["doc"]
    # the archive stores a copy of the input: it is gated on the person's rights statement and run as an operator
    arch = [c for c in LB.DOC_INPUT_COMMANDS if c["name"] == "store_archive"][0]
    assert arch["rights"] and arch["operator"]


def test_reachable_by_others(tmp_path):
    d = tmp_path / "a" / "b"
    d.mkdir(parents=True)
    os.chmod(tmp_path / "a", 0o700)
    try:
        assert not LB._reachable_by_others(str(d))
    finally:
        os.chmod(tmp_path / "a", 0o755)


# ---------------------------------------------------------------- M7: native VST3 / LV2 (tools/vst214)
VST = os.path.join(HERE, "tools", "vst214")


def test_native_vst_evidence_is_applied_after_the_documented_commands(monkeypatch):
    monkeypatch.setattr(LB, "_DOCEV", ({"N1": {"how": "gcov", "commands": [56], "calls": 2}},
                                       {56: {"n": 56, "interp": "python3", "script": "run203.py",
                                             "script_rel": "qa/run203.py", "args": "../tests203.json",
                                             "docs": ["qa/README.md:3"], "rc": 0}}))
    monkeypatch.setattr(LB, "_VSTEV", {
        "N1": {"how": "gcov", "calls": 5, "driver": "probe214", "builds": ["rack"]},
        "N2": {"how": "gcov", "calls": 94, "driver": "host214", "builds": ["StereoEcho"]},
        "N3": {"how": "gcov", "calls": 3, "driver": "probe214", "builds": ["rack", "probe212", "probe210"]},
        "N4": {"how": "gcov", "calls": 48421, "driver": "lv2_pair", "builds": ["lv2_pair"]},
        "N5": {"how": "gcov", "calls": 1, "driver": "host214", "builds": ["PMGain"]}})
    native = "this source was built or run on this input (x) but this function's own code was not counted (gcov)"
    rows = [{"technology_id": t} for t in ("N1", "N2", "N3", "N4", "N5")]
    done = {t: _rec(t, "UNVERIFIED", native, how="native") for t in ("N1", "N2", "N3", "N4")}
    done["N5"] = _rec("N5", "FAILED", "raised ValueError on this input")
    LB._apply_documented(done, rows)
    st = LB._apply_vst(done, rows)
    assert done["N1"]["how"] == "documented_cli_constant"              # the documented command comes first
    assert done["N2"]["how"] == "native_host214_constant" and done["N2"]["input_level"] == "none"
    assert "host214" in done["N2"]["reason"] and "StereoEcho" in done["N2"]["reason"]
    assert done["N3"]["how"] == "native_probe214_constant" and "probe212" in done["N3"]["reason"]
    assert done["N4"]["how"] == "native_lv2_pair_constant" and done["N4"]["calls"] == 48421
    assert done["N4"]["direct_attempt"]["status"] == "UNVERIFIED"
    assert done["N5"]["status"] == "FAILED" and "vst214" in done["N5"]["also_ran_natively_in"]
    assert st["replaced"] == {"UNVERIFIED": 3} and st["annotated"] == {"FAILED": 1}
    assert st["by_driver"] == {"host214": 1, "probe214": 1, "lv2_pair": 1}


def test_native_vst_executions_are_counted_in_the_input_independent_tier():
    src = open(os.path.join(HERE, "tools", "summarize_batch214.py")).read().split("best, per, unexplained")[0]
    ns = {"__file__": os.path.join(HERE, "tools", "summarize_batch214.py")}
    exec(compile(src.replace("root, out = sys.argv[1], sys.argv[2]", ""), ns["__file__"], "exec"), ns)
    for how in ("native_host214_constant", "native_probe214_constant", "native_lv2_pair_constant"):
        assert ns["tier"]({"status": "EXECUTED", "how": how, "input_level": "none"}) == "input_independent"


def _gxx(args, cwd):
    p = subprocess.run(["/usr/bin/g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-I", VST] + args,
                       cwd=cwd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


@pytest.mark.skipif(not os.path.exists("/usr/bin/g++"), reason="needs g++")
def test_host214_drives_probe214_and_the_probe_calls_every_host_method(tmp_path):
    _gxx([os.path.join(VST, "host214.cpp"), "-ldl", "-o", "host214"], tmp_path)
    _gxx(["-fPIC", "-shared", os.path.join(VST, "probe214.cpp"), "-o", "probe.so"], tmp_path)
    log = tmp_path / "probe.log"
    p = subprocess.run([str(tmp_path / "host214"), str(tmp_path / "probe.so"), "--params", "7", "--frames", "2048"],
                       capture_output=True, text=True, env=dict(os.environ, PROBE214_LOG=str(log)))
    assert p.returncode == 0, p.stderr
    calls = [json.loads(x) for x in p.stdout.splitlines()]
    proc = [c for c in calls if c["call"] == "process"][0]
    assert proc["rc"] == 0 and proc["blocks_ok"] == 4 and proc["blocks_failed"] == 0
    assert [c["rc"] for c in calls if c["call"] == "setState"] == [0]
    got = {c["call"]: c for c in map(json.loads, log.read_text().splitlines())}
    assert got["host.getName"]["name"] == "host214"
    assert got["host.createInstance(IMessage)"]["object"] is None      # host214 creates no objects
    assert got["getState"]["written"] == 24 and got["setState"]["valid"] is True
    assert got["input_changes.addParameterData"]["points_read"] == 512
    assert "output_changes.addParameterData+addPoint" in got and got["terminate"]["blocks"] == 4


@pytest.mark.skipif(not os.path.exists("/usr/bin/g++"), reason="needs g++")
def test_shim214_forwards_everything_and_adds_only_the_refusal_calls(tmp_path):
    _gxx(["-fPIC", "-shared", os.path.join(VST, "probe214.cpp"), "-o", "probe.so"], tmp_path)
    _gxx(["-fPIC", "-shared", os.path.join(VST, "shim214.cpp"), "-ldl", "-o", "shim.so"], tmp_path)
    _gxx([os.path.join(VST, "host214.cpp"), "-ldl", "-o", "host214"], tmp_path)
    env = dict(os.environ, PROBE214_LOG=str(tmp_path / "log"), SHIM214_TARGET=str(tmp_path / "probe.so"))
    direct = subprocess.run([str(tmp_path / "host214"), str(tmp_path / "probe.so"), "--frames", "1024", "--out",
                             str(tmp_path / "a.f32")], capture_output=True, text=True, env=env)
    shimmed = subprocess.run([str(tmp_path / "host214"), str(tmp_path / "shim.so"), "--frames", "1024", "--out",
                              str(tmp_path / "b.f32")], capture_output=True, text=True, env=env)
    assert direct.returncode == shimmed.returncode == 0, shimmed.stderr
    assert (tmp_path / "a.f32").read_bytes() == (tmp_path / "b.f32").read_bytes()   # same audio through the shim
    rc = lambda out: [(c["call"], c["rc"]) for c in map(json.loads, out.splitlines()) if "release" not in c["call"]]
    assert rc(direct.stdout) == rc(shimmed.stdout)                                 # same answers to every call
    assert '"summary"' in (tmp_path / "log").read_text()


def test_run_vst214_tables_name_package_sources_and_builders():
    sys.path.insert(0, VST)
    import run_vst214 as RV
    for h in RV.HOSTS + [RV.LV2]:
        assert h["builder"] and all(not f.startswith("/") for f in h["files"])
    assert RV.PROBE_CID == b"PM214ProbeCore01".hex()
    assert {h["name"] for h in RV.HOSTS} == {"render", "runner", "rack", "probe212", "probe210"}
    assert [h["target"] for h in RV.HOSTS if h.get("target")] == ["PrecisionFocus212", "Width210"]


# ---------------------------------------------------------------- package unit tests (evidence/tests214)
def test_package_test_evidence_is_applied_last_and_by_the_same_rule(monkeypatch):
    monkeypatch.setattr(LB, "_DOCEV", ({"P1": {"how": "python", "commands": [3], "calls": 0}},
                                       {3: {"n": 3, "interp": "python", "script": "a.py", "script_rel": "a.py",
                                            "args": "", "docs": ["x.md:1"], "rc": 0}}))
    monkeypatch.setattr(LB, "_VSTEV", {})
    monkeypatch.setattr(LB, "_TESTEV", ({
        "P1": {"returned": 2, "calls_kept": 2, "via_tests": ["t/test_a.py"]},
        "P2": {"returned": 1, "calls_kept": 3, "via_tests": ["t/test_b.py", "t/test_c.py", "t/test_d.py"]},
        "P3": {"returned": 4, "calls_kept": 4, "via_tests": ["t/test_e.py"]},
        "P4": {"returned": 1, "calls_kept": 1, "via_tests": ["t/test_f.py"]}},
        {"test_outcomes": {"PASS": 2886, "FAIL": 1, "SKIP": 17}}))
    rows = [{"technology_id": t} for t in ("P1", "P2", "P3", "P4")]
    done = {"P1": _rec("P1", "NOT_APPLICABLE", "takes no audio-derived input"),
            "P2": _rec("P2", "UNSUPPORTED", "replay of m1.2: argument 'x' (ndarray) was recorded as a hash only (..)"),
            "P3": _rec("P3", "UNSUPPORTED", "replay of m1.2: producer read_wav failed on this input (ValueError: x)"),
            "P4": _rec("P4", "FAILED", "raised ValueError on this input")}
    LB._apply_documented(done, rows)
    LB._apply_vst(done, rows)
    st = LB._apply_tests(done, rows)
    assert done["P1"]["how"] == "documented_cli_constant"                 # documented commands come first
    p2 = done["P2"]
    assert p2["status"] == "EXECUTED" and p2["how"] == "package_test_constant" and p2["input_level"] == "none"
    assert "t/test_b.py, t/test_c.py and 1 more" in p2["reason"] and "2886 passed, 1 failed, 17 skipped" in p2["reason"]
    assert p2["direct_attempt"]["reason"].startswith("replay of m1.2: argument")
    assert done["P3"]["status"] == "UNSUPPORTED" and done["P3"]["also_ran_in_package_tests"] == ["t/test_e.py"]
    assert done["P4"]["status"] == "FAILED" and done["P4"]["also_ran_in_package_tests"] == ["t/test_f.py"]
    assert st["replaced"] == {"UNSUPPORTED": 1} and st["annotated"] == {"UNSUPPORTED": 1, "FAILED": 1}


def test_tests_evidence_counts_only_returned_calls(tmp_path):
    import gzip
    sys.path.insert(0, os.path.join(HERE, "tools", "trace5"))
    import tests_evidence as TE
    t = tmp_path / "trace"
    t.mkdir()
    (t / "outcomes.0_1.jsonl").write_text(
        json.dumps({"test": "a.T.test_x", "outcome": "PASS", "file": "s/test_a.py"}) + "\n" +
        json.dumps({"test": "a.T.test_y", "outcome": "FAIL", "file": "s/test_a.py"}) + "\n" +
        json.dumps({"module": "a", "status": "RAN"}) + "\n")
    per = TE.outcomes([str(t)])
    assert per == {"s/test_a.py": {"PASS": 1, "FAIL": 1}}


def test_body_span_finds_function_bodies_and_skips_declarations():
    sys.path.insert(0, os.path.join(HERE, "tools", "natcov214"))
    import collect as NCL
    src = ['int a(){return 1;}', 'struct X {', '  int f(int q) { if (q) { return 2; } // }', '    return "}"[0]; }',
           '  /* { */ int g();', '};', 'static int h(char c)', '{', "  return c=='}';", '}']
    assert NCL.body_span(src, 1) == (1, 1)
    assert NCL.body_span(src, 3) == (3, 4)          # braces in comments and strings are skipped
    assert NCL.body_span(src, 5) == (5, 5)          # a declaration has no body
    assert NCL.body_span(src, 7) == (7, 10)         # body on the following lines


def test_inlined_function_lines_are_reported_as_lines_not_calls(monkeypatch):
    monkeypatch.setattr(LB, "_VSTEV", {"L1": {"how": "gcov_lines", "calls": 220, "driver": "host214",
                                              "builds": ["Width210"], "lines": [34, 34]}})
    native = "this source was built or run on this input (x) but this function's own code was not counted (gcov)"
    done = {"L1": _rec("L1", "UNVERIFIED", native, how="native")}
    LB._apply_vst(done, [{"technology_id": "L1"}])
    r = done["L1"]["reason"]
    assert "own lines 34-34 executed, the busiest 220 time(s)" in r and "inlined" in r and "call(s)" not in r


def test_reaper_lua_executions_are_input_independent_and_the_same_in_bridge_and_summary():
    """A Lua function entered inside REAPER on this machine (session passed the package's own check) counts as an
    input-independent EXECUTED for every input; the input's own NOT_APPLICABLE is kept as direct_attempt. The batch
    summary re-applies the final REAPER evidence with exactly the same record; other machine-level Lua results keep
    their status."""
    st = json.load(open(os.path.join(HERE, "evidence", "lua214", "status.json")))["records"]
    ex = next(x for x in st if x["status"] == "EXECUTED")
    rec = LB.lua_executed_record(ex["technology_id"], ex)
    assert rec["status"] == "EXECUTED" and rec["how"] == "reaper_lua_constant" and rec["input_level"] == "none"
    assert rec["direct_attempt"]["status"] == "NOT_APPLICABLE" and ex["reason"] in rec["reason"]
    src = open(os.path.join(HERE, "tools", "summarize_batch214.py")).read().split("best, per, unexplained")[0]
    ns = {"__file__": os.path.join(HERE, "tools", "summarize_batch214.py")}
    exec(compile(src.replace("root, out = sys.argv[1], sys.argv[2]", ""), "summarize_batch214", "exec"), ns)
    got = ns["lua_final"]({"technology_id": ex["technology_id"], "file": ex["file"], "status": "NOT_APPLICABLE",
                           "reason": "old", "how": "machine_evidence"})
    for k in ("status", "how", "input_level", "via", "direct_attempt", "reason"):
        assert got[k] == rec[k], k
    assert ns["tier"](got) == "input_independent"
    other = next(x for x in st if x["status"] in ("FAILED", "BLOCKED", "UNVERIFIED"))
    o = ns["lua_final"]({"technology_id": other["technology_id"], "file": other["file"], "status": "EXECUTED",
                         "reason": "x"})
    assert o["status"] == other["status"] and o["how"] == "machine_evidence"
    # the bridge's Lua branch uses the helper (no second copy of the rule)
    bsrc = open(os.path.join(HERE, "legacy_bridge.py")).read()
    assert "done[tid] = lua_executed_record(tid, lu)" in bsrc and bsrc.count('"reaper_lua_constant"') == 1


# ---------------------------------------------------------------- M1b/M1c: module, inline and example commands
@pytest.fixture()
def pkg2(tmp_path):
    """A package whose documents give unittest module commands (fence cd/export, continuation, env prefix, a
    duplicate, a system tool, a missing module), an inline -c command and fenced Python examples."""
    root = str(tmp_path / "pkg2")
    _write(root, "scripts/mod.py", """
        def at_import():
            return 1

        def ok_work():
            return 2

        def fail_work():
            return 3

        def child_work():
            return 4

        def example_work():
            return 5

        def example_bad():
            raise ValueError("bad example")

        def slow_work():
            return 6
    """)
    _write(root, "scripts/test_mod.py", """
        import os, subprocess, sys, time, unittest
        import mod
        mod.at_import()

        class T(unittest.TestCase):
            def test_a_ok(self):
                self.assertEqual(mod.ok_work(), 2)

            def test_b_fail(self):
                mod.fail_work()
                self.assertEqual(1, 2)

            def test_c_child(self):
                out = subprocess.run([sys.executable, "-c", "import mod; print(mod.child_work())"],
                                     capture_output=True, text=True, check=True)
                self.assertEqual(out.stdout.strip(), "4")

            @unittest.skipIf(os.environ.get("SLOW_TESTS") != "1", "slow only")
            def test_d_slow(self):
                mod.slow_work()
                time.sleep(600)
    """)
    _write(root, "lib/extra.py", "X = 1\n")
    _write(root, "scripts/mod.md", '''
        # mod
        ```sh
        python -B -m unittest -v test_mod
        SLOW_TESTS=1 python -B -m unittest -v test_mod
        ```
        Inline: `python -B -c "import mod; mod.example_work()"` and `python -m pip install nothing`.

        ```python
        import mod
        x = mod.example_work()
        ```

        ```python
        mod.example_bad()
        ```

        ```python
        y = x + mod.ok_work()
        ```
    ''')
    _write(root, "qa/README.md", '''
        # qa
        ```sh
        cd scripts
        export PYTHONPATH="$PWD/../lib"
        python -B -m unittest -v \\
            test_mod
        ```
        Also `python -B -m unittest -v test_missing` and again `python -B -m unittest -v test_mod` from scripts.
    ''')
    return root


def test_module_inline_and_example_commands_are_parsed_and_resolved(pkg2):
    cmds, blocks, order = RD.build_commands(pkg2)
    sc = [c for c in cmds if c["kind"] == "script"]                     # `python -B -c "..."` read as a script...
    assert len(sc) == 1 and sc[0]["n"] == 0 and "run as the inline command #" in sc[0]["skip"]   # ...points to it
    by = {(c["docs"][0], c["kind"], c.get("module") or c.get("code") or ""): c for c in cmds}
    readme = by[("qa/README.md:6", "module", "unittest")]               # cd + export + backslash continuation
    assert readme["cwd"] == "scripts" and readme["argv_args"] == ["-v", "test_mod"]
    assert readme["env_documented"] == {"PYTHONPATH": "$PWD/../lib"} and readme["block"] == "qa/README.md:3"
    plain = by[("scripts/mod.md:4", "module", "unittest")]
    slow = by[("scripts/mod.md:5", "module", "unittest")]
    assert plain["cwd"] == "scripts" and plain["env_documented"] == {}
    assert slow["env_documented"] == {"SLOW_TESTS": "1"} and "skip" not in slow
    assert plain["block"] == slow["block"] == "scripts/mod.md:3"
    again = [c for c in cmds if c["docs"][0] == "qa/README.md:9" and c.get("argv_args") == ["-v", "test_mod"]][0]
    assert again["cwd"] == "scripts" and "skip" not in again and again["n"] < plain["n"]   # qa/ is numbered first
    assert plain["skip"].startswith("same command as #%d" % again["n"])        # identical command runs once
    missing = [c for c in cmds if c.get("argv_args") == ["-v", "test_missing"]][0]
    assert "do not resolve" in missing["skip"]
    pip = by[("scripts/mod.md:7", "module", "pip")]
    assert "not a module of the package" in pip["skip"]
    inline = by[("scripts/mod.md:7", "inline", "import mod; mod.example_work()")]
    assert inline["cwd"] == "scripts" and "skip" not in inline
    ex = [c for c in cmds if c["kind"] == "example"][0]
    assert [f["line"] for f in ex["fences"]] == [9, 14, 18] and ex["cwd"] == "scripts"
    assert ex["block"] == "scripts/mod.md:examples" and ex["docs"] == ["scripts/mod.md:9", "scripts/mod.md:14",
                                                                         "scripts/mod.md:18"]
    # placeholders and computed values in documented environments are never run
    assert RD.env_problem({"ROOT": "/absolute/path/to/x"}).startswith("the documented value of ROOT is a placeholder")
    assert "computed by a shell command" in RD.env_problem({"H": "$(python -c 'print(1)')"})
    assert "sets PATH" in RD.env_problem({"PATH": "/x"}) and RD.env_problem({"PYTHONPATH": "$PWD/../lib"}) is None
    assert RD.unittest_targets(["discover", "-s", "qa/x", "-p", "t*.py"]) == ("qa/x", [])
    assert RD.unittest_targets(["-v", "-k", "fast", "a.B.test_c", "d"]) == (None, ["a.B.test_c", "d"])


def _venv_env(out, tmp_path):
    vpy = RD.make_venv(out)
    env0 = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHONPATH", "PM214_", "PM5_"))}
    env0.update(PATH=os.path.join(out, "venv", "bin") + ":" + os.environ.get("PATH", ""), HOME=str(tmp_path),
                TMPDIR=str(tmp_path), PYTHONDONTWRITEBYTECODE="1")
    return vpy, env0


@pytest.mark.timeout(300)
def test_units_that_passed_count_when_the_command_fails_or_is_stopped(pkg2, tmp_path):
    """A unittest command with a failing test counts only the functions entered inside the tests that passed (and in
    the processes those tests started); one stopped at its time limit keeps the tests that passed before it."""
    import shutil
    copy = str(tmp_path / "copy")
    shutil.copytree(pkg2, copy)
    out = str(tmp_path / "out")
    os.makedirs(os.path.join(out, "entered"))
    vpy, env0 = _venv_env(out, tmp_path)
    cmds = {(c["docs"][0], c["kind"]): c for c in RD.build_commands(pkg2)[0]}
    names = lambda n: {e[2] for e in json.load(open(os.path.join(out, "entered", "%03d.json" % n)))}  # noqa: E731
    c = cmds[("scripts/mod.md:4", "module")]
    r = RD.run_one(c, 100, vpy, copy, out, 120, env0)
    assert r["rc"] == 1 and not r["success"] and r["evidence"] == "passed_tests"
    assert r["units"] == {"passed": 2, "failed": 1, "skipped": 1}
    got = names(100)
    assert {"ok_work", "child_work"} <= got and not {"fail_work", "at_import", "slow_work"} & got
    assert r["entered_all"] > r["entered"]                       # fail_work and at_import were entered, not counted
    s = cmds[("scripts/mod.md:5", "module")]
    r = RD.run_one(s, 101, vpy, copy, out, 25, env0)
    assert r["rc"] == "timeout" and r["evidence"] == "passed_tests" and r["units"]["passed"] == 2
    got = names(101)
    assert {"ok_work", "child_work"} <= got and "slow_work" not in got
    # the inline command completes: everything it entered counts
    i = cmds[("scripts/mod.md:7", "inline")]
    r = RD.run_one(i, 102, vpy, copy, out, 120, env0)
    assert r["rc"] == 0 and r["evidence"] == "all" and "example_work" in names(102)
    # fenced examples: one interpreter, fence by fence; the failing fence does not count, the next still runs
    ex = [c for c in RD.build_commands(pkg2)[0] if c["kind"] == "example"][0]
    r = RD.run_one(ex, 103, vpy, copy, out, 120, env0)
    assert r["rc"] == 1 and r["evidence"] == "passed_tests" and r["fences_ok"] == [9, 18]
    assert r["fences_failed"][0]["line"] == 14 and "bad example" in r["fences_failed"][0]["error"]
    got = names(103)
    assert {"example_work", "ok_work"} <= got and "example_bad" not in got
    assert sorted(os.listdir(pkg2)) == ["lib", "qa", "scripts"]          # the package itself is unchanged


def test_collect_reads_several_runs_and_counts_passed_units_only_from_failed_commands(tmp_path, monkeypatch):
    pk = str(tmp_path / "p")
    _write(pk, "m.py", "def a():\n    return 1\n\ndef b():\n    return 2\n\ndef c():\n    return 3\n")
    rows = [{"technology_id": "T%d" % k, "original_source_file": "m.py", "line": ln, "original_function": f}
            for k, (ln, f) in enumerate([(1, "a"), (4, "b"), (7, "c")])]
    monkeypatch.setattr(CD.R, "load_legacy", lambda static: (rows, None))
    runs = {}
    for name, cmds in (("run1", [{"n": 0, "rc": 0, "success": True}, {"n": 1, "rc": 1, "success": False},
                                 {"n": 2, "rc": 1, "success": False}]),
                       ("run2", [{"n": 1, "rc": 1, "success": False, "evidence": "passed_tests", "kind": "module"},
                                 {"n": 2}])):
        d = tmp_path / name / "out"
        os.makedirs(d / "entered")
        json.dump(cmds, open(d / "runs.json", "w"))
        json.dump({}, open(d / "natcov_sources.json", "w"))
        runs[name] = str(d)
    json.dump([["m.py", 1, "a"]], open(os.path.join(runs["run1"], "entered", "000.json"), "w"))
    json.dump([["m.py", 4, "b"]], open(os.path.join(runs["run1"], "entered", "001.json"), "w"))   # old run: failed
    json.dump([["m.py", 7, "c"]], open(os.path.join(runs["run2"], "entered", "001.json"), "w"))   # passed units
    evd = str(tmp_path / "ev")
    monkeypatch.setattr(sys, "argv", ["collect", runs["run1"] + "," + runs["run2"], pk, "static", evd, "--no-pages"])
    assert CD.main() == 0
    f = json.load(open(os.path.join(evd, "functions.json")))["functions"]
    assert f == {"T0": {"how": "python", "commands": [0], "calls": 0},
                 "T2": {"how": "python", "commands": [1], "calls": 0}}       # b: entered only in a failed command
    cm = {c["n"]: c for c in json.load(open(os.path.join(evd, "runs.json")))["commands"]}
    assert cm[1]["run"].endswith("run2/out") and cm[1]["earlier_runs"][0]["rc"] == 1
    assert cm[2]["run"].endswith("run1/out") and "earlier_runs" not in cm[2]


def test_documented_reasons_name_the_kind_and_the_passed_units():
    m = LB._doc_cmd_desc(7, {"kind": "module", "interp": "python3", "flags": ["-B"], "module": "unittest",
                             "args": "-v test_x", "docs": ["s/x.md:3"], "rc": 1, "evidence": "passed_tests",
                             "units": {"passed": 9, "failed": 1}})
    assert m == "#7 `python3 -B -m unittest -v test_x` (s/x.md:3; exit 1; counted only inside its 9 unit(s) that " \
                "passed (others: 1 failed))"
    e = LB._doc_cmd_desc(8, {"kind": "example", "docs": ["s/x.md:9", "s/x.md:20"], "rc": 0, "evidence": "all",
                             "adaptation": "PYTHONPATH=qa"})
    assert e == "#8 the fenced Python example(s) of s/x.md, run in order in one interpreter (lines 9, 20; exit 0; " \
                "declared adaptation: PYTHONPATH=qa)"
    s = LB._doc_cmd_desc(3, {"interp": "python3", "script_rel": "a.py", "args": "--demo", "docs": ["R.md:1"], "rc": 3})
    assert s == "#3 `python3 a.py --demo` (R.md:1; exit 3, documented as a completed result)"


# ------------------------------------------------------------------------------------------------ M9
M9MOD = '''
import hashlib, os
import numpy as np
SR = 48000


def require(t, m):
    if not t:
        raise ValueError(m)


def audio(x):
    x = np.asarray(x, dtype=np.float64)
    require(x.ndim == 2 and x.shape[1] in (1, 2) and 1 <= len(x) <= SR * 180 and np.isfinite(x).all()
            and np.max(np.abs(x)) <= 1, 'finite normalized 48k mono/stereo region')
    return x


def level(x):
    return float(np.sqrt(np.mean(audio(x) ** 2)))


def spectrum_budget(x):
    x = audio(x)
    require(len(x) <= 4096, 'JSON spectrum output budget')
    return np.abs(np.fft.rfft(x[:, 0]))[:8].tolist()


def precise_dft(samples):
    require(1 <= len(samples) <= 128, 'bounded direct DFT length/precision')
    require(all(len(p) == 2 for p in samples), 'complex samples pairs')
    return len(samples)


def vector(x):
    require(type(x) is list and all(type(v) in (int, float) for v in x), 'numeric JSON vector required')
    require(1 <= len(x) <= 1000, 'finite vector budget')
    return sum(x)


def digest(path):
    with path.open('rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def receipt(root, path, sha256):
    p = os.path.join(root, path)
    with open(p, 'rb') as f:
        require(hashlib.sha256(f.read()).hexdigest() == sha256, 'source changed or wrong hash')
    return os.path.getsize(p)


def pinned(root, source):
    return receipt(root, **source)


def symbolic(x):
    return x['kind']
'''


def test_pow2_prefix_steps():
    ns = {}
    src = open(os.path.join(HERE, "legacy_worker.py")).read()
    i = src.index("def _pow2_below(n):")
    exec(src[i:src.index("\n\n\n", i)], ns)
    assert [ns["_pow2_below"](n) for n in (0, 1, 2, 3, 8, 9, 48000, 57600000)] == [0, 0, 1, 2, 4, 8, 32768, 33554432]


def test_rejected_by_name_bindings_are_retried_in_declared_forms(tmp_path):
    import numpy as np
    from universal214 import io213
    root = tmp_path / "Precision_Music_212.0.12"
    d = root / "skills" / "precision-production" / "scripts"
    d.mkdir(parents=True)
    (d / "m9mod.py").write_text(M9MOD)
    f = "skills/precision-production/scripts/m9mod.py"
    idx = LB.py_index(str(root), f)
    rows = [{"technology_id": "LT9%04d" % k, "original_source_file": f, "line": line, "original_function": aq,
             "kind": "MATH"} for k, ((line, aq), _) in enumerate(sorted(idx.items()))]
    sr = 44100
    t = np.arange(sr) / sr
    x = (0.25 * np.sin(2 * np.pi * 220 * t))[:, None]
    src = str(tmp_path / "in.wav")
    io213.write_wav(src, x, sr, 24)
    recs, summ = LB.run(x, sr, src, str(tmp_path / "work"), rows, {}, pkg=str(root), workers=1, call_timeout=20)
    by = {r["function"]: r for r in recs}
    ok = ("EXECUTED", "ANALYSIS_ONLY")
    resampled = "input resampled 44100 -> 48000 Hz (polyphase) because the function's own guard requires it"
    # the guard names 48k: the (frames, 1) layout on the input resampled to the rate it asks for
    a = by["level"]
    assert a["status"] in ok and a["adaptation"][0] == resampled
    assert "input given as a (frames, 1) array" in a["adaptation"]
    assert a["rejection_retry"]["first_error"].startswith("ValueError: finite normalized 48k")
    assert a["first_attempt"]["status"] == "UNSUPPORTED"
    # an output budget: the longest power-of-two prefix the guard accepts
    assert by["spectrum_budget"]["status"] in ok
    assert "cut to the first 4096 of 48000 samples (0.085 s)" in by["spectrum_budget"]["adaptation"]
    # complex samples: (real, 0) pairs, bounded by the guard
    p = by["precise_dft"]
    assert p["status"] in ok and "input samples given as (real, 0) complex pairs" in p["adaptation"]
    assert "cut to the first 128 of 48000 samples (0.003 s)" in p["adaptation"]
    # a JSON number vector with its own budget
    v = by["vector"]
    assert v["status"] in ok and "input samples given as a JSON number list" in v["adaptation"]
    assert "cut to the first 512 of 48000 samples (0.011 s)" in v["adaptation"]
    # pathlib.Path for a function that calls Path methods; the hash is the input copy's own
    g = by["digest"]
    assert g["status"] == "ANALYSIS_ONLY" and g["adaptation"] == [
        "path argument path given as pathlib.Path (the function calls Path methods such as .open on it)"]
    # {path, sha256} source reference inside the sandbox root, at the module's declared rate
    s = by["pinned"]
    assert s["status"] in ok and s["adaptation"][0] == resampled
    assert s["adaptation"][1].startswith("source source given as the {path, sha256} reference")
    # a symbolic argument stays unsupported, with the forms that were tried
    y = by["symbolic"]
    assert y["status"] == "UNSUPPORTED" and "none accepted" in y["normalization_attempt"]["reason"]
    assert all(e["unchanged"] for e in summ["input_integrity"].values())


# ------------------------------------------------------------------------------------------------ M12a
@pytest.fixture()
def pkg3(tmp_path):
    """A package whose documents name request-example scripts in running text: one that completes and writes its
    route report, one that stops at a failing route (after a desktop call that itself calls review_cli.run), one that
    reports a FAIL route without raising, one that a documented command line runs, and a missing one."""
    root = str(tmp_path / "pkg3")
    _write(root, "README.md", """
        # routes
        Examples in `scripts/test_batch70_smoke.py`. See `scripts/test_batch71_smoke.py` and `test_batch72_smoke.py`.
        Run `python scripts/test_batch73_smoke.py` (also named as `scripts/test_batch73_smoke.py`).
        Missing `scripts/test_batch99_smoke.py`; again `scripts/test_batch70_smoke.py`.
    """)
    _write(root, "scripts/routes.py", """
        import os, subprocess, sys

        def feat_ok1():
            return 1

        def feat_ok2():
            out = subprocess.run([sys.executable, "-c", "import routes; print(routes.child_feat())"],
                                 capture_output=True, text=True, check=True,
                                 cwd=os.path.dirname(os.path.abspath(__file__)))
            return int(out.stdout.strip())

        def child_feat():
            return 2

        def feat_bad():
            raise ValueError("bad route input")

        def feat_nine():
            return 9

        def desk_work():
            return 0

        def setup_fixture():
            return 0

        def check_helper():
            return True

        HANDLERS = {"F-1": feat_ok1, "F-2": feat_ok2, "F-3": feat_bad, "F-9": feat_nine}
    """)
    _write(root, "scripts/review_cli.py", """
        import json
        import routes

        def run(spec, out, root):
            with open(spec) as fh:
                d = json.load(fh)
            r = routes.HANDLERS[d.get("feature_id") or d["task"]]()
            with open(out, "w") as fh:
                json.dump({"status": "UNAPPROVED_DIAGNOSTIC_ONLY", "result": {"result": r}}, fh)
    """)
    _write(root, "scripts/desktop_session.py", """
        import json, os
        import review_cli, routes

        def run(request, root, out_dir):
            with open(request) as fh:
                d = json.load(fh)
            os.mkdir(out_dir)
            routes.desk_work()
            review_cli.run(os.path.join(root, d["spec"]["path"]), os.path.join(out_dir, "result.json"), root)
            return 0
    """)
    case = """
        import json, os, sys, tempfile
        import review_cli, desktop_session, routes

        def case(root, fid):
            sp, out = os.path.join(root, fid + "-spec.json"), os.path.join(root, fid + ".json")
            with open(sp, "w") as fh:
                json.dump({"task": "backlog_feature_70", "feature_id": fid, "parameters": {}}, fh)
            review_cli.run(sp, out, root)
            with open(out) as fh:
                return json.load(fh)["result"]["result"]
    """
    _write(root, "scripts/test_batch70_smoke.py", case + """
        def run():
            routes.setup_fixture()
            with tempfile.TemporaryDirectory() as root:
                res = {fid: case(root, fid) for fid in ("F-1", "F-2")}
                assert res == {"F-1": 1, "F-2": 2}
                return {"routes": {k: "PASS" for k in res}, "checks": {"helper": "PASS" if routes.check_helper() else "FAIL"}}

        if __name__ == "__main__":
            r = run()
            with open(sys.argv[1], "w") as fh:
                fh.write(json.dumps(r))
            print(len(r["routes"]), len(r["checks"]))
    """)
    _write(root, "scripts/test_batch71_smoke.py", case + """
        def main():
            routes.setup_fixture()
            with tempfile.TemporaryDirectory() as root:
                for fid in ("F-1", "F-2"):
                    case(root, fid)
                    print(fid, "PASS", flush=True)
                req = os.path.join(root, "desk.json")
                with open(req, "w") as fh:
                    json.dump({"route": "backlog_feature_71", "spec": {"path": "F-1-spec.json"}}, fh)
                desktop_session.run(req, root, os.path.join(root, "desk-out"))
                case(root, "F-3")
                print("F-3", "PASS")
                routes.check_helper()

        if __name__ == "__main__":
            main()
    """)
    _write(root, "scripts/test_batch72_smoke.py", case + """
        def smoke():
            results = {}
            with tempfile.TemporaryDirectory() as root:
                for fid in ("F-1", "F-9"):
                    try:
                        assert case(root, fid) == 1, "unexpected value"
                        results[fid] = {"status": "PASS"}
                    except Exception as e:
                        results[fid] = {"status": "FAIL", "error": str(e)}
            return results

        if __name__ == "__main__":
            r = smoke()
            with open(sys.argv[1], "w") as fh:
                fh.write(json.dumps(r))
            print("PASS", sum(x["status"] == "PASS" for x in r.values()))
    """)
    _write(root, "scripts/test_batch73_smoke.py", "print('ok')\n")
    return root


def test_request_example_scripts_named_in_running_text_are_smoke_commands(pkg3):
    cmds, blocks, order = RD.build_commands(pkg3)
    sm = {c["script"]: c for c in cmds if c["kind"] == "smoke"}
    assert list(sm) == ["test_batch70_smoke.py", "test_batch71_smoke.py", "test_batch72_smoke.py",
                        "test_batch73_smoke.py", "test_batch99_smoke.py"]          # order of first mention
    assert min(c["n"] for c in sm.values()) == max(c["n"] for c in cmds if c["kind"] != "smoke") + 1
    s70 = sm["test_batch70_smoke.py"]
    assert s70["script_rel"] == "scripts/test_batch70_smoke.py" and s70["cwd"] == "" and "skip" not in s70
    assert s70["docs"] == ["README.md:3", "README.md:5"] and s70["block"] == "smoke:test_batch70_smoke.py"
    assert "without a command line" in s70["adaptation"]
    run73 = [c for c in cmds if c["kind"] == "script" and c["script_rel"] == "scripts/test_batch73_smoke.py"][0]
    assert sm["test_batch73_smoke.py"]["skip"] == "the documented command line #%d runs this script" % run73["n"]
    assert sm["test_batch99_smoke.py"]["skip"] == "example script not in the package"
    assert len({c["block_dir"] for c in sm.values()}) == 5                  # one block each


def test_route_verdicts_read_from_the_scripts_reports():
    import run_routes as RR
    assert RR.report_verdicts({"routes": {"F-1": "PASS", "F-2": {"status": "FAIL"}}, "checks": {"a": "PASS",
                                                                                                "b": "FAIL"}}) \
        == ({"F-1": "PASS", "F-2": "FAIL"}, ["check b", "route F-2"])
    assert RR.report_verdicts({"F-1": {"status": "PASS", "algorithm": "x"}, "F-2": {"status": "FAIL", "error": "e"}}) \
        == ({"F-1": "PASS", "F-2": "FAIL"}, ["route F-2"])
    assert RR.report_verdicts([{"route": "x", "status": "PASS"}]) == ({}, [])
    assert RR.report_verdicts(None) == ({}, [])


@pytest.mark.timeout(300)
def test_smoke_scripts_count_whole_or_only_inside_their_passed_route_calls(pkg3, tmp_path):
    import shutil
    copy = str(tmp_path / "copy")
    shutil.copytree(pkg3, copy)
    out = str(tmp_path / "out")
    os.makedirs(os.path.join(out, "entered"))
    vpy, env0 = _venv_env(out, tmp_path)
    sm = {c["script"]: c for c in RD.build_commands(pkg3)[0] if c["kind"] == "smoke"}
    names = lambda n: {e[2] for e in json.load(open(os.path.join(out, "entered", "%03d.json" % n)))}  # noqa: E731
    # completes and reports every route and check PASS: everything its processes entered counts
    r = RD.run_one(sm["test_batch70_smoke.py"], 200, vpy, copy, out, 120, env0)
    assert r["rc"] == 0 and r["success"] and r["evidence"] == "all", r["stderr_tail"]
    assert r["routes_passed"] == ["F-1", "F-2"] and r["route_calls"] == 2 and r["script_error"] is None
    assert {"feat_ok1", "feat_ok2", "child_feat", "setup_fixture", "check_helper", "run"} <= names(200)
    assert json.load(open(os.path.join(out, "prof", "200", "smoke_out.json")))["routes"] == {"F-1": "PASS",
                                                                                           "F-2": "PASS"}
    # stops at a failing route: only the route calls the script marked PASS count, with the processes they started;
    # the desktop call (which calls review_cli.run itself) is one unit, judged by its request's feature
    r = RD.run_one(sm["test_batch71_smoke.py"], 201, vpy, copy, out, 120, env0)
    assert r["rc"] == 1 and not r["success"] and r["evidence"] == "passed_tests"
    assert r["units"] == {"passed": 3, "failed": 1} and r["route_calls"] == 4
    assert r["routes_passed"] == ["F-1", "F-2"] and r["routes_not_passed"] == ["F-3"]
    assert "bad route input" in r["script_error"]
    got = names(201)
    assert {"feat_ok1", "feat_ok2", "child_feat", "desk_work"} <= got
    assert not {"feat_bad", "setup_fixture", "check_helper", "case", "main"} & got
    res = json.load(open(os.path.join(out, "prof", "201", "smoke_result.json")))
    assert [u["unit"] for u in res["units"]] == ["route:1:F-1", "route:2:F-2", "route:3:F-1", "route:4:F-3"]
    assert [u["entry"] for u in res["units"]][2] == "desktop_session.run"
    # ends normally but reports a FAIL route: exit 3, the PASS route counts, the FAIL route (which returned) does not
    r = RD.run_one(sm["test_batch72_smoke.py"], 202, vpy, copy, out, 120, env0)
    assert r["rc"] == 3 and r["evidence"] == "passed_tests" and r["report_not_pass"] == ["route F-9"]
    assert r["routes_passed"] == ["F-1"] and r["routes_not_passed"] == ["F-9"] and r["units"] == {"passed": 1,
                                                                                                    "failed": 1}
    assert "feat_ok1" in names(202) and "feat_nine" not in names(202)
    assert sorted(os.listdir(os.path.join(pkg3, "scripts"))) == [
        "desktop_session.py", "review_cli.py", "routes.py", "test_batch70_smoke.py", "test_batch71_smoke.py",
        "test_batch72_smoke.py", "test_batch73_smoke.py"]                    # the package itself is unchanged


def test_smoke_commands_are_described_with_their_route_calls():
    d = LB._doc_cmd_desc(641, {"kind": "smoke", "script_rel": "s/test_batch50_backlog_smoke.py", "rc": 1,
                               "docs": ["SKILL.md:282", "legacy-notes.md:23"], "evidence": "passed_tests",
                               "units": {"passed": 30, "failed": 1}, "adaptation": "OUT given"})
    assert d == "#641 the request-example script `s/test_batch50_backlog_smoke.py` (the documents name it as the " \
                "routes' examples), run as `python -B SCRIPT OUT` with each route call kept as a unit (SKILL.md:282 " \
                "and 1 more mention(s); exit 1; counted only inside its 30 route call(s) that passed (others: 1 " \
                "failed); declared adaptation: OUT given)"


def test_script_commands_keep_the_documented_environment_and_folder(tmp_path):
    """`export` and `cd` lines of a fence hold for the script commands after them, VAR=value written before the
    interpreter is the command's own; a value computed by a shell command is never run."""
    root = str(tmp_path / "pkg4")
    _write(root, "qa/README.md", '''
        # qa
        ```sh
        export OPENBLAS_NUM_THREADS=1 FULL=1
        python -B qa/envtool.py a.json
        cd tools/sub
        MODE=x PYTHONPATH="$PWD/../../qa/compat" python -B ../../qa/envtool.py b.json
        ```

        ```sh
        export PIN="$(python -c 'print(1)')"
        python -B qa/envtool.py c.json
        ```
    ''')
    _write(root, "qa/envtool.py", """
        import json, os, sys
        keys = ("OPENBLAS_NUM_THREADS", "FULL", "MODE", "PYTHONPATH")
        with open(sys.argv[1], "w") as fh:
            json.dump({"cwd": os.getcwd(), **{k: os.environ.get(k) for k in keys}}, fh)
    """)
    os.makedirs(os.path.join(root, "tools", "sub"))
    os.makedirs(os.path.join(root, "qa", "compat"))
    cmds = {c["args"]: c for c in RD.build_commands(root)[0] if c["kind"] == "script"}
    a, b, c = cmds["a.json"], cmds["b.json"], cmds["c.json"]
    assert a["cwd"] == "" and a["env_documented"] == {"OPENBLAS_NUM_THREADS": "1", "FULL": "1"}
    assert b["cwd"] == "tools/sub" and b["script_rel"] == "qa/envtool.py"
    assert b["env_documented"] == {"OPENBLAS_NUM_THREADS": "1", "FULL": "1", "MODE": "x",
                                   "PYTHONPATH": "$PWD/../../qa/compat"}
    assert "computed by a shell command" in c["skip"]
    copy = str(tmp_path / "copy")
    import shutil
    shutil.copytree(root, copy)
    out = str(tmp_path / "out")
    os.makedirs(os.path.join(out, "entered"))
    vpy, env0 = _venv_env(out, tmp_path)
    r = RD.run_one(dict(b, path=os.path.join(copy, b["script_rel"])), 300, vpy, copy, out, 60, env0)
    assert r["rc"] == 0 and r["success"], r["stderr_tail"]
    got = json.load(open(os.path.join(copy, "tools", "sub", "b.json")))
    assert os.path.realpath(got["cwd"]) == os.path.realpath(os.path.join(copy, "tools", "sub"))
    assert got["OPENBLAS_NUM_THREADS"] == "1" and got["FULL"] == "1" and got["MODE"] == "x"
    assert got["PYTHONPATH"] == os.path.join(copy, "tools", "sub") + "/../../qa/compat"


def test_a_rerun_of_some_commands_keeps_the_other_results_of_the_folder(pkg, tmp_path):
    out = str(tmp_path / "out")
    cmd = [sys.executable, "-B", os.path.join(CLI, "run_documented.py"), pkg, out, "--timeout", "120"]
    assert subprocess.run(cmd, capture_output=True, text=True, timeout=600).returncode == 0
    first = {c["n"]: c for c in json.load(open(os.path.join(out, "runs.json")))}
    hold = [c for c in first.values() if c["script"] == "precision212.py"][0]
    ran = sorted(n for n, c in first.items() if "rc" in c)
    assert len(ran) >= 3
    p = subprocess.run(cmd + ["--only", str(hold["n"])], capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-2000:]
    again = {c["n"]: c for c in json.load(open(os.path.join(out, "runs.json")))}
    assert sorted(n for n, c in again.items() if "rc" in c) == ran          # nothing recorded before was dropped
    assert all(again[n]["rc"] == first[n]["rc"] for n in ran)


def test_commands_in_running_text_end_at_an_attached_particle(tmp_path):
    """"python -B qa/a.py x.json으로 신규 시험을, python -B qa/b.py y.json으로 ... 실행한다": two commands, the second numbered
    after every other command (earlier numbers stay); inside a fence nothing is cut (ZIP해시 stays a placeholder)."""
    root = str(tmp_path / "pkg5")
    _write(root, "qa/README.md", """
        # qa
        새 경로를 사용한다. python -B qa/a.py x.json으로 신규 시험을, python -B qa/b.py y.json으로 이전 시험을 실행한다.

        ```sh
        python -B qa/a.py --sha256 ZIP해시
        ```
    """)
    _write(root, "qa/a.py", "print(1)\n")
    _write(root, "qa/b.py", "print(2)\n")
    cmds = RD.build_commands(root)[0]
    sc = [c for c in cmds if c["kind"] == "script"]
    first = [c for c in sc if c["script_rel"] == "qa/a.py" and c["args"] == "x.json"][0]
    second = [c for c in sc if c["script_rel"] == "qa/b.py"][0]
    fenced = [c for c in sc if "ZIP" in c["args"]][0]
    assert first["n"] == 0 and "skip" not in first
    assert second["args"] == "y.json" and second["late"] and second["n"] == max(c["n"] for c in cmds)
    assert second["block"] == first["block"] and second["block_dir"] == first["block_dir"] and "skip" not in second
    assert fenced["args"] == "--sha256 ZIP해시" and "placeholder" in fenced["skip"]


def test_pages_without_a_content_hash_are_each_driven_once(tmp_path):
    """collect_documented writes the page's sha256; an entry without one is a page of its own (the driver used to
    take every hash-less entry after the first for a duplicate, so documented pages were not driven)."""
    pytest.importorskip("playwright")
    entries = []
    for k in range(3):
        page = tmp_path / ("p%d.html" % k)
        page.write_text("<!doctype html><button id=b>go</button><script>function clicked%d(){document.title='x'}"
                        "document.getElementById('b').addEventListener('click', clicked%d);</script>" % (k, k))
        entries.append(json.dumps({"page": str(page), "via": "documented commands", "input_level": "none"}))
    entries.append(entries[0])                                   # the same entry twice still runs once
    pj = tmp_path / "pages.jsonl"
    pj.write_text("\n".join(entries) + "\n")
    out = tmp_path / "ncov"
    out.mkdir()
    env = dict(os.environ, HOME=str(tmp_path))
    for k in ("PM214_PAGE_JS_ROOT", "DISPLAY", "PM214_NATCOV_DIR"):
        env.pop(k, None)
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "tools", "ui214", "drive_pages.py"), str(pj), str(out),
                        "10"], capture_output=True, text=True, timeout=300, env=env)
    assert p.returncode == 0, p.stderr[-800:]
    summary = json.loads(p.stdout.strip().splitlines()[-1])
    assert summary["pages"] == 3 and summary["ok"] == 3


# ------------------------------------------------------------------------------------------------ late commands
import hashlib  # noqa: E402
import late214  # noqa: E402
import derive214  # noqa: E402


def _sha_text(t):
    return hashlib.sha256(t.encode()).hexdigest()


def test_installed_copies_count_only_when_byte_identical(tmp_path):
    pkg = str(tmp_path / "pkg")
    _write(pkg, "s/a.py", "def f():\n    return 1\n")
    _write(pkg, "s/b.py", "def g():\n    return 2\n")
    with zipfile.ZipFile(os.path.join(pkg, "s", "tool.pyz"), "w") as z:
        z.writestr("m.py", "def h():\n    return 3\n")
    RD._PKG_INDEX.clear()
    run = str(tmp_path / "run")
    same = _write(run, "home/inst/s/a.py", "def f():\n    return 1\n")
    changed = _write(run, "home/inst/s/b.py", "def g():\n    return 22\n")
    renamed = _write(run, "home/inst/other.py", "def g():\n    return 2\n")
    gone = os.path.join(run, "tmp", "x", "a.py")
    os.makedirs(os.path.join(run, "inst2"))
    with zipfile.ZipFile(os.path.join(run, "inst2", "copy.pyz"), "w") as z:
        z.writestr("m.py", "def h():\n    return 3\n")
    member = os.path.join(run, "inst2", "copy.pyz", "m.py")
    ent = {("s/a.py", 1, "f"), ("@" + same, 1, "f"), ("@" + changed, 1, "g"), ("@" + renamed, 1, "g"),
           ("@" + gone, 1, "f"), ("@" + member, 1, "h")}
    out, files = RD.map_alias(ent, pkg, {gone: _sha_text("def f():\n    return 1\n")})
    assert out == {("s/a.py", 1, "f"), ("s/b.py", 1, "g"), ("s/tool.pyz/m.py", 1, "h")}
    assert files[same] == "s/a.py" and files[changed] is None and files[renamed] == "s/b.py"
    # a copy that is gone counts only by the SHA-256 the hook recorded while it existed
    assert files[gone] == "s/a.py"
    assert RD.map_alias({("@" + gone, 1, "f")}, pkg)[1][gone] is None
    assert files[member] == "s/tool.pyz/m.py"


def test_the_hook_records_the_sha_of_an_installed_copy_before_it_is_deleted(tmp_path):
    pkg = str(tmp_path / "pkg")
    _write(pkg, "a.py", "def f():\n    return 1\n")
    run = str(tmp_path / "run")
    copy = _write(run, "tmp/a.py", "def f():\n    return 1\n")
    pdir = str(tmp_path / "prof")
    os.makedirs(pdir)
    code = ("import sys; sys.path.insert(0, %r); import pm214_cliprof_hook; sys.path.insert(0, %r); import a; "
            "import os; a.f(); os.remove(a.__file__)") % (CLI, os.path.dirname(copy))
    env = dict(os.environ, PM214_CLIPROF_DIR=pdir, PM214_CLIPROF_PKG=pkg, PM214_CLIPROF_ALIAS=run)
    p = subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-1500:]
    assert not os.path.exists(copy)
    shas = RD.alias_shas(pdir)
    assert shas == {os.path.realpath(copy): _sha_text("def f():\n    return 1\n")}
    RD._PKG_INDEX.clear()
    ent_all = RD.unit_evidence(pdir)[0]
    assert ("@" + os.path.realpath(copy), 1, "f") in ent_all
    assert ("a.py", 1, "f") in RD.map_alias(ent_all, pkg, shas)[0]


def test_late_commands_are_numbered_last_and_the_ones_not_run_keep_their_reason(tmp_path):
    pkg = str(tmp_path / "pkg")
    _write(pkg, late214.S + "install201.md", "x\n")
    _write(pkg, late214.S + "platform194.md", "x\n")
    cs = late214.commands(pkg, 655)
    assert [c["n"] for c in cs] == list(range(655, 665))
    assert {c["block"] for c in cs} == {"late:" + late214.S + "install201.md", "late:" + late214.S + "platform194.md"}
    skipped = {c["late_key"] for c in cs if "skip" in c}
    assert skipped == {"install201.au", "install201.audit-au", "platform194.open", "platform194.review"}
    assert all(c.get("derived") and c["kind"] == "late" for c in cs if "skip" not in c)
    assert late214.commands(str(tmp_path / "empty"), 0) == []


def _late_ctx(tmp_path, pre, printed=None):
    pkg = str(tmp_path / "pkg")
    _write(pkg, "package-integrity.json", "{}\n")
    bdir = str(tmp_path / "block")
    copy = os.path.join(bdir, "pkg")
    os.makedirs(os.path.join(copy, late214.S))
    home = os.path.join(bdir, "home")
    os.makedirs(home)
    calls = []

    def run_pre(script, args, owner):
        calls.append((script, args))
        return pre(bdir)
    ctx = derive214.Ctx(pkg=pkg, copy=copy, bdir=bdir, home=home, tmp=os.path.join(bdir, "tmp"), vpy="VPY",
                        run_pre=run_pre, printed=printed or (lambda k: ""), system_hook=True)
    return ctx, calls, derive214._sha(os.path.join(pkg, "package-integrity.json"))


def test_install201_values_come_from_the_documented_pack_and_install_outputs(tmp_path):
    def pre(bdir):
        with open(os.path.join(bdir, late214.PYZ), "wb") as fh:
            fh.write(b"PK-archive")
        return "log line\n" + json.dumps({"status": "BUILT", "archive_sha256": hashlib.sha256(b"PK-archive")
                                          .hexdigest()}) + "\n"
    ctx, calls, pin = _late_ctx(tmp_path, pre, printed=lambda k: json.dumps({"receipt_sha256": "r" * 64}))
    arch = hashlib.sha256(b"PK-archive").hexdigest()
    pyz = os.path.join(ctx.bdir, late214.PYZ)
    argv, cwd, declared, disp = late214.materialize({"late_key": "install201.verify"}, ctx)
    assert argv == ["PY", "-I", "-B", pyz, "verify", "--system", "Linux", "--sha256", pin, "--archive-sha256", arch]
    assert cwd == ctx.bdir and not disp and calls == [late214.PACK]
    assert declared["ARCHIVE"]["value"] == arch and declared["PIN"]["value"] == pin
    argv, _, declared, disp = late214.materialize({"late_key": "install201.install"}, ctx)
    assert argv[4:6] == ["install", os.path.join(ctx.home, "PrecisionMusic201")] and argv[-1] == "--display" and disp
    argv, _, declared, _ = late214.materialize({"late_key": "install201.audit"}, ctx)
    assert argv[-2:] == ["--receipt", "r" * 64] and declared["RECEIPT"]["value"] == "r" * 64


def test_install201_refuses_an_archive_whose_bytes_differ_from_the_printed_digest(tmp_path):
    def pre(bdir):
        with open(os.path.join(bdir, late214.PYZ), "wb") as fh:
            fh.write(b"other bytes")
        return json.dumps({"archive_sha256": "0" * 64})
    ctx, _, _ = _late_ctx(tmp_path, pre)
    with pytest.raises(derive214.Underivable, match="ARCHIVE"):
        late214.materialize({"late_key": "install201.verify"}, ctx)


def test_platform194_commands_use_the_install_answers_command_arrays(tmp_path):
    desk = ["/usr/bin/python3.13", "-I", "-B", "-X", "utf8", "/h/Precision194/desktop194.py"]

    def pre(bdir):
        return json.dumps({"status": "OFFLINE_INSTALL_READY", "desktop_command": desk,
                           "review_command": desk + ["--review"]}, indent=2)
    ctx, calls, _ = _late_ctx(tmp_path, pre)
    argv, cwd, declared, disp = late214.materialize({"late_key": "platform194.selftest"}, ctx)
    assert argv == desk + ["--selftest", os.path.join(ctx.home, "PM194-qt-check")] and not disp
    assert declared["recorded"]["value"] is True and calls == [late214.INSTALL194]
    argv = late214.materialize({"late_key": "platform194.portable"}, ctx)[0]
    assert argv == desk + ["--portable", "--selftest", os.path.join(ctx.home, "PM194-portable-check")]
    argv = late214.materialize({"late_key": "platform194.review-test"}, ctx)[0]
    assert argv == desk + ["--review-test", os.path.join(ctx.home, "PM194-review-check")]

    ctx2, _, _ = _late_ctx(tmp_path / "x", lambda b: json.dumps({"desktop_command": desk, "review_command": desk}))
    with pytest.raises(derive214.Underivable, match="--review"):
        late214.materialize({"late_key": "platform194.review-test"}, ctx2)


def test_system_hook_is_written_only_where_absent_and_removed_after(tmp_path):
    venv = str(tmp_path / "v")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=True)
    py = os.path.join(venv, "bin", "python3")
    sp, written = RD.system_hook(py)
    assert sorted(os.path.basename(w) for w in written) == sorted(RD.SYSTEM_HOOK_FILES)
    assert all(w.startswith(sp) and os.path.isfile(w) for w in written)
    with pytest.raises(SystemExit, match="not replaced"):
        RD.system_hook(py)
    RD.remove_system_hook(written)
    assert not any(os.path.exists(w) for w in written)


def test_late_commands_are_kept_by_collect_and_described_in_reasons():
    import inspect
    src = inspect.getsource(CD)
    for k in ("derived_values", "derive_error", "prerequisites", "alias_files", "late_key"):
        assert '"%s"' % k in src
    d = LB._doc_cmd_desc(661, {"kind": "late", "args": "python -I -B PrecisionMusic201.pyz verify --system OS",
                               "docs": ["s/install201.md:18"], "rc": 0, "evidence": "all"})
    assert d.startswith("#661 `python -I -B PrecisionMusic201.pyz verify --system OS` (its program written by an "
                        "earlier documented command")


def test_daw212_demo_hold_code_is_documented_and_only_for_the_script_kind():
    codes, why = RD.DOCUMENTED_STATUS["daw212.py"]
    assert codes == {3} and "daw212_KO.md" in why
    # usage errors (rc 2) and other codes stay failures; only the documented PREPARED/HOLD code counts
    assert 2 not in codes and 1 not in codes
    pkg = os.environ.get("PM214_PKG", "/home/user/work/extracted/Precision_Music_212.0.12")
    try:
        pkg = LB.find_package() or pkg
    except Exception:
        pass
    doc = os.path.join(pkg, "qa", "finish212", "daw212_KO.md")
    if os.path.exists(doc):
        text = open(doc, encoding="utf-8").read()
        assert "| `PREPARED` | 3 |" in text and "| `HOLD` | 3 |" in text and "daw212.py --demo kit" in text


def test_block_copy_of_a_read_only_original_gets_the_owner_write_bit_back(tmp_path):
    src = tmp_path / "orig"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "a.py").write_text("x = 1\n")
    for p in (src / "sub" / "a.py", src / "sub", src):
        os.chmod(p, 0o555 if p.is_dir() else 0o444)
    import shutil
    copy = tmp_path / "copy"
    shutil.copytree(src, copy)
    RD.writable_copy(str(copy))
    assert os.stat(copy / "sub").st_mode & 0o200 and os.stat(copy / "sub" / "a.py").st_mode & 0o200
    assert not os.stat(src / "sub").st_mode & 0o222 and not os.stat(src / "sub" / "a.py").st_mode & 0o222
    for p in (src, src / "sub"):
        os.chmod(p, 0o755)


def test_stems212_documented_codes_exclude_its_verify_mode():
    assert RD.documented_status("qa/finish212/stems212.py", "--demo stems-demo.zip")[0] == {2, 3}
    assert RD.documented_status("qa/finish212/stems212.py", "--verify --demo stems-demo.zip") == (set(), None)
    assert RD.documented_status("qa/finish212/daw212.py", "--demo kit")[0] == {3}
    assert RD.documented_status("other.py", "x") == (set(), None)


def test_a_build_changed_by_native_coverage_is_detected_and_kept_in_the_record(tmp_path):
    nd = tmp_path / "n"
    nd.mkdir()
    assert not RD.natcov_changed_build(str(nd))
    (nd / "compiles.jsonl").write_text('{"id": "c1_1"}\n')
    assert RD.natcov_changed_build(str(nd))
    import inspect
    assert '"natcov_off"' in inspect.getsource(CD) and '"natcov_first"' in inspect.getsource(CD)
    src = inspect.getsource(RD.run_one)
    assert "natcov_changed_build(ndir)" in src and 'res["natcov_off"]' in src and "env0.get(NO_NATCOV)" in src


def test_a_block_runs_again_without_native_coverage_when_it_changed_a_build_and_a_command_failed(tmp_path):
    """A package whose second command compares what the first one compiled: with natcov214's --coverage the bytes
    differ, so the block runs again with the Python profile only and both commands pass; first results are kept."""
    import shutil as _sh
    if not _sh.which("gcc"):
        pytest.skip("needs gcc")
    pkg = tmp_path / "pkg"
    (pkg / "native").mkdir(parents=True)
    (pkg / "native" / "f.c").write_text("int f(void){return 7;}\n")
    (pkg / "build.py").write_text(textwrap.dedent('''\
        import hashlib, subprocess, sys, os
        out = sys.argv[2]
        subprocess.run(["gcc", "-O2", "-fPIC", "-shared", "-Wl,--build-id=none", "native/f.c", "-o", "f.so"],
                       check=True)
        h = hashlib.sha256(open("f.so", "rb").read()).hexdigest()
        if sys.argv[1] == "make":
            open(out, "w").write(h)
        else:
            plain = subprocess.run(["gcc", "-O2", "-fPIC", "-shared", "-Wl,--build-id=none", "native/f.c", "-o",
                                    "g.so"], check=True, env={k: v for k, v in os.environ.items()
                                                              if not k.startswith("PM214_NATCOV")})
            sys.exit(0 if open(out).read() == h else 1)
        '''))
    (pkg / "README.md").write_text("```bash\npython3 build.py make ../h.txt\npython3 build.py verify ../h.txt\n```\n")
    out = tmp_path / "out"
    p = subprocess.run([sys.executable, "-B", os.path.join(HERE, "tools", "cli214", "run_documented.py"), str(pkg),
                        str(out), "--timeout", "120"], capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-800:]
    runs = {r["n"]: r for r in json.load(open(out / "runs.json"))}
    assert runs, p.stdout
    verify = [r for r in runs.values() if "verify" in r.get("args", "")][0]
    if "natcov_first" in verify:              # native coverage instrumented the build: the block ran again
        assert verify["natcov_first"]["success"] is False and verify["natcov_off"]
        assert verify["natcov_trigger"]["failed"] == [verify["n"]] and verify["natcov_trigger"]["built"]
    assert verify["success"] is True


def test_audition210_review_codes_are_documented_but_not_for_its_verify_mode():
    ok, why = RD.documented_status("qa/audition210.py", '--review ../Stereo210.zip "$review" --out ../Listen210.zip')
    assert ok == {2, 3} and "README_KO.md:19-24" in why
    ok, why = RD.documented_status("qa/audition210.py", '--review ../Stereo210.zip "$review" --verify ../L.zip H')
    assert not ok


def test_a_command_description_names_its_derived_placeholders_and_a_block_run_without_native_coverage():
    c = {"kind": "script", "interp": "python3", "script_rel": "precision212.py", "args": "--demo --verify z PIN",
         "docs": ["START_HERE_KO.md:13"], "rc": 0, "evidence": "all", "natcov_off": "why",
         "natcov_trigger": {"built": [112], "failed": [113]},
         "derived_values": {"PIN": {"value": "ab" * 32, "from": "printed by the documented command `x` (sha256)"},
                            "checks": ["z: printed SHA-256 equals the file's"]}}
    d = LB._doc_cmd_desc(113, c)
    assert "placeholders derived: PIN from printed by the documented command" in d and "ab" * 32 not in d
    assert "without native coverage" in d and "(#112)" in d and "failed (#113)" in d


@pytest.mark.timeout(300)
def test_a_command_run_as_nobody_is_refused_a_read_only_write_and_its_redirect_is_kept(tmp_path):
    """as_user: the command runs as nobody (65534), so a write the file permissions refuse is refused as the
    document expects (root would bypass it); redirect: the documented `> FILE` gets the command's standard output."""
    import shutil as _sh
    if os.geteuid() != 0 or not _sh.which("setpriv"):
        pytest.skip("needs root and setpriv")
    import pathlib, tempfile
    base = pathlib.Path(tempfile.mkdtemp(prefix="pm214_asuser_", dir="/tmp"))   # pytest's own folder is 0700
    os.chmod(str(base), 0o755)
    request_cleanup = base
    tmp_path = base
    root = tmp_path / "blk" / "pkg"
    root.mkdir(parents=True)
    (root / "w.py").write_text(textwrap.dedent('''\
        import os, sys
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "locked.txt")
        try:
            open(p, "a").write("x")
            print("WROTE", os.getuid()); sys.exit(1)
        except PermissionError:
            print("REFUSED", os.getuid()); sys.exit(0)
        '''))
    (root / "locked.txt").write_text("keep\n")
    out = str(tmp_path / "out")
    os.makedirs(os.path.join(out, "entered"))
    vpy, env0 = _venv_env(out, tmp_path)
    red = str(tmp_path / "blk" / "said.txt")
    c = {"kind": "script", "interp": "python3", "flags": ["-B"], "script": "w.py", "script_rel": "w.py", "cwd": "",
         "args": "> ../said.txt", "path": str(root / "w.py"), "as_user": True, "redirect": red}
    os.chmod(str(root / "locked.txt"), 0o444)
    r = RD.run_one(c, 400, vpy, str(root), out, 60, env0)
    assert r["rc"] == 0 and r["success"], r.get("stderr_tail")
    assert open(red).read().split() == ["REFUSED", "65534"]
    assert open(root / "locked.txt").read() == "keep\n"
    _sh.rmtree(str(request_cleanup))


def test_install199_readback_recipe_declares_its_media_adaptation_and_checks_the_catalog_pin():
    c = {"block": "skills/precision-production/scripts/install199.md:50", "script_rel":
         "skills/precision-production/scripts/install199.py", "script": "install199.py",
         "args": "readback catalog.json restored.wav d0 d1 d2 d3 d4 d5 d6 --sha256 CATALOG_PIN --rights-confirmed "
                 "--require-readonly"}
    r = derive214.recipe(c)
    assert r and derive214.never(c) is None
    assert "pycdlib" in r["why"] and "unshare -Urm" in r["why"] and "distinct_device_ids 1" in r["why"]
    assert r["readonly"] == ["d%d" % i for i in range(7)]
    assert ("iso_folders", "review199.zip", "media199", 7) in r["prep"]
    assert r["check_equal"][0][1][2] == "spec.catalog_sha256"


def test_a_command_with_read_only_binds_cannot_write_to_them(tmp_path):
    import shutil as _sh
    if os.geteuid() != 0 or not _sh.which("unshare"):
        pytest.skip("needs unshare")
    root = tmp_path / "pkg"
    root.mkdir()
    media = tmp_path / "d0"
    media.mkdir()
    (media / "VOL0.PMV").write_text("v")
    (root / "w.py").write_text(textwrap.dedent('''\
        import os, sys
        try:
            open(os.path.join(sys.argv[1], "x"), "w").write("x")
            sys.exit(1)
        except OSError:
            print(open(os.path.join(sys.argv[1], "VOL0.PMV")).read()); sys.exit(0)
        '''))
    out = str(tmp_path / "out")
    os.makedirs(os.path.join(out, "entered"))
    vpy, env0 = _venv_env(out, tmp_path)
    c = {"kind": "script", "interp": "python3", "flags": ["-B"], "script": "w.py", "script_rel": "w.py", "cwd": "",
         "args": "D0", "args_tokens": [str(media)], "path": str(root / "w.py"), "readonly": [str(media)]}
    r = RD.run_one(c, 401, vpy, str(root), out, 60, env0)
    assert r["rc"] == 0 and r["success"], r.get("stderr_tail")
    assert not (media / "x").exists()

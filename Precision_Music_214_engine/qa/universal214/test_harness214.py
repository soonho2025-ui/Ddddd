"""214 replay-harness fixes: exclusive-create collisions inside the replay sandbox, restored executables,
large-bundle scheduling, final Lua evidence in the batch summary, workers that end with the run that started them."""
import ast
import importlib.util
import json
import os
import signal
import stat
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


R5 = _load("pm214_replay5_t", "replay5.py")


def test_exclusive_create_leftovers_are_removed_and_retried(tmp_path):
    box = tmp_path / "box"
    (box / "f0").mkdir(parents=True)
    for n in ("a.wav", "b.wav", "c.wav"):           # left by an earlier replay step / snapshot pre-fill
        (box / "f0" / n).write_bytes(b"old")
    calls = []

    def fixture(root):                               # like production192._save: open(..., 'xb') per file
        calls.append(1)
        for n in ("a.wav", "b.wav", "c.wav", "d.wav"):
            with open(os.path.join(root, n), "xb") as fh:
                fh.write(b"new")
        return sorted(os.listdir(root))
    out = R5.call_in_sandbox(fixture, (str(box / "f0"),), {}, str(box))
    assert out == ["a.wav", "b.wav", "c.wav", "d.wav"]
    assert all((box / "f0" / n).read_bytes() == b"new" for n in out)
    assert len(calls) == 4                           # linear in the number of leftovers


def test_never_touches_paths_outside_the_sandbox(tmp_path):
    box = tmp_path / "box"
    box.mkdir()
    outside = tmp_path / "keep.wav"
    outside.write_bytes(b"input")

    def f():
        with open(outside, "xb"):
            pass
    with pytest.raises(FileExistsError):
        R5.call_in_sandbox(f, (), {}, str(box))
    assert outside.read_bytes() == b"input"


def test_replay_symlink_to_input_is_unlinked_not_its_target(tmp_path):
    box = tmp_path / "box"
    (box / "f1").mkdir(parents=True)
    inp = tmp_path / "input.wav"
    inp.write_bytes(b"INPUT")
    link = box / "f1" / "trial.wav"
    os.symlink(inp, link)

    def render(p):
        with open(p, "xb") as fh:
            fh.write(b"rendered")
        return True
    assert R5.call_in_sandbox(render, (str(link),), {}, str(box))
    assert not os.path.islink(link) and link.read_bytes() == b"rendered"
    assert inp.read_bytes() == b"INPUT"


def test_restored_executables_get_exec_bit(tmp_path):
    for name, data, exe in (("probe", b"\x7fELF\x02\x01\x01" + b"\0" * 9, True), ("run.sh", b"#!/bin/sh\n", True),
                            ("data.bin", b"\x00\x01", False)):
        p = tmp_path / name
        R5.write_restored(str(p), data)
        assert bool(os.stat(p).st_mode & stat.S_IXUSR) is exe


def test_large_bundles_are_scheduled_as_heavy(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.dirname(HERE))
    from universal214 import legacy_bridge as LB
    small, big = tmp_path / "s.json.gz", tmp_path / "b.json.gz"
    small.write_bytes(b"x" * 1000)
    with open(big, "wb") as fh:
        fh.truncate(int(LB.HEAVY_BUNDLE_BYTES) + 1)
    assert not LB._heavy({"bundle": str(small)})
    assert LB._heavy({"bundle": str(big)})
    assert not LB._heavy(None) and not LB._heavy({"bundle": str(tmp_path / "missing")})


def test_batch_summary_applies_final_lua_evidence():
    st = json.load(open(os.path.join(HERE, "evidence", "lua214", "status.json")))["records"]
    ex = next(x for x in st if x["status"] == "EXECUTED")
    fl = next(x for x in st if x["status"] == "FAILED")
    spec = importlib.util.spec_from_file_location("pm214_sum_t", os.path.join(HERE, "tools", "summarize_batch214.py"))
    src = open(spec.origin).read().split("best, per, unexplained")[0]   # definitions only, no batch scan
    ns = {"__file__": spec.origin}
    exec(compile(src.replace("root, out = sys.argv[1], sys.argv[2]", ""), spec.origin, "exec"), ns)
    a = ns["lua_final"]({"technology_id": ex["technology_id"], "file": ex["file"], "status": "BLOCKED", "reason": "old"})
    b = ns["lua_final"]({"technology_id": fl["technology_id"], "file": fl["file"], "status": "UNVERIFIED", "reason": "old"})
    assert a["status"] == "EXECUTED" and a["how"] == "reaper_lua_constant" and a["input_level"] == "none"
    assert a["direct_attempt"]["status"] == "NOT_APPLICABLE" and "entered inside REAPER on this machine" in a["reason"]
    assert b["status"] == "FAILED" and b["reason"].startswith("machine-level result")
    py = {"technology_id": "LT00001", "file": "qa/x.py", "status": "UNSUPPORTED", "reason": "r"}
    assert ns["lua_final"](py) == py


def test_batch_summary_reads_each_long_segments_input_integrity(tmp_path):
    """A long input runs the legacy layer once per chosen segment, so its ledger has no single input_integrity: the
    summary takes each segment's own legacy_summary.json (a broken file is skipped, never read as unchanged)."""
    spec = importlib.util.spec_from_file_location("pm214_sum_t2", os.path.join(HERE, "tools", "summarize_batch214.py"))
    src = open(spec.origin).read().split("best, per, unexplained")[0]   # definitions only, no batch scan
    ns = {"__file__": spec.origin}
    exec(compile(src.replace("root, out = sys.argv[1], sys.argv[2]", ""), spec.origin, "exec"), ns)
    d = tmp_path / "run_x"
    for k, ok in ((0, True), (20, False)):
        s = d / "legacy" / ("seg_%05d" % k)
        s.mkdir(parents=True)
        (s / "legacy_summary.json").write_text(json.dumps({"input_integrity": {"input.wav": {"unchanged": ok}}}))
    (d / "legacy" / "seg_00039").mkdir()
    (d / "legacy" / "seg_00039" / "legacy_summary.json").write_text("{broken")
    got = ns["segment_integrity"](str(d))
    assert got == {os.path.join("legacy", "seg_00000", "legacy_summary.json") + ":input.wav": {"unchanged": True},
                   os.path.join("legacy", "seg_00020", "legacy_summary.json") + ":input.wav": {"unchanged": False}}
    (tmp_path / "none").mkdir()
    assert ns["segment_integrity"](str(tmp_path / "none")) is None

def test_ui_and_cjs_coverage_evidence():
    d = json.load(open(os.path.join(HERE, "evidence", "ui214", "functions.json")))
    assert len(d["functions"]) == 21 and all(v["ran"] for v in d["functions"].values())
    assert d["ui192"] == {"as_is": "FAIL", "bypass_csp": "PASS"}


# ---------------------------------------------------------------- workers end with the run that started them
ORPHAN_MARK = "pm214-orphan-check"
_CHILD = r"""# pm214-orphan-check
import ast, json, os, signal, sys, threading, time
mode, where, rep = sys.argv[1:4]
if mode == "worker":
    ns = {"os": os, "time": time, "signal": signal}
    for node in ast.parse(open(where).read()).body:
        if isinstance(node, ast.FunctionDef) and node.name == "_exit_with_parent":
            exec(compile(ast.Module([node], []), where, "exec"), ns)
    watch = ns["_exit_with_parent"]
else:
    sys.path.insert(0, where)
    from universal214 import long214
    watch = long214._exit_with_parent
t = watch(os.getppid(), 0.1)


def blocked(tid):
    for ln in open("/proc/self/task/%d/status" % tid):
        if ln.startswith("SigBlk:"):
            return int(ln.split()[1], 16)


def alarm(*_):
    raise TimeoutError


signal.signal(signal.SIGALRM, alarm)
t0 = time.monotonic()
signal.setitimer(signal.ITIMER_REAL, 0.3)
try:
    time.sleep(5)
except TimeoutError:
    pass
d = {"pid": os.getpid(), "watch_blocked": blocked(t.native_id), "main_blocked": blocked(threading.get_native_id()),
     "alarm_s": time.monotonic() - t0}
with open(rep + ".tmp", "w") as fh:
    json.dump(d, fh)
os.replace(rep + ".tmp", rep)
time.sleep(60)
"""
_PARENT = r"""# pm214-orphan-check parent
import subprocess, sys, time
subprocess.Popen([sys.executable, "-I", "-c"] + sys.argv[1:])
time.sleep(120)
"""


def _ours(pid):
    """True while `pid` is a live (not zombie) process running this check's code (a reused pid is never ours)."""
    try:
        with open("/proc/%d/stat" % pid) as fh:
            st = fh.read()
        with open("/proc/%d/cmdline" % pid, "rb") as fh:
            cmd = fh.read()
    except OSError:
        return False
    return st[st.rindex(")") + 2] not in "ZX" and ORPHAN_MARK.encode() in cmd


def _ends_with_parent(tmp_path, mode, where):
    """parent -> child, the child running the watch under test; the parent is killed with SIGKILL and the child has
    to end by itself. While the watch runs, only the main thread takes SIGALRM and its blocking sleep is still cut
    short by it (the per-call time limit of the worker works as before). Returns the seconds the child took to end."""
    rep = tmp_path / ("orphan_%s.json" % mode)
    par = subprocess.Popen([sys.executable, "-I", "-c", _PARENT, _CHILD, mode, where, str(rep)])
    child = None
    try:
        t0 = time.monotonic()
        while not rep.exists():
            assert par.poll() is None and time.monotonic() - t0 < 120, "the child never reported"
            time.sleep(0.05)
        r = json.loads(rep.read_text())
        child = r["pid"]
        alrm = 1 << (signal.SIGALRM - 1)
        assert r["watch_blocked"] & alrm and not r["main_blocked"] & alrm
        assert r["alarm_s"] < 3
        assert _ours(child)
        par.kill()
        par.wait()
        t1 = time.monotonic()
        while _ours(child) and time.monotonic() - t1 < 15:
            time.sleep(0.05)
        assert not _ours(child), "the worker outlived its killed parent"
        return time.monotonic() - t1
    finally:
        if par.poll() is None:
            par.kill()
            par.wait()
        if child and _ours(child):
            os.kill(child, signal.SIGKILL)


def test_legacy_worker_ends_with_the_bridge_that_started_it(tmp_path):
    # seen once: a demo run killed by a test's time limit left its legacy worker running on
    assert _ends_with_parent(tmp_path, "worker", os.path.join(HERE, "legacy_worker.py")) < 15
    # the worker starts the watch first thing, on the process id the bridge writes into the job
    tree = ast.parse(open(os.path.join(HERE, "legacy_worker.py")).read())
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    first = main.body[0].value
    assert ast.unparse(first) == "_exit_with_parent(JOB.get('parent') or _PARENT)"
    assert '"parent": os.getpid()' in open(os.path.join(HERE, "legacy_bridge.py")).read()


def test_long_mode_segment_workers_end_with_the_run_that_started_them(tmp_path, monkeypatch):
    assert _ends_with_parent(tmp_path, "long", os.path.dirname(HERE)) < 15
    # run_segment_jobs hands every segment worker the run's own process id
    sys.path.insert(0, os.path.dirname(HERE))
    from universal214 import long214
    seen = []

    class _Proc:
        returncode = 0

        def communicate(self):
            return "", ""

    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: seen.append(args) or _Proc())
    monkeypatch.setattr(long214, "_seg_job", lambda j: j)
    jobs = [tuple([None] * 6 + [str(tmp_path / ("seg%d.json" % k))]) for k in range(2)]
    long214.run_segment_jobs(jobs, 2)
    assert len(seen) == 2 and all(a[-1].endswith(", %d)" % os.getpid()) for a in seen)

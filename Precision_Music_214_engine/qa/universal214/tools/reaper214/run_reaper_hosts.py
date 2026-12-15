"""Run the legacy package's own REAPER paths on a real REAPER installation (214).

Usage (inside an X display, e.g. xvfb-run -a): run_reaper_hosts.py PKG_COPY REAPER_ROOT OUT_JSON [step ...]

The pins each path demands (tree digest, executable digest, exact version, request digests) are computed from the
package's own functions and the installation; nothing in the package is changed. Each step's result (or the
exception) is written to OUT_JSON. Use with natcov (PM214_NATCOV_DIR) to record ReaScript function entries."""
import json
import os
import sys
import time
import traceback
from pathlib import Path

pkg, home, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
steps = sys.argv[4:] or ["offline196", "hosts193", "native192", "project194", "host204", "host190", "daw191", "daw212"]
scripts = pkg / "skills/precision-production/scripts"
sys.path[:0] = [str(scripts), str(pkg / "qa"), str(pkg / "qa/finish212")]
os.chdir(scripts)
import lab190 as lab  # noqa: E402
import hosts193  # noqa: E402
import offline196  # noqa: E402

TREE = hosts193.reaper_tree(home)["sha256"]
IMAGE = offline196.IMAGE
VERSION = offline196.VERSION
SYN = {"operation": "reaper", "consent": "SYNTHETIC_OFFLINE_ONLY"}


def req(spec):
    return lab.sha(lab.encode(spec))


def brief(v, depth=0):
    if isinstance(v, dict):
        return {k: brief(x, depth + 1) for k, x in list(v.items())[:40]} if depth < 3 else "{...}"
    if isinstance(v, (list, tuple)):
        return [brief(x, depth + 1) for x in v[:8]] if depth < 3 else "[...]"
    if isinstance(v, (bytes, bytearray)):
        return "<%d bytes>" % len(v)
    if isinstance(v, float) or isinstance(v, (int, str, bool)) or v is None:
        return v
    return repr(v)[:200]


def offline196_step():
    os.environ.update(PM196_REAPER_ROOT=str(home), PM196_REAPER_TREE_SHA256=TREE,
                      PM196_REAPER_REQUEST_SHA256=req(offline196.consent()))
    q, f = offline196.run(Path.cwd(), offline196.consent())
    return dict(host_executed=q.get("host_executed"), artifacts=len(f), comparison=brief(q.get("comparison")))


def hosts193_step():
    os.environ.update(PM193_REAPER_ROOT=str(home), PM193_REAPER_TREE_SHA256=TREE, PM193_REAPER_REQUEST_SHA256=req(SYN))
    seen = _watch_take()
    try:
        r, f = hosts193.run(Path.cwd(), dict(SYN))
    except Exception as e:
        raise RuntimeError("%r; rendered take seen by the check: %s" % (e, seen))
    return dict(result=brief(r), files=len(f), take=seen)


def _watch_take():
    """Record what REAPER rendered before the package's own baseline check judges it (observation only)."""
    import native192
    import numpy as np
    seen = []
    orig = native192.assess_retime

    def wrapped(x, *a, **k):
        x = np.asarray(x)
        seen.append(dict(shape=list(x.shape), expected=[native192.X_FRAMES, 2], finite=bool(np.isfinite(x).all()),
                         peak=float(np.abs(x).max()) if x.size else None))
        return orig(x, *a, **k)
    native192.assess_retime = wrapped
    return seen


def native192_step():
    import native192
    os.environ.update(PM192_REAPER_ROOT=str(home), PM192_REAPER_TREE_SHA256=native192.checked_tree(home)["sha256"],
                      PM192_ALLOW_REAPER="SYNTHETIC_ONLY")
    seen = _watch_take()
    try:
        r, f = native192.run(Path.cwd(), dict(SYN))
    except Exception as e:
        raise RuntimeError("%r; rendered take seen by the check: %s" % (e, seen))
    return dict(result=brief(r), files=len(f), take=seen)


def project194_step():
    import project194 as pj
    import tempfile
    plan = pj.example()
    report, payload = pj.run(Path.cwd(), plan)
    with tempfile.TemporaryDirectory(prefix="pm214-p194-", dir=str(Path.cwd())) as d:
        for k, b in payload.items():
            (Path(d) / k).write_bytes(b)
        rel = os.path.relpath(os.path.join(d, "project-plan.json"), Path.cwd())
        index = {"path": rel, "sha256": lab.sha(payload["project-plan.json"])}
        spec = dict(operation="project", intent="execute", job=plan["job"], index=index, consent="SYNTHETIC_OFFLINE_ONLY")
        os.environ.update(PM193_REAPER_ROOT=str(home), PM193_REAPER_TREE_SHA256=TREE, PM193_REAPER_REQUEST_SHA256=req(SYN),
                          PM194_REAPER_EXE_SHA256=IMAGE, PM194_REAPER_VERSION=VERSION,
                          PM194_PROJECT_REQUEST_SHA256=req(spec))
        r, f = pj.run(Path.cwd(), spec)
    return dict(plan_status=report.get("status"), result=brief(r), files=len(f))


def operator_reaper(script, wait_for, timeout=240):
    """The operator step the package leaves to a person: a private copy of the installation (the original tree is
    never written), a fresh reaper.ini with no plug-in paths and dummy audio, HOME in the temporary folder, and the
    package's script as the -new argument. Waits for REAPER to quit or for the expected output files."""
    import shutil
    import signal
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory(prefix="pm214-op-") as d:
        app = Path(d) / "REAPER"
        shutil.copytree(home, app, symlinks=True)
        empty = Path(d) / "empty"
        empty.mkdir()
        (app / "reaper.ini").write_text("[REAPER]\n" + "".join("%s=%s\n" % (k, empty) for k in (
            "vstpath", "vstpath64", "clap_path_linux-x86_64", "lv2path")) + "linux_audio_mode=3\nrenderbsnew=128\n")
        env = {"HOME": d, "PATH": "/usr/bin:/bin", "DISPLAY": os.environ.get("DISPLAY", ""),
               "XAUTHORITY": os.environ.get("XAUTHORITY", ""), "LANG": "C.UTF-8"}
        argv = [str(app / "reaper"), "-newinst", "-nosplash", "-cfgfile", str(app / "reaper.ini"), "-new", str(script)]
        t0 = time.time()
        p = subprocess.Popen(argv, cwd=str(Path(script).parent), env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        quit_by_itself, seen_at = False, None
        while time.time() - t0 < timeout:
            if p.poll() is not None:
                quit_by_itself = True
                break
            if all((Path(script).parent / w).exists() for w in wait_for):
                seen_at = seen_at or time.time()
                if time.time() - seen_at > 5:
                    break
            time.sleep(0.2)
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
        return dict(seconds=round(time.time() - t0, 1), quit_by_itself=quit_by_itself, returncode=p.returncode,
                    outputs={w: (Path(script).parent / w).exists() for w in wait_for})


def host204_step():
    import host204
    out = {}
    for case in host204.HOST_MODES:
        spec = {"mode": "measure", "case": case}
        os.environ.update(PM204_REAPER_ROOT=str(home), PM204_REAPER_TREE_SHA256=TREE, PM204_REAPER_REQUEST_SHA256=req(spec))
        r, f = host204.run(Path.cwd(), spec)
        out[case] = dict(status=r.get("status"), host_executed=r.get("host_executed"), files=len(f))
    return out


def host190_step():
    import host190
    import tempfile
    with tempfile.TemporaryDirectory(prefix="pm214-h190-") as d:
        kit = Path(d) / "kit"
        r = host190.prepare(str(kit))
        op = operator_reaper(kit / "run.lua", ["receipt.txt"])
        rep = host190.inspect(str(kit), r["contract_sha256"])
    return dict(prepare=r.get("status"), operator=op, inspect=brief(rep))


def daw191_step():
    import daw191
    from test_daw191 import example
    job = example()
    rep, files = daw191.run(Path.cwd(), dict(operation="prepare", job=job))
    import tempfile
    with tempfile.TemporaryDirectory(prefix="pm214-d191-", dir=str(Path.cwd())) as d:
        for k, b in files.items():
            (Path(d) / k).write_bytes(b)
        op = operator_reaper(Path(d) / "import.lua", ["readback.txt"])
        v, _ = daw191.run(Path.cwd(), dict(operation="verify", job=job, folder=os.path.relpath(d, Path.cwd()), pin=rep["pin"]))
    return dict(prepare=rep.get("status"), operator=op, verify=brief(v))


def daw212_step():
    import daw212
    import tempfile
    with tempfile.TemporaryDirectory(prefix="pm214-d212-") as d:
        kit = Path(d) / "kit"
        rep = daw212.stage(None, dict(demo=True), str(kit))
        luas = sorted(p.name for p in kit.glob("*.lua"))
        placeholders = {}
        for n in ("trace.tsv", "dry.wav", "X.wav", "repeat.wav"):   # demo kit ships stand-ins: REAPER must rewrite them
            if (kit / n).exists():
                placeholders[n] = lab.sha((kit / n).read_bytes())
                (kit / n).unlink()
        op = operator_reaper(kit / luas[0], ["trace.tsv", "dry.wav", "X.wav", "repeat.wav"]) if luas else None
        after = sorted(p.name for p in kit.iterdir())
        rewritten = {n: (kit / n).exists() and lab.sha((kit / n).read_bytes()) != h for n, h in placeholders.items()}
        ins = daw212.inspect(str(kit), rep["plan_sha256"])
    return dict(stage=rep.get("state"), lua=luas, rewritten_by_reaper=rewritten, operator=op, files_after=after, inspect=brief(ins))


res = {"reaper_root": str(home), "tree_sha256": TREE, "image_sha256": IMAGE, "version": VERSION, "steps": {}}
helper = None
if os.environ.get("DISPLAY"):   # the operator's answer to REAPER's first-run question (see answer_first_run.sh)
    import subprocess
    helper = subprocess.Popen(["sh", os.path.join(os.path.dirname(os.path.abspath(__file__)), "answer_first_run.sh"),
                               out + ".answers.log", "7200"])
for s in steps:
    t0 = time.time()
    os.environ["PM214_REAPER_STEP"] = s
    try:
        v = globals()[s + "_step"]()
        res["steps"][s] = dict(ok=True, seconds=round(time.time() - t0, 1), **v)
    except Exception as e:
        res["steps"][s] = dict(ok=False, seconds=round(time.time() - t0, 1), error=repr(e)[:500],
                               trace=traceback.format_exc()[-1500:])
    print(s, res["steps"][s].get("ok"), res["steps"][s].get("error", ""), flush=True)
if helper:
    helper.terminate()
    try:
        res["first_run_answers"] = open(out + ".answers.log").read().splitlines()
    except OSError:
        res["first_run_answers"] = []
json.dump(res, open(out, "w"), indent=1, default=str)

"""The legacy package's REAPER Lua paths on a real REAPER (214).

Needs REAPER 7.86 for Linux x86_64 (the build whose executable SHA-256 the package pins in offline196.IMAGE),
an X server (xvfb-run) and xdotool for REAPER's first-run question. Skipped (never passed) when PM214_REAPER_ROOT is
not set. The package itself is copied to a temporary folder and never changed."""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PKG = os.environ.get("PM214_LEGACY_PKG", os.path.join(os.path.dirname(ROOT), "Precision_Music_212.0.12"))
REAPER = os.environ.get("PM214_REAPER_ROOT", "")
pytestmark = pytest.mark.skipif(not (REAPER and os.path.isfile(os.path.join(REAPER, "reaper")) and shutil.which("xvfb-run")
                                     and shutil.which("xdotool") and os.path.isdir(PKG)),
                                reason="REAPER 7.86 (PM214_REAPER_ROOT), xvfb-run, xdotool or the legacy package missing")
DRIVER = os.path.join(HERE, "tools", "reaper214", "run_reaper_hosts.py")


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    d = tmp_path_factory.mktemp("reaper")
    pkg = d / "pkg"
    shutil.copytree(PKG, pkg, symlinks=True)
    cov = d / "cov"
    out = d / "hosts.json"
    env = dict(os.environ, PM214_NATCOV_DIR=str(cov), PM214_NATCOV_MODULE="test_reaper214",
               PYTHONPATH=os.path.join(HERE, "tools", "natcov214", "site"))
    r = subprocess.run(["xvfb-run", "-a", sys.executable, "-B", DRIVER, str(pkg), REAPER, str(out),
                        "offline196", "project194"], capture_output=True, text=True, timeout=1800, env=env,
                       cwd=str(pkg / "skills/precision-production/scripts"))
    print(r.stdout[-2000:], r.stderr[-2000:])
    return json.load(open(out)), cov


def test_package_pins_match_the_installed_reaper(run):
    doc, _ = run
    assert doc["version"] == "7.86/linux-x86_64"
    import hashlib
    assert hashlib.sha256(open(os.path.join(REAPER, "reaper"), "rb").read()).hexdigest() == doc["image_sha256"]


def test_offline196_and_project194_run_in_reaper(run):
    doc, _ = run
    assert doc["steps"]["offline196"]["ok"] and doc["steps"]["offline196"]["host_executed"] is True
    assert doc["steps"]["offline196"]["artifacts"] == 14
    p = doc["steps"]["project194"]
    assert p["ok"] and p["result"]["status"] == "SYNTHETIC_PROJECT_MEASURED" and p["result"]["host_executed"] is True


def test_reascript_function_entries_recorded_inside_reaper(run):
    _, cov = run
    rows = [l.split("\t") for l in open(cov / "lua" / "calls.tsv").read().splitlines() if l.startswith("R")]
    assert len({r[0] for r in rows}) >= 4                     # offline196: 2 project + 2 gain sessions, project194 more
    assert all(r[3].startswith("REAPER 7.86") for r in rows)

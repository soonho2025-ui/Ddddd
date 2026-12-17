"""Run one of the package's documented command lines in this process under a Python profile hook and record every
package function it entered.

usage: python3 -I -B cliprof.py OUT_JSON PKG SAFE_PATH SCRIPT [ARG ...]

SAFE_PATH is 1 when the documentation runs the script with -I (the script's folder is then not put on sys.path, as
Python's isolated mode does) and 0 otherwise. The script runs as __main__ with sys.argv = [SCRIPT, ARG ...], exactly as
"python3 SCRIPT ARG ..." would run it. OUT_JSON receives {"rc": exit status, "entered": [[file, first line, qualname],
...], "seconds": wall time}; functions are recorded by the code object that ran (file relative to PKG, co_firstlineno,
co_qualname), the same key the legacy workers use. Nothing in PKG is changed by this wrapper."""
import json
import os
import runpy
import sys
import threading
import time

out_json, pkg, safe, script = sys.argv[1], os.path.realpath(sys.argv[2]), sys.argv[3] == "1", sys.argv[4]
args = sys.argv[5:]
PREFIX = pkg + os.sep
ENTERED = set()


def _prof(frame, event, arg):
    if event == "call":
        fn = frame.f_code.co_filename
        if fn.startswith(PREFIX):
            co = frame.f_code
            ENTERED.add((fn[len(PREFIX):], co.co_firstlineno, co.co_qualname))


def _write(rc, t0):
    sys.setprofile(None)
    threading.setprofile(None)
    tmp = out_json + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({"rc": rc, "entered": sorted(ENTERED), "seconds": round(time.time() - t0, 3), "pid": os.getpid()}, fh)
    os.replace(tmp, out_json)


def main():
    t0 = time.time()
    script_path = os.path.realpath(script)
    sys.argv = [script] + args
    # the interpreter's own path for "python3 SCRIPT": the script's folder first (unless -I), then the standard library
    if sys.path and sys.path[0] in ("", os.path.dirname(os.path.abspath(__file__))):
        sys.path.pop(0)
    if not safe:
        sys.path.insert(0, os.path.dirname(script_path))
    # a fork (multiprocessing) child records into its own file
    os.register_at_fork(after_in_child=lambda: _child_reset())
    rc = 0
    threading.setprofile(_prof)
    sys.setprofile(_prof)
    try:
        runpy.run_path(script_path, run_name="__main__")
    except SystemExit as e:
        c = e.code
        rc = 0 if c is None else (c if isinstance(c, int) else 1)
        if not isinstance(c, int) and c is not None:
            sys.stderr.write(str(c) + "\n")
    except BaseException:
        import traceback
        traceback.print_exc()
        rc = 1
    finally:
        try:
            sys.stdout.flush()
        except Exception:      # noqa: BLE001
            pass
        _write(rc, t0)
    return rc


def _child_reset():
    global out_json
    out_json = out_json + ".fork%d" % os.getpid()
    ENTERED.clear()
    import atexit
    atexit.register(lambda: _write(0, time.time()))


if __name__ == "__main__":
    os._exit(main()) if os.environ.get("PM214_CLIPROF_HARD_EXIT") == "1" else sys.exit(main())

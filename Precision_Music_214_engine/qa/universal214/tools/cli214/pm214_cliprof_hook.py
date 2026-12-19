"""Profile hook for the package's documented command lines (loaded by a .pth file of the engine's private virtual
environment; inert unless PM214_CLIPROF_DIR and PM214_CLIPROF_PKG are set).

Every Python process started from that environment - the documented command itself and every Python subprocess it
starts with sys.executable or "python3" from PATH - records the package functions it entered (file relative to the
package, co_firstlineno, co_qualname: the key the legacy workers use) and writes them at exit to
PM214_CLIPROF_DIR/<pid>.json. A process that ends with os._exit writes them first; a process that is killed writes
nothing (its entries are simply not counted). Nothing in the package is changed.

Units: when the process runs unit tests (unittest's TestResult, patched as soon as unittest.result is imported - the
hook imports nothing of unittest itself) or fenced examples (tools/cli214/run_example.py calls begin/outcome/end), the
entries made between the start of a unit and its outcome are kept per unit. A unit that passed appends its entries at
once to PM214_CLIPROF_DIR/<pid>.passed.jsonl, so a command that is stopped at its time limit still leaves the entries
of the units that passed. A failed, erroring or skipped unit, an expected failure and an unexpected success are not
passed. Python processes started inside a unit carry it (environment PM214_CLIPROF_TEST = "<pid>|<unit>"; a forked
child takes it from its parent) and write it as parent_test, so their entries can be counted with that unit.

A program's own profiler does not switch the record off: sys.setprofile / threading.setprofile are chained, so the
program's profile function receives every event as before (sys.getprofile / threading.getprofile return it) while the
record goes on; it is called by this hook on the interpreter's behalf and is entered like any call. A callback that the
program registers with sys.monitoring is wrapped the same way (called unchanged, its value returned), so its entry is
recorded too: the interpreter runs such callbacks with profiling paused, so they are otherwise never seen.

Installed copies: with PM214_CLIPROF_ALIAS (folders of the run outside the package copy) the functions of Python files
under those folders are recorded too, as ("@" + absolute path, co_firstlineno, co_qualname); run_documented.py keeps
such an entry only for a file byte-identical to a file of the package (the copy an installer of the package wrote) and
counts it for that package file. A child process started with an environment of the program's own keeps the record's
PM214_CLIPROF_* / PM214_NATCOV_* variables (subprocess.Popen(env=...)), so an installed program started that way by
the same interpreter is recorded as well. (The
package's QA runners qa/run190-193.py and qa/regress191-192.py install their own profiler around every test and
remove it afterwards; without the chain the record stopped at the first test.)"""
import os
import sys

_D = os.environ.get("PM214_CLIPROF_DIR")
_P = os.environ.get("PM214_CLIPROF_PKG")
# folders outside the package whose Python files are recorded too, under their absolute path marked with "@" (the
# installed copies an installer of the package writes into the run's folder); run_documented.py keeps such an entry
# only when the file is byte-identical to a file of the package, and then counts it for that file
_A = tuple(os.path.realpath(p) + os.sep for p in (os.environ.get("PM214_CLIPROF_ALIAS") or "").split(os.pathsep) if p)
TEST_ENV = "PM214_CLIPROF_TEST"
# set by install(): unit API (begin(unit), outcome(unit, kind), end(unit)) for drivers such as run_example.py, and
# mark_passed(unit) for a driver that learns a unit's verdict only after it ended (run_routes.py: the request-example
# script reports its routes at the end)
begin = outcome = end = mark_passed = None
NOT_PASSED = ("failed", "error")


def install():
    global begin, outcome, end, mark_passed
    import atexit
    import json
    import threading
    import time
    prefix = os.path.realpath(_P) + os.sep
    entered = set()
    passed_entered = set()
    flushed = set()
    outcomes = {}
    st = {"t0": time.time(), "unit": None, "cur": None, "parent_test": os.environ.get(TEST_ENV) or None,
          "written": False, "ended": "exit"}

    # SHA-256 of each installed copy at the time its first function was entered: an installer may delete its copy
    # (a temporary folder) before run_documented.py reads the record
    alias_sha = {}

    def alias_seen(fn):
        if fn not in alias_sha:
            try:
                import hashlib
                with open(fn, "rb") as fh:
                    alias_sha[fn] = hashlib.sha256(fh.read()).hexdigest()
            except Exception:       # noqa: BLE001  (a member of an archive: the archive stays in the run's folder)
                alias_sha[fn] = None

    def prof(frame, event, arg):
        if event == "call":
            fn = frame.f_code.co_filename
            if fn.startswith(prefix):
                co = frame.f_code
                k = (fn[len(prefix):], co.co_firstlineno, co.co_qualname)
            elif _A and fn.startswith(_A):
                co = frame.f_code
                k = ("@" + fn, co.co_firstlineno, co.co_qualname)
                alias_seen(fn)
            else:
                return
            entered.add(k)
            cur = st["cur"]
            if cur is not None:
                cur.add(k)

    code_keys = {}

    def code_key(f):
        """The record key of a Python callable's code (None outside the package)."""
        co = getattr(f, "__code__", None) or getattr(getattr(f, "__func__", None), "__code__", None)
        if co is None:
            return None
        k = code_keys.get(co, 0)
        if k == 0:
            fn = co.co_filename
            k = ((fn[len(prefix):], co.co_firstlineno, co.co_qualname) if fn.startswith(prefix) else
                 ("@" + fn, co.co_firstlineno, co.co_qualname) if _A and fn.startswith(_A) else None)
            code_keys[co] = k
            if k is not None and k[0].startswith("@"):
                alias_seen(fn)
        return k

    def note(k):
        entered.add(k)
        cur = st["cur"]
        if cur is not None:
            cur.add(k)

    real_setprofile, real_tsetprofile = sys.setprofile, threading.setprofile
    tl = threading.local()       # the program's own profile function in this thread
    t_hook = [None]              # the program's threading.setprofile function (for threads started later)

    def chained(frame, event, arg):
        prof(frame, event, arg)
        f = getattr(tl, "their", None)
        if f is not None:
            k = code_key(f)
            if k is not None:
                note(k)
            return f(frame, event, arg)

    def setprofile(f):
        if f is prof:
            f = None
        tl.their = f
        real_setprofile(prof if f is None else chained)

    def getprofile():
        return getattr(tl, "their", None)

    def tsetprofile(f):
        t_hook[0] = None if f is prof else f
        real_tsetprofile(prof if t_hook[0] is None else t_hook[0])

    def tgetprofile():
        return t_hook[0]

    mon = getattr(sys, "monitoring", None)
    real_register = getattr(mon, "register_callback", None)

    def register_callback(tool_id, event, func):
        k = code_key(func) if func is not None else None
        if k is None:
            return real_register(tool_id, event, func)
        inner = func

        def callback(*a):
            note(k)
            return inner(*a)
        callback.__wrapped__ = inner
        return real_register(tool_id, event, callback)

    def _begin(unit):
        st["unit"], st["cur"] = unit, set()
        os.environ[TEST_ENV] = "%d|%s" % (os.getpid(), unit)

    def _outcome(unit, kind):
        if outcomes.get(unit) in NOT_PASSED:      # a failed sub-test or an earlier error keeps the unit failed
            return
        outcomes[unit] = kind
        if kind == "passed" and st["unit"] == unit and st["cur"] is not None:
            cur = st["cur"]
            passed_entered.update(cur)
            new = cur - flushed
            flushed.update(new)
            try:
                with open(os.path.join(_D, "%d.passed.jsonl" % os.getpid()), "a") as fh:
                    fh.write(json.dumps({"test": unit, "entered": sorted(new)}) + "\n")
            except Exception:       # noqa: BLE001
                pass

    ended = {}       # unit -> its entries, kept after the unit ended for mark_passed (bounded)

    def _end(unit):
        if st["unit"] == unit:
            if st["cur"] is not None and len(ended) < 5000:
                ended[unit] = st["cur"]
            st["unit"], st["cur"] = None, None
        if st["parent_test"]:
            os.environ[TEST_ENV] = st["parent_test"]
        else:
            os.environ.pop(TEST_ENV, None)

    def _mark_passed(unit):
        """A unit that already ended passed: its kept entries count like those of a unit whose outcome was passed."""
        cur = ended.get(unit)
        if cur is None or outcomes.get(unit) in NOT_PASSED:
            return False
        outcomes[unit] = "passed"
        passed_entered.update(cur)
        new = cur - flushed
        flushed.update(new)
        try:
            with open(os.path.join(_D, "%d.passed.jsonl" % os.getpid()), "a") as fh:
                fh.write(json.dumps({"test": unit, "entered": sorted(new)}) + "\n")
        except Exception:       # noqa: BLE001
            pass
        return True

    begin, outcome, end, mark_passed = _begin, _outcome, _end, _mark_passed

    def write():
        if st["written"]:
            return
        st["written"] = True
        try:
            real_setprofile(None)
            real_tsetprofile(None)
            p = os.path.join(_D, "%d.json" % os.getpid())
            with open(p + ".tmp", "w") as fh:
                json.dump({"pid": os.getpid(), "ppid": os.getppid(), "argv": list(sys.argv)[:12],
                           "entered": sorted(entered), "seconds": round(time.time() - st["t0"], 3),
                           "parent_test": st["parent_test"], "tests": outcomes,
                           "passed_entered": sorted(passed_entered), "ended": st["ended"],
                           "alias_sha256": {k: v for k, v in alias_sha.items() if v}}, fh)
            os.replace(p + ".tmp", p)
        except Exception:       # noqa: BLE001
            pass

    def child():
        unit = st["unit"]
        entered.clear()
        passed_entered.clear()
        ended.clear()
        flushed.clear()
        outcomes.clear()
        st.update(t0=time.time(), unit=None, cur=None, written=False, ended="exit")
        if unit is not None:
            st["parent_test"] = "%d|%s" % (os.getppid(), unit)
            os.environ[TEST_ENV] = st["parent_test"]

    real_exit = os._exit

    def _exit(code):
        st["ended"] = "_exit(%s)" % code
        write()
        real_exit(code)

    def tid(test):
        try:
            return test.id()
        except Exception:       # noqa: BLE001
            return repr(test)[:200]

    def patch_result(TR):
        if getattr(TR, "_pm214_patched", False):
            return
        o = {k: getattr(TR, k) for k in ("startTest", "stopTest", "addSuccess", "addFailure", "addError", "addSkip",
                                         "addSubTest", "addExpectedFailure", "addUnexpectedSuccess")}

        def startTest(self, test):
            _begin(tid(test))
            return o["startTest"](self, test)

        def stopTest(self, test):
            try:
                return o["stopTest"](self, test)
            finally:
                _end(tid(test))

        def addSuccess(self, test):
            _outcome(tid(test), "passed")
            return o["addSuccess"](self, test)

        def addFailure(self, test, err):
            _outcome(tid(test), "failed")
            return o["addFailure"](self, test, err)

        def addError(self, test, err):
            _outcome(tid(test), "error")
            return o["addError"](self, test, err)

        def addSkip(self, test, reason):
            _outcome(tid(test), "skipped")
            return o["addSkip"](self, test, reason)

        def addSubTest(self, test, subtest, err):
            if err is not None:
                _outcome(tid(test), "failed")
            return o["addSubTest"](self, test, subtest, err)

        def addExpectedFailure(self, test, err):
            _outcome(tid(test), "expected_failure")
            return o["addExpectedFailure"](self, test, err)

        def addUnexpectedSuccess(self, test):
            _outcome(tid(test), "unexpected_success")
            return o["addUnexpectedSuccess"](self, test)

        for f in (startTest, stopTest, addSuccess, addFailure, addError, addSkip, addSubTest, addExpectedFailure,
                  addUnexpectedSuccess):
            f.__qualname__ = "TestResult." + f.__name__
            setattr(TR, f.__name__, f)
        TR._pm214_patched = True

    class PatchUnittest:
        """Meta path finder that only reacts to unittest.result: loads it as usual, then patches its TestResult."""

        def find_spec(self, name, path=None, target=None):
            if name != "unittest.result":
                return None
            from importlib.machinery import PathFinder
            spec = PathFinder.find_spec(name, path)
            if spec is None or spec.loader is None or not hasattr(spec.loader, "exec_module"):
                return spec
            orig = spec.loader.exec_module

            def exec_module(module):
                orig(module)
                try:
                    patch_result(module.TestResult)
                except Exception:       # noqa: BLE001
                    pass
            spec.loader.exec_module = exec_module
            return spec

    if "unittest.result" in sys.modules:
        patch_result(sys.modules["unittest.result"].TestResult)
    else:
        sys.meta_path.insert(0, PatchUnittest())
    os._exit = _exit
    os.register_at_fork(after_in_child=child)
    atexit.register(write)
    sys.setprofile, sys.getprofile = setprofile, getprofile
    threading.setprofile = tsetprofile
    if hasattr(threading, "getprofile"):
        threading.getprofile = tgetprofile
    if real_register is not None:
        mon.register_callback = register_callback
    # a program that starts a child process with an environment of its own (an installer starting the program it
    # installed with a cleaned environment) still passes the record's PM214_CLIPROF_* / PM214_NATCOV_* variables on
    try:
        import subprocess as _sp
        _init = _sp.Popen.__init__

        def __init__(self, *a, **kw):
            env = kw.get("env")
            if env is not None and not any(isinstance(k, bytes) for k in env):
                missing = {k: v for k, v in os.environ.items()
                           if k.startswith(("PM214_CLIPROF", "PM214_NATCOV")) and k not in env}
                if missing:
                    kw["env"] = dict(env, **missing)
            return _init(self, *a, **kw)
        __init__.__wrapped__ = _init
        _sp.Popen.__init__ = __init__
    except Exception:       # noqa: BLE001
        pass
    real_tsetprofile(prof)
    real_setprofile(prof)


if _D and _P and os.path.isdir(_D):
    try:
        install()
    except Exception:       # noqa: BLE001
        pass
    # native/JS evidence of what the command builds or runs (natcov214: gcov flags on package sources, V8 preload)
    _N = os.environ.get("PM214_CLIPROF_NATCOV_LIB")
    if _N and os.environ.get("PM214_NATCOV_DIR"):
        sys.path.insert(0, _N)
        try:
            import natcov as _natcov
            _natcov.install()
        except Exception:       # noqa: BLE001
            pass
        finally:
            sys.path.remove(_N)

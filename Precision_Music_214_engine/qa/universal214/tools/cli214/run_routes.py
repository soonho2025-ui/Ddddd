"""Run one of the package's request-example scripts - the scripts its documents name as the examples of the review
routes ("Examples in `scripts/test_batch51_smoke.py`", "See `scripts/test_batch52_smoke.py` and ...", "실행 예시는
`scripts/test_batch49_smoke.py`") - in this interpreter, as `python SCRIPT OUT` runs it, with every route call the
script makes kept as a unit of the profile hook (pm214_cliprof_hook.py).

usage: run_routes.py SCRIPT OUT_JSON RESULT_JSON

SCRIPT runs as __main__ (runpy) with sys.argv = [SCRIPT, OUT_JSON] - the scripts that write a route report take the
report's path as their one argument (`P(sys.argv[1]).write_text(...)`), the others ignore it - and with the script's
folder first on sys.path, where `python SCRIPT` puts it. Each call of review_cli.run(spec, out, root) and of
desktop_session.run(request, root, out_dir) - the package's two request entry points - that the script makes (a call
made inside another one, such as desktop_session.run's own review_cli.run, belongs to the outer one) is one unit
"route:<k>:<feature>", feature being the request's feature_id, else its task or route.

The script's own verdicts decide which units passed:
  - the script ended normally (no exception, exit status 0 or none) and its report (OUT_JSON, when it wrote one)
    marks no route and no check other than PASS: every unit passed; exit status 0;
  - otherwise a unit passed when its call returned and the script marked its feature PASS - in its report, or by
    printing "<feature> PASS" -; no other unit did; exit status 1 when the script raised or exited with another
    status, 3 when it ended normally but its report marks a route or a check that is not PASS.
RESULT_JSON: {"script", "exit", "error", "report", "report_not_pass", "printed_pass", "printed_fail",
"units": [{"unit", "feature", "entry", "returned", "error", "verdict", "passed"}]}."""
import json
import os
import re
import runpy
import sys
import traceback

PRINTED = re.compile(r"^\s*([A-Za-z0-9_.:-]+)\s+(PASS|FAIL)\b", re.M)


class Tee:
    """sys.stdout as the script sees it: writes go through unchanged and are kept (bounded) for the PASS lines."""

    def __init__(self, inner, limit=8 << 20):
        self._inner, self._parts, self._size, self._limit = inner, [], 0, limit

    def write(self, s):
        if self._size < self._limit and isinstance(s, str):
            self._parts.append(s)
            self._size += len(s)
        return self._inner.write(s)

    def text(self):
        return "".join(self._parts)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def _load(p):
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, TypeError):
        return None


def feature_of(entry, args):
    """The feature a route call is for: the request's feature_id, else its task (review_cli) or route (desktop)."""
    if not args:
        return "?"
    d = _load(args[0])
    if not isinstance(d, dict):
        return os.path.splitext(os.path.basename(str(args[0])))[0]
    if entry == "desktop_session.run" and isinstance(d.get("spec"), dict) and len(args) > 1:
        s = _load(os.path.join(str(args[1]), str(d["spec"].get("path", ""))))
        if isinstance(s, dict) and s.get("feature_id"):
            return str(s["feature_id"])
    for k in ("feature_id", "task", "route"):
        if isinstance(d.get(k), str) and d[k]:
            return d[k]
    return os.path.splitext(os.path.basename(str(args[0])))[0]


def report_verdicts(rep):
    """(route verdicts {feature: PASS|other}, [names of routes or checks not PASS]) from the script's report: the
    "routes" / "checks" maps (a value is "PASS" or {"status": ...}) or, without them, a map feature -> {"status"}."""
    routes, bad = {}, []
    if not isinstance(rep, dict):
        return routes, bad

    def status(v):
        if isinstance(v, dict):
            v = v.get("status")
        return v if isinstance(v, str) else None
    if isinstance(rep.get("routes"), dict) or isinstance(rep.get("checks"), dict):
        for k, v in (rep.get("routes") or {}).items():
            routes[k] = status(v)
        for k, v in (rep.get("checks") or {}).items():
            if status(v) != "PASS":
                bad.append("check " + k)
    else:
        for k, v in rep.items():
            s = status(v)
            if s in ("PASS", "FAIL") or (isinstance(v, dict) and "status" in v):
                routes[k] = s
    bad += ["route " + k for k, s in routes.items() if s != "PASS"]
    return routes, bad


def main():
    script, out_json, res_json = (os.path.abspath(x) for x in sys.argv[1:4])
    H = sys.modules.get("pm214_cliprof_hook")
    hook = H if H is not None and getattr(H, "begin", None) else None
    sys.argv = [script, out_json]
    sys.path[0] = os.path.dirname(script)
    units, depth = [], [0]

    def wrap(mod, name, entry):
        orig = getattr(mod, name)

        def run(*a, **k):
            if depth[0]:
                return orig(*a, **k)
            rec = {"unit": None, "feature": feature_of(entry, a), "entry": entry, "returned": False, "error": None}
            rec["unit"] = "route:%d:%s" % (len(units) + 1, rec["feature"])
            units.append(rec)
            depth[0] += 1
            if hook:
                hook.begin(rec["unit"])
            try:
                r = orig(*a, **k)
                rec["returned"] = True
                return r
            except BaseException as e:
                rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:300])
                raise
            finally:
                depth[0] -= 1
                if hook:
                    hook.end(rec["unit"])
        run.__wrapped__ = orig
        setattr(mod, name, run)
    import review_cli
    wrap(review_cli, "run", "review_cli.run")
    try:
        import desktop_session
        wrap(desktop_session, "run", "desktop_session.run")
    except Exception:       # noqa: BLE001 - a package without the desktop entry point still runs its review routes
        pass
    tee = Tee(sys.stdout)
    sys.stdout = tee
    error, code = None, 0
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as e:
        c = e.code
        code = 0 if c is None else (c if isinstance(c, int) else 1)
        if code:
            error = "SystemExit(%r)" % (c,)
    except BaseException as e:      # noqa: BLE001
        error = "%s: %s" % (type(e).__name__, str(e)[:500])
        traceback.print_exc()
        code = 1
    finally:
        sys.stdout = tee._inner
    try:
        sys.stdout.flush()
    except Exception:       # noqa: BLE001
        pass
    rep = _load(out_json) if os.path.exists(out_json) else None
    routes, bad = report_verdicts(rep)
    text = tee.text()
    printed = {}
    for m in PRINTED.finditer(text):
        if printed.get(m.group(1)) != "FAIL":       # a FAIL line of a feature outweighs its PASS lines
            printed[m.group(1)] = m.group(2)
    ok = code == 0 and not bad
    for u in units:
        v = routes.get(u["feature"]) or printed.get(u["feature"])
        u["verdict"] = "PASS" if ok else v
        u["passed"] = bool(ok or (u["returned"] and v == "PASS"))
        if hook:
            if u["passed"]:
                hook.mark_passed(u["unit"])
            elif u["error"] or v not in (None, "PASS"):
                hook.outcome(u["unit"], "failed")
    status = 0 if ok else (3 if code == 0 else 1)
    res = {"script": script, "exit": status, "error": error, "report": rep is not None, "report_not_pass": bad,
           "printed_pass": sorted(k for k, v in printed.items() if v == "PASS"),
           "printed_fail": sorted(k for k, v in printed.items() if v == "FAIL"), "units": units}
    with open(res_json + ".tmp", "w") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    os.replace(res_json + ".tmp", res_json)
    return status


if __name__ == "__main__":
    sys.exit(main())

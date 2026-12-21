"""Run the fenced Python examples of one package document, in document order, the way a person runs them: pasted in
order into one Python session started in the example's folder (sys.path[0] is that folder, as with python -c).

usage: python -B run_example.py SPEC_JSON RESULT_JSON
SPEC_JSON: {"doc": "path/in/package.md", "fences": [{"line": first line of the fence, "code": "..."}]}
Each fence is one unit of the profile hook (pm214_cliprof_hook begin/outcome/end): it passes when its code ran to the
end without an exception (SystemExit(0) included). A fence that raises is recorded with its exception and the next
fence still runs in the same namespace (it may then fail on its own). RESULT_JSON gets, per fence, ok and the
exception; the exit status is 0 only when every fence passed. Nothing is changed in the package: the examples run
in the block's own copy."""
import builtins
import json
import os
import sys
import time
import traceback


def main():
    spec_p, res_p = sys.argv[1], sys.argv[2]
    spec = json.load(open(spec_p, encoding="utf-8"))
    sys.path[0] = ""            # like python -c: the current folder first, not this driver's folder
    try:
        import pm214_cliprof_hook as H
    except ImportError:
        H = None
    hook = H is not None and H.begin is not None
    ns = {"__name__": "__main__", "__builtins__": builtins, "__doc__": None}
    out = []
    for f in spec["fences"]:
        unit = "%s:%d" % (spec["doc"], f["line"])
        t0 = time.time()
        if hook:
            H.begin(unit)
        ok, err = True, None
        try:
            exec(compile(f["code"], "<%s>" % unit, "exec"), ns)
        except SystemExit as e:
            ok = e.code in (None, 0)
            err = None if ok else "SystemExit(%r)" % (e.code,)
        except BaseException as e:      # noqa: BLE001
            ok = False
            err = "".join(traceback.format_exception_only(type(e), e)).strip()[-600:]
            tb = traceback.format_exc()[-1500:]
            sys.stderr.write("fence %s failed:\n%s\n" % (unit, tb))
        if hook:
            H.outcome(unit, "passed" if ok else "failed")
            H.end(unit)
        out.append({"unit": unit, "line": f["line"], "ok": ok, "error": err, "seconds": round(time.time() - t0, 3)})
        with open(res_p + ".tmp", "w") as fh:
            json.dump({"doc": spec["doc"], "fences": out}, fh, indent=0)
        os.replace(res_p + ".tmp", res_p)
    sys.stdout.flush()
    return 0 if all(x["ok"] for x in out) else 1


if __name__ == "__main__":
    sys.exit(main())

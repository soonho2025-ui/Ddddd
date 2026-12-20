"""Drive one of the package's Tk desktop windows the way a reviewer would, under the same profile hook as
tools/cli214/cliprof.py, and record every package function it entered.

usage: python3 -I -B tkdrive.py OUT_JSON PKG SAFE_PATH PLAN_JSON SCRIPT [ARG ...]

PLAN_JSON: {"steps": [{"press": "<button text>", "answers": [<dialog answer>, ...]}, ...]}
Each step presses the window's button with that text (Tk's own Button.invoke, the same call a mouse click makes) and
answers the dialogs that button opens, in order, by typing into the dialog's own entry field and pressing its OK
button. An answer is a string (typed as is), {"from_window": "<regex>"} (the first match group of a regex over the
text the window shows at that moment, as a person copies a hash it printed), or null (the dialog's Cancel button).
After the last step the window is closed with WM_DELETE_WINDOW, as the close button does. Nothing in PKG is changed by
this wrapper; the only change to the program's run is that a reviewer, not a person, presses the buttons.

OUT_JSON receives {"rc", "entered": [[file, first line, qualname], ...], "seconds", "steps": [what each step did],
"window_text": [the window's text after each step]}."""
import json
import os
import re
import runpy
import sys
import threading
import time

out_json, pkg, safe, plan_json, script = sys.argv[1], os.path.realpath(sys.argv[2]), sys.argv[3] == "1", \
    sys.argv[4], sys.argv[5]
args = sys.argv[6:]
PLAN = json.load(open(plan_json))
PREFIX = pkg + os.sep
ENTERED = set()
LOG = []
TEXTS = []


def _prof(frame, event, arg):
    if event == "call":
        fn = frame.f_code.co_filename
        if fn.startswith(PREFIX):
            co = frame.f_code
            ENTERED.add((fn[len(PREFIX):], co.co_firstlineno, co.co_qualname))


def _walk(w):
    yield w
    for c in w.winfo_children():
        yield from _walk(c)


def _window_text(root):
    import tkinter as tk
    out = []
    for w in _walk(root):
        try:
            if isinstance(w, tk.Text):
                out.append(w.get("1.0", "end"))
            elif w.winfo_class() in ("Label", "TLabel", "Message"):
                out.append(str(w.cget("text")))
        except Exception:      # noqa: BLE001
            pass
    return "\n".join(out)


def _install():
    import tkinter as tk
    real = tk.Misc.mainloop
    state = {"started": False}

    def answer_dialogs(root, queue):
        """Answer an open dialog (Tk's file/directory dialog or a tkinter.simpledialog query) from the queue."""
        t = root.tk
        for path in ("__tk_choosedir", "__tk_filedialog"):
            full = "." + path
            try:
                # Tk keeps a finished file dialog withdrawn for reuse, so only a mapped one is open
                if not int(t.eval("winfo exists %s" % full)) or not int(t.eval("winfo ismapped %s" % full)):
                    continue
            except tk.TclError:
                continue
            ans = queue.pop(0) if queue else None
            if ans is None:
                LOG.append({"dialog": path, "answer": "cancel"})
                t.eval("%s.contents.f2.cancel invoke" % full)
                return True
            ans = _resolve(root, ans)
            LOG.append({"dialog": path, "answer": ans})
            t.eval("%s.contents.f2.ent delete 0 end" % full)
            t.eval("%s.contents.f2.ent insert 0 {%s}" % (full, ans))
            t.eval("%s.contents.f2.ok invoke" % full)
            # Tk's directory dialog goes into a typed folder on the first OK and selects it when OK is pressed again
            # with the same folder typed (choosedir.tcl OkCmd, case 4a), as a person does
            for _ in range(3):
                t.eval("update idletasks")
                if not int(t.eval("winfo exists %s" % full)) or not int(t.eval("winfo ismapped %s" % full)):
                    break
                t.eval("%s.contents.f2.ent delete 0 end" % full)
                t.eval("%s.contents.f2.ent insert 0 {%s}" % (full, ans))
                t.eval("%s.contents.f2.ok invoke" % full)
            return True
        for w in _walk(root):
            if w is root or not isinstance(w, tk.Toplevel) or not w.winfo_ismapped():
                continue
            entries = [e for e in _walk(w) if isinstance(e, (tk.Entry,))]
            if not entries:
                continue
            ans = queue.pop(0) if queue else None
            buttons = {str(b.cget("text")): b for b in _walk(w) if isinstance(b, tk.Button)}
            if ans is None:
                LOG.append({"dialog": "query", "answer": "cancel"})
                (buttons.get("Cancel") or w).invoke() if buttons.get("Cancel") else w.destroy()
                return True
            ans = _resolve(root, ans)
            LOG.append({"dialog": "query", "answer": ans})
            entries[0].delete(0, "end")
            entries[0].insert(0, ans)
            buttons["OK"].invoke()
            return True
        return False

    def _resolve(root, ans):
        if isinstance(ans, dict) and "from_window" in ans:
            m = re.search(ans["from_window"], _window_text(root))
            return m.group(1) if m else ""
        return str(ans)

    def drive(root):
        steps = list(PLAN["steps"])
        pending = []

        def poll():
            try:
                if pending and answer_dialogs(root, pending[0]):
                    pass
            except Exception as e:      # noqa: BLE001
                LOG.append({"dialog_error": repr(e)})
            root.after(300, poll)

        def step():
            if not steps:
                LOG.append({"close": True})
                TEXTS.append(_window_text(root))
                try:
                    root.protocol("WM_DELETE_WINDOW")
                    handler = root.tk.call("wm", "protocol", root._w, "WM_DELETE_WINDOW")
                    if handler:
                        root.tk.eval(handler)
                    else:
                        root.destroy()
                except tk.TclError:
                    pass
                return
            s = steps.pop(0)
            queue = list(s.get("answers") or [])
            pending[:] = [queue]
            btn = [b for b in _walk(root) if b.winfo_class() in ("Button", "TButton")
                   and str(b.cget("text")) == s["press"]]
            if not btn:
                LOG.append({"press": s["press"], "found": False})
            else:
                LOG.append({"press": s["press"], "found": True})
                btn[0].invoke()
            TEXTS.append(_window_text(root))
            root.after(int(s.get("wait_ms", 1500)), step)

        root.after(300, poll)
        root.after(1200, step)

    def mainloop(self, n=0):
        if not state["started"]:
            state["started"] = True
            drive(self._root())
        return real(self, n)

    tk.Misc.mainloop = mainloop


def _write(rc, t0):
    sys.setprofile(None)
    threading.setprofile(None)
    tmp = out_json + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({"rc": rc, "entered": sorted(ENTERED), "seconds": round(time.time() - t0, 3),
                   "steps": LOG, "window_text": [t[-2000:] for t in TEXTS]}, fh, ensure_ascii=False)
    os.replace(tmp, out_json)


def main():
    t0 = time.time()
    script_path = os.path.realpath(script)
    sys.argv = [script] + args
    if sys.path and sys.path[0] in ("", os.path.dirname(os.path.abspath(__file__))):
        sys.path.pop(0)
    if not safe:
        sys.path.insert(0, os.path.dirname(script_path))
    _install()
    rc = 0
    threading.setprofile(_prof)
    sys.setprofile(_prof)
    try:
        runpy.run_path(script_path, run_name="__main__")
    except SystemExit as e:
        c = e.code
        rc = 0 if c is None else (c if isinstance(c, int) else 1)
    except BaseException as e:      # noqa: BLE001
        LOG.append({"exception": repr(e)})
        rc = 1
    _write(rc, t0)
    sys.exit(rc)


if __name__ == "__main__":
    main()

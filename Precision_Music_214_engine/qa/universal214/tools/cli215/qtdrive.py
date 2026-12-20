"""Drive one of the package's Qt desktop windows the way a reviewer would and record every package function that ran,
in every thread (Qt worker threads included: Python's sys.monitoring sees code started by a QThread, which a
per-thread profile hook such as tools/cli214/cliprof.py does not).

usage: python3 -I -B qtdrive.py OUT_JSON PKG SAFE_PATH PLAN_JSON SCRIPT [ARG ...]

PLAN_JSON: {"steps": [...], "close": true}. A step is one of
  {"press": "<button text>", "answers": [...], "wait": "enabled", "wait_ms": N}
      press the window's QPushButton with that text (QAbstractButton.click, the call a mouse click makes) and answer
      the dialogs it opens in order: a file or folder dialog gets the path typed into its file name field and OK
      (the dialog's Open button), a text query gets the text and OK (the dialog's OK button), null is the dialog's Cancel.
      "wait": "enabled" waits (at most wait_ms) until that button can be pressed again, i.e. its work finished.
  {"choose": "<text in a combo box item>"}   pick that item in the window's combo box, as a person does.
  {"fill": {"placeholder": "<field placeholder>", "text": <answer>}}   type into that text field.
  {"sleep_ms": N}
An answer may be {"newest": "<glob>"} (the newest file matching it, e.g. the ZIP the previous step wrote into a
folder the program named), or {"sha256_of": "<path or glob>"}: the SHA-256 of that file, as a person computes it with sha256sum before
pasting it (a pin derived from the file itself, user decision 2). After the steps the window is closed with
QWidget.close(), the call the title bar's close button makes, when "close" is true. With no plan steps the program
runs unattended (its own self-test options), under the same recorder. Nothing in PKG is changed by this wrapper.

OUT_JSON receives {"rc", "entered": [[file, first line, qualname], ...], "seconds", "steps", "window_text"}."""
import glob
import hashlib
import json
import os
import runpy
import sys
import time

out_json, pkg, safe, plan_json, script = sys.argv[1], os.path.realpath(sys.argv[2]), sys.argv[3] == "1", \
    sys.argv[4], sys.argv[5]
args = sys.argv[6:]
PLAN = json.load(open(plan_json)) if plan_json != "-" else {"steps": []}
PREFIX = pkg + os.sep
ENTERED = set()
LOG = []
TEXTS = []
MON = sys.monitoring
TOOL = MON.PROFILER_ID


def _start(code, offset):
    fn = code.co_filename
    if fn.startswith(PREFIX):
        ENTERED.add((fn[len(PREFIX):], code.co_firstlineno, code.co_qualname))
    return MON.DISABLE      # one event per code object is enough


def _texts(W):
    out = []
    for w in W.QApplication.allWidgets():
        try:
            if isinstance(w, (W.QLabel,)) and w.isVisible():
                out.append(w.text())
            elif isinstance(w, (W.QPlainTextEdit, W.QTextEdit)) and w.isVisible():
                out.append(w.toPlainText())
        except RuntimeError:
            pass
    return "\n".join(out)


def _install():
    from PyQt5 import QtWidgets as W, QtCore as C
    real = W.QApplication.exec_
    state = {"started": False}

    def one(pattern):
        hits = sorted(glob.glob(pattern), key=os.path.getmtime)
        return hits[-1] if hits else pattern

    def resolve(ans):
        if isinstance(ans, dict) and "sha256_of" in ans:
            return hashlib.sha256(open(one(ans["sha256_of"]), "rb").read()).hexdigest()
        if isinstance(ans, dict) and "newest" in ans:
            return one(ans["newest"])
        return str(ans)

    def press(w, role):
        """Press the dialog's own Open/OK (or Cancel) button, the way a person ends the dialog."""
        box = w.findChild(W.QDialogButtonBox)
        for b in box.buttons() if box is not None else []:
            if box.buttonRole(b) == role and b.isEnabled():
                b.click()
                return
        raise RuntimeError("dialog has no enabled button for role %r" % role)

    def answer(queue):
        w = W.QApplication.activeModalWidget()
        if w is None or not isinstance(w, (W.QFileDialog, W.QInputDialog)):
            return
        ans = queue.pop(0) if queue else None
        kind = type(w).__name__
        if ans is None:
            LOG.append({"dialog": kind, "answer": "cancel"})
            press(w, W.QDialogButtonBox.RejectRole)
            return
        ans = resolve(ans)
        LOG.append({"dialog": kind, "answer": ans})
        if isinstance(w, W.QFileDialog):
            edit = w.findChild(W.QLineEdit, "fileNameEdit")
            if os.path.isdir(ans) and w.fileMode() != W.QFileDialog.Directory:
                w.setDirectory(ans)
            elif edit is not None:
                w.setDirectory(os.path.dirname(ans) or "/")
                edit.setText(os.path.basename(ans) if w.fileMode() != W.QFileDialog.Directory else ans)
            press(w, W.QDialogButtonBox.AcceptRole)
        else:
            w.setTextValue(ans)
            press(w, W.QDialogButtonBox.AcceptRole)

    def buttons(text):
        return [b for b in W.QApplication.allWidgets()
                if isinstance(b, W.QAbstractButton) and b.text() == text and b.isVisible()]

    def drive():
        steps = list(PLAN["steps"])
        cur = {"queue": [], "wait": None}

        def poll():
            try:
                answer(cur["queue"])
            except Exception as e:      # noqa: BLE001
                LOG.append({"dialog_error": repr(e)})

        timer = C.QTimer()
        timer.timeout.connect(poll)
        timer.start(200)
        state["timer"] = timer

        def step():
            if cur["wait"]:
                btn, until = cur["wait"]
                if not btn.isEnabled() and time.time() < until:
                    C.QTimer.singleShot(300, step)
                    return
                LOG.append({"waited_enabled": btn.isEnabled()})
                cur["wait"] = None
            TEXTS.append(_texts(W))
            if not steps:
                if PLAN.get("close", True):
                    wins = [w for w in W.QApplication.topLevelWidgets() if w.isVisible()
                            and not isinstance(w, (W.QDialog, W.QMenu))]
                    LOG.append({"close": [type(w).__name__ for w in wins]})
                    for w in wins:
                        w.close()
                    C.QTimer.singleShot(int(PLAN.get("close_wait_ms", 3000)), step_quit)
                return
            s = steps.pop(0)
            delay = 800
            if "sleep_ms" in s:
                delay = int(s["sleep_ms"])
            elif "fill" in s:
                # type into the text field that shows this placeholder, as a person pastes a value
                f = s["fill"]
                edits = [e for e in W.QApplication.allWidgets() if isinstance(e, W.QLineEdit) and e.isVisible()
                         and e.placeholderText() == f["placeholder"]]
                if edits:
                    edits[0].setText(resolve(f["text"]))
                LOG.append({"fill": f["placeholder"], "found": bool(edits)})
            elif "choose" in s:
                hit = False
                for box in [b for b in W.QApplication.allWidgets() if isinstance(b, W.QComboBox)]:
                    for i in range(box.count()):
                        if s["choose"] in box.itemText(i):
                            box.setCurrentIndex(i)
                            hit = True
                            break
                LOG.append({"choose": s["choose"], "found": hit})
            else:
                cur["queue"] = list(s.get("answers") or [])
                found = buttons(s["press"])
                LOG.append({"press": s["press"], "found": bool(found), "enabled": bool(found) and found[0].isEnabled()})
                if found:
                    if s.get("wait") == "enabled":
                        cur["wait"] = (found[0], time.time() + s.get("wait_ms", 120000) / 1000.0)
                    found[0].click()
                delay = int(s.get("after_ms", 800))
            C.QTimer.singleShot(delay, step)

        def step_quit():
            app = W.QApplication.instance()
            if app is not None and any(w.isVisible() for w in W.QApplication.topLevelWidgets()):
                LOG.append({"still_open_after_close": True})
            if app is not None:
                app.quit()

        C.QTimer.singleShot(1500, step)

    def exec_(*a, **k):
        if not state["started"] and PLAN["steps"]:
            state["started"] = True
            drive()
        return real()      # QApplication.exec_ is static: the instance it was called on is not passed on

    W.QApplication.exec_ = exec_
    W.QApplication.exec = exec_


def _write(rc, t0):
    MON.set_events(TOOL, 0)
    tmp = out_json + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({"rc": rc, "entered": sorted(ENTERED), "seconds": round(time.time() - t0, 3),
                   "steps": LOG, "window_text": [t[-2500:] for t in TEXTS]}, fh, ensure_ascii=False)
    os.replace(tmp, out_json)


def main():
    t0 = time.time()
    script_path = os.path.realpath(script)
    sys.argv = [script] + args
    if sys.path and sys.path[0] in ("", os.path.dirname(os.path.abspath(__file__))):
        sys.path.pop(0)
    if not safe:
        sys.path.insert(0, os.path.dirname(script_path))
    if PLAN["steps"]:
        _install()
    MON.use_tool_id(TOOL, "pm215-qtdrive")
    MON.register_callback(TOOL, MON.events.PY_START, _start)
    MON.set_events(TOOL, MON.events.PY_START)
    rc = 0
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

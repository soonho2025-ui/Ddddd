"""Press everything in the real window at random and report what breaks.

    python tools/monkey.py song.wav --seconds 60 --seed 1

Buttons, sliders, lists, keys, dialogs, view changes and new files come in any
order, also while a song is being processed. Files are written to a temporary
folder. Any Python exception or unexpected session error makes the exit code 1.
"""

from __future__ import annotations

import argparse
import collections
import faulthandler
import hashlib
import os
import random
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QSettings, QStandardPaths, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QDesktopServices  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QAbstractSlider, QApplication, QComboBox, QFileDialog, QWidget  # noqa: E402

from sonic_ultra.ai import runtime  # noqa: E402
from sonic_ultra.ui import dialogs, theme  # noqa: E402
from sonic_ultra.ui.window import Window  # noqa: E402

EXPECTED = {"error.cancelled"}
KEYS = (Qt.Key.Key_Space, Qt.Key.Key_A, Qt.Key.Key_D, Qt.Key.Key_Left, Qt.Key.Key_Right)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("song", type=Path)
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--seed", type=int, default=1)
    o = ap.parse_args()
    faulthandler.enable()
    pick, song = random.Random(o.seed), o.song.resolve()
    digest = hashlib.sha256(song.read_bytes()).hexdigest()
    found: collections.Counter = collections.Counter()
    actions: collections.Counter = collections.Counter()
    sys.excepthook = lambda t, v, tb: found.update(["".join(traceback.format_exception(t, v, tb)[-4:])])

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        out = Path(folder)
        broken = out / "broken.mp3"
        broken.write_text("not music")
        n = iter(range(10**6))
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(song), ""))
        QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([str(song), str(broken)], ""))
        QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(out / "batch"))
        QFileDialog.getSaveFileName = staticmethod(lambda _w, _t, start, *_: (str(out / f"{next(n)} {Path(start).name}"), ""))
        QDesktopServices.openUrl = staticmethod(lambda _u: True)
        dialogs.reveal = lambda _p: None
        runtime.download = lambda *a, **k: None

        QStandardPaths.setTestModeEnabled(True)
        app = QApplication(sys.argv[:1])
        app.setOrganizationName("SONIC TEST")
        app.setApplicationName(f"monkey{os.getpid()}")
        QSettings().setValue("batch/folder", str(out / "batch"))
        theme.load_fonts()
        app.setStyleSheet(theme.STYLE)
        w = Window()
        w.resize(1440, 900)
        w.show()
        w.session.failed.connect(lambda key, detail: key in EXPECTED or found.update([f"{key}: {detail[:300]}"]))
        w.open_paths([song])
        end = time.monotonic() + o.seconds

        def press(root: QWidget) -> None:
            kinds = (QAbstractButton, QAbstractSlider, QComboBox)
            seen = [x for x in root.findChildren(QWidget) if isinstance(x, kinds) and x.isVisible() and x.isEnabled()]
            if not seen:
                return
            x = pick.choice(seen)
            text = x.text() if isinstance(x, QAbstractButton) else ""
            actions[x.accessibleName() or text or type(x).__name__] += 1
            if isinstance(x, QAbstractSlider):
                x.setValue(pick.randint(x.minimum(), x.maximum()))
            elif isinstance(x, QComboBox):
                x.setCurrentIndex(pick.randrange(max(1, x.count())))
            else:
                QTest.mouseClick(x, Qt.MouseButton.LeftButton)

        def act() -> None:
            top = app.activeModalWidget() or app.activePopupWidget()
            r = pick.random()
            if time.monotonic() > end:
                if top is not None:
                    top.close()
            elif top is not None:
                main_button = getattr(top, "save", None) or getattr(top, "start", None)
                if r < 0.2 and isinstance(main_button, QAbstractButton) and main_button.isEnabled():
                    main_button.click()
                elif r > (0.98 if getattr(top, "worker", None) else 0.85):  # give a running batch some time
                    top.close()
                else:
                    press(top)
            elif r < 0.74:
                press(w)
            elif r < 0.80:
                w._set_expert(pick.choice(("expert", "simple")))
            elif r < 0.84:
                w.open_paths([song])
            elif r < 0.92:
                QTest.keyClick(w, pick.choice(KEYS))
            elif w.wave.isVisible():
                QTest.mouseClick(w.wave, Qt.MouseButton.LeftButton, pos=QPoint(pick.randint(2, w.wave.width() - 2), 60))

        # A dialog blocks the event that opened it, so every action gets an event of its own.
        timer = QTimer(interval=60)
        timer.timeout.connect(lambda: QTimer.singleShot(0, act))
        timer.start()
        QTimer.singleShot(int(o.seconds * 1000) + 1500, app.quit)
        app.exec()
        timer.stop()
        w.close()
        files = sorted(p.name for p in out.rglob("*") if p.is_file() and p != broken)
        QSettings().clear()
    if hashlib.sha256(song.read_bytes()).hexdigest() != digest:
        found["the original file was changed"] += 1
    print(f"seed {o.seed}: {sum(actions.values())} actions on {len(actions)} controls, {len(files)} files written")
    for text, count in found.most_common():
        print(f"{count} x {text}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

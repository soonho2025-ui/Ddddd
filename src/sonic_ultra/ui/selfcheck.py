"""``--self-check FOLDER``: the application tests itself on the computer it runs on.

The real window opens a generated, deliberately damaged song, repairs it, plays
all three versions and exports the result. The folder then holds pictures of the
window and ``self-check.json``. Used by the automated builds, and useful when
something does not work on somebody's computer: nothing leaves the machine.
"""

from __future__ import annotations

import json
import platform
import sys
import time
import traceback
from pathlib import Path

import numpy as np
import soundfile as sf
from PySide6.QtCore import QElapsedTimer, QSettings, qVersion
from PySide6.QtWidgets import QApplication

from .. import __version__
from ..playback.player import MODES, output_devices
from .dialogs import ExportDialog

RATE = 44100


def damaged_song(seconds: float = 14.0) -> np.ndarray:
    """Chords, bass and drums, clipped, with hum: work for the repair modules."""
    g = np.random.default_rng(7)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    beat = t % 0.5
    x = np.zeros((n, 2))
    for i, f in enumerate((220.0, 277.2, 329.6, 440.0, 659.3)):
        env = 0.6 + 0.4 * np.sin(2 * np.pi * (0.13 + 0.03 * i) * t + i)
        for h in range(1, 7):
            pan = 0.5 + 0.3 * np.sin(i + h)
            x += (0.05 / h * env * np.sin(2 * np.pi * f * h * t + i * h))[:, None] * [pan, 1 - pan]
    x += (0.20 * np.exp(-beat * 9) * np.sin(2 * np.pi * 55 * t))[:, None]
    x += (0.10 * np.exp(-((t + 0.25) % 0.5) * 60))[:, None] * g.standard_normal((n, 2))
    x /= np.percentile(np.abs(x), 99.0)  # one percent of the samples will not fit
    x *= (1 - np.exp(-(((t - 6.4) / 0.35) ** 8)))[:, None]  # a quiet moment, where only the hum is left
    x += (0.008 * np.sin(2 * np.pi * 50 * t) + 0.004 * np.sin(2 * np.pi * 150 * t))[:, None]
    x += 1e-4 * g.standard_normal((n, 2))
    return (np.clip(x, -1.0, 1.0) * 0.55).astype(np.float32)


def run(window, folder: Path) -> int:
    app = QApplication.instance()
    folder.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "version": __version__,
        "system": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "packaged": bool(getattr(sys, "frozen", False)),
        "qt": qVersion(),
        "qt_platform": app.platformName(),
        "outputs": [name for _, name in output_devices()],
        "steps": {},
    }

    def until(cond, seconds: float, what: str) -> None:
        clock = QElapsedTimer()
        clock.start()
        while not cond():
            if clock.elapsed() > seconds * 1000:
                raise TimeoutError(what)
            app.processEvents()
            time.sleep(0.005)
        report["steps"][what] = round(clock.elapsed() / 1000, 2)

    def pause(seconds: float) -> None:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.005)

    def picture(name: str) -> None:
        app.processEvents()
        if not window.grab().save(str(folder / f"{name}.png")):
            raise OSError(f"cannot write {name}.png")

    problems: list[str] = []
    s, player = window.session, window.player
    s.failed.connect(lambda key, detail: problems.append(f"{key}: {detail}"))
    song = folder / "자체 점검 song.wav"  # a name that is not plain ASCII on purpose
    out = folder / "result.flac"
    try:
        x = damaged_song()
        sf.write(song, x, RATE, "PCM_16")
        before = song.read_bytes()
        out.unlink(missing_ok=True)
        s.open(song)
        until(lambda: (s.analysis is not None and not s.working) or problems, 180, "open and analyse")
        picture("1-original")
        if not problems:
            s.enhance()
            until(lambda: (s.result is not None and not s.working) or problems, 240, "enhance")
        if not problems:
            r = s.result
            report["modules"] = [] if r.no_action else r.plan.audible()
            report["checks_failed"] = [] if r.no_action else [c.key for c in r.verification.failed()]
            window.toggle_play()
            pause(1.0)
            a = player.position
            pause(1.0)
            report["playback"] = {"silent": player.silent, "latency_ms": round(player.latency * 1000), "speed": round((player.position - a) / RATE, 2), "underruns": player.underruns}
            for mode in MODES:
                window.set_mode(mode)
                pause(0.4)
                picture(f"2-{mode}")
            window.toggle_play()
            done: list = []
            s.exported.connect(done.append)
            QSettings().remove("export/folder")  # as on the very first use
            dialog = ExportDialog(s, window)  # through the real buttons, only the system's file dialog is answered here
            dialog.form.fmt.set_value("flac")
            dialog.ask = lambda start, kinds: str(out)
            dialog.save.click()
            until(lambda: done or problems, 120, "export")
            y, sr = sf.read(out)
            report["export"] = {"frames_match": len(y) == len(x) and sr == RATE, "finite": bool(np.isfinite(y).all())}
        report["original_untouched"] = song.read_bytes() == before
    except Exception:
        problems.append(traceback.format_exc())
    report["problems"] = problems
    export = report.get("export", {})
    report["ok"] = bool(
        not problems and report["original_untouched"] and export.get("frames_match") and export.get("finite")
        and "declip" in report["modules"] and not report["checks_failed"] and 0.7 < report["playback"]["speed"] < 1.3
    )  # fmt: skip
    (folder / "self-check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["ok"] else 1

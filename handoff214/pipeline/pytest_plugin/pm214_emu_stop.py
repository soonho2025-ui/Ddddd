"""pytest plugin for the final 214 run (kept outside the engine, loaded with -p): once the emulator tests have
finished, shut the Android emulator down so its software CPU emulation (TCG) does not slow the rest of the suite.
It changes no test and no engine file; it only stops the emulator this run started."""
import os
import subprocess
import time

_EMU = "test_android214_emulator.py"
_state = {"seen": False, "done": False}


def pytest_runtest_logstart(nodeid, location):
    if _EMU in nodeid:
        _state["seen"] = True
    elif _state["seen"] and not _state["done"]:
        _state["done"] = True
        adb, note = os.environ.get("PM214_STOP_ADB"), os.environ.get("PM214_STOP_NOTE")
        if adb:
            r = subprocess.run([adb, "emu", "kill"], capture_output=True, text=True, timeout=60)
            if note:
                with open(note, "a") as fh:
                    fh.write("%s emulator stopped (adb emu kill rc=%d) after the emulator tests, before %s\n"
                             % (time.strftime("%H:%M:%S", time.gmtime()), r.returncode, nodeid))

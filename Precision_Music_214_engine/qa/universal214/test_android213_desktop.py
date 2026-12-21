"""JNI bridge (android213) built and run on the desktop JVM against Python reference values.
This verifies the C/JNI/Java code path only. It is not an Android test: Android stays BLOCKED/UNAVAILABLE.
Skipped (never passed) when cc, javac or java is missing."""
import os
import shutil
import struct
import subprocess
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))
from universal214 import k_loud as kl, synth213 as S  # noqa: E402

TOOLS = all(shutil.which(t) for t in ("cc", "javac", "java"))


def _case(path, x, sr):
    x = np.atleast_2d(np.asarray(x, float).T).T if x.ndim == 1 else x
    lufs = kl.integrated_lufs(x, sr)[0]
    (b1, a1), (b2, a2) = kl.kweight_coeffs(sr)
    k = list(b1) + list(a1) + list(b2) + list(a2)
    vals = [float(sr), float(x.shape[1]), float(lufs), float(np.max(np.abs(x)))] + [float(v) for v in k] + [float(x.size)]
    with open(path, "xb") as f:
        f.write(struct.pack("<%dd" % len(vals), *vals))
        f.write(np.ascontiguousarray(x, "<f8").tobytes())


@pytest.mark.skipif(not TOOLS, reason="cc/javac/java not installed: JNI desktop check cannot run")
def test_jni_bridge_matches_python_on_desktop(tmp_path):
    cases = []
    x, _ = S.music(44100, 120.0, 2, True)
    cases.append((np.stack([x, np.roll(x, 7) * 0.7], 1), 44100))
    cases.append((S.speech()[0], 16000))
    cases.append((S.surround51()[0][: 48000 * 4], 48000))
    cases.append((np.stack([x] * 1, 1) * 1e-4, 44100))          # below the -70 LUFS absolute gate: -inf
    cases.append((np.r_[x, np.zeros(44100 * 3), x * 0.05][:, None], 44100))   # relative gate drops the quiet part
    files = []
    for i, (sig, sr) in enumerate(cases):
        p = str(tmp_path / ("case%d.bin" % i)); _case(p, sig, sr); files.append(p)
    r = subprocess.run(["sh", os.path.join(ROOT, "android213", "build_desktop.sh"), str(tmp_path / "build")] + files,
                       capture_output=True, text=True, timeout=600)
    print(r.stdout, r.stderr)
    assert r.returncode == 0 and "ALL PASS" in r.stdout
    assert r.stdout.count("PASS") == len(files) + 1

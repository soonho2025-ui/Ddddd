"""Android NDK build of the JNI bridge (android213) and execution of the NDK-compiled code on ARM64/ARMv7 (214).

1. CMakeLists.txt is built with the official Android NDK toolchain (android.toolchain.cmake) for arm64-v8a,
   armeabi-v7a, x86_64 and x86; each libpm213jni.so is checked: ELF machine, Android dynamic linker dependencies
   (bionic libc/libm/libdl) and the four exported Java_..._PmKernel_* entry points.
2. The same JNI and kernel sources are linked statically against bionic with a minimal C stand-in for JNIEnv
   (ndk_test/jni_harness.c) and run under qemu-aarch64 / qemu-arm user emulation on 5 cases with Python reference
   values (same checks as the desktop JVM test).

Not shown here: a run on an Android device or emulator, under ART (no device, no system image, no KVM).
Skipped when the NDK (PM214_ANDROID_NDK or /home/user/work/ndk/android-ndk-r30), cmake or qemu is missing."""
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from universal214 import synth213 as S  # noqa: E402
from test_android213_desktop import _case  # noqa: E402

NDK = os.environ.get("PM214_ANDROID_NDK", "/home/user/work/ndk/android-ndk-r30")
BIN = os.path.join(NDK, "toolchains", "llvm", "prebuilt", "linux-x86_64", "bin")
HAVE = os.path.isdir(BIN) and shutil.which("cmake") and shutil.which("ninja")
ABIS = {"arm64-v8a": ("AArch64", "aarch64-linux-android24-clang", "qemu-aarch64"),
        "armeabi-v7a": ("ARM", "armv7a-linux-androideabi24-clang", "qemu-arm"),
        "x86_64": ("Advanced Micro Devices X86-64", "x86_64-linux-android24-clang", None),
        "x86": ("Intel 80386", "i686-linux-android24-clang", None)}
ENTRY = ["Java_com_precisionmusic_pm213_PmKernel_" + n for n in ("version", "kweightCoeffs", "peak", "integratedLufs")]


def _readelf(args, path):
    return subprocess.run([os.path.join(BIN, "llvm-readelf")] + args + [path], capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def cases(tmp_path_factory):
    d = tmp_path_factory.mktemp("cases")
    x, _ = S.music(44100, 120.0, 2, True)
    sigs = [(np.stack([x, np.roll(x, 7) * 0.7], 1), 44100), (S.speech()[0], 16000), (S.surround51()[0][: 48000 * 4], 48000),
            (np.stack([x], 1) * 1e-4, 44100), (np.r_[x, np.zeros(44100 * 3), x * 0.05][:, None], 44100)]
    out = []
    for i, (sig, sr) in enumerate(sigs):
        p = str(d / ("case%d.bin" % i))
        _case(p, sig, sr)
        out.append(p)
    return out


@pytest.mark.skipif(not HAVE, reason="Android NDK, cmake or ninja not available")
@pytest.mark.parametrize("abi", list(ABIS))
def test_ndk_cmake_build_produces_android_jni_library(abi, tmp_path):
    b = tmp_path / abi
    tc = os.path.join(NDK, "build", "cmake", "android.toolchain.cmake")
    subprocess.run(["cmake", "-G", "Ninja", "-S", os.path.join(ROOT, "android213"), "-B", str(b),
                    "-DCMAKE_TOOLCHAIN_FILE=" + tc, "-DANDROID_ABI=" + abi, "-DANDROID_PLATFORM=android-24",
                    "-DCMAKE_BUILD_TYPE=Release"], check=True, capture_output=True, text=True)
    subprocess.run(["cmake", "--build", str(b)], check=True, capture_output=True, text=True)
    so = str(b / "libpm213jni.so")
    h = _readelf(["-h"], so)
    assert ABIS[abi][0] in h and "DYN" in h
    dyn = _readelf(["-d"], so)
    assert "libc.so" in dyn and "libm.so" in dyn
    syms = _readelf(["--dyn-syms"], so)
    for e in ENTRY:
        assert e in syms, e


@pytest.mark.skipif(not HAVE, reason="Android NDK not available")
@pytest.mark.parametrize("abi", ["arm64-v8a", "armeabi-v7a", "x86_64"])
def test_ndk_compiled_bridge_runs_on_bionic_and_matches_python(abi, cases, tmp_path):
    machine, cc, qemu = ABIS[abi]
    if qemu and not shutil.which(qemu):
        pytest.skip(qemu + " not installed")
    exe = str(tmp_path / ("jni_harness_" + abi))
    a = os.path.join(ROOT, "android213")
    subprocess.run([os.path.join(BIN, cc), "-static", "-std=c99", "-O2", "-ffp-contract=off", "-Wall", "-Wextra",
                    "-I" + os.path.join(ROOT, "native213"), os.path.join(a, "ndk_test", "jni_harness.c"),
                    os.path.join(a, "jni", "pm213_jni.c"), os.path.join(ROOT, "native213", "pm_kernel.c"), "-lm", "-o", exe],
                   check=True, capture_output=True, text=True)
    assert machine in _readelf(["-h"], exe)
    r = subprocess.run(([qemu] if qemu else []) + [exe] + cases, capture_output=True, text=True, timeout=600)
    print(r.stdout, r.stderr)
    assert r.returncode == 0 and "ALL PASS" in r.stdout
    assert r.stdout.count("PASS") == len(cases) + 2

"""The JNI bridge (android213) on Android itself (214): ART in an Android 11 emulator.

1. dalvikvm64 / dalvikvm32 (ART) load the NDK-built x86_64 / x86 libpm213jni.so through -Dpm213.lib and run
   PmKernelDesktopTest (dex from d8) on the 5 reference cases.
2. A real APK (android213/apk: aapt2, d8, zipalign, apksigner; lib/<abi>/ for 4 ABIs) is installed with adb and
   run with "am instrument": PmKernel loads the library with System.loadLibrary from the installed APK.

What this is: the official Android emulator (system image sdk_phone_x86_64, API 30) running in software emulation
(TCG, no KVM) on this host. What it is not: a physical phone, an ARM CPU under ART (arm64-v8a ran only as a
static bionic executable under qemu-user, see test_android214_ndk.py), or a Play-store build.
Skipped (never passed) when no emulator/device answers adb or the SDK/NDK pieces are missing."""
import os
import shutil
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
from test_android214_ndk import NDK, cases  # noqa: E402,F401  (fixture)

SDK = os.environ.get("ANDROID_SDK", "/home/user/work/android_sdk")
ADB = os.path.join(SDK, "platform-tools", "adb")
BT = os.path.join(SDK, "build-tools", "37.0.0")
JAR = os.path.join(SDK, "platforms", "android-11", "android.jar")
ABIS = ("arm64-v8a", "armeabi-v7a", "x86_64", "x86")


def _adb(*a, timeout=600):
    return subprocess.run([ADB] + list(a), capture_output=True, text=True, timeout=timeout)


def _device():
    if not os.path.exists(ADB):
        return None
    try:
        r = _adb("shell", "getprop", "sys.boot_completed", timeout=20)
    except subprocess.TimeoutExpired:
        return None
    return r.returncode == 0 and r.stdout.strip() == "1"


HAVE = all(os.path.exists(p) for p in (BT, JAR, NDK)) and shutil.which("javac") and shutil.which("cmake") and _device()
pytestmark = pytest.mark.skipif(not HAVE, reason="no booted Android emulator/device on adb, or SDK/NDK missing")


@pytest.fixture(scope="module")
def libs(tmp_path_factory):
    d = tmp_path_factory.mktemp("ndk")
    tc = os.path.join(NDK, "build", "cmake", "android.toolchain.cmake")
    for abi in ABIS:
        b = d / abi
        subprocess.run(["cmake", "-G", "Ninja", "-S", os.path.join(ROOT, "android213"), "-B", str(b),
                        "-DCMAKE_TOOLCHAIN_FILE=" + tc, "-DANDROID_ABI=" + abi, "-DANDROID_PLATFORM=android-24",
                        "-DCMAKE_BUILD_TYPE=Release"], check=True, capture_output=True, text=True)
        subprocess.run(["cmake", "--build", str(b)], check=True, capture_output=True, text=True)
    return d


def _abis():
    return _adb("shell", "getprop", "ro.product.cpu.abilist", timeout=20).stdout.strip().split(",")


# Under software emulation (TCG) sys.boot_completed can be 1 while system_server is still publishing services (or
# restarting): "adb install" then fails inside the package service with a NullPointerException on
# StorageManager.getVolumes() (seen once, ~2 minutes after boot). Installing waits until the storage ("mount") and
# package services answer, three checks in a row; an install that still fails on one of these not-ready signatures
# waits again and is retried (same APK, same assertions; at most 3 attempts).
_NOT_READY = ("StorageManager", "null object reference", "Can't find service", "Failure calling service", "device offline",
              "Broken pipe", "cmd: Failure")


def _services_ready(timeout=900):
    t0, ok = time.monotonic(), 0
    while time.monotonic() - t0 < timeout:
        try:
            mount = _adb("shell", "service", "check", "mount", timeout=60).stdout
            pkg = _adb("shell", "service", "check", "package", timeout=60).stdout
            pm = _adb("shell", "pm", "path", "android", timeout=120).stdout
        except subprocess.TimeoutExpired:
            mount = pkg = pm = ""
        if "mount: found" in mount and "package: found" in pkg and pm.strip().startswith("package:"):
            ok += 1
            if ok >= 3:
                return True
        else:
            ok = 0
        time.sleep(5)
    return False


def _install(apk, attempts=3):
    r = None
    for k in range(attempts):
        assert _services_ready(), "the device's storage/package services did not come up"
        r = _adb("install", apk, timeout=1800)
        print("adb install attempt %d: rc=%d %s" % (k + 1, r.returncode, (r.stdout + r.stderr).strip()[-300:]))
        if r.returncode == 0 or not any(sig in r.stdout + r.stderr for sig in _NOT_READY):
            break
        time.sleep(10)
    return r


@pytest.mark.parametrize("abi,vm", [("x86_64", "dalvikvm64"), ("x86", "dalvikvm32")])
def test_art_runs_ndk_library_and_matches_python(abi, vm, libs, cases, tmp_path):
    if abi not in _abis():
        pytest.skip(abi + " not supported by this device")
    out = tmp_path / "classes"
    out.mkdir()
    subprocess.run(["javac", "--release", "8", "-nowarn", "-d", str(out),
                    os.path.join(ROOT, "android213", "java", "com", "precisionmusic", "pm213", "PmKernel.java"),
                    os.path.join(ROOT, "android213", "desktop_test", "PmKernelDesktopTest.java")],
                   check=True, capture_output=True, text=True)
    classes = [str(p) for p in out.rglob("*.class")]
    subprocess.run([os.path.join(BT, "d8"), "--min-api", "24", "--lib", JAR, "--output", str(tmp_path)] + classes,
                   check=True, capture_output=True, text=True)
    dev = "/data/local/tmp/pm214_" + abi
    assert _adb("shell", "rm -rf %s && mkdir -p %s" % (dev, dev)).returncode == 0
    for src in [str(tmp_path / "classes.dex"), str(libs / abi / "libpm213jni.so")] + list(cases):
        assert _adb("push", src, dev + "/").returncode == 0
    names = " ".join(dev + "/" + os.path.basename(c) for c in cases)
    r = _adb("shell", "cd %s && %s -Dpm213.lib=%s/libpm213jni.so -cp %s/classes.dex PmKernelDesktopTest %s; echo EXIT=$?"
             % (dev, vm, dev, dev, names), timeout=1800)
    print(r.stdout, r.stderr)
    _adb("shell", "rm -rf " + dev)
    assert "EXIT=0" in r.stdout and "ALL PASS" in r.stdout
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("case ")]
    assert len(lines) == len(cases) and all(ln.endswith(" PASS") for ln in lines)


def test_installed_apk_loads_library_with_loadlibrary_and_matches_python(libs, cases, tmp_path):
    out = tmp_path / "apk"
    r = subprocess.run(["sh", os.path.join(ROOT, "android213", "apk", "build_apk.sh"), str(out), str(libs)] + list(cases),
                       capture_output=True, text=True, timeout=900, env=dict(os.environ, ANDROID_SDK=SDK))
    assert r.returncode == 0, r.stderr[-2000:]
    apk = str(out / "pm213-jni-check.apk")
    listing = subprocess.run(["unzip", "-l", apk], capture_output=True, text=True).stdout
    for abi in ABIS:
        assert "lib/%s/libpm213jni.so" % abi in listing
    assert _services_ready(), "the device's storage/package services did not come up"
    _adb("uninstall", "com.precisionmusic.pm213.check", timeout=300)   # a copy signed with another test key
    r = _install(apk)
    assert r.returncode == 0, r.stdout + r.stderr
    try:
        r = _adb("shell", "am", "instrument", "-w", "-r",
                 "com.precisionmusic.pm213.check/com.precisionmusic.pm213.PmApkCheck", timeout=1800)
        print(r.stdout)
        assert "INSTRUMENTATION_CODE: 0" in r.stdout
        assert "ALL PASS cases=%d" % len(cases) in r.stdout
        assert "version=213000" in r.stdout
        assert "abi=" + _abis()[0] in r.stdout
    finally:
        _adb("uninstall", "com.precisionmusic.pm213.check", timeout=300)

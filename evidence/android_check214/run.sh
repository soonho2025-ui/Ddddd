#!/bin/sh
# [1] Android emulator check: boot AVD pm214 (API 30 x86_64, TCG, no KVM) the way pipeline/final_suite2.sh does, run
# test_android214_emulator.py, shut the emulator down.
export ANDROID_SDK_ROOT=/home/user/work/android_sdk ANDROID_HOME=/home/user/work/android_sdk ANDROID_AVD_HOME=/home/user/work/android_avd
export ANDROID_I_WANT_MY_TCG=yes
D=/home/user/work/r5/android_check
ADB=$ANDROID_SDK_ROOT/platform-tools/adb
$ANDROID_SDK_ROOT/emulator/emulator -avd pm214 -no-window -no-audio -no-boot-anim -no-snapshot -accel off -gpu swiftshader_indirect -no-metrics > $D/emulator.log 2>&1 &
EP=$!
echo "emulator pid $EP $(date -u +%H:%M:%S)"
T0=$(date +%s)
while [ "$($ADB shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != "1" ]; do
  sleep 10
  if ! kill -0 $EP 2>/dev/null; then echo "EMULATOR EXITED"; tail -5 $D/emulator.log; break; fi
  if [ $(( $(date +%s) - T0 )) -gt 2400 ]; then echo "BOOT TIMEOUT"; break; fi
done
echo "booted after $(( $(date +%s) - T0 )) s $(date -u +%H:%M:%S)"
echo "boot_completed=$($ADB shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') abilist=$($ADB shell getprop ro.product.cpu.abilist 2>/dev/null | tr -d '\r') product=$($ADB shell getprop ro.product.name 2>/dev/null | tr -d '\r')"
cd /home/user/work/r5/Precision_Music_214_engine && timeout 7200 python3 -B -m pytest -q -p no:cacheprovider -rfEs qa/universal214/test_android214_emulator.py > $D/pytest.log 2>&1
echo "PYTEST_EXIT=$?" >> $D/pytest.log
tail -4 $D/pytest.log
$ADB emu kill >/dev/null 2>&1
sleep 15
kill $EP 2>/dev/null
$ADB kill-server >/dev/null 2>&1
echo "DONE $(date -u +%H:%M:%S)"

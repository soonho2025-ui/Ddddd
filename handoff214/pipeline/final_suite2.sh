#!/bin/sh
# Final full 214 suite: the Android emulator is booted first so the emulator tests run (not skipped); the plugin
# pm214_emu_stop shuts the emulator down as soon as those tests are done, so the rest of the suite runs without it.
export ANDROID_SDK_ROOT=/home/user/work/android_sdk ANDROID_HOME=/home/user/work/android_sdk ANDROID_AVD_HOME=/home/user/work/android_avd
# no KVM here: software emulation (TCG) has to be asked for explicitly
export ANDROID_I_WANT_MY_TCG=yes
ENG=/home/user/work/r5/Precision_Music_214_engine
LOG=$ENG/qa/universal214/evidence/pytest_final_214.log
ADB=$ANDROID_SDK_ROOT/platform-tools/adb
NOTE=/home/user/work/emulator_stop_note.txt
: > $NOTE
$ANDROID_SDK_ROOT/emulator/emulator -avd pm214 -no-window -no-audio -no-boot-anim -no-snapshot -accel off -gpu swiftshader_indirect -no-metrics > /home/user/work/emulator_final.log 2>&1 &
EP=$!
echo "emulator pid $EP $(date -u +%H:%M:%S)"
T0=$(date +%s)
while [ "$($ADB shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != "1" ]; do
  sleep 10
  if ! kill -0 $EP 2>/dev/null; then echo "EMULATOR EXITED"; tail -3 /home/user/work/emulator_final.log; break; fi
  if [ $(( $(date +%s) - T0 )) -gt 1500 ]; then echo "BOOT TIMEOUT"; break; fi
done
echo "booted after $(( $(date +%s) - T0 )) s $(date -u +%H:%M:%S)"
echo "boot_completed=$($ADB shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') abilist=$($ADB shell getprop ro.product.cpu.abilist 2>/dev/null | tr -d '\r')"
echo "pytest start $(date -u +%H:%M:%S)"
cd $ENG && PYTHONPATH=/tmp/claude-0/s/880807194771/scratchpad/pytest_plugin PM214_STOP_ADB=$ADB PM214_STOP_NOTE=$NOTE \
  PM214_REAPER_ROOT=/home/user/work/reaper/reaper_linux_x86_64/REAPER PM214_LEGACY_V5=/home/user/work/r5/store5_full \
  xvfb-run -a timeout 14400 python3 -B -m pytest -q -p no:cacheprovider -p pm214_emu_stop -rfEs qa/universal214 > $LOG 2>&1
echo "PYTEST_EXIT=$?" >> $LOG
tail -4 $LOG
cat $NOTE
$ADB emu kill >/dev/null 2>&1
sleep 15
kill $EP 2>/dev/null
$ADB kill-server >/dev/null 2>&1
echo "SUITE_DONE $(date -u +%H:%M:%S)"

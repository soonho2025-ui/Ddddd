#!/bin/sh
# Operator helper for REAPER on a fresh portable copy: answers REAPER's first-run question
# "You are running a portable REAPER install. Would you like to scan system VST/CLAP/LV2 paths?" with "No"
# (keep the session isolated from system plug-ins, the same choice offline196 makes in its reaper.ini).
# Also answers daw191's "Local review" save question with its default Yes. REAPER's "Error opening devices" box
# (no sound card here) is left open: the offline paths render without a device (no audio hardware here). Every answer is logged with a time stamp. usage: answer_first_run.sh LOG [SECONDS]
LOG=$1; END=$(( $(date +%s) + ${2:-3600} ))
while [ "$(date +%s)" -lt "$END" ]; do
  for w in $(xdotool search --onlyvisible --name "^Portable installation$" 2>/dev/null); do
    xdotool mousemove --window "$w" 227 105 click 1 && echo "$(date -u +%FT%TZ) answered No to 'Portable installation' window $w" >> "$LOG"
  done
  # daw191 (operator workflow): "Local review ... blank tab and save paired WAV in <its own temporary folder>?" -> Yes
  for w in $(xdotool search --onlyvisible --name "^Local review$" 2>/dev/null); do
    xdotool key --window "$w" Return && echo "$(date -u +%FT%TZ) answered Yes (default button) to 'Local review' window $w" >> "$LOG"
  done
  # host190 (operator diagnostic): "Trusted installed effect" -> the name of the package's own freshly built VST3,
  # written by the driver to $PM214_FX_FILE only while host190 runs; "Normalized parameter ramp" -> its default
  FXF=${PM214_FX_FILE:-/tmp/pm214_fx_answer.txt}
  for w in $(xdotool search --onlyvisible --name "^Trusted installed effect on synthetic audio$" 2>/dev/null); do
    if [ -f "$FXF" ]; then
      FX=$(cat "$FXF")
      xdotool windowactivate --sync "$w" 2>/dev/null; xdotool key ctrl+a; xdotool type --delay 30 "$FX"; sleep 0.3; xdotool key Return
      echo "$(date -u +%FT%TZ) typed '$FX' + Return into 'Trusted installed effect on synthetic audio' window $w" >> "$LOG"; sleep 1.5
    fi
  done
  for w in $(xdotool search --onlyvisible --name "^Normalized parameter ramp$" 2>/dev/null); do
    xdotool windowactivate --sync "$w" 2>/dev/null; xdotool key Return
    echo "$(date -u +%FT%TZ) accepted default '0,0.25,0.75' (Return) in 'Normalized parameter ramp' window $w" >> "$LOG"; sleep 1.5
  done
  # host190: "Open synthetic project, load trusted native plug-in and render dry/wet WAV? ... Local diagnostic only" -> Yes
  for w in $(xdotool search --onlyvisible --name "^Local diagnostic only$" 2>/dev/null); do
    xdotool windowactivate --sync "$w" 2>/dev/null; xdotool key Return
    echo "$(date -u +%FT%TZ) answered Yes (default button) to 'Local diagnostic only' window $w" >> "$LOG"; sleep 1.5
  done
  # host190 final notice "Unsigned paired renders are ready ..." (title 'Precision Music', OK only)
  if [ -f "${PM214_FX_FILE:-/tmp/pm214_fx_answer.txt}" ]; then
    for w in $(xdotool search --onlyvisible --name "^Precision Music$" 2>/dev/null); do
      xdotool windowactivate --sync "$w" 2>/dev/null; xdotool key Return
      echo "$(date -u +%FT%TZ) closed 'Precision Music' notice (OK) window $w" >> "$LOG"; sleep 1.5
    done
  fi
  sleep 0.5
done

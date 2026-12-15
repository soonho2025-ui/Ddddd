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
  sleep 0.5
done

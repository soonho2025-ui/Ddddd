#!/bin/sh
A=/home/user/work/m10gap/ab
S=/home/user/work/r5/store5b
P=/home/user/work/r5/prod_old_engine/Precision_Music_214_engine/qa/universal214/tools/legacy_dev_run.py
D=/home/user/work/r5/Precision_Music_214_engine/qa/universal214/tools/legacy_dev_run.py
C=/home/user/work/corpus214
export PLAYWRIGHT_BROWSERS_PATH=/home/user/work/pw-browsers
run() { name=$1; tool=$2; inp=$3; files=$4
  echo "$name start $(date -u +%T)" >> $A/ab.log
  mkdir -p $A/$name
  timeout 5400 xvfb-run -a python3 -B $tool $inp $A/$name/work $S --files $files --workers 1 --timeout 60 > $A/$name/out.txt 2>&1
  echo "$name exit $? $(date -u +%T)" >> $A/ab.log; }
FL=$(cat $A/files_lost.txt)
run l_old $P $C/mono_melody.wav $FL

echo ALLDONE11b >> $A/ab.log

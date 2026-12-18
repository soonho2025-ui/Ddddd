#!/bin/sh
A=/home/user/work/m10gap/ab
while ! grep -q ALLDONE4 $A/ab.log; do sleep 30; done
S=/home/user/work/m10gap/devstore
P=/home/user/work/r5/Precision_Music_214_engine/qa/universal214/tools/legacy_dev_run.py
D=/home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/legacy_dev_run.py
C=/home/user/work/corpus214
export PLAYWRIGHT_BROWSERS_PATH=/home/user/work/pw-browsers
run() { name=$1; tool=$2; inp=$3; files=$4
  echo "$name start $(date -u +%T)" >> $A/ab.log
  mkdir -p $A/$name
  timeout 5400 xvfb-run -a python3 -B $tool $inp $A/$name/work $S --files $files --workers 2 --timeout 60 > $A/$name/out.txt 2>&1
  echo "$name exit $? $(date -u +%T)" >> $A/ab.log; }
FE=styles212.py,stereo205.py,hearing201.py,listen192.py,multiregion_review.py,voice201.py
run e_prod $P $C/vocal.wav $FE
run e_dev  $D $C/vocal.wav $FE
echo ALLDONE5 >> $A/ab.log

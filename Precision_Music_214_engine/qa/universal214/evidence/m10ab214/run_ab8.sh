#!/bin/sh
A=/home/user/work/m10gap/ab
S=/home/user/work/m10gap/devstore
D=/home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/legacy_dev_run.py
C=/home/user/work/corpus214
export PLAYWRIGHT_BROWSERS_PATH=/home/user/work/pw-browsers
run() { name=$1; inp=$2; files=$3; w=$4
  echo "$name start $(date -u +%T)" >> $A/ab.log
  mkdir -p $A/$name
  timeout 5400 xvfb-run -a python3 -B $D $inp $A/$name/work $S --files $files --workers $w --timeout 60 > $A/$name/out.txt 2>&1
  echo "$name exit $? $(date -u +%T)" >> $A/ab.log; }
run r_dev2 $C/vocal.wav rhythm194.py 1
run b_dev4 $C/long_20min.wav dsp190.py,speech194.py,audition195.py,scene194.py,advanced_edit.py,master192.py,perceptual192.py 2
echo ALLDONE8 >> $A/ab.log

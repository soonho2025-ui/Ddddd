#!/bin/sh
A=/home/user/work/m10gap/ab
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
FB=dsp190.py,speech194.py,audition195.py,scene194.py,advanced_edit.py,master192.py,perceptual192.py
run a2_dev_scene $D $A/stems_sum_scaled.wav scene202.py
run v_prod_scene $P $C/vocal.wav scene202.py
run v_dev_scene $D $C/vocal.wav scene202.py
run b_dev $D $C/long_20min.wav $FB
echo ALLDONE2 >> $A/ab.log

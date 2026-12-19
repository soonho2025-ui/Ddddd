#!/bin/sh
A=/home/user/work/m10gap/ab
while ! grep -q ALLDONE3 $A/ab.log; do sleep 30; done
S=/home/user/work/m10gap/devstore
D=/home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/legacy_dev_run.py
C=/home/user/work/corpus214
export PLAYWRIGHT_BROWSERS_PATH=/home/user/work/pw-browsers
name=b_dev2
echo "$name start $(date -u +%T)" >> $A/ab.log
mkdir -p $A/$name
timeout 5400 xvfb-run -a python3 -B $D $C/long_20min.wav $A/$name/work $S --files dsp190.py,speech194.py,audition195.py,scene194.py,advanced_edit.py,master192.py,perceptual192.py --workers 2 --timeout 60 > $A/$name/out.txt 2>&1
echo "$name exit $? $(date -u +%T)" >> $A/ab.log
echo ALLDONE4 >> $A/ab.log

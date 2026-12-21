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
FD=desktop212.py
FC=production_101.py,review_diagnostics.py,extended_music.py
FB=dsp190.py,speech194.py,audition195.py,scene194.py,advanced_edit.py,master192.py,perceptual192.py
run d_prod $P $C/vocal.wav $FD
run d_dev  $D $C/vocal.wav $FD
run c_prod $P $C/music_drums.wav $FC
run c_dev  $D $C/music_drums.wav $FC
run a_prod_raw $P $A/stems_sum_raw.wav $(cat $A/files_a.txt)
run a_dev_scaled $D $A/stems_sum_scaled.wav $(cat $A/files_a.txt)
run b_prod $P $C/long_20min.wav $FB
run b_dev  $D $C/long_20min.wav $FB
echo ALLDONE >> $A/ab.log

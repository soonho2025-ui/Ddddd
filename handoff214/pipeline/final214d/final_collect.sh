#!/bin/sh
# 최종 수집 (run1 제외): run2r, run3r, run4r, run5, run6, run6b, run6c, run6d, run6e, a6, run7, m13
export PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
E=/home/user/work/r5/Precision_Music_214_engine/qa/universal214
R=/home/user/work/r5
RUNS=$R/cli214_run2r/out,$R/cli214_run3r/out,$R/cli214_run4r/out,$R/cli214_run5/out,/home/claude/runs/run6/out,/home/claude/runs/run6b/out,$R/cli214_run6c/out,$R/cli214_run6d/out,$R/cli214_run6e/out,$R/cli214_a6/out,$R/cli214_run7/out,$R/cli214_m13/out
cd /home/user/work/r5/Precision_Music_214_engine
echo "start $(date -u +%T)" > $R/final_collect.log
xvfb-run -a python3 -B $E/tools/cli214/collect_documented.py $RUNS /home/user/work/extracted/Precision_Music_212.0.12 $E/evidence/static_audit $E/evidence/cli214 >> $R/final_collect.log 2>&1
echo "EXIT $? $(date -u +%T)" >> $R/final_collect.log

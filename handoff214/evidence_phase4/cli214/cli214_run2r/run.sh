#!/bin/sh
# run2 again (the original run2-4 output folders, 48 GB, were not carried over; final collection needs them).
# Same arguments as handoff214/evidence_phase4/cli214/cli214_run2/run.sh, current DEV runner (all fixes since).
cd /home/user/work/r5/cli214_run2r
xvfb-run -a python3 -B /home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/cli214/run_documented.py /home/user/work/extracted/Precision_Music_212.0.12 /home/user/work/r5/cli214_run2r/out --timeout 900 --jobs 2 > run.log 2>&1
echo "EXIT $?" >> run.log
echo done > done.txt

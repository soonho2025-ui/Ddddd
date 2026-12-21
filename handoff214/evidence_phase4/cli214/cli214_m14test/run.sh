#!/bin/sh
cd /home/user/work/r5/cli214_m14test
python3 -B /home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/cli214/run_documented.py /home/user/work/extracted/Precision_Music_212.0.12 /home/user/work/r5/cli214_m14test/out2 --only 379,380,242,243,282,283,286 --timeout 1800 --jobs 2 > run.log 2>&1
echo "EXIT $?" >> run.log

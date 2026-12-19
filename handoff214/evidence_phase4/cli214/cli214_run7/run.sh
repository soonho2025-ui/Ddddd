#!/bin/sh
# handoff section 7 D-2: blocks 028-037 again (Python 3.13, current profile hook), #654 included
cd /home/user/work/r5/cli214_run7
xvfb-run -a python3 -B /home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/cli214/run_documented.py /home/user/work/extracted/Precision_Music_212.0.12 /home/user/work/r5/cli214_run7/out --kinds none --also 51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74,75,654 --rerun-timeout 3600 --discover-timeout 18000 --timeout 3600 --jobs 1 > run.log 2>&1
echo "EXIT $?" >> run.log
echo done > done.txt

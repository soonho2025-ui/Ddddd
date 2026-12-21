#!/bin/bash
cd /home/user/work/r5/cli214_run3r
xvfb-run -a python3 -B /home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/cli214/run_documented.py /home/user/work/extracted/Precision_Music_212.0.12 /home/user/work/r5/cli214_run3r/out --kinds module,inline,example --only $(cat only.txt) --timeout 1800 --jobs 1 > run.log 2>&1
echo "EXIT $?" >> run.log
echo done > done.txt

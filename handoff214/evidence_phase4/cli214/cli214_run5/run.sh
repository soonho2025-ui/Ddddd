#!/bin/bash
cd /home/user/work/r5/cli214_run5
xvfb-run -a python3 -B /home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/cli214/run_documented.py /home/user/work/extracted/Precision_Music_212.0.12 /home/user/work/r5/cli214_run5/out --kinds none --also 76,77,78,79,80,81,82,83,84,85,86,87,88,89,90,91,92,93,94,95,424 --rerun-timeout 3600 --discover-timeout 18000 --timeout 3600 --jobs 2 > run.log 2>&1
echo "EXIT $?" >> run.log
echo done > done.txt

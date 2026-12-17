#!/bin/bash
cd /home/user/work/r5
nice -n 5 python3 -B /home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/trace5/build_store5.py /home/user/work/r5/trace5c /home/user/work/r5/store5b > store5b_build.log 2>&1
echo "BUILD_RC $?" >> store5b_build.log

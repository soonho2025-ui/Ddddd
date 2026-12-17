#!/bin/bash
cd /tmp/claude-0/s/880807194771/scratchpad/p4/collect_prov
E=/home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214
nice -n 5 python3 -B $E/tools/cli214/collect_documented.py /home/user/work/r5/cli214_run2/out,/home/user/work/r5/cli214_run3/out,/home/user/work/r5/cli214_run4/out /home/user/work/extracted/Precision_Music_212.0.12 $E/evidence/static_audit /tmp/claude-0/s/880807194771/scratchpad/p4/collect_prov/evd > collect.log 2>&1
echo "RC $?" >> collect.log

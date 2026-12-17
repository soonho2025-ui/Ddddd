#!/bin/bash
cd /home/user/work/r5/dev_m6
PM214_LEGACY_V5=/home/user/work/r5/store5b nice -n 5 python3 -B /tmp/claude-0/s/880807194771/scratchpad/sub_bridge_dev3.py /home/user/work/corpus214/mono_melody.wav /home/user/work/r5/dev_m6/work /home/user/work/r5/batch214c/mono_pitch/run_028fdffac3756d33/legacy_records.jsonl 2 /tmp/claude-0/s/880807194771/scratchpad/p4/m6_tids.txt > run.log 2>&1
echo "RC $?" >> run.log

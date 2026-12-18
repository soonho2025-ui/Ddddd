#!/bin/sh
bash /home/claude/ddddd/handoff214/pipeline/store5b_build.sh
echo "STORE5B_DONE $(tail -1 /home/user/work/r5/store5b_build.log) $(date -u +%T)" >> /home/user/work/m10gap/ab/ab.log

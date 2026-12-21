#!/bin/sh
# batch214d가 끝나면: 줄어든 기술 A/B(run_ab12) -> run2r 이어서 -> run3r -> run4r (차례로, CPU 경합 없이)
L=/home/user/work/r5/after_batch.log
until grep -q ALLDONE /home/user/work/r5/batch214d/chain_log.txt; do sleep 30; done
echo "batch ALLDONE seen $(date -u +%T)" >> $L
sh /home/user/work/m10gap/ab/run_ab12.sh; echo "ab12 done $(date -u +%T)" >> $L
for r in 2 3 4; do
  d=/home/user/work/r5/cli214_run${r}r
  if [ ! -f $d/done.txt ]; then echo "run${r}r start $(date -u +%T)" >> $L; sh $d/run.sh; echo "run${r}r end $(date -u +%T)" >> $L; fi
done
echo AFTER_DONE >> $L

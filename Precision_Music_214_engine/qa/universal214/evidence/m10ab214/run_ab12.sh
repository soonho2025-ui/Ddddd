#!/bin/sh
# 배치 뒤: batch214d에서 줄어든 기술 중 mono_pitch 30개 밖의 13개를, 옛 운영 엔진과 새 엔진으로 같은 store5b에서 돌려 원인 확인
A=/home/user/work/m10gap/ab
S=/home/user/work/r5/store5b
P=/home/user/work/r5/prod_old_engine/Precision_Music_214_engine/qa/universal214/tools/legacy_dev_run.py
D=/home/user/work/r5/Precision_Music_214_engine/qa/universal214/tools/legacy_dev_run.py
C=/home/user/work/corpus214
export PLAYWRIGHT_BROWSERS_PATH=/home/user/work/pw-browsers
run() { name=$1; tool=$2; inp=$3; files=$4
  echo "$name start $(date -u +%T)" >> $A/ab.log
  mkdir -p $A/$name
  timeout 5400 xvfb-run -a python3 -B $tool $inp $A/$name/work $S --files $files --workers 1 --timeout 60 > $A/$name/out.txt 2>&1
  echo "$name exit $? $(date -u +%T)" >> $A/ab.log; }
for e in old new; do
  if [ $e = old ]; then T=$P; else T=$D; fi
  run m_${e}_speech $T $C/speech.wav batch190.py
  run m_${e}_drums $T $C/music_drums.wav arrange193.py,auditory194.py,external_master_eq.py,sampled_audio.py
  run m_${e}_env $T $C/environmental.wav semantic_mutation181.py
  run m_${e}_s51 $T $C/surround51.wav pulse212.py
  run m_${e}_stems $T $A/stems_sum_scaled.wav backlog113.py,backlog117.py,backlog121.py,review_cli.py
done
echo ALLDONE12 >> $A/ab.log

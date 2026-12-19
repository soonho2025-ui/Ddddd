#!/bin/sh
# 214 fourth batch (batch214d): all 15 inputs with the engine that has the metric-10 fixes a-e (ported from DEV after
# the subset comparisons against production), on the M6 replay store store5b (trace5c: trace5_out with the 55 re-traced
# modules accepted by cmp_retrace, same choice as 107c45e). batch214/214b/214c are kept as evidence. Resumable like
# batch214c_chain.sh, except that an unfinished input folder is moved aside (not deleted). Difference from batch214c_chain.sh: the long input gets a 18000 s limit instead of 9000 s
# (the legacy layer now retries guard-named normalizations; declared in the report).
cd /home/user/work/r5/Precision_Music_214_engine || exit 1
B=/home/user/work/r5/batch214d
mkdir -p "$B"
for n in mono_pitch speech_denoise drums_bpm_tone percussion drums_protect environmental noisy_mp3 surround51 surround714 hires96 stems nodrums_bpm vocal stereo_music long_20min; do
  [ -n "$n" ] || continue
  if ls "$B/$n"/run_*/ledger.json >/dev/null 2>&1; then continue; fi
  R=0
  if [ "$n" = long_20min ] && ls "$B/$n"/run_*/long/run_state.json >/dev/null 2>&1; then R=1; elif [ -d "$B/$n" ]; then mv "$B/$n" "$B/$n.unfinished.$(date +%s)"; fi
  T=9000; [ "$n" = long_20min ] && T=18000
  echo "START $n $(date -u +%H:%M:%S)" >> "$B/chain_log.txt"
  PM214_BATCH_RESUME=$R PM214_LEGACY_V5=/home/user/work/r5/store5b timeout $T python3 -B qa/universal214/tools/run_batch214.py \
    /home/user/work/corpus214 "$B" qa/universal214/evidence/static_audit "$n" >> "$B/log_$n.txt" 2>&1
  echo "EXIT=$? $n $(date -u +%H:%M:%S)" >> "$B/chain_log.txt"
  df -h / | tail -1 >> "$B/chain_log.txt"
done
echo ALLDONE >> "$B/chain_log.txt"

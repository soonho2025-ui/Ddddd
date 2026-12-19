#!/bin/bash
# targeted re-trace (phase 4, M6): the 55 test modules behind hash-only arguments, with larger value budgets
export PM5_TRACE_FUNC_BYTES=268435456 PM5_TRACE_MAX_BLOB=67108864 PM5_TRACE_MAX_SNAP=33554432 PM5_TRACE_STORE_PRODUCED=1 PM5_TRACE_LRU=60000
T=/home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/trace5/run_traced.py
cd /home/user/work/r5
python3 -B $T /home/user/work/r5/trace_pkg2 /home/user/work/r5/trace5b_out --shard 0/2 --timeout 3600 --modules 4,20,98,101,102,107,123,125,126,130,134,136,138,145,159,173,174,175,181,196,198,199,200,202,209,210,211,212,213,214,225,238,251,252,253,254,255,257,258,259,260,261,262,263,264,267,268,276,286,288,303,305,307,309,311 > trace5b_out/shard0.log 2>&1 &
python3 -B $T /home/user/work/r5/trace_pkg2 /home/user/work/r5/trace5b_out --shard 1/2 --timeout 3600 --modules 4,20,98,101,102,107,123,125,126,130,134,136,138,145,159,173,174,175,181,196,198,199,200,202,209,210,211,212,213,214,225,238,251,252,253,254,255,257,258,259,260,261,262,263,264,267,268,276,286,288,303,305,307,309,311 > trace5b_out/shard1.log 2>&1 &
wait
echo RETRACE_DONE > trace5b_out/done.txt

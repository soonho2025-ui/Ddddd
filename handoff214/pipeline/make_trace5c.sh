#!/bin/sh
# trace5c = the original trace of the package's unit tests (trace5_out) where each re-traced module (trace5b_out,
# retrace_m6.sh) replaces the old one only if cmp_retrace.py accepted it (same test outcomes, module ran to the end:
# retrace_choice_final.json "use_new"). Reconstructed from the folder used on 2026-12-17 (verified: same 314 links).
# Then: store5b_build.sh (build_store5.py trace5c store5b).
R=${R:-/home/user/work/r5}
CHOICE=${1:-$R/retrace_choice_final.json}
C=$R/trace5c
mkdir -p "$C/mods"
ln -sfn "$R/trace5_out/blobs" "$C/blobs"
for m in $(ls "$R/trace5_out/mods"); do
  if python3 -I -c "import json,sys; sys.exit(0 if 'mods/$m' in json.load(open('$CHOICE'))['use_new'] else 1)"; then
    ln -sfn "$R/trace5b_out/mods/$m" "$C/mods/$m"
  else
    ln -sfn "$R/trace5_out/mods/$m" "$C/mods/$m"
  fi
done

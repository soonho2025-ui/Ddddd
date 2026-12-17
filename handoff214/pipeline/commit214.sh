#!/bin/sh
# Copy the final 214 engine into the repository (no caches), add the top-level README and ZIP verification, commit.
set -e
REPO=/home/user/Ddddd
SRC=/home/user/work/r5
SP=/tmp/claude-0/s/880807194771/scratchpad
cd "$REPO"
[ "$(git branch --show-current)" = "claude/brave-johnson-f1cbam" ] || { echo "wrong branch"; exit 1; }
if [ -d "$REPO/Precision_Music_214_engine" ]; then rm -rf "$REPO/Precision_Music_214_engine"; fi
(cd "$SRC" && tar --exclude=__pycache__ --exclude=.pytest_cache --exclude='*.pyc' -cf - Precision_Music_214_engine) | (cd "$REPO" && tar -xf -)
cp "$SP/README_214_KO.md" "$REPO/README_214_KO.md"
cp /home/user/work/final/ZIP_VERIFY_214.json "$REPO/ZIP_VERIFY_214.json"
git add -A
git status --short | head -20
git commit -q -F "$SP/commit_msg.txt"
git log --oneline | head -3

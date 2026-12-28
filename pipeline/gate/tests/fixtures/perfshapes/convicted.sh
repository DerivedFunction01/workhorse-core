#!/bin/bash
# Convicted shell specimens for the perf-shapes leg.
pruned_b="$(awk -v r="repo=$slug" \
  '$1=="act=trim" && $2==r { print $i }' \
  "$LEDGER_FILE" | sort -u)"
newest="$(find "$tree" -printf '%T@\n' | sort -rn | head -1)"
out="$(timeout 60 git ls-remote --heads "$url" "refs/heads/$b")"
head_sha="$($GIT -C "$tree" rev-parse HEAD)"
walk="$(find "$WS_ROOT" -maxdepth 4 -name .git -print)"

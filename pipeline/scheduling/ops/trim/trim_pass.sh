#!/usr/bin/env bash
# One trim pass over every trim target: the controller-side
# worktree trim (soft tier every pass, deep tier on its 12h
# boundary), the venue trim dispatch, and the venue staging
# sweep. Every leg prints its own lines and shares one exit
# alphabet: 0 clean, 3 completed with partials (a standing
# ok outcome for the trim legs), anything else a hard
# failure. The pass exits 1 on a hard leg failure, else 3
# when any leg read partial, else 0.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
STAMP="$REPO/state/trim-pass-last-deep"
fail=0
partial=0
leg() {
  local rc=$1
  if [ "$rc" -eq 3 ]; then partial=3;
  elif [ "$rc" -ne 0 ]; then fail=1; fi
}
bash "$REPO/ops/worktree_trim.sh" --tier soft; leg $?
bash "$REPO/ops/venue_trim_dispatch.sh"; leg $?
python3 "$REPO/ops/watches/staging_sweep.py"; leg $?
now=$(date +%s)
last=0
if [ -f "$STAMP" ]; then last=$(cat "$STAMP" 2>/dev/null || echo 0); fi
case "$last" in ''|*[!0-9]*) last=0 ;; esac
if [ $((now - last)) -ge 43200 ]; then
  bash "$REPO/ops/worktree_trim.sh" --tier deep
  deep_rc=$?
  leg $deep_rc
  if [ "$deep_rc" -eq 0 ] || [ "$deep_rc" -eq 3 ]; then
    echo "$now" > "$STAMP" || fail=1
  fi
fi
if [ "$fail" -ne 0 ]; then exit 1; fi
exit $partial

#!/usr/bin/env bash
# One trim pass over every trim target: the controller-side
# worktree trim (soft tier every pass, deep tier on its 12h
# boundary), the venue trim dispatch, and the venue staging
# sweep. Every leg prints its own lines; the pass exits 1
# when a leg fails hard (the staging sweep's exit 3 is its
# speak class, not a failure).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
STAMP="$REPO/state/trim-pass-last-deep"
fail=0
bash "$REPO/ops/worktree_trim.sh" --tier soft || fail=1
bash "$REPO/ops/venue_trim_dispatch.sh" || fail=1
python3 "$REPO/ops/watches/staging_sweep.py"
sweep_rc=$?
if [ "$sweep_rc" -ne 0 ] && [ "$sweep_rc" -ne 3 ]; then fail=1; fi
now=$(date +%s)
last=0
if [ -f "$STAMP" ]; then last=$(cat "$STAMP" 2>/dev/null || echo 0); fi
case "$last" in ''|*[!0-9]*) last=0 ;; esac
if [ $((now - last)) -ge 43200 ]; then
  bash "$REPO/ops/worktree_trim.sh" --tier deep || fail=1
  echo "$now" > "$STAMP" || fail=1
fi
exit $fail

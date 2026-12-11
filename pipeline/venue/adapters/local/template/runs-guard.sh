#!/bin/bash
# In-container runs guard: the disk discipline for a local
# venue's run output, running inside the workspace container
# on the agent's own crontab (the entrypoint installs the
# crontab and starts cron; the interval is settable per
# instance via RUNS_GUARD_CRON). Every sweep:
#
#   1. ARCHIVE — a run dir under ${HOME}/runs whose newest content
#      is older than RUNS_ARCHIVE_AFTER_HOURS (default 6)
#      moves to ${HOME}/runs-archive. Age reads the newest file
#      mtime inside the dir, never the dir's own stamp: a
#      live run's output files keep moving, so a live run
#      never reads old; a settled or stalled dir goes quiet
#      and archives on schedule.
#   2. PRUNE — an archive entry whose newest content is
#      older than RUNS_ARCHIVE_KEEP_HOURS (default 24) is
#      removed outright. The archive is a layover, not a
#      store: total retention is bounded by the keep figure,
#      and no state exempts an entry.
#
# Both bounds are env-settable (the instance .env via the
# compose environment block); the defaults are the standing
# form. Every act is one line in ${HOME}/runs-guard.log, plus a
# per-sweep summary with the runs and archive sizes.
set -u
# Argument surface: none. This is the vendored
# refuse-any-argument guard of the unified argv
# contract (contract home: pipeline/platform/argv.py;
# bash adapter: argv.sh in the same home) — vendored,
# not sourced, because the Dockerfile copies this file
# OUT of the checkout into the image, where no adapter
# stands beside it. Any argument is a usage refusal
# (exit 2); --help prints usage. Sync obligation: if
# the contract's no-argument guard form changes in
# argv.sh, this block changes with it.
if [ $# -gt 0 ]; then
  case "$1" in
    --help|-h)
      echo "usage: runs-guard.sh"
      exit 0
      ;;
    *)
      echo "runs-guard: unexpected argument: $1" >&2
      echo "usage: runs-guard.sh" >&2
      exit 2
      ;;
  esac
fi

RUNS_DIR="${RUNS_DIR:-$HOME/runs}"
ARCHIVE_DIR="${RUNS_ARCHIVE_DIR:-$HOME/runs-archive}"
AFTER_HOURS="${RUNS_ARCHIVE_AFTER_HOURS:-6}"
KEEP_HOURS="${RUNS_ARCHIVE_KEEP_HOURS:-24}"
LOG="${RUNS_GUARD_LOG:-$HOME/runs-guard.log}"
stamp=$(date -Is)

[ -d "$RUNS_DIR" ] || exit 0
mkdir -p "$ARCHIVE_DIR"

# fresh <dir> <hours>: succeeds when any file inside the
# dir was written within the window.
fresh() {
  [ -n "$(find "$1" -type f -newermt "-$2 hours" -print -quit 2>/dev/null)" ]
}

archived=0
for d in "$RUNS_DIR"/*; do
  [ -d "$d" ] || continue
  if ! fresh "$d" "$AFTER_HOURS"; then
    if mv "$d" "$ARCHIVE_DIR/" 2>/dev/null; then
      archived=$((archived + 1))
      echo "$stamp ARCHIVED ${d##*/} (no writes for ${AFTER_HOURS}h)" >> "$LOG"
    fi
  fi
done

pruned=0
for d in "$ARCHIVE_DIR"/*; do
  [ -d "$d" ] || continue
  if ! fresh "$d" "$KEEP_HOURS"; then
    if rm -rf "$d" 2>/dev/null; then
      pruned=$((pruned + 1))
      echo "$stamp PRUNED ${d##*/} (archived content older than ${KEEP_HOURS}h)" >> "$LOG"
    fi
  fi
done

runs_kb=$(du -sk "$RUNS_DIR" 2>/dev/null | cut -f1); runs_kb=${runs_kb:-0}
arch_kb=$(du -sk "$ARCHIVE_DIR" 2>/dev/null | cut -f1); arch_kb=${arch_kb:-0}
echo "$stamp SWEEP archived=$archived pruned=$pruned runs=$((runs_kb / 1024))M archive=$((arch_kb / 1024))M" >> "$LOG"

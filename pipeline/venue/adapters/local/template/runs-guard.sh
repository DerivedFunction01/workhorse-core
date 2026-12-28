#!/bin/bash
# In-container runs guard: the disk discipline for a local
# venue's run output, running inside the workspace container
# on the agent's own crontab (the entrypoint installs the
# crontab and starts cron; the interval is settable per
# instance via RUNS_GUARD_CRON). Every sweep:
#
#   1. ARCHIVE — a run dir under ${HOME}/runs moves to
#      ${HOME}/runs-archive the sweep it stands settled:
#      its terminal face (a checkpoint carrying an
#      exit_code, or the run's .exit-code face) stands —
#      no grace stands between the settle and the
#      archive; the collector's pull races the archive's
#      keep window below, which is the layover's whole
#      definition — or, for a dir with no terminal face,
#      its newest content is older than
#      RUNS_ARCHIVE_AFTER_HOURS (default 6). Age reads
#      the newest file mtime inside the dir, never the dir's
#      own stamp: a live run's output files keep moving, so
#      a live run never reads old. Nothing generated is
#      meant to survive its run's settle on a local disk
#      (owner directive 2026-12-12); the age leg remains
#      only for dirs whose form carries no terminal face.
#   2. PRUNE — an archive entry whose newest content is
#      older than RUNS_ARCHIVE_KEEP_HOURS (default 2) is
#      removed outright. The archive is a layover for the
#      collector's pull, not a store: total retention is
#      bounded by the keep figure, and no state exempts an
#      entry but the hold below.
#   3. STAGING — every non-hidden top-level directory
#      under ${HOME} other than the runs stores is
#      generated staging scratch by the estate's form
#      (job work roots, input and span caches, stage
#      trees): an entry quiet for
#      RUNS_ARCHIVE_AFTER_HOURS is removed outright, no
#      archive layover. The set is derived, never named:
#      a programme's root joins by standing there, and
#      no root is exempted by name. Hidden directories
#      are the agent's own machinery and stand outside
#      the census by structure.
#   4. BUDGET — when RUNS_WORKSPACE_BUDGET_GB is set (a
#      positive figure with an optional denomination: a
#      bare integer or <n>G is GiB, <n>M is MiB; unset
#      or 0 in any denomination leaves this leg inert),
#      the two runs estates are priced
#      together after the acts above: while their
#      combined mass stands over the budget, archive
#      entries are pruned oldest-first (the entry's
#      own mtime) until the mass fits or no eligible
#      entry remains. An entry is eligible only once
#      its newest content is older than
#      RUNS_ARCHIVE_AFTER_HOURS: a just-settled tree
#      inside its post-settle grace — the layover the
#      collector's pull races — is never budget-pruned,
#      and the runs root itself is never touched, as
#      live and unarchived trees are not this guard's
#      to kill. The time rule alone let an archive of
#      settled trees stand at full size beside a live
#      build dying for disk; the budget is the price
#      the keep answers to. The figure is plant-time
#      (the instance .env via the compose environment
#      block); no default stands in its place.
#   5. TRIM — after any removal the sweep issues fstrim on
#      the container's filesystems when it can, so blocks
#      freed inside the guest are released to the backend
#      data file instead of standing allocated in it.
#   HOLD — a run dir or archive entry carrying a
#      .runs-guard-hold file at its root is held: no leg
#      moves it — it is not archived, pruned, or
#      budget-pruned — however old or settled it stands.
#      The marker's existence is the whole signal (a
#      consumer plants it when a tree is its standing
#      input at a path this guard would otherwise
#      clear); its first line is provenance, carried on
#      the sweep's HELD line for that tree. Removing
#      the marker returns the tree to the standing
#      rules on the next sweep. The staging census
#      never reaches a held tree: it walks the home's
#      other roots and excludes both runs estates by
#      structure.
#
# The bounds are env-settable (the instance .env via the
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
HOLD_MARKER=".runs-guard-hold"
AFTER_HOURS="${RUNS_ARCHIVE_AFTER_HOURS:-6}"
KEEP_HOURS="${RUNS_ARCHIVE_KEEP_HOURS:-2}"
BUDGET_GB="${RUNS_WORKSPACE_BUDGET_GB:-}"
LOG="${RUNS_GUARD_LOG:-$HOME/runs-guard.log}"
LOCK="${RUNS_GUARD_LOCK:-$HOME/runs-guard.lock}"
LOG_MAX_KB="${RUNS_GUARD_LOG_MAX_KB:-1024}"
FIND_TIMEOUT="${RUNS_GUARD_FIND_TIMEOUT:-20}"
stamp=$(date -Is)

[ -d "$RUNS_DIR" ] || exit 0
mkdir -p "$ARCHIVE_DIR"

# Singleton: a sweep that finds the lock held exits
# without acting, so overlapping cron invocations
# never race the moves, removals, and log appends.
exec 9>"$LOCK"
flock -n 9 || exit 0

# Log rotation: one generation, rolled at the size
# cap before this sweep appends, so the log's growth
# is bounded however long the instance stands.
if [ -f "$LOG" ]; then
  log_kb=$(du -sk "$LOG" 2>/dev/null | cut -f1); log_kb=${log_kb:-0}
  if [ "$log_kb" -gt "$LOG_MAX_KB" ]; then
    mv "$LOG" "$LOG.1" 2>/dev/null || true
  fi
fi

# fresh <dir> <hours>: succeeds when any file inside the
# dir was written within the window. The walk is bounded
# by the find timeout: a tree too deep or stalled to
# answer inside it reads as carrying no fresh file.
fresh() {
  [ -n "$(timeout "$FIND_TIMEOUT" find "$1" -type f -newermt "-$2 hours" -print -quit 2>/dev/null)" ]
}

# settled <dir>: succeeds when the run's terminal face
# stands — a checkpoint carrying an exit_code inside
# the dir, or the dir's sibling .exit-code face. The
# face standing is the whole test: settled is
# archivable the sweep it is read.
settled() {
  if [ -f "$1/checkpoint.json" ] && grep -q '"exit_code"' "$1/checkpoint.json" 2>/dev/null; then
    return 0
  fi
  [ -f "$1.exit-code" ]
}

# held <dir>: succeeds when the dir carries a hold
# marker at its root. Existence is the whole test;
# the marker's content is provenance only.
held() {
  [ -f "$1/$HOLD_MARKER" ]
}

# held_note <dir>: the marker's first line, or the
# standing placeholder when it carries none.
held_note() {
  note=""
  IFS= read -r note < "$1/$HOLD_MARKER" 2>/dev/null
  [ -n "$note" ] || note="no provenance"
  printf '%s' "$note"
}

# Hold accounting rides the two estate legs below:
# each held tree or entry is counted and logged on a
# HELD line at the leg that would otherwise act on
# it, and skipped there — one pass per estate, no
# separate census walk.
held_count=0
held_face=""

removed=0
archived=0
for d in "$RUNS_DIR"/*; do
  [ -d "$d" ] || continue
  if held "$d"; then
    held_count=$((held_count + 1))
    echo "$stamp HELD ${d##*/} ($(held_note "$d"))" >> "$LOG"
    continue
  fi
  if settled "$d"; then
    if mv "$d" "$ARCHIVE_DIR/" 2>/dev/null; then
      archived=$((archived + 1))
      echo "$stamp ARCHIVED ${d##*/} (settled)" >> "$LOG"
    else
      echo "$stamp ARCHIVE-FAILED ${d##*/} (settled)" >> "$LOG"
    fi
  elif ! fresh "$d" "$AFTER_HOURS"; then
    if mv "$d" "$ARCHIVE_DIR/" 2>/dev/null; then
      archived=$((archived + 1))
      echo "$stamp ARCHIVED ${d##*/} (no writes for ${AFTER_HOURS}h)" >> "$LOG"
    else
      echo "$stamp ARCHIVE-FAILED ${d##*/} (no writes for ${AFTER_HOURS}h)" >> "$LOG"
    fi
  fi
done

pruned=0
for d in "$ARCHIVE_DIR"/*; do
  [ -d "$d" ] || continue
  if held "$d"; then
    held_count=$((held_count + 1))
    echo "$stamp HELD ${d##*/} ($(held_note "$d"))" >> "$LOG"
    continue
  fi
  if ! fresh "$d" "$KEEP_HOURS"; then
    if rm -rf "$d" 2>/dev/null; then
      pruned=$((pruned + 1))
      removed=1
      echo "$stamp PRUNED ${d##*/} (archived content older than ${KEEP_HOURS}h)" >> "$LOG"
    else
      echo "$stamp PRUNE-FAILED ${d##*/} (archived content older than ${KEEP_HOURS}h)" >> "$LOG"
    fi
  fi
done
[ "$held_count" -gt 0 ] && held_face=" held=$held_count"
[ "$archived" -gt 0 ] && removed=1

# Staging roots: every non-hidden top-level directory
# other than the runs stores, derived from the home's
# own census — regenerable scratch, dropped outright
# once quiet, no archive layover for generated staging.
staged=0
for root in "$HOME"/*/; do
  root="${root%/}"
  case "$root" in
    "$RUNS_DIR"|"$ARCHIVE_DIR") continue ;;
  esac
  for d in "$root"/*; do
    [ -d "$d" ] || continue
    if ! fresh "$d" "$AFTER_HOURS"; then
      if rm -rf "$d" 2>/dev/null; then
        staged=$((staged + 1))
        removed=1
        echo "$stamp STAGE-DROPPED ${root##*/}/${d##*/} (staging quiet for ${AFTER_HOURS}h)" >> "$LOG"
      else
        echo "$stamp STAGE-DROP-FAILED ${root##*/}/${d##*/} (staging quiet for ${AFTER_HOURS}h)" >> "$LOG"
      fi
    fi
  done
done

# Budget leg: price the two runs estates against the
# plant-set workspace budget and prune the archive
# oldest-first while the combined mass stands over it.
# Inert unless the knob carries a positive figure (a
# bare integer or <n>G in GiB, <n>M in MiB); a
# measurement failure logs and leaves the standing
# acts' result standing — this leg never fails a sweep.
# The summary names the budget in its canonical
# denomination: whole GiB as <n>G, anything else <n>M.
budget_pruned=0
budget_face=""
if [ -n "$BUDGET_GB" ]; then
  budget_num="$BUDGET_GB"
  budget_unit="G"
  case "$BUDGET_GB" in
    *M) budget_num=${BUDGET_GB%M}; budget_unit="M" ;;
    *G) budget_num=${BUDGET_GB%G} ;;
  esac
  case "$budget_num" in
    ''|*[!0-9]*)
      echo "$stamp BUDGET-SKIPPED (RUNS_WORKSPACE_BUDGET_GB is not a positive integer: $BUDGET_GB)" >> "$LOG"
      ;;
    *)
      budget_value=$((10#$budget_num))
      if [ "$budget_value" -gt 0 ]; then
        if [ "$budget_unit" = "M" ]; then
          budget_kb=$((budget_value * 1024))
        else
          budget_kb=$((budget_value * 1024 * 1024))
        fi
        if [ $((budget_kb % (1024 * 1024))) -eq 0 ]; then
          budget_label="$((budget_kb / 1024 / 1024))G"
        else
          budget_label="$((budget_kb / 1024))M"
        fi
        b_runs=$(du -sk "$RUNS_DIR" 2>/dev/null | cut -f1)
        b_arch=$(du -sk "$ARCHIVE_DIR" 2>/dev/null | cut -f1)
        if [ -z "$b_runs" ] || [ -z "$b_arch" ]; then
          echo "$stamp BUDGET-SKIPPED (workspace measure failed)" >> "$LOG"
          budget_face=" budget=$budget_label workspace=unmeasured"
        else
          before_kb=$((b_runs + b_arch))
          mass_kb=$before_kb
          if [ "$mass_kb" -gt "$budget_kb" ]; then
            # Entries are taken oldest-first: the find
            # stream is ordered in one pass by the awk
            # below, on the entry mtime with the whole
            # line as tie-break — the order this loop
            # has always consumed.
            budget_order=$(find "$ARCHIVE_DIR" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' 2>/dev/null | awk '
              function keyless(k1, l1, k2, l2,   p1, p2, i1, i2, f1, f2) {
                p1 = index(k1, "."); p2 = index(k2, ".")
                i1 = (p1 > 0) ? substr(k1, 1, p1 - 1) : k1
                i2 = (p2 > 0) ? substr(k2, 1, p2 - 1) : k2
                if (length(i1) != length(i2)) return length(i1) < length(i2)
                if (i1 != i2) return i1 < i2
                f1 = (p1 > 0) ? substr(k1, p1 + 1) : ""
                f2 = (p2 > 0) ? substr(k2, p2 + 1) : ""
                if (f1 != f2) return f1 < f2
                return l1 < l2
              }
              { n++; i = n
                while (i > 1 && keyless($1, $0, keys[i-1], lines[i-1])) {
                  keys[i] = keys[i-1]; lines[i] = lines[i-1]; i--
                }
                keys[i] = $1; lines[i] = $0 }
              END { for (i = 1; i <= n; i++) print lines[i] }
            ')
            while IFS= read -r entry; do
              [ -n "$entry" ] || continue
              [ "$mass_kb" -gt "$budget_kb" ] || break
              d=${entry#* }
              held "$d" && continue
              fresh "$d" "$AFTER_HOURS" && continue
              ekb=$(du -sk "$d" 2>/dev/null | cut -f1); ekb=${ekb:-0}
              if rm -rf "$d" 2>/dev/null; then
                budget_pruned=$((budget_pruned + 1))
                removed=1
                mass_kb=$((mass_kb - ekb))
                echo "$stamp BUDGET-PRUNED ${d##*/} (entry $((ekb / 1024))M; workspace over the $budget_label budget)" >> "$LOG"
              else
                echo "$stamp BUDGET-PRUNE-FAILED ${d##*/} (workspace over the $budget_label budget)" >> "$LOG"
              fi
            done <<EOF
$budget_order
EOF
          fi
          budget_face=" budget=$budget_label workspace=$((before_kb / 1024))M->$((mass_kb / 1024))M budget-pruned=$budget_pruned"
        fi
      fi
      ;;
  esac
fi

# Freed blocks only leave the backend data file when the
# guest issues TRIM; an unprivileged failure is a log line,
# never a sweep failure.
if [ "$removed" -eq 1 ] && command -v fstrim >/dev/null 2>&1; then
  if fstrim -a 2>/dev/null; then
    echo "$stamp FSTRIM ok" >> "$LOG"
  else
    echo "$stamp FSTRIM unavailable (unprivileged or unsupported)" >> "$LOG"
  fi
fi

runs_kb=$(du -sk "$RUNS_DIR" 2>/dev/null | cut -f1); runs_kb=${runs_kb:-0}
arch_kb=$(du -sk "$ARCHIVE_DIR" 2>/dev/null | cut -f1); arch_kb=${arch_kb:-0}
echo "$stamp SWEEP archived=$archived pruned=$pruned staged=$staged runs=$((runs_kb / 1024))M archive=$((arch_kb / 1024))M$budget_face$held_face" >> "$LOG"

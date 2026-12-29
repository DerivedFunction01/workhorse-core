#!/usr/bin/env bash
# Venue trim dispatch — the hourly cadence half of the
# venue-form trim (owner ruling, 2026-11-26: the same
# trim system maintains both local venues' disk on the
# same automatic cadence, no manual ask). Dispatches the
# venue-trim runner job to each local venue, waits for
# each pass inside a bound, and prints each venue's
# report as this job's own output: per-surface
# before/after counts and every act line, so an over-cap
# venue is visible in the pass record the hour it
# happens. A venue that cannot be reached or whose pass
# ends partial is named (VENUE-TRIM-DISPATCH-FAILED /
# VENUE-TRIM-REPORT-MISSING, or the report's own non-zero
# VENUE-TRIM-EXIT) and this script ends partial (3) —
# a silent exemption is the defect this system exists to
# remove. Each launch is attempted twice (a transient
# transport window must not cost the whole hour), and a
# launch that still fails prints the runner's own output
# under the FAILED line, so the record names the cause.
# Every target carries a priced budget across its launch
# attempts, its wait, and its report reads: a venue whose
# transport does not answer is skipped inside its price
# and named VENUE-TRIM-UNMEASURED, so the run completes
# inside its own bound with every leg accounted.
#
# Exit codes: 0 = both venues trimmed and at cap;
# 3 = partial (a venue unreachable, unreported, or its
# pass partial).
set -uo pipefail

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=paths.sh
. "$OPS_DIR/paths.sh"
export PATH="$SCHED_PATH"
REPO_ROOT="$(cd "$OPS_DIR/../../.." && pwd)"
VENUE_RUN="$REPO_ROOT/pipeline/venue/bin/venue-run"
# The report read rides the runner's own SSH transport.
# The identity is a deployment binding, never a literal
# in tracked code: the env override wins; the default
# derives from the workspace root the paths spine
# provides — the venue keypair lives in the workspace's
# own key home (.keys/id_ed25519_venue, the same identity
# the lease config names for both local targets). The
# home .ssh pair is not authorized on the venue
# containers; a read riding it fails auth and, stderr
# discarded, reads as an empty report (the 2026-12-07
# 17:22Z REPORT-MISSING).
SSH_IDENTITY="${VENUE_TRIM_SSH_IDENTITY:-$SCHED_WS_ROOT/.keys/id_ed25519_venue}"
SSH_KNOWN_HOSTS="$(dirname "$SSH_IDENTITY")/known_hosts_venue"

# The dispatch set — runner job, ssh port, venue label per
# line — is deployment data: it lives in the untracked
# targets file beside this script (venue-trim-targets.txt,
# seeded from the tracked venue-trim-targets.example.txt),
# never as literals in tracked code. VENUE_TRIM_TARGETS
# names another file. Absent targets file: refuse by name
# — there is no built-in venue set.
TARGETS_FILE="${VENUE_TRIM_TARGETS:-$OPS_DIR/venue-trim-targets.txt}"
if [ ! -f "$TARGETS_FILE" ]; then
  echo "venue-trim-dispatch: no targets file at $TARGETS_FILE (copy venue-trim-targets.example.txt there and supply this deployment's venues)" >&2
  exit 3
fi

partial=0

# The per-target budget, in seconds (env-overridable for
# specimens). Priced from the measured faces: a healthy
# on-venue pass takes seconds and a loaded birth leg
# minutes, so 600 carries a live target whole; two dead
# targets at full price still complete inside the job's
# 1800s bound.
TARGET_BUDGET_S="${VENUE_TRIM_TARGET_BUDGET_S:-600}"

dispatch() {
  # $1 = runner job, $2 = ssh port, $3 = venue label.
  # The launch is attempted twice, 30s apart: a launch
  # rides the venue transport, whose post-restart
  # credential churn fails individual attempts in windows
  # of minutes (the 2026-12-07 12:22Z run lost the whole
  # hour to one such window on a single attempt). A final
  # failure prints the runner's own output under the
  # FAILED line — a failure with no cause in the record
  # is the evidence gap this form exists to close.
  local out run_id report attempt deadline remaining rc
  local job_name="$1" venue_label="$3"
  deadline=$((SECONDS + TARGET_BUDGET_S))
  unmeasured() {
    echo "VENUE-TRIM-UNMEASURED venue=$venue_label job=$job_name"
    partial=3
  }
  out=""
  for attempt in 1 2; do
    remaining=$((deadline - SECONDS))
    if [ "$remaining" -le 0 ]; then
      unmeasured
      return
    fi
    out="$(timeout --kill-after=15 "${remaining}s" \
      "$VENUE_RUN" "$1" --detach 2>&1)"
    rc=$?
    if [ "$rc" = 0 ]; then
      break
    fi
    if [ "$rc" = 124 ]; then
      unmeasured
      return
    fi
    [ "$attempt" = 1 ] && sleep "${VENUE_TRIM_RETRY_PAUSE:-30}"
  done
  run_id="$(printf %s "$out" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("run_id",""))' 2>/dev/null)"
  if [ -z "$run_id" ]; then
    echo "VENUE-TRIM-DISPATCH-FAILED venue=$3 job=$1"
    printf %s "$out" | grep -v '^$' | tail -3 | \
      sed 's/^/  dispatch-output: /'
    partial=3
    return
  fi
  remaining=$((deadline - SECONDS))
  if [ "$remaining" -le 0 ]; then
    unmeasured
    return
  fi
  timeout --kill-after=15 "$((remaining + 30))s" \
    "$VENUE_RUN" --wait "$run_id" --max="$remaining" \
    >/dev/null 2>&1 || true
  remaining=$((deadline - SECONDS))
  if [ "$remaining" -le 0 ]; then
    unmeasured
    return
  fi
  report=""
  for attempt in 1 2; do
    report="$(ssh -p "$2" -i "$SSH_IDENTITY" \
      -o UserKnownHostsFile="$SSH_KNOWN_HOSTS" \
      -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 \
      agent@127.0.0.1 "cat runs/$run_id/trim-report.txt" 2>/dev/null)"
    [ -n "$report" ] && break
    [ "$attempt" = 1 ] && sleep "${VENUE_TRIM_RETRY_PAUSE:-10}"
  done
  if [ -z "$report" ]; then
    echo "VENUE-TRIM-REPORT-MISSING venue=$3 run=$run_id"
    partial=3
    return
  fi
  echo "== venue $3 run $run_id:"
  printf '%s\n' "$report"
  case "$report" in
    *"VENUE-TRIM-EXIT rc=0"*) : ;;
    *) partial=3 ;;
  esac
}

while read -r job port label _rest; do
  case "$job" in ''|\#*) continue ;; esac
  dispatch "$job" "$port" "$label"
done < "$TARGETS_FILE"
exit "$partial"

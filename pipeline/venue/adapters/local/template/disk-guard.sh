#!/bin/bash
# Host-side guard for the instance's total disk budget: the sum of
# the instance's whole footprint against the assigned cap (WARN and
# STOP thresholds from the instance .env). The STOP act prices the
# host drive's own free space beside the budget: the stop protects
# the host drive, so a budget crossing with the host drive standing
# clear warns and defers to the estate trim loop (the compact's
# owner), and a stop that fires latches and is recovered by this
# guard itself when the emergency clears. The footprint is the
# instance folder PLUS the container backend's data file where the
# backend keeps one: on the WSL / Docker Desktop backend the
# containers' writable layers — the job trees included — live in
# docker_data.vhdx, outside the folder, and `docker system df`
# under-reports that estate by orders of magnitude (it accounts
# live objects, not the physical file: specimen 2026-12-12 (larger local host),
# system df 1.768 GB against a 701.9 GB vhdx, while the guard
# watched only the folder and the host drive filled past the
# allowance). setup.sh writes the backend data file's path into
# the instance .env (DISK_GUARD_VHDX) when it finds one; with no
# path configured the measure is the folder alone, the form for
# backends whose storage stands inside the folder.
# Cron: */15 * * * *  <instance>/disk-guard.sh
set -u
# Argument surface: none. This is the vendored
# refuse-any-argument guard of the unified argv
# contract (contract home: pipeline/platform/argv.py;
# bash adapter: argv.sh in the same home) — vendored,
# not sourced, because setup.sh copies this file OUT
# of the checkout into the instance directory, where
# no adapter stands beside it. Any argument is a usage
# refusal (exit 2); --help prints usage. Sync
# obligation: if the contract's no-argument guard form
# changes in argv.sh, this block changes with it.
if [ $# -gt 0 ]; then
  case "$1" in
    --help|-h)
      echo "usage: disk-guard.sh"
      exit 0
      ;;
    *)
      echo "disk-guard: unexpected argument: $1" >&2
      echo "usage: disk-guard.sh" >&2
      exit 2
      ;;
  esac
fi
DIR="$(cd "$(dirname "$0")" && pwd)"
# Thresholds come from the instance .env when present (cron does not
# inherit the shell env setup.sh wrote them for).
if [ -f "$DIR/.env" ]; then
  DISK_WARN_GB="${DISK_WARN_GB:-$(grep -oP '^DISK_WARN_GB=\K.+' "$DIR/.env" || true)}"
  DISK_STOP_GB="${DISK_STOP_GB:-$(grep -oP '^DISK_STOP_GB=\K.+' "$DIR/.env" || true)}"
  DISK_GUARD_VHDX="${DISK_GUARD_VHDX:-$(grep -oP '^DISK_GUARD_VHDX=\K.+' "$DIR/.env" || true)}"
  DISK_HOST_MARGIN_GB="${DISK_HOST_MARGIN_GB:-$(grep -oP '^DISK_HOST_MARGIN_GB=\K.+' "$DIR/.env" || true)}"
  DISK_GUARD_HOST_DIR="${DISK_GUARD_HOST_DIR:-$(grep -oP '^DISK_GUARD_HOST_DIR=\K.+' "$DIR/.env" || true)}"
fi
WARN_GB="${DISK_WARN_GB:-120}"
STOP_GB="${DISK_STOP_GB:-128}"
HOST_MARGIN_GB="${DISK_HOST_MARGIN_GB:-10}"
HOST_DIR="${DISK_GUARD_HOST_DIR:-/mnt/c}"
LOG="$DIR/disk-guard.log"
STATE="$DIR/disk-guard.state"

folder_kb=$(du -sk "$DIR" 2>/dev/null | cut -f1); folder_kb=${folder_kb:-0}
# The backend data file's physical size is the host truth for
# the container estate: the file's length is its allocated
# footprint, including blocks freed inside the guest but not
# yet reclaimed by compaction — the allowance binds what the
# host actually carries, not what the guest accounts.
vhdx_kb=0
vhdx_face="none"
if [ -n "${DISK_GUARD_VHDX:-}" ]; then
  vhdx_face=""
  for vhdx_path in $DISK_GUARD_VHDX; do
    if [ -f "$vhdx_path" ]; then
      vhdx_bytes=$(stat -c %s "$vhdx_path" 2>/dev/null || echo 0)
      vhdx_kb=$(( vhdx_kb + vhdx_bytes / 1024 ))
      vhdx_face="${vhdx_face}${vhdx_path##*/} "
    else
      vhdx_face="${vhdx_face}missing:${vhdx_path##*/} "
    fi
  done
fi
total_kb=$(( folder_kb + vhdx_kb ))
total_gb=$(( total_kb / 1024 / 1024 ))
stamp=$(date -Is)

# The stop protects the HOST DRIVE, so it prices the host
# drive's own free space (the drvfs read is the host
# volume's real face, unlike the distro filesystem's).
# A budget crossing with the host drive standing clear is
# the estate loop's ground — it owns the compact that
# shrinks the data file — and reads WARN here, never a
# stop: a stop on the budget alone fired every pass
# against a shared backend file charged to one instance,
# and nothing in this guard ever started the venue back
# (local-aux, 2026-12-14: the venue-host stopped gracefully
# on this cron's cadence all day, the trim loop restarting
# it into the next stop). Where the host read does not
# stand (no drvfs mount), the budget form governs alone.
host_free_gb=""
if [ -d "$HOST_DIR" ]; then
  host_free_kb=$(df -k "$HOST_DIR" 2>/dev/null | awk 'NR==2 {print $4}')
  [ -n "$host_free_kb" ] && host_free_gb=$(( host_free_kb / 1024 / 1024 ))
fi
host_emergency=1
if [ -n "$host_free_gb" ] && [ "$host_free_gb" -gt "$HOST_MARGIN_GB" ]; then
  host_emergency=0
fi

latched=0
[ -f "$STATE" ] && latched=1

if [ "$total_gb" -ge "$STOP_GB" ] && [ "$host_emergency" -eq 1 ]; then
  # The stop latches: it fires once per standing
  # emergency, and the guard that stopped the venue is
  # the guard that starts it when the emergency clears —
  # a one-way stopper leaves the venue down for whatever
  # other actor happens by.
  if [ "$latched" -eq 0 ]; then
    echo "$stamp STOP folder=${folder_kb}K vhdx=${vhdx_kb}K (${vhdx_face}) total=${total_gb}G >= ${STOP_GB}G host_free=${host_free_gb:-na}G" >> "$LOG"
    (cd "$DIR" && docker compose stop ubuntu) >> "$LOG" 2>&1
    echo "stopped_epoch=$(date +%s)" > "$STATE"
  fi
elif [ "$total_gb" -ge "$STOP_GB" ]; then
  echo "$stamp WARN folder=${folder_kb}K vhdx=${vhdx_kb}K (${vhdx_face}) total=${total_gb}G >= ${STOP_GB}G host_free=${host_free_gb}G stop=deferred-to-estate-loop" >> "$LOG"
elif [ "$total_gb" -ge "$WARN_GB" ]; then
  echo "$stamp WARN folder=${folder_kb}K vhdx=${vhdx_kb}K (${vhdx_face}) total=${total_gb}G >= ${WARN_GB}G" >> "$LOG"
fi

if [ "$latched" -eq 1 ] && { [ "$total_gb" -lt "$WARN_GB" ] || [ "$host_emergency" -eq 0 ]; }; then
  echo "$stamp RECOVER total=${total_gb}G host_free=${host_free_gb:-na}G" >> "$LOG"
  (cd "$DIR" && docker compose up -d ubuntu) >> "$LOG" 2>&1
  rm -f "$STATE"
fi

#!/bin/bash
# Host-side hard reset for a local venue (owner
# ruling, settled 2026-12-07): the wipe boundary is
# the host compute folder — the venue's install
# target — removed entire, and the venue returns as
# a completely new fresh container from its image.
# The trims (disk guard, runs guard, venue trim)
# are the between-resets backstop, not the
# discipline.
#
# This script lives in the reset kit
# (the per-venue reset-kit directory), planted by setup.sh at
# every install and standing OUTSIDE the folder it
# removes. The kit carries everything the return
# needs: a runnable snapshot of the install
# (setup.sh + template + argv.sh in their repo
# layout), the recorded install values, and the
# plant secrets — so the fresh venue re-plants
# through the ordinary install form, not a backup.
# Uncollected run records and results die with the
# folder; that loss is the ruling's own term, and
# the kit's stamp and log are the cause of record.
#
# Acts, in order: guards (an incomplete kit aborts
# before any teardown — a fresh venue planted with
# no authorized key is a locked door); the venue's
# containers down (every process the runner sent
# dies with its container); the workspace unmounted
# and its fstab line removed; the compute folder
# removed entire; setup re-run from the kit with
# the recorded values; the stamp written.
#
# Cadence: RESET_EVERY_DAYS in the kit's reset.conf
# — formed armed at the stated value (3) by setup;
# the owner edits the conf to change the cadence or
# stand the discipline down. The host crontab runs
# the no-argument form hourly; it fires when the
# stamp stands older than the cadence. --fire resets
# now; --plan prints the boundary and the acts,
# touching nothing.
set -u
# Argument surface: [--due | --fire | --plan]. The
# declared-surface form of the unified argv contract
# (contract home: pipeline/platform/argv.py; bash
# adapter: argv.sh in the same home), written out
# here because the kit is a standalone plant: no
# checkout stands beside it. An unknown argument is
# a usage refusal (exit 2); --help prints usage.
MODE="--due"
if [ $# -gt 1 ]; then
  echo "usage: reset.sh [--due | --fire | --plan]" >&2
  exit 2
fi
if [ $# -eq 1 ]; then
  case "$1" in
    --due|--fire|--plan) MODE="$1" ;;
    --help|-h) echo "usage: reset.sh [--due | --fire | --plan]"; exit 0 ;;
    *)
      echo "reset-kit: unexpected argument: $1" >&2
      echo "usage: reset.sh [--due | --fire | --plan]" >&2
      exit 2
      ;;
  esac
fi

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SETUP_SNAPSHOT="$KIT/repo/pipeline/venue/adapters/local/setup.sh"
STAMP="$KIT/last-reset.epoch"
LOG="$KIT/reset.log"
# shellcheck disable=SC1091
[ -f "$KIT/values.env" ] && . "$KIT/values.env"
# shellcheck disable=SC1091
[ -f "$KIT/reset.conf" ] && . "$KIT/reset.conf"
TARGET="${TARGET:-}"
EVERY_DAYS="${RESET_EVERY_DAYS:-}"

log_line() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $1" >> "$LOG"; }

due_state() {
  case "$EVERY_DAYS" in
    ""|0|*[!0-9]*) echo "off"; return ;;
  esac
  if [ ! -f "$STAMP" ]; then echo "due"; return; fi
  local last now age_days
  last="$(cat "$STAMP" 2>/dev/null || echo 0)"
  now="$(date +%s)"
  age_days=$(( (now - last) / 86400 ))
  if [ "$age_days" -ge "$EVERY_DAYS" ]; then echo "due"; else echo "not-due $age_days"; fi
}

guard_problems() {
  [ -n "$TARGET" ] || echo "no TARGET recorded in values.env"
  [ "$TARGET" != "/" ] || echo "TARGET is the filesystem root"
  [ "$TARGET" != "$KIT" ] || echo "TARGET is the reset kit itself"
  [ -f "$SETUP_SNAPSHOT" ] || echo "the kit's setup snapshot is missing"
  [ -s "$KIT/authorized_keys" ] || echo "the kit's authorized_keys is missing or empty — the fresh venue would be unreachable"
  [ -f "$KIT/.env" ] || echo "the kit's .env (tailscale auth) is missing"
}

if [ "$MODE" = "--plan" ]; then
  echo "reset-kit plan: kit=$KIT target=${TARGET:-<unset>} due=$(due_state) every_days=${EVERY_DAYS:-unset}"
  echo "acts: compose down -> unmount workspace -> drop fstab line -> rm -rf target -> setup from kit snapshot"
  echo "guards: $(guard_problems | paste -sd'; ' - || true)"
  exit 0
fi

if [ "$MODE" = "--due" ]; then
  case "$(due_state)" in
    off) log_line "RESET-SKIP reason=off"; exit 0 ;;
    not-due*) log_line "RESET-SKIP reason=not-due age=$(due_state | cut -d' ' -f2) every=$EVERY_DAYS"; exit 0 ;;
  esac
fi

PROBLEMS="$(guard_problems)"
if [ -n "$PROBLEMS" ]; then
  log_line "RESET-ABORT problems=$PROBLEMS"
  echo "reset-kit: refusing to tear down: $PROBLEMS" >&2
  exit 1
fi

# KILL — the venue's containers down; every process
# the runner sent dies with its container.
if [ -f "$TARGET/docker-compose.yml" ]; then
  (cd "$TARGET" && docker compose down -v) || docker rm -f venue-host agent-tailscale || true
else
  docker rm -f venue-host agent-tailscale || true
fi
# UNMOUNT + fstab: the workspace image's loop mount
# must release before the folder can go.
if mountpoint -q "$TARGET/workspace" 2>/dev/null; then
  if [ "$(id -u)" = "0" ]; then umount "$TARGET/workspace" || exit 1; else sudo umount "$TARGET/workspace" || exit 1; fi
fi
if [ -w /etc/fstab ]; then
  sed -i "\|$TARGET/workspace.img|d" /etc/fstab || true
fi
# WIPE — the compute folder, entire.
rm -rf "$TARGET"
# RETURN — a fresh container from the image, through
# the ordinary install with the recorded values.
# shellcheck disable=SC1091
. "$KIT/.env"
GH_FLAG=()
[ -s "$KIT/id_venue" ] && GH_FLAG=(--github-key-file "$KIT/id_venue")
TS_OAUTH_CLIENT_ID="${TS_OAUTH_CLIENT_ID:-}" \
TS_OAUTH_CLIENT_SECRET="${TS_OAUTH_CLIENT_SECRET:-}" \
TS_TAG="${TS_TAG:-}" \
  bash "$SETUP_SNAPSHOT" \
  --target "$TARGET" --name "${VENUE_NAME:-}" \
  --cpus "${CPUS:-4}" --mem "${MEM:-8g}" --pids "${PIDS:-4096}" \
  --workspace-gb "${WORKSPACE_GB:-96}" --total-gb "${TOTAL_GB:-128}" \
  --authorized-key "$(cat "$KIT/authorized_keys")" \
  "${GH_FLAG[@]}" --yes
date +%s > "$STAMP"
log_line "RESET-FIRED mode=$MODE target=$TARGET container=$(docker ps -q -f name=venue-host | head -1)"
echo "reset-kit: fired target=$TARGET"
exit 0

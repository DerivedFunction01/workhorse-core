#!/usr/bin/env bash
# Owner-side trim for a local venue, run from Git Bash on
# Windows — OUTSIDE WSL, on purpose (owner's form,
# 2026-12-12): when Docker/WSL dies from consuming the
# disk, an in-WSL trimmer dies with it; this script stands
# on the Windows side and still sees the whole estate. It
# wraps the same acts as the kit's in-form trim
# (template/trim-vhdx.sh) from the other side of the glass:
#
#   1. MEASURE — the backend data files' physical sizes:
#      Docker Desktop's docker_data.vhdx and the WSL
#      distro's own ext4.vhdx (the instance folder the
#      guard logs lives inside that one, so compacting it
#      IS the folder's trim from this side). Both are
#      found by glob under the user's profile; HOST_TRIM_
#      VHDX names extra files, one per line is not needed —
#      space-separated, Git Bash paths.
#   2. ACT — at or past HOST_TRIM_TRIGGER_GB (default 120)
#      on either file, or whenever the stack reads crashed
#      or stopped (Docker Desktop absent, WSL down, or the
#      engine unreachable): shut Docker/WSL down cleanly,
#      compact each file (Optimize-VHD when the Hyper-V
#      module stands, else diskpart's compact vdisk), then
#      restart Docker Desktop, wait for the engine, and
#      bring the venue stack back up in its instance dir.
#   3. LOG — host-trim.log beside this script, guard-style:
#      CHECK / DEFER / TRIM-BEGIN / COMPACT / TRIM-END /
#      RECOVER lines with each file's size before and
#      after. The shrink is read from the files themselves.
#
# Run forms (one script, his choice):
#   host-trim.sh --once          one measure (+ act if due)
#   host-trim.sh --loop [mins]   repeat the check (default
#                                15) in this Git Bash window
#   Task Scheduler: program bash.exe of the Git Bash
#   install, arguments this script's path + --once, every
#   15 minutes, "run with highest privileges" (compaction
#   needs elevation; an interactive run takes the UAC
#   prompt at act time).
#
# Config (environment): HOST_TRIM_TRIGGER_GB,
# HOST_TRIM_DISTRO (the venue's WSL distro name; default:
# the first listed by wsl -l -q), HOST_TRIM_INSTANCE
# (the instance dir inside the distro, default ~/instance),
# HOST_TRIM_VHDX (extra data files to measure/compact).
set -u

MODE="once"
INTERVAL_MIN=15
case "${1:-}" in
  --once) MODE="once" ;;
  --loop) MODE="loop"; INTERVAL_MIN="${2:-15}" ;;
  --help|-h)
    echo "usage: host-trim.sh [--once | --loop [minutes]]"
    exit 0
    ;;
  "") MODE="once" ;;
  *)
    echo "host-trim: unexpected argument: $1" >&2
    echo "usage: host-trim.sh [--once | --loop [minutes]]" >&2
    exit 2
    ;;
esac

DIR="$(cd "$(dirname "$0")" && pwd)"
LOG="$DIR/host-trim.log"
TRIGGER_GB="${HOST_TRIM_TRIGGER_GB:-120}"
# The venue instance lives in the WSL distro; its path
# there, for the stack restart:
INSTANCE_WSL="${HOST_TRIM_INSTANCE_WSL:-~/instance}"

log() { echo "$(date -Is) $*" >> "$LOG"; }
say() { echo "$*"; log "$*"; }

winpath() { cygpath -w "$1"; }

discover_vhdx() {
  local found=""
  local p
  for p in /c/Users/*/AppData/Local/Docker/wsl/disk/docker_data.vhdx \
           /c/Users/*/AppData/Local/Packages/*Ubuntu*/LocalState/ext4.vhdx \
           /c/Users/*/AppData/Local/Packages/*Debian*/LocalState/ext4.vhdx; do
    [ -f "$p" ] && found="$found $p"
  done
  if [ -n "${HOST_TRIM_VHDX:-}" ]; then
    found="$found $HOST_TRIM_VHDX"
  fi
  echo "$found"
}

size_gb() { local b; b=$(stat -c %s "$1" 2>/dev/null || echo 0); echo $(( b / 1024 / 1024 / 1024 )); }
size_b() { stat -c %s "$1" 2>/dev/null || echo 0; }

distro() {
  if [ -n "${HOST_TRIM_DISTRO:-}" ]; then
    echo "$HOST_TRIM_DISTRO"
    return
  fi
  wsl.exe -l -q 2>/dev/null | tr -d '\0\r' | head -1
}

stack_state() {
  # up | stopped | crashed — docker desktop process, wsl
  # state, and the engine's own answer, in that order.
  if ! tasklist.exe 2>/dev/null | grep -qi "Docker Desktop"; then
    echo "stopped"
    return
  fi
  local d; d=$(distro)
  if [ -z "$d" ]; then
    echo "stopped"
    return
  fi
  if timeout 30 wsl.exe -d "$d" -- docker info >/dev/null 2>&1; then
    echo "up"
  else
    echo "crashed"
  fi
}

compact_one() {
  # $1 = Git Bash path of the vhdx. Compaction needs the
  # file released (WSL shut down — the caller did) and
  # elevation on the Windows side.
  local p="$1" w; w=$(winpath "$p")
  if powershell.exe -NoProfile -Command "if (Get-Command Optimize-VHD -ErrorAction SilentlyContinue) { Optimize-VHD -Path '$w' -Mode Full; exit 0 } else { exit 3 }" >> "$LOG" 2>&1; then
    log "COMPACT optimize-vhd ok $p"
    return 0
  fi
  local dp="$DIR/.host-trim-diskpart.txt"
  {
    echo "select vdisk file=\"$w\""
    echo "attach vdisk readonly"
    echo "compact vdisk"
    echo "detach vdisk"
    echo "exit"
  } > "$dp"
  powershell.exe -NoProfile -Command "Start-Process diskpart -ArgumentList '/s \"$(winpath "$dp")\"' -Verb RunAs -Wait" >> "$LOG" 2>&1 || true
  rm -f "$dp"
  log "COMPACT diskpart attempted (fallback) $p"
}

one_pass() {
  local files; files=$(discover_vhdx)
  if [ -z "${files// /}" ]; then
    say "CHECK no vhdx found (Docker/WSL data files absent)"
    return 0
  fi
  local state; state=$(stack_state)
  local due=0 faces=""
  local p
  for p in $files; do
    local g; g=$(size_gb "$p")
    faces="$faces ${p##*/}=${g}G"
    [ "$g" -ge "$TRIGGER_GB" ] && due=1
  done
  if [ "$due" -eq 0 ] && [ "$state" = "up" ]; then
    log "CHECK ok$faces state=up trigger=${TRIGGER_GB}G"
    return 0
  fi
  local reason="threshold"
  [ "$state" != "up" ] && reason="stack $state"
  say "TRIM-BEGIN reason=$reason$faces trigger=${TRIGGER_GB}G"

  # Clean shutdown of the whole estate, from Windows.
  powershell.exe -NoProfile -Command "Stop-Process -Name 'Docker Desktop' -Force -ErrorAction SilentlyContinue" >> "$LOG" 2>&1 || true
  wsl.exe --shutdown >> "$LOG" 2>&1 || true
  sleep 5

  local before after
  for p in $files; do
    before=$(size_b "$p")
    compact_one "$p"
    after=$(size_b "$p")
    say "COMPACTED ${p##*/} size=${after}B (was ${before}B, shrink $(( (before - after) / 1024 / 1024 ))M)"
  done

  # Restart: Docker Desktop, engine wait, venue stack.
  powershell.exe -NoProfile -Command "Start-Process 'C:\\Program Files\\Docker\\Docker\\Docker Desktop.exe'" >> "$LOG" 2>&1 || true
  local d; d=$(distro)
  local i
  for i in $(seq 1 30); do
    if [ -n "$d" ] && timeout 30 wsl.exe -d "$d" -- docker info >/dev/null 2>&1; then
      break
    fi
    sleep 10
  done
  if [ -n "$d" ]; then
    timeout 120 wsl.exe -d "$d" -- bash -c "cd $INSTANCE_WSL && docker compose up -d" >> "$LOG" 2>&1 || true
  fi
  say "TRIM-END state=$(stack_state)"
}

if [ "$MODE" = "loop" ]; then
  say "LOOP start interval=${INTERVAL_MIN}m trigger=${TRIGGER_GB}G"
  while true; do
    one_pass
    sleep $(( INTERVAL_MIN * 60 ))
  done
else
  one_pass
fi

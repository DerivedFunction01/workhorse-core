#!/bin/bash
# Host-side trim for the backend data file (docker_data.vhdx):
# the companion the disk guard never had. The guard measures
# the vhdx's physical size and stops the venue at the cap —
# but a vhdx never shrinks when the guest frees blocks, so
# once ordinary work grows the file past the cap the guard
# becomes a permanent stopper (specimen MSI 2026-12-12:
# 172G file against a 128G cap, the container stopped every
# 15 minutes while the guest inside stood nearly empty).
# This leg is the trimmer the owner ordered in its place:
# when the file stands at or past TRIM_TRIGGER_GB (default
# the guard's WARN line, always below STOP) it compacts the
# file back to the guest's live size and restarts the stack,
# so trimming happens before the cap trips instead of by
# container stop after it.
#
# The act, in order: stop the compose stack; stop Docker
# Desktop and shut WSL down so the file is released; compact
# from Windows (Optimize-VHD when the Hyper-V module stands,
# else diskpart's compact vdisk); restart Docker Desktop;
# wait for the engine; bring the stack back up. Every step
# is one line in trim-vhdx.log with the file's size before
# and after — the shrink is the proof, read from the file
# itself, never from the guest's accounting.
#
# While job trees are live (any run dir under the container's
# runs root with writes inside the last TRIM_LIVE_MINUTES)
# the leg defers and logs DEFER — a compact never kills a
# running job's venue from under it. The guard's STOP stays
# the backstop for a file that crosses the cap with jobs
# live; on the next pass after that stop the stack stands
# stopped, no trees are live, and this leg compacts and
# restarts it — the stop becomes one trim cycle, not a loop.
# Cron: 7-59/15 * * * *  <instance>/trim-vhdx.sh (offset from
# the guard's */15 so the guard's face for the quarter is
# already written when the trim reads the same faces).
set -u
# Argument surface: none. Vendored refuse-any-argument guard
# of the unified argv contract (contract home:
# pipeline/platform/argv.py; bash adapter: argv.sh in the
# same home) — vendored, not sourced, because setup.sh
# copies this file OUT of the checkout into the instance
# directory. Any argument is a usage refusal (exit 2);
# --help prints usage.
if [ $# -gt 0 ]; then
  case "$1" in
    --help|-h)
      echo "usage: trim-vhdx.sh"
      exit 0
      ;;
    *)
      echo "trim-vhdx: unexpected argument: $1" >&2
      echo "usage: trim-vhdx.sh" >&2
      exit 2
      ;;
  esac
fi
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$DIR/.env" ]; then
  DISK_STOP_GB="${DISK_STOP_GB:-$(grep -oP '^DISK_STOP_GB=\K.+' "$DIR/.env" || true)}"
  DISK_WARN_GB="${DISK_WARN_GB:-$(grep -oP '^DISK_WARN_GB=\K.+' "$DIR/.env" || true)}"
  DISK_GUARD_VHDX="${DISK_GUARD_VHDX:-$(grep -oP '^DISK_GUARD_VHDX=\K.+' "$DIR/.env" || true)}"
  TRIM_TRIGGER_GB="${TRIM_TRIGGER_GB:-$(grep -oP '^TRIM_TRIGGER_GB=\K.+' "$DIR/.env" || true)}"
fi
STOP_GB="${DISK_STOP_GB:-128}"
TRIGGER_GB="${TRIM_TRIGGER_GB:-${DISK_WARN_GB:-$((STOP_GB - 8))}}"
LIVE_MINUTES="${TRIM_LIVE_MINUTES:-15}"
LOG="$DIR/trim-vhdx.log"
stamp=$(date -Is)

# No backend data file configured: this backend's storage
# stands inside the instance folder and the guard's measure
# is the whole story — nothing to compact.
[ -n "${DISK_GUARD_VHDX:-}" ] || exit 0

vhdx_path=""
vhdx_bytes=0
for p in $DISK_GUARD_VHDX; do
  if [ -f "$p" ]; then
    b=$(stat -c %s "$p" 2>/dev/null || echo 0)
    if [ "$b" -gt "$vhdx_bytes" ]; then
      vhdx_bytes=$b
      vhdx_path=$p
    fi
  fi
done
[ -n "$vhdx_path" ] || exit 0
vhdx_gb=$(( vhdx_bytes / 1024 / 1024 / 1024 ))
if [ "$vhdx_gb" -lt "$TRIGGER_GB" ]; then
  exit 0
fi

# Live job trees bar the act: a run dir with fresh writes is
# a job in flight, and a compact stops its venue.
live=0
if (cd "$DIR" && docker compose ps --status running -q ubuntu >/dev/null 2>&1); then
  fresh=$(cd "$DIR" && docker compose exec -T ubuntu \
    find "$HOME/runs" -maxdepth 2 -type f \
    -newermt "-${LIVE_MINUTES} minutes" -print -quit 2>/dev/null || true)
  [ -n "$fresh" ] && live=1
fi
if [ "$live" -eq 1 ]; then
  echo "$stamp DEFER vhdx=${vhdx_gb}G >= trigger ${TRIGGER_GB}G, job trees live" >> "$LOG"
  exit 0
fi

echo "$stamp TRIM-BEGIN vhdx=${vhdx_path} size=${vhdx_bytes}B (${vhdx_gb}G) trigger=${TRIGGER_GB}G stop=${STOP_GB}G" >> "$LOG"
(cd "$DIR" && docker compose stop ubuntu) >> "$LOG" 2>&1 || true

PS="${TRIM_PS_EXE:-/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe}"
WSL="${TRIM_WSL_EXE:-/mnt/c/Windows/System32/wsl.exe}"
win_path=$(echo "$vhdx_path" | sed -e 's|^/mnt/\([a-z]\)/|\U\1:\\|' -e 's|/|\\|g')
if [ -x "$PS" ]; then
  "$PS" -NoProfile -Command "Stop-Process -Name 'Docker Desktop' -Force -ErrorAction SilentlyContinue" >> "$LOG" 2>&1 || true
  [ -x "$WSL" ] && "$WSL" --shutdown >> "$LOG" 2>&1 || true
  sleep 5
  if "$PS" -NoProfile -Command "if (Get-Command Optimize-VHD -ErrorAction SilentlyContinue) { Optimize-VHD -Path '$win_path' -Mode Full; exit 0 } else { exit 3 }" >> "$LOG" 2>&1; then
    echo "$stamp COMPACT optimize-vhd ok" >> "$LOG"
  else
    dp_script="$DIR/.trim-diskpart.txt"
    {
      echo "select vdisk file=\"$win_path\""
      echo "attach vdisk readonly"
      echo "compact vdisk"
      echo "detach vdisk"
      echo "exit"
    } > "$dp_script"
    win_script=$(echo "$dp_script" | sed -e 's|^/mnt/\([a-z]\)/|\U\1:\\|' -e 's|/|\\|g')
    "$PS" -NoProfile -Command "Start-Process diskpart -ArgumentList '/s \"$win_script\"' -Verb RunAs -Wait" >> "$LOG" 2>&1 || true
    rm -f "$dp_script"
    echo "$stamp COMPACT diskpart attempted (fallback)" >> "$LOG"
  fi
  # Docker Desktop's exe rides beside the docker CLI's
  # install tree (resources/bin/docker, three levels up),
  # never a baked drive path; TRIM_DOCKER_DESKTOP_EXE
  # overrides the derivation, in the TRIM_PS_EXE form.
  dd_win="${TRIM_DOCKER_DESKTOP_EXE:-}"
  if [ -z "$dd_win" ]; then
    docker_bin=$(command -v docker || true)
    case "$docker_bin" in
      /mnt/*)
        dd_posix="$(dirname "$(dirname "$(dirname "$docker_bin")")")/Docker Desktop.exe"
        dd_win=$(echo "$dd_posix" | sed -e 's|^/mnt/\([a-z]\)/|\U\1:\\|' -e 's|/|\\|g')
        ;;
    esac
  fi
  if [ -n "$dd_win" ]; then
    "$PS" -NoProfile -Command "Start-Process '$dd_win'" >> "$LOG" 2>&1 || true
  else
    echo "$stamp RESTART-SKIPPED docker desktop exe not derivable (docker not on a mounted windows tree; set TRIM_DOCKER_DESKTOP_EXE)" >> "$LOG"
  fi
else
  echo "$stamp COMPACT-SKIPPED powershell interop absent at $PS — file NOT compacted" >> "$LOG"
fi

# Wait for the engine, then bring the stack back.
for _ in $(seq 1 30); do
  if (cd "$DIR" && docker info >/dev/null 2>&1); then
    break
  fi
  sleep 10
done
(cd "$DIR" && docker compose up -d ubuntu) >> "$LOG" 2>&1 || true

after_bytes=$(stat -c %s "$vhdx_path" 2>/dev/null || echo 0)
echo "$stamp TRIM-END vhdx size=${after_bytes}B (was ${vhdx_bytes}B, shrink $(( (vhdx_bytes - after_bytes) / 1024 / 1024 ))M)" >> "$LOG"

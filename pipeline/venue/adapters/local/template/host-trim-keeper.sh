#!/usr/bin/env bash
# host-trim-keeper — the WSL-side keeper for the
# host-trim loop. The loop's lifecycle is machinery
# end-to-end (owner ruling, 2026-12-13): no owner act
# starts, stops, restarts, or updates it. setup.sh
# plants this keeper in the instance dir and arms it
# in the distro's crontab (every 15 minutes and at
# reboot); setup's formation run is the only host act
# in the loop's life.
#
# The keeper's whole judgment is the loop's own state
# face: the loop stamps its state file on every pass,
# parked passes included, so a fresh stamp is the loop
# alive. When the stamp goes stale past the park-aware
# bound (the pass interval plus the park interval plus
# slack), or no state stands at all, the keeper re-arms
# the loop through its own --detach verb — which
# refuses to double-arm against a live recorded pid,
# so a keeper pass can never stack a second loop.
# Every act is logged, timestamped, beside the loop's
# own log in the clone.
set -u
CLONE="${1:?usage: host-trim-keeper.sh <loop-clone-path> [--force]}"
FORCE=0
[ "${2:-}" = "--force" ] && FORCE=1
SDIR="$CLONE/pipeline/venue/adapters/local"
STATE="$SDIR/host-trim.state"
CONF="$SDIR/host-trim.conf"
KLOG="$SDIR/host-trim-keeper.log"

logk() { echo "$(date -Is) $*" >> "$KLOG"; }

cfgv() {
  local v=""
  if [ -f "$CONF" ]; then
    v=$(grep -oP "^$1=\\K.*" "$CONF" 2>/dev/null | tail -1 || true)
  fi
  echo "${v:-$2}"
}

arm() {
  local bash_exe="${GIT_BASH_EXE:-}" cand
  for cand in "/mnt/c/Program Files/Git/bin/bash.exe" /mnt/c/Users/*/AppData/Local/Programs/Git/bin/bash.exe; do
    [ -n "$bash_exe" ] && break
    if [ -f "$cand" ]; then bash_exe="$cand"; break; fi
  done
  if [ -z "$bash_exe" ]; then
    logk "WARN ARM-SKIPPED reason=git-bash-not-found"
    return 1
  fi
  local win_script win_bash
  win_script=$(wslpath -w "$SDIR/host-trim.sh")
  win_bash=$(wslpath -w "$bash_exe")
  if powershell.exe -NoProfile -Command "Start-Process -FilePath '$win_bash' -ArgumentList '-c','\"$win_script\" --detach' -WindowStyle Hidden" >/dev/null 2>&1; then
    logk "INFO ARMED via=$win_bash"
  else
    logk "WARN ARM-FAILED via=$win_bash"
    return 1
  fi
}

if [ "$FORCE" = "1" ]; then
  arm
  exit 0
fi

epoch=$(grep -oP '^LAST_RUN_EPOCH=\K[0-9]+' "$STATE" 2>/dev/null | tail -1 || true)
if [ -z "$epoch" ]; then
  logk "INFO ARM reason=no-state"
  arm
  exit 0
fi
interval=$(cfgv INTERVAL_MINUTES 15)
park=$(cfgv PARK_INTERVAL_MINUTES 120)
bound=$(( (interval + park + 30) * 60 ))
age=$(( $(date +%s) - epoch ))
if [ "$age" -gt "$bound" ]; then
  logk "INFO ARM reason=stale age_s=$age bound_s=$bound"
  arm
fi
exit 0

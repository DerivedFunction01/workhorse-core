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
#
# Before that judgment, every pass carries the estate's
# currency legs (owner ruling, 2026-12-17: the loop
# automates its own cures; no cure reaches this estate
# as a manual copy act again):
#   1. CLONE SYNC — the loop's clone fast-forwards from
#      its origin when its tree stands clean, so a cure
#      landed in the tracked sources arrives here on
#      this cadence. A dirty tree, a non-clone, or a
#      failed fetch is logged and left, never forced.
#   2. PLANT REFRESH — the instance's planted machinery
#      (the disk guard, and this keeper itself) is
#      compared against the clone's current templates;
#      a differing plant is re-planted in setup's own
#      form (stage beside, chmod, rename over), so the
#      guard standing here is always the cured form the
#      clone carries. A pre-cure guard stopping the
#      venue stack on its own cadence is the defect
#      this leg exists to close.
set -u
CLONE="${1:?usage: host-trim-keeper.sh <loop-clone-path> [--force]}"
FORCE=0
[ "${2:-}" = "--force" ] && FORCE=1
SDIR="$CLONE/pipeline/venue/adapters/local"
STATE="$SDIR/host-trim.state"
CONF="$SDIR/host-trim.conf"
KLOG="$SDIR/host-trim-keeper.log"
IDIR="$(cd "$(dirname "$0")" && pwd)"
TPL="$SDIR/template"

logk() { echo "$(date -Is) $*" >> "$KLOG"; }

sync_clone() {
  [ -d "$CLONE/.git" ] || { logk "INFO CLONE-SYNC-SKIPPED reason=not-a-clone"; return 0; }
  # The loop's own runtime faces (its state file and the
  # logs) stand in this tree and move on every pass; they
  # are not dirt. Anything else modified or untracked is.
  if git -C "$CLONE" status --porcelain 2>/dev/null \
      | grep -vE 'host-trim\.(state|log)$|host-trim-keeper\.log$' \
      | grep -q .; then
    logk "INFO CLONE-SYNC-SKIPPED reason=dirty-tree"
    return 0
  fi
  if timeout 120 git -C "$CLONE" pull --ff-only origin HEAD >/dev/null 2>&1; then
    logk "INFO CLONE-SYNCED sha=$(git -C "$CLONE" rev-parse --short HEAD 2>/dev/null)"
  else
    logk "WARN CLONE-SYNC-FAILED"
  fi
}

refresh_plant() {
  # $1 = planted file name; $2 = its template in the clone;
  # $3 = setup's mode form for the plant: "sealed" (the
  # guard: chmod a-r once planted) or "runnable" (this
  # keeper: cron reads and executes it every pass).
  local name="$1" src="$2" mode="$3" dst="$IDIR/$1" stage
  [ -f "$src" ] || return 0
  if [ -f "$dst" ]; then
    # A sealed plant reads as a difference to a plain
    # compare; setup's own refresh lifts the seal to
    # read, then re-seals — the same form here, so an
    # already-current plant stands untouched.
    chmod u+r "$dst" 2>/dev/null || true
    if cmp -s "$src" "$dst"; then
      [ "$mode" = "sealed" ] && chmod a-r "$dst" 2>/dev/null
      return 0
    fi
  fi
  stage="$IDIR/.$name.stage"
  local sha
  sha=$(sha256sum "$src" 2>/dev/null | cut -c1-12)
  if cp "$src" "$stage" && chmod 700 "$stage" && mv "$stage" "$dst"; then
    if [ "$mode" = "sealed" ]; then
      chmod a-r "$dst" 2>/dev/null || true
    else
      chmod u+rx "$dst" 2>/dev/null || true
    fi
    logk "INFO REPLANTED name=$name sha=$sha"
  else
    rm -f "$stage"
    logk "WARN REPLANT-FAILED name=$name"
  fi
}

sync_clone
refresh_plant disk-guard.sh "$TPL/disk-guard.sh" sealed
refresh_plant host-trim-keeper.sh "$TPL/host-trim-keeper.sh" runnable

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

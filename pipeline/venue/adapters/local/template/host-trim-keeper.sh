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
#      A REWRITTEN origin (a sanitization pass and its
#      force-push) is this leg's own act too, under the
#      serve-resync discipline: standing modifications
#      are byte-compared against the rewritten tip,
#      what differs is preserved in a named hold and
#      reported, the rest resets clean to the tip, and
#      origin/HEAD is reset with it. No seat waits on a
#      hand resync after a rewrite.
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

runtime_face() {
  # The loop's own runtime faces (its state file and the
  # logs) stand in this tree and move on every pass; they
  # are continuity, never dirt and never a hold.
  case "$1" in
    *host-trim.state|*host-trim.log|*host-trim-keeper.log) return 0 ;;
    *) return 1 ;;
  esac
}

resync_to_tip() {
  # The serve-resync discipline, mechanized: standing
  # modifications byte-compare against the new tip —
  # equal is discard-safe, differing is preserved in a
  # named hold and reported — then the tree resets
  # clean to the tip and origin/HEAD resets with it.
  # Local-only commits are named as a hold (they stay
  # in the clone's object store); untracked files are
  # never touched; the runtime faces are set aside and
  # restored across the reset.
  local tip="$1" branch="$2" hold_dir path aside f
  hold_dir="$SDIR/resync-holds/$(date +%Y%m%dT%H%M%SZ)"
  aside="$SDIR/.resync-aside"
  rm -rf "$aside"; mkdir -p "$aside"
  for f in host-trim.state host-trim.log host-trim-keeper.log; do
    [ -f "$SDIR/$f" ] && cp "$SDIR/$f" "$aside/$f"
  done
  git -C "$CLONE" status --porcelain 2>/dev/null | while IFS= read -r line; do
    path="${line:3}"
    case "$path" in *" -> "*) path="${path##* -> }" ;; esac
    runtime_face "$path" && continue
    [ -f "$CLONE/$path" ] || continue
    if git -C "$CLONE" show "$tip:$path" 2>/dev/null | cmp -s - "$CLONE/$path"; then
      logk "INFO RESYNC-DISCARD-SAFE name=$path"
    else
      mkdir -p "$hold_dir/$(dirname "$path")"
      cp "$CLONE/$path" "$hold_dir/$path"
      logk "INFO RESYNC-HOLD name=$path hold=$hold_dir/$path"
    fi
  done
  if ! git -C "$CLONE" merge-base --is-ancestor HEAD "$tip" 2>/dev/null; then
    logk "INFO RESYNC-HOLD commits=$(git -C "$CLONE" rev-list "$tip"..HEAD 2>/dev/null | tr '\n' ' ')"
  fi
  if git -C "$CLONE" reset --hard "$tip" >/dev/null 2>&1; then
    git -C "$CLONE" symbolic-ref refs/remotes/origin/HEAD "refs/remotes/origin/$branch" 2>/dev/null || true
    for f in host-trim.state host-trim.log host-trim-keeper.log; do
      [ -f "$aside/$f" ] && cp "$aside/$f" "$SDIR/$f"
    done
    rm -rf "$aside"
    logk "INFO RESYNCED sha=$(git -C "$CLONE" rev-parse --short HEAD 2>/dev/null) tip=$branch"
  else
    logk "WARN RESYNC-FAILED tip=$branch"
  fi
}

sync_clone() {
  [ -d "$CLONE/.git" ] || { logk "INFO CLONE-SYNC-SKIPPED reason=not-a-clone"; return 0; }
  local branch tip
  branch=$(git -C "$CLONE" symbolic-ref --short HEAD 2>/dev/null || echo main)
  if ! timeout 120 git -C "$CLONE" fetch origin >/dev/null 2>&1; then
    logk "WARN CLONE-SYNC-FAILED reason=fetch"
    return 0
  fi
  tip=$(git -C "$CLONE" rev-parse "origin/$branch" 2>/dev/null) || { logk "WARN CLONE-SYNC-FAILED reason=no-remote-tip"; return 0; }
  if [ "$(git -C "$CLONE" rev-parse HEAD 2>/dev/null)" = "$tip" ]; then
    logk "INFO CLONE-SYNCED sha=$(git -C "$CLONE" rev-parse --short HEAD 2>/dev/null)"
    return 0
  fi
  if git -C "$CLONE" merge-base --is-ancestor HEAD "$tip" 2>/dev/null; then
    # Fast-forward stands open: a clean tree pulls; a
    # tree with standing modifications takes the same
    # byte-compare discipline as a rewrite.
    if git -C "$CLONE" status --porcelain 2>/dev/null \
        | grep -vE 'host-trim\.(state|log)$|host-trim-keeper\.log$' \
        | grep -q .; then
      resync_to_tip "$tip" "$branch"
    elif timeout 120 git -C "$CLONE" pull --ff-only origin HEAD >/dev/null 2>&1; then
      logk "INFO CLONE-SYNCED sha=$(git -C "$CLONE" rev-parse --short HEAD 2>/dev/null)"
    else
      logk "WARN CLONE-SYNC-FAILED reason=pull"
    fi
  else
    # No ancestry either way the ff form can use: the
    # origin history was rewritten (or this clone
    # carries local commits). The resync act decides.
    resync_to_tip "$tip" "$branch"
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

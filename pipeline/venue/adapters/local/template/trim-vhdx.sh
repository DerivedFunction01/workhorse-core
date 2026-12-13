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
#
# A compaction reclaims only blocks the guest has
# discarded, so the cycle is decided by a guest-side
# reclaim before any compact: prune the engine estate
# that carries no state (never volumes) and run the
# host's discard pass (TRIM_DISCARD_CMD, where the host
# configures one). A pass whose reclaim falls below the
# floor (TRIM_MIN_SHRINK_MB) has nothing for a compact to
# win: it logs NO-WIN and touches neither the file nor
# the stack. Consecutive no-win and no-shrink passes
# count in the state file. At the bound
# (TRIM_MAX_NOPROGRESS) the state escalates — and an
# escalation ACTS before it reports: the leg reclaims
# actively inside the guest and the backend data (dead
# containers, stale images entire, build caches, expired
# run trees past the runs guard's keep bound), discards
# again, and compacts once against that reclaim. Only a
# state that survives the escalation reclaim is
# reported upward (ESCALATION-EXHAUSTED, carrying what
# was removed and what remains) and latched: later
# passes log STAND-DOWN and exit, until an operator
# removes the state file or a below-trigger reading
# clears it. A pass that shrinks the file past the
# floor resets the count. (The unbounded form this
# replaces restarted the stack every 15 minutes at
# shrink 0, indefinitely.)
#
# The escalation's posture is clean-session
# disposability: the venue's backend data is treated
# the way a clean Colab session is treated — disposable
# state, reclaimable aggressively, because the venue's
# value is its capacity, not its accumulated contents;
# what a job needs is re-planted or re-fetched, not
# preserved. And the escalation is configuration-gated:
# TRIM_RECLAIM_SET in the instance .env names the
# reclaim faces for this venue (containers, images,
# builder, volumes, runtrees) — where it stands empty
# the escalation is inert: the bound reports the state
# (ESCALATION-NOT-CONFIGURED) and latches, and no
# aggressive act runs on an unconfigured venue. The
# ordinary cycle above the escalation is unchanged by
# either clause — conservative, volumes never pruned.
#
# Logging: if the loop logs, every line carries a
# timestamp — the cycle's own lines and the output of
# the acts it runs (piped through log_lines) alike —
# and the escalation and reclamation acts log what was
# removed, its size, and when, so cadence, duration,
# and correlation with venue symptoms read from the
# log alone.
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
  TRIM_MIN_SHRINK_MB="${TRIM_MIN_SHRINK_MB:-$(grep -oP '^TRIM_MIN_SHRINK_MB=\K.+' "$DIR/.env" || true)}"
  TRIM_MAX_NOPROGRESS="${TRIM_MAX_NOPROGRESS:-$(grep -oP '^TRIM_MAX_NOPROGRESS=\K.+' "$DIR/.env" || true)}"
  TRIM_DISCARD_CMD="${TRIM_DISCARD_CMD:-$(grep -oP '^TRIM_DISCARD_CMD=\K.+' "$DIR/.env" || true)}"
  TRIM_RUNS_KEEP_HOURS="${TRIM_RUNS_KEEP_HOURS:-$(grep -oP '^TRIM_RUNS_KEEP_HOURS=\K.+' "$DIR/.env" || true)}"
  TRIM_RECLAIM_SET="${TRIM_RECLAIM_SET:-$(grep -oP '^TRIM_RECLAIM_SET=\K.+' "$DIR/.env" || true)}"
fi
STOP_GB="${DISK_STOP_GB:-128}"
TRIGGER_GB="${TRIM_TRIGGER_GB:-${DISK_WARN_GB:-$((STOP_GB - 8))}}"
LIVE_MINUTES="${TRIM_LIVE_MINUTES:-15}"
MIN_SHRINK_MB="${TRIM_MIN_SHRINK_MB:-1024}"
MAX_NOPROGRESS="${TRIM_MAX_NOPROGRESS:-3}"
# The escalation's run-tree bound is the runs guard's
# own keep figure, mirrored — one budget, two readers.
RUNS_KEEP_HOURS="${TRIM_RUNS_KEEP_HOURS:-24}"
LOG="$DIR/trim-vhdx.log"
STATE="$DIR/trim-vhdx.state"
stamp=$(date -Is)
log_lines() {
  # If the loop logs, every line carries a timestamp —
  # the cycle's own lines (stamped at their echo) and
  # the output of the acts it runs alike, piped through
  # here — so cadence, duration, and correlation with
  # venue symptoms read from the log alone. The
  # escalation and reclamation acts log under the same
  # rule, with what was removed, its size, and when.
  local line
  while IFS= read -r line; do
    echo "$(date -Is) $line" >> "$LOG"
  done
}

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
  rm -f "$STATE"
  exit 0
fi

# No-progress accounting: the count of consecutive
# passes that won nothing, and the escalation latch.
noprogress=0
escalated=0
if [ -f "$STATE" ]; then
  noprogress=$(grep -oP '^noprogress=\K[0-9]+' "$STATE" 2>/dev/null || echo 0)
  escalated=$(grep -oP '^escalated=\K[0-9]+' "$STATE" 2>/dev/null || echo 0)
fi
if [ "$escalated" = "1" ]; then
  echo "$stamp STAND-DOWN vhdx=${vhdx_gb}G noprogress=$noprogress (escalated; an operator act or a below-trigger reading resets)" >> "$LOG"
  exit 0
fi
reclaim_mb=0
prune_mb_of() {
  # The MB figure one prune face reports, 0 when it
  # reports nothing reclaimable.
  local out mb
  out=$("$@" 2>/dev/null || true)
  mb=$(echo "$out" | grep -oP 'reclaimed space: \K[0-9.]+(GB|MB|KB|B)' | tail -1 | awk '{
    v=$0; u=v; gsub(/[0-9.]/,"",u); gsub(/[^0-9.]/,"",v)
    if (u=="GB") print int(v*1024); else if (u=="KB") print int(v/1024); else if (u=="B") print 0; else print int(v)
  }' || true)
  case "$mb" in *[!0-9]*|"") mb=0 ;; esac
  echo "$mb"
}

run_compact() {
  # The compact act itself: stop the stack, release the
  # file, compact from Windows, restart, measure. Sets
  # after_bytes and shrink_mb; the shrink is the proof.
  (cd "$DIR" && docker compose stop ubuntu) 2>&1 | log_lines || true
  PS="${TRIM_PS_EXE:-/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe}"
  WSL="${TRIM_WSL_EXE:-/mnt/c/Windows/System32/wsl.exe}"
  win_path=$(echo "$vhdx_path" | sed -e 's|^/mnt/\([a-z]\)/|\U\1:\\|' -e 's|/|\\|g')
  if [ -x "$PS" ]; then
    "$PS" -NoProfile -Command "Stop-Process -Name 'Docker Desktop' -Force -ErrorAction SilentlyContinue" 2>&1 | log_lines || true
    [ -x "$WSL" ] && "$WSL" --shutdown 2>&1 | log_lines || true
    sleep 5
    ps_out=$("$PS" -NoProfile -Command "if (Get-Command Optimize-VHD -ErrorAction SilentlyContinue) { Optimize-VHD -Path '$win_path' -Mode Full; exit 0 } else { exit 3 }" 2>&1)
    ps_rc=$?
    [ -n "$ps_out" ] && printf '%s\n' "$ps_out" | log_lines
    if [ "$ps_rc" -eq 0 ]; then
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
      "$PS" -NoProfile -Command "Start-Process diskpart -ArgumentList '/s \"$win_script\"' -Verb RunAs -Wait" 2>&1 | log_lines || true
      rm -f "$dp_script"
      echo "$stamp COMPACT diskpart attempted (fallback)" >> "$LOG"
    fi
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
      "$PS" -NoProfile -Command "Start-Process '$dd_win'" 2>&1 | log_lines || true
    else
      echo "$stamp RESTART-SKIPPED docker desktop exe not derivable (docker not on a mounted windows tree; set TRIM_DOCKER_DESKTOP_EXE)" >> "$LOG"
    fi
  else
    echo "$stamp COMPACT-SKIPPED powershell interop absent at $PS — file NOT compacted" >> "$LOG"
  fi
  for _ in $(seq 1 30); do
    if (cd "$DIR" && docker info >/dev/null 2>&1); then
      break
    fi
    sleep 10
  done
  (cd "$DIR" && docker compose up -d ubuntu) 2>&1 | log_lines || true
  after_bytes=$(stat -c %s "$vhdx_path" 2>/dev/null || echo 0)
  shrink_mb=$(( (vhdx_bytes - after_bytes) / 1024 / 1024 ))
  echo "$stamp TRIM-END vhdx size=${after_bytes}B (was ${vhdx_bytes}B, shrink ${shrink_mb}M, reclaim ${reclaim_mb}MB)" >> "$LOG"
}

escalation_reclaim() {
  # The escalation act, gated on the venue's configured
  # reclaim set: reclaim actively inside the guest and
  # the backend data — the faces TRIM_RECLAIM_SET names
  # among dead containers, stale images entire, build
  # caches, unused volumes, and expired run trees past
  # the runs guard's keep bound (a tree quiet past the
  # bound is settled by the guard's own measure) — then
  # discard, then one compact against that reclaim.
  # Returns 0 when the file ends under the trigger or
  # the compact shrank it past the floor; 1 when the
  # state survives, with the removed/remaining
  # accounting in the log as the upward report.
  if [ -z "${TRIM_RECLAIM_SET:-}" ]; then
    echo "$stamp ESCALATION-NOT-CONFIGURED vhdx=${vhdx_gb}G trigger=${TRIGGER_GB}G after $noprogress consecutive no-progress passes; aggressive reclamation is not configured on this venue (TRIM_RECLAIM_SET stands empty) — the over-threshold state is reported on this line and no aggressive act runs" >> "$LOG"
    return 1
  fi
  echo "$stamp ESCALATION-BEGIN vhdx=${vhdx_gb}G trigger=${TRIGGER_GB}G after $noprogress consecutive no-progress passes; reclaim set: $TRIM_RECLAIM_SET (clean-session disposability: the backend data is disposable state, reclaimed aggressively)" >> "$LOG"
  local c_mb=0 i_mb=0 b_mb=0 v_mb=0 t_mb=0 face
  for face in $TRIM_RECLAIM_SET; do
    case "$face" in
      containers) c_mb=$(prune_mb_of docker container prune -f) ;;
      images) i_mb=$(prune_mb_of docker image prune -a -f) ;;
      builder) b_mb=$(prune_mb_of docker builder prune -a -f) ;;
      volumes) v_mb=$(prune_mb_of docker volume prune -f) ;;
    esac
  done
  echo "$stamp ESCALATION-PRUNE containers=${c_mb}MB images=${i_mb}MB builder=${b_mb}MB volumes=${v_mb}MB" >> "$LOG"
  df_summary=$(docker system df 2>/dev/null | awk 'NR>1 {printf "%s=%s/%s ", tolower($1), $4, $3}' || true)
  echo "$stamp ESCALATION-DF vhdx=${vhdx_gb}G guest_df=$(df -h / 2>/dev/null | tail -1 | awk '{print $2"/"$3"/"$4}') docker_df: ${df_summary:-unavailable}" >> "$LOG"
  case " $TRIM_RECLAIM_SET " in
    *" runtrees "*)
      guest_script='keep_h="$1"
total=0
for root in "$HOME/runs" "$HOME/runs-archive"; do
  [ -d "$root" ] || continue
  for d in "$root"/*/; do
    [ -d "$d" ] || continue
    newest=$(find "$d" -type f -printf "%T@\n" 2>/dev/null | sort -rn | head -1 || true)
    [ -n "$newest" ] || newest=0
    now=$(date +%s)
    age_h=$(awk -v a="$now" -v b="$newest" "BEGIN {print int((a-b)/3600)}")
    if [ "$age_h" -ge "$keep_h" ]; then
      sz=$(du -sm "$d" 2>/dev/null | cut -f1 || echo 0)
      rm -rf "$d"
      total=$(( total + sz ))
    fi
  done
done
echo "$total"'
      t_mb=$(printf '%s' "$guest_script" | (cd "$DIR" && docker compose exec -T ubuntu bash -s -- "$RUNS_KEEP_HOURS") 2>/dev/null || true)
      case "$t_mb" in *[!0-9]*|"") t_mb=0 ;; esac
      ;;
  esac
  echo "$stamp ESCALATION-RUNTREES removed=${t_mb}MB (keep bound ${RUNS_KEEP_HOURS}h)" >> "$LOG"
  if [ -n "${TRIM_DISCARD_CMD:-}" ]; then
    echo "$stamp DISCARD $TRIM_DISCARD_CMD" >> "$LOG"
    eval "$TRIM_DISCARD_CMD" 2>&1 | log_lines || true
  fi
  reclaim_mb=$(( c_mb + i_mb + b_mb + v_mb + t_mb ))
  run_compact
  after_gb=$(( after_bytes / 1024 / 1024 / 1024 ))
  if [ "$after_gb" -lt "$TRIGGER_GB" ] || [ "$shrink_mb" -ge "$MIN_SHRINK_MB" ]; then
    echo "$stamp ESCALATION-RECLAIMED vhdx=${after_gb}G removed: containers=${c_mb}MB images=${i_mb}MB builder=${b_mb}MB volumes=${v_mb}MB run_trees=${t_mb}MB compact_shrink=${shrink_mb}MB" >> "$LOG"
    rm -f "$STATE"
    return 0
  fi
  df_face=$(df -h / 2>/dev/null | tail -1 | awk '{print $2"/"$3"/"$4}')
  echo "$stamp ESCALATION-EXHAUSTED vhdx=${after_gb}G remains over trigger=${TRIGGER_GB}G; removed: containers=${c_mb}MB images=${i_mb}MB builder=${b_mb}MB volumes=${v_mb}MB run_trees=${t_mb}MB compact_shrink=${shrink_mb}MB; remaining: guest_df=$df_face — this state survived real reclamation and is reported upward on this line" >> "$LOG"
  return 1
}

count_nowin() {
  noprogress=$(( noprogress + 1 ))
  if [ "$noprogress" -ge "$MAX_NOPROGRESS" ]; then
    if escalation_reclaim; then
      return 0
    fi
    printf 'noprogress=%s\nescalated=1\n' "$noprogress" > "$STATE"
  else
    printf 'noprogress=%s\nescalated=0\n' "$noprogress" > "$STATE"
  fi
}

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

# Guest-side reclaim, while the stack still stands: the
# discard pass a compaction can only win from. Volumes
# are never pruned — they can carry state. The host's
# own discard pass (TRIM_DISCARD_CMD, e.g. an fstrim
# inside the backend's distro) runs where configured;
# its output rides the log verbatim.
reclaim_mb=$(prune_mb_of docker system prune -f)
if [ -n "${TRIM_DISCARD_CMD:-}" ]; then
  echo "$stamp DISCARD $TRIM_DISCARD_CMD" >> "$LOG"
  eval "$TRIM_DISCARD_CMD" 2>&1 | log_lines || true
fi
if [ "$reclaim_mb" -lt "$MIN_SHRINK_MB" ]; then
  echo "$stamp NO-WIN vhdx=${vhdx_gb}G reclaim=${reclaim_mb}MB below floor=${MIN_SHRINK_MB}MB noprogress=$(( noprogress + 1 )); stack untouched" >> "$LOG"
  count_nowin
  exit 0
fi

df_summary=$(docker system df 2>/dev/null | awk 'NR>1 {printf "%s=%s/%s ", tolower($1), $4, $3}' || true)
echo "$stamp TRIM-BEGIN vhdx=${vhdx_path} size=${vhdx_bytes}B (${vhdx_gb}G) trigger=${TRIGGER_GB}G stop=${STOP_GB}G reclaim=${reclaim_mb}MB guest_df=$(df -h / 2>/dev/null | tail -1 | awk '{print $2"/"$3"/"$4}') docker_df: ${df_summary:-unavailable}" >> "$LOG"
run_compact
if [ "$shrink_mb" -ge "$MIN_SHRINK_MB" ]; then
  rm -f "$STATE"
else
  echo "$stamp COMPACT-NO-SHRINK shrink=${shrink_mb}MB below floor=${MIN_SHRINK_MB}MB despite reclaim=${reclaim_mb}MB noprogress=$(( noprogress + 1 ))" >> "$LOG"
  count_nowin
fi

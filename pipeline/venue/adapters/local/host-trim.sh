#!/usr/bin/env bash
# Owner-side trim for a local venue, run from Git Bash on
# Windows — OUTSIDE WSL, on purpose (owner's form,
# 2026-12-12): when Docker/WSL dies from consuming the
# disk, an in-WSL trimmer dies with it; this script stands
# on the Windows side and still sees the whole estate.
# This script is the estate's ONE trim loop (owner
# ruling): the in-WSL template form is retired, setup.sh
# installs no second loop, and any in-WSL piece this
# loop needs is invoked by it, never scheduled apart.
#
#   1. MEASURE — the backend data files' physical sizes:
#      Docker Desktop's docker_data.vhdx and the WSL
#      distro's own ext4.vhdx (the instance folder the
#      guard logs lives inside that one, so compacting it
#      IS the folder's trim from this side), plus every
#      consumer the config names.
#   2. ACT — at or past the trigger on either data file:
#      shut Docker/WSL down cleanly, compact each data
#      file (Optimize-VHD when the Hyper-V module stands,
#      else diskpart's compact vdisk), prune the named
#      consumer directories, then restart the estate. And
#      on ANY pass, an engine-down face (docker-absent /
#      engine-unreachable) with no size trigger is a
#      recovery cycle, not a trim: the loop starts Docker
#      Desktop itself — by `docker desktop start` whenever
#      the CLI stands on PATH, else from the exe path
#      (the config's, else the path it captured into state
#      while the CLI stood up, else the standard install
#      location) — waits for the engine, and brings the
#      venue stack up. The dead stack is cured on the
#      loop's own cadence, never left for a manual start.
#   3. LOG — terse CLI lines in docker's form, one per
#      event: timestamp, level, event token, key=value
#      fields, no prose. The events read as the recovery
#      timeline: CHECK / SKIP, and on an act FOUND-DEAD
#      (face= which face read dead) / TRIM-BEGIN /
#      COMPACTED / PRUNED / RESTART-DECIDED / STACK-UP /
#      TRIM-END, with sizes before and after read from
#      the files themselves.
#
# THE TRIM DECISION (owner ruling, the cure this loop
# carries): a compact is decided on a guest-side reclaim,
# never on cadence or size alone. Before any compact the
# loop reclaims inside the guest (docker system prune —
# never volumes — plus the configured discard pass,
# DISCARD_CMD) and compacts only when the reclaim clears
# the floor (RECLAIM_FLOOR_MB): the guest's discarded
# blocks are the only space a compact can win, and a
# pass that wins nothing shuts nothing down. The gate's
# reading is the system prune's — which never touches
# volumes — so on an estate whose configured reclaim
# set stands, a sub-floor gate reading earns no NO-WIN:
# the pass proceeds to the escalation, and a NO-WIN is
# earned only by the escalation's own outcome (the
# estate still at or past the trigger after the full
# set plus its compact). Consecutive no-win and
# no-shrink passes on an unconfigured estate count in
# state; at the bound (MAX_NOPROGRESS) the state escalates — and the
# escalation ACTS: it reclaims actively under
# clean-session disposability (the backend data is
# disposable state; what a job needs is re-planted or
# re-fetched, not preserved) through the faces
# RECLAIM_SET names (containers, images, builder,
# volumes, runtrees), discards again, and compacts once.
# The escalation's last tier, when RECLAIM_SET also
# names purge: a state that survives the escalation's
# own compact is not merely reported — the data disk
# itself is removed and Docker Desktop recreates it
# clean on its next start (the CLI form of Troubleshoot
# -> Clean / Purge data on this estate's layout: the
# data is a standalone disk file, not a distro), and
# the instance stack rebuilds from its own compose.
# The purge never touches the distro's own disk, which
# carries the instance dir. Only a state that survives
# every tier is reported (ESCALATION-EXHAUSTED, with
# what was removed and what remains) and latched to a
# stand-down. The
# escalation is configuration-gated: RECLAIM_SET standing
# empty in host-trim.conf leaves it inert — the bound
# reports ESCALATION-NOT-CONFIGURED and no aggressive
# act runs; nothing here is default-on. The decision
# governs passes where the stack stands up; a dead-stack
# pass is the recovery cycle below, whose compact (when
# size also triggers) has no guest to reclaim from and
# stands outside the floor. Every log line carries a
# timestamp — the loop's own lines and the output of the
# acts it runs alike.
#
# CONFIG AND STATE live beside the script on the Windows
# side — nothing about timing or targets is read from
# WSL-side config. host-trim.conf (shape:
# host-trim.conf.example in this repo) carries the
# interval, the trigger, extra data files, the other
# consumers, the log location, and the restart targets.
# host-trim.state (written by the script) carries the
# last run's epoch, action, and sizes: an invocation
# inside the configured interval is a logged SKIP, so
# the cadence is the config's whether Task Scheduler
# fires the script every minute or a loop drives it.
#
# Run forms (one script, his choice):
#   host-trim.sh [--once] [--force]   one pass; --force
#                                bypasses the cadence gate
#   host-trim.sh --loop          repeat at the config's
#                                interval in this window
#   host-trim.sh --detach        the loop, docker-style:
#                                started in the background,
#                                returns immediately; the
#                                pid stands in host-trim.pid
#                                beside the state file
#   host-trim.sh --stop          stop the detached loop
#                                by its recorded pid
#   host-trim.sh --status        running or not, with the
#                                last state face
#   host-trim.sh --logs [n]      tail the log (default 50)
#   Task Scheduler: program bash.exe of the Git Bash
#   install, arguments this script's path + --once, on
#   any frequent schedule, "run with highest privileges"
#   (compaction needs elevation; an interactive run takes
#   the UAC prompt at act time; a detached loop carries
#   the elevation of the shell that launched it).
set -u

MODE="once"
FORCE=0
LOGS_N=50
prev=""
for arg in "$@"; do
  if [ "$prev" = "--logs" ]; then
    LOGS_N="$arg"
    prev=""
    continue
  fi
  case "$arg" in
    --once) MODE="once" ;;
    --loop) MODE="loop" ;;
    --detach) MODE="detach" ;;
    --stop) MODE="stop" ;;
    --status) MODE="status" ;;
    --logs) MODE="logs"; prev="--logs" ;;
    --force) FORCE=1 ;;
    --help|-h)
      echo "usage: host-trim.sh [--once | --loop] [--force]"
      echo "       host-trim.sh --detach | --stop | --status | --logs [n]"
      exit 0
      ;;
    *)
      echo "host-trim: unexpected argument: $arg" >&2
      echo "usage: host-trim.sh [--once | --loop] [--force]" >&2
      echo "       host-trim.sh --detach | --stop | --status | --logs [n]" >&2
      exit 2
      ;;
  esac
done

DIR="$(cd "$(dirname "$0")" && pwd)"
CONF="$DIR/host-trim.conf"
STATE_FILE="$DIR/host-trim.state"
PID_FILE="$DIR/host-trim.pid"

# conf_value KEY — the config's value for KEY, or empty.
conf_value() {
  [ -f "$CONF" ] || return 0
  grep -oP "^$1=\\K.*" "$CONF" 2>/dev/null | tail -1 | tr -d '\r'
}
# cfg KEY DEFAULT — environment wins, then the config,
# then the default (the environment is the test seam; the
# config is the owner's surface).
cfg() {
  local env_v="${!1:-}"
  if [ -n "$env_v" ]; then
    echo "$env_v"
    return
  fi
  local conf_v; conf_v=$(conf_value "$1")
  if [ -n "$conf_v" ]; then
    echo "$conf_v"
  else
    echo "$2"
  fi
}

INTERVAL_MINUTES=$(cfg INTERVAL_MINUTES 15)
TRIGGER_GB=$(cfg TRIGGER_GB 120)
CONSUMER_KEEP_DAYS=$(cfg CONSUMER_KEEP_DAYS 7)
EXTRA_CONSUMERS=$(cfg EXTRA_CONSUMERS "")
VHDX_EXTRA=$(cfg VHDX_FILES "")
RESTART_STACK=$(cfg RESTART_STACK 1)
RECLAIM_FLOOR_MB=$(cfg RECLAIM_FLOOR_MB 1024)
MAX_NOPROGRESS=$(cfg MAX_NOPROGRESS 3)
RECLAIM_SET=$(cfg RECLAIM_SET "")
COMPOSE_ATTEMPTS=$(cfg COMPOSE_ATTEMPTS 12)
COMPOSE_PAUSE_S=$(cfg COMPOSE_PAUSE_S 10)
DISCARD_CMD=$(cfg DISCARD_CMD "")
RUNS_KEEP_HOURS=$(cfg RUNS_KEEP_HOURS 24)
# No default: the instance folder is this deployment's
# own fact, carried by the config (the environment is
# the test seam) — with no config standing, the first
# run asks for it and forms the config from the answer
# (the resolution block below). A value keeps the
# literal-tilde form: it is
# expanded by the shell INSIDE the distro (the compose
# restart's bash -c), whose home is the venue user's —
# never by this outer Git Bash, whose home is the
# Windows profile.
INSTANCE_WSL=$(cfg INSTANCE_WSL "")
DISTRO_CFG=$(cfg DISTRO "")
# No default here: an unset DOCKER_DESKTOP_EXE is a fact
# the resolver below works with (config, then the path
# captured into state while the CLI stood up, then the
# standard install location) — a baked default would
# mask which of the three supplied it.
DOCKER_DESKTOP_EXE_CFG=$(cfg DOCKER_DESKTOP_EXE "")
LOG=$(cfg LOG_FILE "$DIR/host-trim.log")

log() { echo "$(date -Is) $*" >> "$LOG"; }
# Act output rides the log through here, so every line
# it writes carries a timestamp like the loop's own.
log_lines() {
  local line
  while IFS= read -r line; do
    log "$line"
  done
}
# A detached loop's stdout rides to the log already; say
# speaks to the terminal only in the foreground forms.
say() { log "$*"; [ -n "${HOST_TRIM_DETACHED:-}" ] || echo "$*"; }

winpath() { cygpath -w "$1"; }
size_gb() { local b; b=$(stat -c %s "$1" 2>/dev/null || echo 0); echo $(( b / 1024 / 1024 / 1024 )); }
size_b() { stat -c %s "$1" 2>/dev/null || echo 0; }
path_kb() {
  if [ -d "$1" ]; then
    du -sk "$1" 2>/dev/null | cut -f1
  else
    echo $(( $(size_b "$1") / 1024 ))
  fi
}

# --- state -------------------------------------------------
state_value() {
  [ -f "$STATE_FILE" ] || return 0
  grep -oP "^$1=\\K.*" "$STATE_FILE" 2>/dev/null | tail -1
}
write_state() {
  # $1 = action, $2 = sizes face. The captured Desktop
  # exe path rides across writes — it is state the loop
  # earned while the CLI stood up, spent by later
  # dead-stack cycles.
  local captured; captured=$(state_value DOCKER_DESKTOP_EXE_CAPTURED)
  local np; np=$(state_value NOPROGRESS)
  local esc; esc=$(state_value ESCALATED)
  {
    echo "LAST_RUN_EPOCH=$(date +%s)"
    echo "LAST_RUN=$(date -Is)"
    echo "LAST_ACTION=$1"
    echo "LAST_SIZES=$2"
    [ -n "$captured" ] && echo "DOCKER_DESKTOP_EXE_CAPTURED=$captured"
    [ -n "$np" ] && echo "NOPROGRESS=$np"
    [ -n "$esc" ] && echo "ESCALATED=$esc"
  } > "$STATE_FILE"
}
state_set() {
  # state_set KEY VALUE — set one key, preserving the rest.
  local key="$1" val="$2" tmp="$STATE_FILE.tmp"
  if [ -f "$STATE_FILE" ]; then
    grep -v "^$key=" "$STATE_FILE" > "$tmp" || true
  else
    : > "$tmp"
  fi
  echo "$key=$val" >> "$tmp"
  mv "$tmp" "$STATE_FILE"
}

discover_vhdx() {
  local found=""
  local p
  for p in /c/Users/*/AppData/Local/Docker/wsl/disk/docker_data.vhdx \
           /c/Users/*/AppData/Local/Packages/*Ubuntu*/LocalState/ext4.vhdx \
           /c/Users/*/AppData/Local/Packages/*Debian*/LocalState/ext4.vhdx; do
    [ -f "$p" ] && found="$found $p"
  done
  if [ -n "$VHDX_EXTRA" ]; then
    found="$found $VHDX_EXTRA"
  fi
  echo "$found"
}

distro() {
  if [ -n "$DISTRO_CFG" ]; then
    echo "$DISTRO_CFG"
    return
  fi
  # The instance's distro, never Docker's own: the
  # docker-desktop entries carry no user environment
  # (no instance dir, no integrated CLI), so a first-line
  # pick of one misreads every face built on it.
  wsl.exe -l -q 2>/dev/null | tr -d '\0\r' | grep -v '^docker-desktop' | head -1
}

engine_up() {
  # The engine's real face. The Windows-side CLI reads it
  # directly (its default context is the Desktop engine —
  # the same read the owner's hand checks make), so it
  # governs whenever the CLI stands. The WSL-distro read
  # is the fallback only: inside a distro, `docker` is
  # the WSL-integration shim, whose answer depends on
  # the picked distro and the integration pipe — the
  # face that read engine-unreachable twice on a live
  # engine (owner's log, 2026-12-12) while the venue
  # answered from every other side.
  if command -v docker >/dev/null 2>&1; then
    timeout 30 docker info >/dev/null 2>&1
    return
  fi
  local d; d=$(distro)
  [ -n "$d" ] && timeout 30 wsl.exe -d "$d" -- docker info >/dev/null 2>&1
}

containers_face() {
  # The containers' actual state, from the instance's
  # own compose ps: up (every service running, healthy
  # where a healthcheck is defined) | starting (running,
  # health not yet healthy) | down (a service not
  # running, no services standing, or the read itself
  # failed). This — never engine reachability — is the
  # stack-up verdict's substance: an engine can answer
  # while its containers were never started (hp-envy's
  # first pass, 2026-12-13: the restart's compose leg
  # died on a not-yet-existing daemon socket, was never
  # re-driven, and the pass still closed state=up).
  local d; d=$(distro)
  [ -n "$d" ] || { echo "down"; return; }
  local out; out=$(timeout 30 wsl.exe -d "$d" -- bash -c "cd $INSTANCE_WSL && docker compose ps --format '{{.Service}} {{.State}} {{.Health}}'" 2>/dev/null || true)
  [ -n "$out" ] || { echo "down"; return; }
  local svc state health seen=0
  while read -r svc state health; do
    [ -n "$svc" ] || continue
    seen=$((seen+1))
    [ "$state" = "running" ] || { echo "down"; return; }
    if [ -n "$health" ] && [ "$health" != "healthy" ]; then
      echo "starting"
      return
    fi
  done <<EOF2
$out
EOF2
  [ "$seen" -ge 1 ] && echo "up" || echo "down"
}

stack_face() {
  # The stack's face, named at the granularity the
  # recovery timeline logs: up | starting | down (the
  # containers' own state, via containers_face) |
  # docker-absent (the Docker Desktop process is not
  # there) | wsl-down (no distro answers) |
  # engine-unreachable (both stand but the engine does
  # not answer). A pass may close state=up only on the
  # up face; every other face names itself in the close.
  if ! tasklist.exe 2>/dev/null | grep -qi "Docker Desktop"; then
    echo "docker-absent"
    return
  fi
  local d; d=$(distro)
  if [ -z "$d" ]; then
    echo "wsl-down"
    return
  fi
  if ! engine_up; then
    echo "engine-unreachable"
    return
  fi
  containers_face
}

desktop_exe() {
  # The Docker Desktop exe, resolved in the owner's
  # order: the config when he set it; else the path
  # captured into state while the CLI stood up; else the
  # standard install location when it stands there.
  if [ -n "$DOCKER_DESKTOP_EXE_CFG" ]; then
    echo "$DOCKER_DESKTOP_EXE_CFG"
    return
  fi
  local captured; captured=$(state_value DOCKER_DESKTOP_EXE_CAPTURED)
  if [ -n "$captured" ]; then
    echo "$captured"
    return
  fi
  local std="/c/Program Files/Docker/Docker/Docker Desktop.exe"
  [ -f "$std" ] && echo "$std"
}

capture_exe() {
  # While the docker CLI is up, capture the Desktop exe
  # path from the CLI's own install and persist it in
  # state, so a later dead-stack cycle can start what it
  # cannot find. The CLI stands at
  # <install>/resources/bin/docker(.exe); the Desktop exe
  # stands at <install>/Docker Desktop.exe. A config-set
  # path is never overridden.
  [ -n "$DOCKER_DESKTOP_EXE_CFG" ] && return 0
  local cli_path; cli_path=$(command -v docker 2>/dev/null || true)
  [ -n "$cli_path" ] || return 0
  local install; install=$(dirname "$(dirname "$(dirname "$cli_path")")")
  local cand="$install/Docker Desktop.exe"
  [ -f "$cand" ] || return 0
  local captured; captured=$(state_value DOCKER_DESKTOP_EXE_CAPTURED)
  if [ "$captured" != "$cand" ]; then
    state_set DOCKER_DESKTOP_EXE_CAPTURED "$cand"
    log "INFO CAPTURED docker_desktop_exe=$cand source=cli-install"
  fi
}

start_stack_engine() {
  start_stack_body "$1"
}

start_stack() {
  start_stack_body "$1"
  compose_up
}

start_stack_body() {
  # start_stack REASON — the timeline's back half, shared
  # by the trim act and the plain recovery cycle: the
  # decision line, the start from the resolved exe path,
  # the engine wait, the venue stack, the confirmation.
  local reason="$1"
  say "INFO RESTART-DECIDED reason=$reason instance=$INSTANCE_WSL"
  # The start form, owner's ruling: the CLI's own
  # `docker desktop start` whenever the CLI stands on
  # PATH (his hand-confirmed form); the exe-path
  # resolution (config, then captured, then the standard
  # location) is the fallback for when the CLI form is
  # unavailable; START-FAILED stands only when both are.
  if command -v docker >/dev/null 2>&1; then
    docker desktop start 2>&1 | log_lines || true
  else
    local exe; exe=$(desktop_exe)
    if [ -n "$exe" ]; then
      local win_exe; win_exe=$(winpath "$exe")
      powershell.exe -NoProfile -Command "Start-Process '$win_exe'" 2>&1 | log_lines || true
    else
      say "ERROR START-FAILED cli=absent exe=unknown"
    fi
  fi
  local d; d=$(distro)
  local i
  for i in $(seq 1 30); do
    if engine_up; then
      break
    fi
    sleep 10
  done
}

compose_up() {
  # The compose half of the start. The up itself is
  # re-driven until the daemon accepts it — bounded by
  # COMPOSE_ATTEMPTS, every failed attempt logged —
  # because a restart's first compose can arrive before
  # the daemon socket exists, and a swallowed failure
  # leaves the containers unstarted under an answering
  # engine. After an accepted up, the verdict polls the
  # containers' own state to the same bound; STACK-UP
  # carries that verdict, never the engine's.
  local d; d=$(distro)
  if [ -n "$d" ]; then
    local attempt=1 rc=0 out=""
    while :; do
      out=$(timeout 120 wsl.exe -d "$d" -- bash -c "cd $INSTANCE_WSL && docker compose up -d" 2>&1); rc=$?
      [ -n "$out" ] && printf '%s\n' "$out" | log_lines
      [ "$rc" = "0" ] && break
      say "WARN COMPOSE-ATTEMPT attempt=${attempt} rc=${rc} (the daemon did not accept the up; retrying)"
      [ "$attempt" -ge "$COMPOSE_ATTEMPTS" ] && break
      attempt=$((attempt+1))
      sleep "$COMPOSE_PAUSE_S"
    done
    local poll=1 cface=""
    while :; do
      cface=$(containers_face)
      [ "$cface" = "up" ] && break
      [ "$poll" -ge "$COMPOSE_ATTEMPTS" ] && break
      poll=$((poll+1))
      sleep "$COMPOSE_PAUSE_S"
    done
  fi
  local back; back=$(stack_face)
  if [ "$back" = "up" ]; then
    say "INFO STACK-UP face=up"
  else
    say "WARN STACK-UP face=$back"
  fi
}

load_archives() {
  # The purge recovery's offline half: load the stack's
  # image archives from the instance cache (planted by
  # setup on the distro disk, which the purge cannot
  # reach), so the compose up that follows pulls nothing
  # and builds nothing. No archives standing reads
  # LOAD-ABSENT and the compose falls back to the
  # network build — a defect face, logged, never silent.
  local d; d=$(distro)
  if [ -z "$d" ]; then
    say "WARN LOAD-ABSENT distro=unknown; recovery falls back to the network build"
    return 0
  fi
  local guest='cd "$1" || exit 3
shopt -s nullglob
tars=(cache/*.tar)
if [ ${#tars[@]} -eq 0 ]; then echo LOAD-NONE; exit 0; fi
for t in "${tars[@]}"; do docker load -i "$t" || exit 4; done
echo "LOAD-DONE ${#tars[@]}"'
  local out; out=$(printf '%s' "$guest" | timeout 600 wsl.exe -d "$d" -- bash -s -- "$INSTANCE_WSL" 2>&1 || true)
  printf '%s\n' "$out" | grep -v '^LOAD-' | log_lines || true
  case "$out" in
    *LOAD-DONE*)
      local n; n=$(printf '%s' "$out" | grep -oP 'LOAD-DONE \K[0-9]+' | tail -1)
      say "INFO LOAD archives=${n:-?} source=instance-cache (zero image/build network fetches follow)"
      ;;
    *)
      say "WARN LOAD-ABSENT no image archives in the instance cache; recovery falls back to the network build"
      ;;
  esac
}

compact_one() {
  # $1 = Git Bash path of the vhdx. Compaction needs the
  # file released (WSL shut down — the caller did) and
  # elevation on the Windows side.
  local p="$1" w; w=$(winpath "$p")
  local ps_out ps_rc
  ps_out=$(powershell.exe -NoProfile -Command "if (Get-Command Optimize-VHD -ErrorAction SilentlyContinue) { Optimize-VHD -Path '$w' -Mode Full; exit 0 } else { exit 3 }" 2>&1)
  ps_rc=$?
  [ -n "$ps_out" ] && printf '%s\n' "$ps_out" | log_lines
  if [ "$ps_rc" -eq 0 ]; then
    log "INFO COMPACT method=optimize-vhd result=ok path=$p"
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
  powershell.exe -NoProfile -Command "Start-Process diskpart -ArgumentList '/s \"$(winpath "$dp")\"' -Verb RunAs -Wait" 2>&1 | log_lines || true
  rm -f "$dp"
  log "INFO COMPACT method=diskpart result=attempted path=$p"
}

# --- the trim decision (the cure) -------------------------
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

guest_df_face() {
  local d; d=$(distro)
  [ -n "$d" ] || { echo unavailable; return; }
  local f; f=$(timeout 30 wsl.exe -d "$d" -- df -h / 2>/dev/null | tr -d '\r' | tail -1 | awk '{print $2"/"$3"/"$4}')
  echo "${f:-unavailable}"
}

docker_df_face() {
  local f; f=$(docker system df 2>/dev/null | awk 'NR>1 {printf "%s=%s/%s ", tolower($1), $4, $3}')
  echo "${f:-unavailable}"
}

run_discard() {
  # The host-configured discard pass, inside the distro
  # (DISCARD_CMD names the act for the host's topology —
  # an fstrim form); its output rides the log stamped.
  [ -n "$DISCARD_CMD" ] || return 0
  local d; d=$(distro)
  log "INFO DISCARD cmd=$DISCARD_CMD"
  [ -n "$d" ] && timeout 120 wsl.exe -d "$d" -- bash -c "$DISCARD_CMD" 2>&1 | log_lines || true
}

guest_reclaim() {
  # The pre-compact reclaim: prune the engine estate
  # that carries no state (never volumes), then the
  # configured discard. Echoes the reclaimed MB.
  local mb; mb=$(prune_mb_of docker system prune -f)
  run_discard
  echo "$mb"
}

trim_act() {
  # The act itself, shared by the ordinary cycle and
  # the escalation: clean shutdown of the whole estate
  # from Windows, compact each data file, prune the
  # named consumers, restart. Sets TOTAL_SHRINK_MB.
  powershell.exe -NoProfile -Command "Stop-Process -Name 'Docker Desktop' -Force -ErrorAction SilentlyContinue" 2>&1 | log_lines || true
  wsl.exe --shutdown 2>&1 | log_lines || true
  sleep 5
  TOTAL_SHRINK_MB=0
  local before after p
  for p in $files; do
    before=$(size_b "$p")
    compact_one "$p"
    after=$(size_b "$p")
    TOTAL_SHRINK_MB=$(( TOTAL_SHRINK_MB + (before - after) / 1024 / 1024 ))
    say "INFO COMPACTED file=${p##*/} size_b=${after} was_b=${before} shrink_mb=$(( (before - after) / 1024 / 1024 ))"
  done
  for p in $EXTRA_CONSUMERS; do
    if [ -d "$p" ]; then
      before=$(path_kb "$p")
      find "$p" -mindepth 1 -maxdepth 1 -mtime "+$CONSUMER_KEEP_DAYS" -exec rm -rf {} + 2>/dev/null || true
      after=$(path_kb "$p")
      say "INFO PRUNED file=${p##*/} size_k=${after} was_k=${before} keep_days=${CONSUMER_KEEP_DAYS}"
    fi
  done
  if [ "$RESTART_STACK" = "1" ]; then
    start_stack "$reason"
  else
    say "INFO RESTART-SKIPPED reason=config restart_stack=0"
  fi
  say "INFO TRIM-END state=$(stack_face)"
}

purge_data() {
  # The purge tier: the CLI form of Docker Desktop's
  # Troubleshoot -> Clean / Purge data for this estate's
  # layout (Desktop 4.30+: the engine's data is the
  # standalone disk docker_data.vhdx, mounted into the
  # docker-desktop distro — there is no data distro to
  # unregister). Stop the estate, delete the data disk,
  # start Desktop (it recreates a fresh empty data disk
  # when the file is absent), load the stack's planted
  # image archives from the instance cache, and rebuild
  # the instance stack from its own compose — the
  # recovery fetches nothing for the stack's images.
  # The
  # instance dir and the distro's own disk stand outside
  # the data disk and survive; images, containers, and
  # named volumes do not — that loss is the tier's
  # definition, and the BEGIN line names it. Returns 0
  # when the stack stands back up with the fresh disk
  # under the trigger.
  local data="" p
  for p in $files; do
    [ "${p##*/}" = "docker_data.vhdx" ] && data="$p"
  done
  if [ -z "$data" ]; then
    say "WARN PURGE-UNAVAILABLE no docker_data.vhdx among the estate's data files; nothing removed"
    return 1
  fi
  local before; before=$(size_b "$data")
  say "WARN PURGE-BEGIN file=${data##*/} size_b=${before} (all images, containers, and named volumes die with the data disk; the instance dir and the distro disk survive)"
  powershell.exe -NoProfile -Command "Stop-Process -Name 'Docker Desktop' -Force -ErrorAction SilentlyContinue" 2>&1 | log_lines || true
  wsl.exe --shutdown 2>&1 | log_lines || true
  sleep 5
  if [ -f "$data" ]; then
    rm -f "$data" 2>&1 | log_lines || true
  fi
  if [ -f "$data" ]; then
    say "WARN PURGE-FAILED file=${data##*/} still stands after the shutdown (a holder remains); nothing else attempted"
    return 1
  fi
  say "INFO PURGE-DELETED file=${data##*/} freed_b=${before}"
  if [ "$RESTART_STACK" = "1" ]; then
    # The offline recovery: engine first (Desktop has
    # recreated the data disk), then the planted image
    # archives load, then the compose up — no pull, no
    # build, no network fetch for the stack's images.
    start_stack_engine "purge"
    load_archives
    compose_up
  else
    say "INFO RESTART-SKIPPED reason=config restart_stack=0"
    say "WARN PURGE-END state=$(stack_face) (stack restart configured off; Desktop recreates the data disk on its next start)"
    return 1
  fi
  local after=0
  [ -f "$data" ] && after=$(size_b "$data")
  local back; back=$(stack_face)
  say "INFO PURGE-END file=${data##*/} size_b=${after} was_b=${before} state=${back}"
  [ "$back" = "up" ] && [ $(( after / 1024 / 1024 / 1024 )) -lt "$TRIGGER_GB" ]
}

escalation_reclaim() {
  # The escalation act, gated on the venue's configured
  # reclaim set: reclaim actively under clean-session
  # disposability through the faces RECLAIM_SET names,
  # discard again, then one compact (trim_act). Returns
  # 0 when the estate ends under the trigger or the
  # compact shrank past the floor; 1 when the state
  # survives, reported on the EXHAUSTED line with what
  # was removed and what remains.
  if [ -z "$RECLAIM_SET" ]; then
    say "WARN ESCALATION-NOT-CONFIGURED trigger_gb=${TRIGGER_GB} reclaim_set=empty; the over-threshold state is reported on this line and no aggressive act runs"
    state_set ESCALATED 1
    return 1
  fi
  say "INFO ESCALATION-BEGIN trigger_gb=${TRIGGER_GB} reclaim_set=$RECLAIM_SET posture=clean-session-disposable"
  local c_mb=0 i_mb=0 b_mb=0 v_mb=0 t_mb=0 face
  for face in $RECLAIM_SET; do
    case "$face" in
      containers) c_mb=$(prune_mb_of docker container prune -f) ;;
      images) i_mb=$(prune_mb_of docker image prune -a -f) ;;
      builder) b_mb=$(prune_mb_of docker builder prune -a -f) ;;
      # -a is load-bearing: this engine's volume prune
      # removes only ANONYMOUS volumes by default, and
      # venue volumes are named — without it the face is
      # a no-op against the class it exists to remove
      # (owner's rig, 2026-12-13: a named 6 GiB volume
      # read volumes_mb=0 and survived the pass entire).
      # The containers face was audited alongside: its
      # prune carries no such default-shift — it removes
      # every stopped container, and has no -a flag.
      volumes) v_mb=$(prune_mb_of docker volume prune -a -f) ;;
    esac
  done
  say "INFO ESCALATION-PRUNE containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb}"
  case " $RECLAIM_SET " in
    *" runtrees "*)
      local d; d=$(distro)
      if [ -n "$d" ]; then
        local guest_script='keep_h="$1"
total=0
for root in "$HOME/runs" "$HOME/runs-archive"; do
  [ -d "$root" ] || continue
  for dd in "$root"/*/; do
    [ -d "$dd" ] || continue
    newest=$(find "$dd" -type f -printf "%T@\n" 2>/dev/null | sort -rn | head -1 || true)
    [ -n "$newest" ] || newest=0
    now=$(date +%s)
    age_h=$(awk -v a="$now" -v b="$newest" "BEGIN {print int((a-b)/3600)}")
    if [ "$age_h" -ge "$keep_h" ]; then
      sz=$(du -sm "$dd" 2>/dev/null | cut -f1 || echo 0)
      rm -rf "$dd"
      total=$(( total + sz ))
    fi
  done
done
echo "$total"'
        t_mb=$(printf '%s' "$guest_script" | timeout 120 wsl.exe -d "$d" -- bash -s -- "$RUNS_KEEP_HOURS" 2>/dev/null | tr -d '\r' | tail -1 || true)
        case "$t_mb" in *[!0-9]*|"") t_mb=0 ;; esac
      fi
      ;;
  esac
  say "INFO ESCALATION-RUNTREES removed_mb=${t_mb} keep_hours=${RUNS_KEEP_HOURS}"
  say "INFO ESCALATION-DF$faces guest_df=$(guest_df_face) docker_df: $(docker_df_face)"
  run_discard
  trim_act
  local max_gb=0 g p afaces=""
  for p in $files; do
    g=$(size_gb "$p")
    afaces="$afaces ${p##*/}_gb=${g}"
    [ "$g" -gt "$max_gb" ] && max_gb=$g
  done
  if [ "$max_gb" -lt "$TRIGGER_GB" ] || [ "$TOTAL_SHRINK_MB" -ge "$RECLAIM_FLOOR_MB" ]; then
    say "INFO ESCALATION-RECLAIMED$afaces removed: containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb} run_trees_mb=${t_mb} compact_shrink_mb=${TOTAL_SHRINK_MB}"
    state_set NOPROGRESS 0
    state_set ESCALATED 0
    return 0
  fi
  case " $RECLAIM_SET " in
    *" purge "*)
      # The last tier: the state survived prune, discard,
      # and compact — remove the data itself and let
      # Desktop recreate it clean, then rebuild the stack.
      if purge_data; then
        # The faces are re-measured: the purge replaced
        # the data disk after afaces was taken.
        afaces=""
        for p in $files; do
          afaces="$afaces ${p##*/}_gb=$(size_gb "$p")"
        done
        say "INFO ESCALATION-RECLAIMED$afaces removed: containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb} run_trees_mb=${t_mb} compact_shrink_mb=${TOTAL_SHRINK_MB} purge=done"
        state_set NOPROGRESS 0
        state_set ESCALATED 0
        return 0
      fi
      ;;
  esac
  say "WARN ESCALATION-EXHAUSTED$afaces trigger_gb=${TRIGGER_GB}; removed: containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb} run_trees_mb=${t_mb} compact_shrink_mb=${TOTAL_SHRINK_MB}; remaining: guest_df=$(guest_df_face) docker_df: $(docker_df_face) — this state survived real reclamation and is reported upward on this line"
  state_set ESCALATED 1
  return 1
}

count_nowin() {
  local np; np=$(state_value NOPROGRESS)
  np=$(( ${np:-0} + 1 ))
  state_set NOPROGRESS "$np"
  if [ "$np" -ge "$MAX_NOPROGRESS" ]; then
    escalation_reclaim || true
  fi
}

one_pass() {
  # Cadence gate: the config's interval binds every
  # driver. A loop pass is its own cadence (it sleeps the
  # interval), so the gate binds one-shot invocations.
  if [ "$MODE" = "once" ] && [ "$FORCE" -eq 0 ]; then
    local last; last=$(state_value LAST_RUN_EPOCH)
    if [ -n "$last" ]; then
      local now age
      now=$(date +%s)
      age=$(( now - last ))
      if [ "$age" -lt $(( INTERVAL_MINUTES * 60 )) ]; then
        say "INFO SKIP reason=cadence age_s=${age} interval_m=${INTERVAL_MINUTES}"
        return 0
      fi
    fi
  fi

  local files; files=$(discover_vhdx)
  if [ -z "${files// /}" ]; then
    say "INFO CHECK vhdx=none"
    write_state "check-none" "none"
    return 0
  fi
  local state; state=$(stack_face)
  local due=0 faces=""
  local p
  for p in $files; do
    local g; g=$(size_gb "$p")
    faces="$faces ${p##*/}_gb=${g}"
    [ "$g" -ge "$TRIGGER_GB" ] && due=1
  done
  local cfaces=""
  for p in $EXTRA_CONSUMERS; do
    [ -e "$p" ] && cfaces="$cfaces ${p##*/}_mb=$(( $(path_kb "$p") / 1024 ))"
  done
  if [ "$state" = "up" ]; then
    # The CLI stands: earn the exe path a dead cycle
    # will need, before anything else can go wrong.
    capture_exe
  fi
  if [ "$due" -eq 0 ] && [ "$state" = "up" ]; then
    log "INFO CHECK state=up$faces consumers=${cfaces:-none} trigger_gb=${TRIGGER_GB}"
    write_state "check-ok" "$faces"
    # Below trigger: the no-progress accounting clears.
    state_set NOPROGRESS 0
    state_set ESCALATED 0
    return 0
  fi
  local reason="threshold"
  if [ "$state" != "up" ]; then
    reason="stack-$state"
    # The recovery timeline's first line: which face read
    # dead.
    say "WARN FOUND-DEAD face=$state"
  fi
  # The plain recovery cycle: an engine-down face with no
  # size trigger is started, not trimmed — the loop cures
  # the dead stack on its own cadence (the npipe
  # dockerDesktopLinuxEngine state the owner hit by hand
  # is this face), with the full timeline and no compact.
  if [ "$due" -eq 0 ] && { [ "$state" = "docker-absent" ] || [ "$state" = "engine-unreachable" ]; }; then
    if [ "$RESTART_STACK" = "1" ]; then
      start_stack "$reason"
    else
      say "INFO RESTART-SKIPPED reason=config restart_stack=0"
    fi
    write_state "recover-$state" "$faces"
    return 0
  fi
  # Due with the stack up: the trim decision governs.
  # The reclaim runs first, while the guest stands; a
  # compact is decided only on a reclaim at or past the
  # floor, and a pass that wins nothing shuts nothing
  # down — it counts toward the escalation bound.
  if [ "$state" = "up" ]; then
    if [ "$(state_value ESCALATED)" = "1" ]; then
      say "INFO STAND-DOWN$faces noprogress=$(state_value NOPROGRESS) (escalated; an operator act or a below-trigger pass resets)"
      write_state "stand-down" "$faces"
      return 0
    fi
    local reclaim_mb; reclaim_mb=$(guest_reclaim)
    if [ "$reclaim_mb" -lt "$RECLAIM_FLOOR_MB" ]; then
      if [ -n "$RECLAIM_SET" ]; then
        # Volumes-blind gate: the system prune's reading
        # never covers the configured set (volumes above
        # all), so it cannot earn this pass a NO-WIN. The
        # escalation runs, and its own outcome — reclaimed
        # and under the trigger, or exhausted and latched —
        # is the pass's verdict.
        escalation_reclaim || true
        write_state "escalation" "$faces"
        return 0
      fi
      say "INFO NO-WIN$faces reclaim_mb=${reclaim_mb} floor_mb=${RECLAIM_FLOOR_MB} noprogress=$(( $(state_value NOPROGRESS) + 1 )); stack untouched"
      count_nowin
      write_state "no-win" "$faces"
      return 0
    fi
    say "INFO TRIM-BEGIN reason=$reason$faces trigger_gb=${TRIGGER_GB} reclaim_mb=${reclaim_mb} guest_df=$(guest_df_face) docker_df: $(docker_df_face)"
    trim_act
    if [ "$TOTAL_SHRINK_MB" -ge "$RECLAIM_FLOOR_MB" ]; then
      write_state "trim-$reason" "$faces"
      state_set NOPROGRESS 0
      state_set ESCALATED 0
    elif [ -n "$RECLAIM_SET" ]; then
      # A no-shrink ordinary compact earns no NO-WIN on a
      # configured estate either: the escalation's faces
      # (the volumes the compact could not reach) have
      # not run yet. Its outcome is the pass's verdict.
      escalation_reclaim || true
      write_state "escalation" "$faces"
    else
      say "INFO COMPACT-NO-SHRINK shrink_mb=${TOTAL_SHRINK_MB} floor_mb=${RECLAIM_FLOOR_MB} reclaim_mb=${reclaim_mb} noprogress=$(( $(state_value NOPROGRESS) + 1 ))"
      count_nowin
      write_state "trim-$reason" "$faces"
    fi
    return 0
  fi
  # Due with a dead stack: the standing form — the
  # shutdown faces are no-ops on a down estate, the
  # compact proceeds (no guest stands to reclaim from),
  # and start_stack is the recovery.
  say "INFO TRIM-BEGIN reason=$reason$faces trigger_gb=${TRIGGER_GB}"
  trim_act
  write_state "trim-$reason" "$faces"
}

# --- detached lifecycle (docker's form) --------------------
recorded_pid() {
  [ -f "$PID_FILE" ] || return 0
  tr -dc '0-9' < "$PID_FILE"
}
pid_live() {
  local p; p=$(recorded_pid)
  [ -n "$p" ] && kill -0 "$p" 2>/dev/null
}

# The config is the source of the instance folder —
# there is no script default for it. The first run on
# a host forms the config: with no config file standing
# and a terminal to ask on, the run asks which folder
# to target, writes the config with the answer (and the
# resolved values of the other keys, so the formed file
# is the complete surface), and proceeds reading from
# it; the loop's later runs read the formed config and
# never ask. A first run with no terminal fails named —
# the formation is an interactive act. A config that
# stands without the value fails named too: an existing
# config is read, never asked over. The read-only forms
# (stop, status, logs) never consume the folder and are
# not gated on it. The answered value is exported, so
# the detached child the --detach form launches
# resolves the same value through the environment leg.
form_conf() {
  {
    echo "# host-trim config — formed by the script's first"
    echo "# run from the answers it asked for; edit freely."
    echo "INTERVAL_MINUTES=$INTERVAL_MINUTES"
    echo "TRIGGER_GB=$TRIGGER_GB"
    echo "CONSUMER_KEEP_DAYS=$CONSUMER_KEEP_DAYS"
    echo "EXTRA_CONSUMERS=$EXTRA_CONSUMERS"
    echo "VHDX_FILES=$VHDX_EXTRA"
    echo "RESTART_STACK=$RESTART_STACK"
    echo "RECLAIM_FLOOR_MB=$RECLAIM_FLOOR_MB"
    echo "MAX_NOPROGRESS=$MAX_NOPROGRESS"
    echo "COMPOSE_ATTEMPTS=$COMPOSE_ATTEMPTS"
    echo "COMPOSE_PAUSE_S=$COMPOSE_PAUSE_S"
    echo "RECLAIM_SET=$RECLAIM_SET"
    echo "DISCARD_CMD=$DISCARD_CMD"
    echo "RUNS_KEEP_HOURS=$RUNS_KEEP_HOURS"
    echo "INSTANCE_WSL=$INSTANCE_WSL"
    echo "DISTRO=$DISTRO_CFG"
    echo "DOCKER_DESKTOP_EXE=$DOCKER_DESKTOP_EXE_CFG"
    echo "LOG_FILE=$LOG"
  } > "$CONF"
}
case "$MODE" in
  once|loop|detach)
    if [ -z "$INSTANCE_WSL" ] && [ ! -f "$CONF" ]; then
      if [ -z "${HOST_TRIM_DETACHED:-}" ] && [ -t 0 ]; then
        printf 'host-trim: which folder inside the WSL distro holds the venue instance? ' >&2
        read -r INSTANCE_WSL || INSTANCE_WSL=""
      fi
      if [ -z "$INSTANCE_WSL" ]; then
        log "ERROR NO-CONF instance=unset mode=$MODE"
        echo "host-trim: no config file and no instance folder given — run once interactively to form host-trim.conf" >&2
        exit 2
      fi
      export INSTANCE_WSL
      form_conf
      log "INFO CONF-FORMED instance=$INSTANCE_WSL"
    elif [ -z "$INSTANCE_WSL" ]; then
      log "ERROR NO-INSTANCE instance=unset mode=$MODE"
      echo "host-trim: INSTANCE_WSL is not set in host-trim.conf — name the instance folder there" >&2
      exit 2
    fi
    ;;
esac

case "$MODE" in
  detach)
    if pid_live; then
      echo "host-trim: already running (pid $(recorded_pid))"
      exit 0
    fi
    rm -f "$PID_FILE"
    HOST_TRIM_DETACHED=1 nohup bash "$0" --loop >> "$LOG" 2>&1 &
    disown 2>/dev/null || true
    for _ in $(seq 1 20); do
      pid_live && break
      sleep 0.5
    done
    if pid_live; then
      echo "host-trim: started (pid $(recorded_pid)); log: $LOG (host-trim.sh --logs)"
      exit 0
    fi
    echo "host-trim: the detached loop did not come up; see $LOG" >&2
    exit 1
    ;;
  stop)
    if ! pid_live; then
      rm -f "$PID_FILE"
      echo "host-trim: not running"
      exit 0
    fi
    p=$(recorded_pid)
    kill "$p" 2>/dev/null || true
    for _ in $(seq 1 20); do
      kill -0 "$p" 2>/dev/null || break
      sleep 0.5
    done
    if kill -0 "$p" 2>/dev/null; then
      kill -9 "$p" 2>/dev/null || true
    fi
    rm -f "$PID_FILE"
    log "INFO STOP pid=$p source=verb"
    echo "host-trim: stopped (pid $p)"
    exit 0
    ;;
  status)
    if pid_live; then
      echo "host-trim: running (pid $(recorded_pid))"
      rc=0
    else
      echo "host-trim: not running"
      rc=1
    fi
    if [ -f "$STATE_FILE" ]; then
      echo "last run:   $(state_value LAST_RUN)"
      echo "last act:   $(state_value LAST_ACTION)"
      echo "last sizes: $(state_value LAST_SIZES)"
    fi
    exit $rc
    ;;
  logs)
    touch "$LOG"
    tail -n "$LOGS_N" "$LOG"
    exit 0
    ;;
esac

if [ "$MODE" = "loop" ]; then
  echo $$ > "$PID_FILE"
  trap 'rm -f "$PID_FILE"' EXIT
  say "INFO LOOP interval_m=${INTERVAL_MINUTES} trigger_gb=${TRIGGER_GB}"
  while true; do
    one_pass
    INTERVAL_MINUTES=$(cfg INTERVAL_MINUTES 15)
    sleep $(( INTERVAL_MINUTES * 60 ))
  done
else
  one_pass
fi

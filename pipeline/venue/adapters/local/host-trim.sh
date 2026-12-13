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
  {
    echo "LAST_RUN_EPOCH=$(date +%s)"
    echo "LAST_RUN=$(date -Is)"
    echo "LAST_ACTION=$1"
    echo "LAST_SIZES=$2"
    [ -n "$captured" ] && echo "DOCKER_DESKTOP_EXE_CAPTURED=$captured"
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

stack_face() {
  # The stack's face, named at the granularity the
  # recovery timeline logs: up | docker-absent (the
  # Docker Desktop process is not there) | wsl-down (no
  # distro answers) | engine-unreachable (both stand but
  # the engine does not answer).
  if ! tasklist.exe 2>/dev/null | grep -qi "Docker Desktop"; then
    echo "docker-absent"
    return
  fi
  if engine_up; then
    echo "up"
    return
  fi
  local d; d=$(distro)
  if [ -z "$d" ]; then
    echo "wsl-down"
  else
    echo "engine-unreachable"
  fi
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

start_stack() {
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
    docker desktop start >> "$LOG" 2>&1 || true
  else
    local exe; exe=$(desktop_exe)
    if [ -n "$exe" ]; then
      local win_exe; win_exe=$(winpath "$exe")
      powershell.exe -NoProfile -Command "Start-Process '$win_exe'" >> "$LOG" 2>&1 || true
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
  if [ -n "$d" ]; then
    timeout 120 wsl.exe -d "$d" -- bash -c "cd $INSTANCE_WSL && docker compose up -d" >> "$LOG" 2>&1 || true
  fi
  local back; back=$(stack_face)
  if [ "$back" = "up" ]; then
    say "INFO STACK-UP face=up"
  else
    say "WARN STACK-UP face=$back"
  fi
}

compact_one() {
  # $1 = Git Bash path of the vhdx. Compaction needs the
  # file released (WSL shut down — the caller did) and
  # elevation on the Windows side.
  local p="$1" w; w=$(winpath "$p")
  if powershell.exe -NoProfile -Command "if (Get-Command Optimize-VHD -ErrorAction SilentlyContinue) { Optimize-VHD -Path '$w' -Mode Full; exit 0 } else { exit 3 }" >> "$LOG" 2>&1; then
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
  powershell.exe -NoProfile -Command "Start-Process diskpart -ArgumentList '/s \"$(winpath "$dp")\"' -Verb RunAs -Wait" >> "$LOG" 2>&1 || true
  rm -f "$dp"
  log "INFO COMPACT method=diskpart result=attempted path=$p"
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
  say "INFO TRIM-BEGIN reason=$reason$faces trigger_gb=${TRIGGER_GB}"

  # Clean shutdown of the whole estate, from Windows.
  powershell.exe -NoProfile -Command "Stop-Process -Name 'Docker Desktop' -Force -ErrorAction SilentlyContinue" >> "$LOG" 2>&1 || true
  wsl.exe --shutdown >> "$LOG" 2>&1 || true
  sleep 5

  local before after
  for p in $files; do
    before=$(size_b "$p")
    compact_one "$p"
    after=$(size_b "$p")
    say "INFO COMPACTED file=${p##*/} size_b=${after} was_b=${before} shrink_mb=$(( (before - after) / 1024 / 1024 ))"
  done

  # The other consumers: prune named directories of
  # entries older than the keep window (files are
  # measured only — their trim is their owner's form).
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

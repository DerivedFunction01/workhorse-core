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

SCRIPT_ARGV=("$@")
INTERVAL_MINUTES=$(cfg INTERVAL_MINUTES 15)
TRIGGER_GB=$(cfg TRIGGER_GB 120)
JOB_ENVELOPE_GB=$(cfg JOB_ENVELOPE_GB 0)
# Trigger coherence: the trigger and the job envelope
# are one accounting. A venue that admits a job class
# whose own working envelope (its spill cap plus its
# staged mass) exceeds TRIGGER_GB carries that envelope
# as JOB_ENVELOPE_GB, and the effective trigger is the
# larger of the two — a threshold set below the envelope
# trips on the job's own admitted mass by construction
# (MSI, 2026-12-13: trigger 120 against a 160 GiB spill
# cap; the trimmer fired on the fire's own spill).
TRIGGER_GB_CFG=$TRIGGER_GB
if [ "$JOB_ENVELOPE_GB" -gt "$TRIGGER_GB" ]; then
  TRIGGER_GB=$JOB_ENVELOPE_GB
fi
CONSUMER_KEEP_DAYS=$(cfg CONSUMER_KEEP_DAYS 7)
EXTRA_CONSUMERS=$(cfg EXTRA_CONSUMERS "")
VHDX_EXTRA=$(cfg VHDX_FILES "")
RESTART_STACK=$(cfg RESTART_STACK 1)
RECLAIM_FLOOR_MB=$(cfg RECLAIM_FLOOR_MB 1024)
MAX_NOPROGRESS=$(cfg MAX_NOPROGRESS 3)
RECLAIM_SET=$(cfg RECLAIM_SET "")
PARK_INTERVAL_MINUTES=$(cfg PARK_INTERVAL_MINUTES 120)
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
  local pk; pk=$(state_value PARKED)
  local pks; pks=$(state_value PARK_SIG)
  local asg; asg=$(state_value ACTED_SIG)
  local urf; urf=$(state_value UPDATE_REFUSED)
  {
    echo "LAST_RUN_EPOCH=$(date +%s)"
    echo "LAST_RUN=$(date -Is)"
    echo "LAST_ACTION=$1"
    echo "LAST_SIZES=$2"
    [ -n "$captured" ] && echo "DOCKER_DESKTOP_EXE_CAPTURED=$captured"
    [ -n "$np" ] && echo "NOPROGRESS=$np"
    [ -n "$esc" ] && echo "ESCALATED=$esc"
    [ -n "$pk" ] && echo "PARKED=$pk"
    [ -n "$pks" ] && echo "PARK_SIG=$pks"
    [ -n "$asg" ] && echo "ACTED_SIG=$asg"
    [ -n "$urf" ] && echo "UPDATE_REFUSED=$urf"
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

live_runs_face() {
  # The in-flight read: which runs stand live in the
  # venue-host container right now. A run is live when
  # its tree carries no exit face and its recorded root
  # pid stands in the container's /proc, or its tree was
  # touched inside the launch window (120 s) — the
  # runner's own faces, read through the compose exec
  # channel. Echoes the live run ids, one per line;
  # echoes UNREADABLE when the channel does not answer
  # (the probe's closing sentinel missing) — an unread
  # in-flight face proves nothing either way.
  local d; d=$(distro)
  [ -n "$d" ] || { echo "UNREADABLE"; return; }
  local probe='for dir in /home/agent/runs/*/; do
  [ -d "$dir" ] || continue
  [ -f "$dir/exit" ] && continue
  pid=$(cat "$dir/root.pid" 2>/dev/null || true)
  live=0
  case "$pid" in ""|*[!0-9]*) ;; *) [ -d "/proc/$pid" ] && live=1 ;; esac
  if [ "$live" -eq 0 ]; then
    newest=$(find "$dir" -type f -printf "%T@\n" 2>/dev/null | sort -rn | head -1 || true)
    [ -n "$newest" ] || newest=0
    age=$(awk -v a="$(date +%s)" -v b="$newest" "BEGIN {print int(a-b)}")
    [ "$age" -lt 120 ] && live=1
  fi
  [ "$live" -eq 1 ] && basename "$dir"
done
echo PROBE-OK'
  local out; out=$(printf '%s' "$probe" | timeout 60 wsl.exe -d "$d" -- bash -c "cd $INSTANCE_WSL && docker compose exec -T ubuntu bash -s" 2>/dev/null | tr -d '\r' || true)
  case "$out" in
    *PROBE-OK*) printf '%s\n' "$out" | grep -v '^PROBE-OK$' | grep -v '^$' || true ;;
    *) echo "UNREADABLE" ;;
  esac
}

defer_if_live() {
  # The threshold guard: while any run stands live in
  # the stack — or the in-flight face cannot be read —
  # no restart-deciding act runs this pass. Returns 0
  # (and logs the defer) when the pass must defer, 1
  # when the way is clear. The read rides the decision
  # point itself; the residual window between the final
  # read and the stop is seconds, and a fire launching
  # into a stack already stopping is refused by the
  # runner's own placement validation.
  local live; live=$(live_runs_face)
  if [ "$live" = "UNREADABLE" ]; then
    say "WARN TRIM-DEFER reason=inflight-unreadable (no restart is decided on an unread in-flight face)"
    return 0
  fi
  if [ -n "$live" ]; then
    say "INFO TRIM-DEFER reason=live-runs runs=$(printf '%s' "$live" | paste -sd, -) (a threshold face never restart-decides a stack carrying live runs)"
    return 0
  fi
  return 1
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

# The act family (stack start, archive load,
# compact, guest reclaim, purge, escalation) stands in the sourced
# part beside this script — the pair is the plant.
# A plant without the part cannot act and refuses
# by name rather than degrading silently.
if [ -f "$DIR/host-trim-reclaim.sh" ]; then
  . "$DIR/host-trim-reclaim.sh"
else
  echo "$(date -Is) ERROR PART-MISSING part=host-trim-reclaim.sh dir=$DIR" >> "${LOG:-$DIR/host-trim.log}"
  echo "host-trim: act part missing beside the script: $DIR/host-trim-reclaim.sh" >&2
  exit 2
fi

state_signature() {
  # The measured state a park decision keys on: the
  # data files' exact sizes, the stack's face, and the
  # run trees' total mass. The park lifts only when
  # this changes — a file moves, the stack's face
  # changes, or the mass clears (a venue-side clearing
  # frees the overlay's blocks without moving the file,
  # so the mass leg is what lets a cleared estate
  # unpark and earn its compact).
  local files="$1" sig="" p
  for p in $files; do sig="$sig $(size_b "$p")"; done
  local mass; mass=$(runs_mass_face | grep -oP 'runs_mb=\K[0-9]+' || true)
  echo "sizes:${sig} face:$(stack_face) runs_mb:${mass:-na}"
}

self_update() {
  # Pass zero of the cycle: fast-forward the loop's own
  # clone from origin (ff-only) and re-exec when the
  # pair's own files changed, so a landed cure takes
  # effect on the next cycle with no host act. A
  # non-ff or dirty-conflicting state is refused and
  # reported once per HEAD — never forced. Outside a
  # clone (a copied plant) the face is inert.
  local root; root=$(git -C "$DIR" rev-parse --show-toplevel 2>/dev/null || true)
  [ -n "$root" ] || return 0
  local pair="pipeline/venue/adapters/local/host-trim.sh pipeline/venue/adapters/local/host-trim-reclaim.sh"
  local before; before=$(git -C "$root" hash-object $pair 2>/dev/null | paste -sd, - || true)
  [ -n "$before" ] || return 0
  if [ "${HOST_TRIM_REEXECED:-}" = "$before" ]; then
    return 0
  fi
  if ! timeout 120 git -C "$root" pull --ff-only >/dev/null 2>&1; then
    local head; head=$(git -C "$root" rev-parse HEAD 2>/dev/null || echo unknown)
    if [ "$(state_value UPDATE_REFUSED)" != "$head" ]; then
      say "WARN SELF-UPDATE-REFUSED head=$head (the clone does not fast-forward; the update face parks and reports — never forced)"
      state_set UPDATE_REFUSED "$head"
    fi
    return 0
  fi
  local after; after=$(git -C "$root" hash-object $pair 2>/dev/null | paste -sd, - || true)
  if [ -n "$after" ] && [ "$after" != "$before" ]; then
    say "INFO SELF-UPDATE applied (the pair changed under the pull; re-exec on the landed form)"
    HOST_TRIM_REEXECED="$after" exec bash "$DIR/host-trim.sh" "${SCRIPT_ARGV[@]}"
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

  self_update

  local files; files=$(discover_vhdx)
  if [ -z "${files// /}" ]; then
    say "INFO CHECK vhdx=none"
    write_state "check-none" "none"
    return 0
  fi
  local state; state=$(stack_face)
  local sig; sig=$(state_signature "$files")
  if [ "$(state_value PARKED)" = "1" ]; then
    if [ "$(state_value PARK_SIG)" = "$sig" ]; then
      say "INFO PARKED state=unchanged (CHECK-only at the park interval; the park lifts when the measured state changes)"
      write_state "parked" "$sig"
      return 0
    fi
    say "INFO UNPARK reason=state-changed (the measured state moved; the pass runs)"
    state_set PARKED 0
    state_set ESCALATED 0
    state_set NOPROGRESS 0
    state_set ACTED_SIG ""
  fi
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
    if defer_if_live; then
      write_state "deferred" "$faces"
      return 0
    fi
    if [ -n "$(state_value ACTED_SIG)" ] && [ "$(state_value ACTED_SIG)" = "$sig" ]; then
      # The last restart-deciding act against this exact
      # measured state removed and shrunk nothing worth
      # the floor, and the state has not moved since:
      # park rather than restart-decide it a second time.
      state_set PARKED 1
      state_set PARK_SIG "$sig"
      say "INFO PARKED reason=no-win-unchanged (a pass that removed and shrunk nothing never restart-decides the same state twice)"
      write_state "parked" "$faces"
      return 0
    fi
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
    say "INFO TRIM-BEGIN reason=$reason$faces trigger_gb=${TRIGGER_GB} reclaim_mb=${reclaim_mb} guest_df=$(guest_df_face) overlay_df=$(overlay_df_face) runs_mass: $(runs_mass_face) docker_df: $(docker_df_face)"
    if defer_if_live; then
      write_state "deferred" "$faces"
      return 0
    fi
    trim_act
    if [ "$TOTAL_SHRINK_MB" -lt "$RECLAIM_FLOOR_MB" ]; then
      state_set ACTED_SIG "$sig"
    fi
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
    echo "TRIGGER_GB=$TRIGGER_GB_CFG"
    echo "PARK_INTERVAL_MINUTES=$PARK_INTERVAL_MINUTES"
    echo "JOB_ENVELOPE_GB=$JOB_ENVELOPE_GB"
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
  say "INFO LOOP interval_m=${INTERVAL_MINUTES} trigger_gb=${TRIGGER_GB} envelope_gb=${JOB_ENVELOPE_GB}"
  while true; do
    one_pass
    INTERVAL_MINUTES=$(cfg INTERVAL_MINUTES 15)
    PARK_INTERVAL_MINUTES=$(cfg PARK_INTERVAL_MINUTES 120)
    if [ "$(state_value PARKED)" = "1" ]; then
      sleep $(( PARK_INTERVAL_MINUTES * 60 ))
    else
      sleep $(( INTERVAL_MINUTES * 60 ))
    fi
  done
else
  one_pass
fi

# host-trim-reclaim.sh — the act half of
# host-trim.sh, sourced by it from beside itself.
# This file defines functions only; host-trim.sh
# owns the config, the state, the faces, and the
# driver. It is planted beside host-trim.sh wherever
# host-trim.sh is planted — the pair is the plant.
# Extracted under the repo line cap: the reclaim
# family (stack start, archive load, compact,
# guest reclaim, purge, escalation) is the growth
# surface, and it grows here, not in the driver.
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
      say "INFO LOAD archives=${n:-?} source=instance-cache"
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
  # No verdict of its own: the caller's COMPACTED line
  # carries the measured size before and after, which
  # is the only shrink figure the pass prices.
  log "INFO COMPACT method=diskpart path=$p"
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
  if [ -z "$f" ]; then
    # The direct form read nothing (the owner's log,
    # 2026-12-13: unavailable on every line while every
    # other wsl face answered) — retry through the
    # shell form the discard face rides before the face
    # reports unavailable.
    f=$(timeout 30 wsl.exe -d "$d" -- bash -c "df -h /" 2>/dev/null | tr -d '\r' | tail -1 | awk '{print $2"/"$3"/"$4}')
  fi
  echo "${f:-unavailable}"
}

overlay_df_face() {
  # The attribution face: the venue-host container's
  # own overlay filesystem (size/used/avail), read from
  # inside the container through the compose exec
  # channel. This — not the distro's df, which reads a
  # different disk — is where a fire's staged mass and
  # spill land: on the owner's 2026-12-13 log the vhdx
  # grew 17 GB to 185 GB while docker_df read 1.768 GB
  # of images, because the mass was files in the
  # overlay, a class no image face can name.
  local d; d=$(distro)
  [ -n "$d" ] || { echo unavailable; return; }
  local f; f=$(timeout 30 wsl.exe -d "$d" -- bash -c "cd $INSTANCE_WSL && docker compose exec -T ubuntu df -h /" 2>/dev/null | tr -d '\r' | tail -1 | awk '{print $2"/"$3"/"$4}')
  echo "${f:-unavailable}"
}

runs_mass_face() {
  # The run trees' mass inside the container: the total
  # and the three largest trees, by run id — the
  # escalation's naming of which fire's mass it is
  # looking at. Rides the same exec channel as the
  # overlay face; unavailable when the channel is.
  local d; d=$(distro)
  [ -n "$d" ] || { echo unavailable; return; }
  local probe='MASS_TMP=$(mktemp)
total=0
for dir in $HOME/runs/*/; do
  [ -d "$dir" ] || continue
  sz=$(du -sm "$dir" 2>/dev/null | cut -f1 || echo 0)
  total=$((total + sz))
  echo "$sz $(basename "$dir")"
done > "$MASS_TMP"
sort -rn "$MASS_TMP" | head -3 | while read -r sz id; do printf "%s:%s," "$id" "$sz"; done
echo "TOTAL $total"
rm -f "$MASS_TMP"'
  local out; out=$(printf '%s' "$probe" | timeout 60 wsl.exe -d "$d" -- bash -c "cd $INSTANCE_WSL && docker compose exec -T ubuntu bash -s" 2>/dev/null | tr -d '\r' || true)
  local total; total=$(printf '%s\n' "$out" | awk '/^TOTAL / {print $2}')
  [ -n "$total" ] || { echo unavailable; return; }
  local top; top=$(printf '%s\n' "$out" | grep -v '^TOTAL ' | awk '{printf "%s:%s,", $2, $1}' | sed 's/,$//')
  echo "runs_mb=${total} top=${top:-none}"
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
  # that carries no state — the system prune and the
  # volume prune alike (the system prune never touches
  # volumes, and a reclaim that cannot see them prices
  # the estate wrong) — then the configured discard.
  # Echoes the reclaimed MB, both prunes summed.
  local mb vb
  mb=$(prune_mb_of docker system prune -f)
  vb=$(prune_mb_of docker volume prune -a -f)
  run_discard
  echo $(( mb + vb ))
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
      # A consumer's entries are scratch by definition:
      # the prune takes them entire, no age keep.
      find "$p" -mindepth 1 -maxdepth 1 -exec rm -rf {} + 2>/dev/null || true
      after=$(path_kb "$p")
      say "INFO PRUNED file=${p##*/} size_k=${after} was_k=${before}"
    fi
  done
  start_stack "$reason"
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
  say "WARN PURGE-BEGIN file=${data##*/} size_b=${before}"
  powershell.exe -NoProfile -Command "Stop-Process -Name 'Docker Desktop' -Force -ErrorAction SilentlyContinue" 2>&1 | log_lines || true
  wsl.exe --shutdown 2>&1 | log_lines || true
  sleep 5
  if [ -f "$data" ]; then
    rm -f "$data" 2>&1 | log_lines || true
  fi
  if [ -f "$data" ]; then
    say "WARN PURGE-FAILED file=${data##*/} reason=still-standing"
    return 1
  fi
  say "INFO PURGE-DELETED file=${data##*/} freed_b=${before}"
  # The offline recovery: engine first (Desktop has
  # recreated the data disk), then the planted image
  # archives load, then the compose up — no pull, no
  # build, no network fetch for the stack's images.
  start_stack_engine "purge"
  load_archives
  compose_up
  local after=0
  [ -f "$data" ] && after=$(size_b "$data")
  local back; back=$(stack_face)
  say "INFO PURGE-END file=${data##*/} size_b=${after} was_b=${before} state=${back}"
  [ "$back" = "up" ] && [ $(( after / 1024 / 1024 / 1024 )) -lt "$TRIGGER_GB" ]
}

escalation_reclaim() {
  # The escalation act, standing and ungated: reclaim
  # actively under clean-session disposability through
  # the full standing set (dead containers, stale
  # images, builder cache, volumes, run trees), discard
  # again, then one compact (trim_act); still over the
  # trigger, the purge tier runs in the same pass.
  # Returns 0 when the estate ends under the trigger;
  # 1 when the state survives every tier, reported on
  # the EXHAUSTED line with what was removed and what
  # remains. Nothing latches: the next pass runs the
  # whole ladder again.
  say "INFO ESCALATION-BEGIN trigger_gb=${TRIGGER_GB} posture=clean-session-disposable"
  local c_mb i_mb b_mb v_mb t_mb=0
  c_mb=$(prune_mb_of docker container prune -f)
  i_mb=$(prune_mb_of docker image prune -a -f)
  b_mb=$(prune_mb_of docker builder prune -a -f)
  # -a is load-bearing: this engine's volume prune
  # removes only ANONYMOUS volumes by default, and
  # venue volumes are named — without it the face is
  # a no-op against the class it exists to remove
  # (owner's rig, 2026-12-13: a named 6 GiB volume
  # read volumes_mb=0 and survived the pass entire).
  # The containers face was audited alongside: its
  # prune carries no such default-shift — it removes
  # every stopped container, and has no -a flag.
  v_mb=$(prune_mb_of docker volume prune -a -f)
  say "INFO ESCALATION-PRUNE containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb}"
  local d; d=$(distro)
  if [ -n "$d" ]; then
    local guest_script='total=0
for root in "$HOME/runs" "$HOME/runs-archive"; do
  [ -d "$root" ] || continue
  for dd in "$root"/*/; do
    [ -d "$dd" ] || continue
    sz=$(du -sm "$dd" 2>/dev/null | cut -f1 || echo 0)
    rm -rf "$dd"
    total=$(( total + sz ))
  done
done
echo "$total"'
    t_mb=$(printf '%s' "$guest_script" | timeout 120 wsl.exe -d "$d" -- bash -s 2>/dev/null | tr -d '\r' | tail -1 || true)
    case "$t_mb" in *[!0-9]*|"") t_mb=0 ;; esac
  fi
  say "INFO ESCALATION-RUNTREES removed_mb=${t_mb}"
  say "INFO ESCALATION-DF$faces guest_df=$(guest_df_face) overlay_df=$(overlay_df_face) runs_mass: $(runs_mass_face) docker_df: $(docker_df_face)"
  run_discard
  trim_act
  local max_gb=0 g p afaces=""
  for p in $files; do
    g=$(size_gb "$p")
    afaces="$afaces ${p##*/}_gb=${g}"
    [ "$g" -gt "$max_gb" ] && max_gb=$g
  done
  if [ "$max_gb" -lt "$TRIGGER_GB" ]; then
    say "INFO ESCALATION-RECLAIMED$afaces removed: containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb} run_trees_mb=${t_mb} compact_shrink_mb=${TOTAL_SHRINK_MB}"
    return 0
  fi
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
    return 0
  fi
  say "WARN ESCALATION-EXHAUSTED$afaces trigger_gb=${TRIGGER_GB}; removed: containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb} run_trees_mb=${t_mb} compact_shrink_mb=${TOTAL_SHRINK_MB}; remaining: guest_df=$(guest_df_face) overlay_df=$(overlay_df_face) runs_mass: $(runs_mass_face) docker_df: $(docker_df_face)"
  return 1
}


start_stack_engine() {
  start_stack_body "$1"
}

start_stack() {
  start_stack_body "$1"
  compose_up
}

recover_stack() {
  # The recovery cycle's pick: a wedged engine takes
  # the restart leg on its face alone — no count of
  # earlier passes gates it — and every other down
  # face takes the plain start.
  [ "$1" = "engine-unreachable" ] && { restart_stack "$2"; return; }
  start_stack "$2"
}
restart_stack() {
  # The wedged-engine restart: only the stop half is
  # new — the CLI's restart where the CLI stands;
  # otherwise stop the Desktop processes and shut WSL
  # down. The leg then re-enters the standing start
  # path (start_stack) unchanged.
  say "WARN STACK-RESTART reason=$1 form=desktop-restart"
  if command -v docker >/dev/null 2>&1; then
    docker desktop restart 2>&1 | log_lines || true
  else
    powershell.exe -NoProfile -Command "Stop-Process -Name 'Docker Desktop' -Force -ErrorAction SilentlyContinue" 2>&1 | log_lines || true
    wsl.exe --shutdown 2>&1 | log_lines || true
  fi
  start_stack "$1"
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

degraded_services() {
  # The compose project's non-host members that are not
  # in a healthy running state, comma-joined (empty when
  # none, or when the read fails — a reporting face,
  # never a verdict). Read from the instance's own
  # compose ps, the same source containers_face prices.
  local d; d=$(distro)
  [ -n "$d" ] || return 0
  local out; out=$(timeout 30 wsl.exe -d "$d" -- bash -c "cd $INSTANCE_WSL && docker compose ps --format '{{.Service}} {{.State}} {{.Health}}'" 2>/dev/null || true)
  [ -n "$out" ] || return 0
  local svc state health names=""
  while read -r svc state health; do
    [ -n "$svc" ] || continue
    [ "$svc" = "ubuntu" ] && continue
    if [ "$state" != "running" ] || { [ -n "$health" ] && [ "$health" != "healthy" ]; }; then
      names="${names:+$names,}$svc"
    fi
  done <<EOF2
$out
EOF2
  echo "$names"
}

degraded_face() {
  # The CHECK line's suffix naming the degraded members,
  # empty when the project stands whole.
  local names; names=$(degraded_services)
  [ -n "$names" ] && echo " services_degraded=$names"
  return 0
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
      say "WARN COMPOSE-ATTEMPT attempt=${attempt} rc=${rc}"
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

self_update() {
  # Pass zero of the cycle: fast-forward the loop's own
  # clone from origin (ff-only) and re-exec when the
  # pair's own files changed, so a landed cure takes
  # effect on the next cycle with no host act. A
  # non-ff or dirty-conflicting state is refused —
  # never forced, and never latched: the refusal is
  # reported on every pass it stands, and the keeper's
  # resync is the repair that clears it. Outside a
  # clone (a copied plant) the face is inert.
  local root; root=$(git -C "$DIR" rev-parse --show-toplevel 2>/dev/null || true)
  [ -n "$root" ] || return 0
  local pair="pipeline/venue/adapters/local/host-trim.sh pipeline/venue/adapters/local/host-trim-reclaim.sh"
  local before; before=$(git -C "$root" hash-object $pair 2>/dev/null | paste -sd, - || true)
  [ -n "$before" ] || return 0
  if [ "${HOST_TRIM_REEXECED:-}" = "$before" ]; then
    # The marker is spent being honored: it guards the
    # re-exec'd process's birth pass only. Left standing
    # it skips every later pull as well — and the pair
    # can only change by pulling, so a marker that
    # outlives its pass latches the update shut.
    HOST_TRIM_REEXECED=""
    return 0
  fi
  if ! timeout 120 git -C "$root" pull --ff-only >/dev/null 2>&1; then
    local head; head=$(git -C "$root" rev-parse HEAD 2>/dev/null || echo unknown)
    say "WARN SELF-UPDATE-REFUSED head=$head"
    return 0
  fi
  local after; after=$(git -C "$root" hash-object $pair 2>/dev/null | paste -sd, - || true)
  if [ -n "$after" ] && [ "$after" != "$before" ]; then
    say "INFO SELF-UPDATE state=applied"
    HOST_TRIM_REEXECED="$after" exec bash "$DIR/host-trim.sh" "${SCRIPT_ARGV[@]}"
  fi
}

# --- the funnel leg's resolution -----------------------
# The funnel leg calls the node's Tailscale CLI wherever
# the node lives. Resolution walks the manual diagnosis
# in script form, in its order: first the venue stack's
# own sidecar container (the template's form: the
# tailscale service owns the node's identity and shares
# its network namespace with the workspace service, so
# the CLI stands at `docker exec agent-tailscale
# tailscale` in the stack's distro), then the WSL
# distros, whose binary home is not fixed: the leg's
# exec context carries a minimal PATH, and the node may
# live in any of the host's distros — per distro, the
# install locations, a login shell's PATH, the running
# daemon's own directory (the CLI ships beside
# tailscaled), the service's exec line, and a bounded
# find. The probe's findings ride the leg's FUNNEL line,
# so a miss is evidence, not a guess.
FUNNEL_D=""
FUNNEL_TS=""
FUNNEL_CONTAINER=""
FUNNEL_MARKS=""
FUNNEL_SVC=""
FUNNEL_DAEMON=""

# funnel_try_container: the stack's sidecar container.
# Sets FUNNEL_D (the stack's distro, the exec's route
# in) / FUNNEL_TS / FUNNEL_CONTAINER on a hit.
funnel_try_container() {
  FUNNEL_CONTAINER=""
  local d; d=$(distro)
  [ -n "$d" ] || return 1
  if timeout 20 wsl.exe -d "$d" -- docker exec agent-tailscale tailscale status >/dev/null 2>&1; then
    FUNNEL_D="$d"
    FUNNEL_TS="tailscale"
    FUNNEL_CONTAINER="agent-tailscale"
    return 0
  fi
  return 1
}

# funnel_cli_beside <tailscaled path>: echoes the CLI
# path standing beside a tailscaled binary, or nothing.
funnel_cli_beside() {
  case "${1##*/}" in
    tailscaled) printf '%s' "${1%d}" ;;
  esac
}

# funnel_try_distro <distro>: sets FUNNEL_TS on a hit.
funnel_try_distro() {
  local dd="$1" p v args daemon svc svcbin cand found
  FUNNEL_TS=""
  for p in /usr/bin/tailscale /usr/local/bin/tailscale /snap/bin/tailscale; do
    if timeout 20 wsl.exe -d "$dd" -- test -x "$p" 2>/dev/null; then
      FUNNEL_TS="$p"
      return 0
    fi
  done
  v=$(timeout 20 wsl.exe -d "$dd" -- bash -lc 'command -v tailscale' 2>/dev/null || true)
  if [ -n "$v" ]; then
    FUNNEL_TS="$v"
    return 0
  fi
  args=$(timeout 20 wsl.exe -d "$dd" -- ps -eo args 2>/dev/null | grep -m 1 '[t]ailscaled' || true)
  daemon=$(printf '%s' "$args" | awk '{print $1}')
  if [ -n "$daemon" ]; then
    FUNNEL_DAEMON="$daemon"
    cand=$(funnel_cli_beside "$daemon")
    if [ -n "$cand" ] && timeout 20 wsl.exe -d "$dd" -- test -x "$cand" 2>/dev/null; then
      FUNNEL_TS="$cand"
      return 0
    fi
  fi
  svc=$(timeout 20 wsl.exe -d "$dd" -- systemctl show tailscaled -p ExecStart --value 2>/dev/null || true)
  svcbin=$(printf '%s' "$svc" | grep -oP 'path=\K[^ ;}]+' | head -1)
  if [ -z "$svcbin" ]; then
    svcbin=$(printf '%s' "$svc" | awk '{print $1}')
  fi
  if [ -n "$svcbin" ]; then
    FUNNEL_SVC="$svcbin"
    cand=$(funnel_cli_beside "$svcbin")
    if [ -n "$cand" ] && timeout 20 wsl.exe -d "$dd" -- test -x "$cand" 2>/dev/null; then
      FUNNEL_TS="$cand"
      return 0
    fi
  fi
  found=$(timeout 30 wsl.exe -d "$dd" -- find /usr /opt /snap /home -maxdepth 5 -name tailscale -type f 2>/dev/null | head -1 || true)
  if [ -n "$found" ]; then
    FUNNEL_TS="$found"
    return 0
  fi
  return 1
}

# funnel_resolve: the sidecar container first, then the
# stack's distro and every other user distro; sets
# FUNNEL_D / FUNNEL_TS (and FUNNEL_CONTAINER on a
# container hit) on a hit and FUNNEL_MARKS with the
# per-place miss marks.
funnel_resolve() {
  FUNNEL_D=""
  FUNNEL_TS=""
  FUNNEL_CONTAINER=""
  FUNNEL_MARKS=""
  FUNNEL_SVC=""
  FUNNEL_DAEMON=""
  if funnel_try_container; then
    return 0
  fi
  FUNNEL_MARKS="container:miss"
  local first; first=$(distro)
  local list; list=$(wsl.exe -l -q 2>/dev/null | tr -d '\0\r' | grep -v '^docker-desktop' | grep -v '^$' || true)
  local ordered="$first" d
  while IFS= read -r d; do
    if [ -n "$d" ] && [ "$d" != "$first" ]; then
      ordered="$ordered
$d"
    fi
  done <<EOF2
$list
EOF2
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    if funnel_try_distro "$d"; then
      FUNNEL_D="$d"
      return 0
    fi
    FUNNEL_MARKS="${FUNNEL_MARKS:+$FUNNEL_MARKS,}$d:miss"
  done <<EOF2
$ordered
EOF2
  return 1
}


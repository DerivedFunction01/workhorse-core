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
    say "WARN PURGE-END state=$(stack_face) restart_stack=0"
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
  say "INFO ESCALATION-DF$faces guest_df=$(guest_df_face) overlay_df=$(overlay_df_face) runs_mass: $(runs_mass_face) docker_df: $(docker_df_face)"
  if defer_if_live; then
    # A defer is not an exhaustion: no latch — the next
    # pass retries the escalation once the runs settle.
    say "INFO ESCALATION-DEFER reason=inflight"
    return 1
  fi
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
    state_set ACTED_SIG ""
    state_set PARKED 0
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
  state_set PARKED 1
  state_set PARK_SIG "$(state_signature "$files")"
  say "WARN ESCALATION-EXHAUSTED$afaces trigger_gb=${TRIGGER_GB}; removed: containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb} run_trees_mb=${t_mb} compact_shrink_mb=${TOTAL_SHRINK_MB}; remaining: guest_df=$(guest_df_face) overlay_df=$(overlay_df_face) runs_mass: $(runs_mass_face) docker_df: $(docker_df_face)"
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


start_stack_engine() {
  start_stack_body "$1"
}

start_stack() {
  start_stack_body "$1"
  compose_up
}

recover_stack() {
  # The recovery cycle's pick: a first cycle on a down
  # signature starts only; a wedged engine on its
  # repeated signature escalates to the restart leg.
  [ "$1" = "engine-unreachable" ] && [ "$(state_value FLAP_COUNT)" -ge 2 ] && { restart_stack "$2"; return; }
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

flap_gate() {
  # The liveness leg's restart bound. $1 = the down
  # face. A restart that returns the stack to up only
  # for the next pass to read the identical down
  # signature again is a cycle, not a recovery: restarts
  # against one standing signature are counted, and past
  # STACK_FLAP_MAX the leg parks on that signature —
  # reported once as STACK-FLAP — until the signature
  # moves or the stack reads up (flap_clear). Returns 0
  # when the restart may proceed.
  local sig="$1:$(degraded_services)"
  local n
  if [ "$(state_value FLAP_SIG)" = "$sig" ]; then
    n=$(( $(state_value FLAP_COUNT) + 1 ))
    state_set FLAP_COUNT "$n"
  else
    state_set FLAP_SIG "$sig"
    state_set FLAP_COUNT 1
    state_set FLAP_REPORTED ""
    n=1
  fi
  if [ "$n" -gt "$STACK_FLAP_MAX" ]; then
    if [ "$(state_value FLAP_REPORTED)" != "$sig" ]; then
      say "WARN STACK-FLAP sig=$sig restarts=$n max=$STACK_FLAP_MAX"
      state_set FLAP_REPORTED "$sig"
    fi
    return 1
  fi
  return 0
}

flap_clear() {
  # The stack read up: the flap accounting resets.
  state_set FLAP_SIG ""
  state_set FLAP_COUNT 0
  state_set FLAP_REPORTED ""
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


# The trim-kill guard faces and the lifecycle faces
# (moved from the driver under the same line-cap
# decomposition: the act half carries the growth).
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
  local probe='for dir in $HOME/runs/*/; do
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
    say "WARN TRIM-DEFER reason=inflight-unreadable"
    return 0
  fi
  if [ -n "$live" ]; then
    say "INFO TRIM-DEFER reason=live-runs runs=$(printf '%s' "$live" | paste -sd, -)"
    return 0
  fi
  return 1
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
      say "WARN SELF-UPDATE-REFUSED head=$head"
      state_set UPDATE_REFUSED "$head"
    fi
    return 0
  fi
  local after; after=$(git -C "$root" hash-object $pair 2>/dev/null | paste -sd, - || true)
  if [ -n "$after" ] && [ "$after" != "$before" ]; then
    say "INFO SELF-UPDATE state=applied"
    HOST_TRIM_REEXECED="$after" exec bash "$DIR/host-trim.sh" "${SCRIPT_ARGV[@]}"
  fi
}


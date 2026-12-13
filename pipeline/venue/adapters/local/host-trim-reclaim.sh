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
  local probe='total=0
for dir in /home/agent/runs/*/; do
  [ -d "$dir" ] || continue
  sz=$(du -sm "$dir" 2>/dev/null | cut -f1 || echo 0)
  total=$((total + sz))
  echo "$sz $(basename "$dir")"
done > /tmp/.runs-mass.$$
sort -rn /tmp/.runs-mass.$$ | head -3 | while read -r sz id; do printf "%s:%s," "$id" "$sz"; done
echo "TOTAL $total"
rm -f /tmp/.runs-mass.$$'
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
  say "INFO ESCALATION-DF$faces guest_df=$(guest_df_face) overlay_df=$(overlay_df_face) runs_mass: $(runs_mass_face) docker_df: $(docker_df_face)"
  if defer_if_live; then
    # A defer is not an exhaustion: no latch — the next
    # pass retries the escalation once the runs settle.
    say "INFO ESCALATION-DEFER (the compact waits on the in-flight face above)"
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
  say "WARN ESCALATION-EXHAUSTED$afaces trigger_gb=${TRIGGER_GB}; removed: containers_mb=${c_mb} images_mb=${i_mb} builder_mb=${b_mb} volumes_mb=${v_mb} run_trees_mb=${t_mb} compact_shrink_mb=${TOTAL_SHRINK_MB}; remaining: guest_df=$(guest_df_face) overlay_df=$(overlay_df_face) runs_mass: $(runs_mass_face) docker_df: $(docker_df_face) — this state survived real reclamation and is reported upward on this line"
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


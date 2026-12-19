# trim_branchcap.sh — the worktree trim's branch cap
# phase: archive-before-delete binding of each side's
# surviving branch population to the branch cap.
# Sourced by ops/worktree_trim.sh after
# trim_transport.sh; called from branch_sweep. Reads
# the sweep's locals (l_surv, o_surv, l_blocked,
# o_blocked, origin_ok, have_base) through bash
# dynamic scoping.
#
#      namespace, written to a per-pass staged file
#      (branches.bundle.staged-<pid>) in the archive
#      directory, and verified there; the union with the
#      standing archive then happens under a
#      per-archive-directory flock (.merge.lock): inside
#      the lock the standing bundle and the staged bundle
#      are fetched into the archive ref namespace, the
#      union bundle is written to a fresh temp file,
#      verified, and renamed over branches.bundle, and
#      manifest.tsv is rewritten the same way (temp file,
#      rename) — the standing archive is only ever
#      replaced whole, by a verified union, and passes
#      serialize only on that short merge, never on
#      bundle creation. A staged file is removed once
#      merged; on any failure it is left in place and
#      named in the BRANCH-CAP-FAIL line — a source of
#      record until merged — and the standing archive
#      stands untouched. Only then do the excess refs go:
#      local through trim_local_branch, origin through the
#      queue and its drain. The disposition is uniform
#      over the SELECTABLE population: candidates rank by
#      tip activity and the newest `cap` stand — and a
#      candidate is selectable only under the
#      verified-landing rule (2026-12-12): its tip is
#      contained in the side's base, the same containment
#      the sweep computes. An unlanded branch is never
#      cap-selected, never dispositioned, and never
#      charged for origin deletion; when the unlanded
#      population alone exceeds the cap, the side reports
#      BRANCH-CAP-OVER with unlanded among its survivor
#      reasons and cuts nothing unlanded. The rule is a
#      property of the census, not an exempt set: it
#      names no branch and reads no state beyond the
#      containment the sweep already computes.
#      (Owner, 2026-11-22: no exceptions as a hard
#      requirement — a live pass once printed live=12
#      cap=10 never=12, the whole population exempt and
#      the cap binding nothing. That ruling bans exempt
#      SETS — name lists and state carve-outs carried in
#      code; the structural exclusions below are not a
#      set: each is a property of the census itself,
#      derived from the repo at census time — or, for a
#      declared principal, named in the untracked
#      deployment config that already carries the target
#      set and caps — with no name literals and no
#      registry in the script.)
#      - principal branches (2026-11-23 cure): the base
#        branch — the ref containment is measured
#        against, the main worktree's own checkout — and
#        the remote's default branch (the origin/HEAD
#        symref target). A principal is never a sweep
#        candidate, never cap-selectable, never seeded,
#        and the drain refuses and drops any charge
#        naming one (BRANCH-DRAIN-SKIP reason=principal).
#        Declared principals (2026-11-24 cure) stand in
#        the same set: a repo whose standing integration
#        branch is neither the base nor the remote's
#        default — a tenant repo lands through dev while
#        both derivations resolve to main — declares it
#        in repos.conf's optional 4th field, and it is
#        principal in every phase (sweep, cap census,
#        seed, drain). The 2026-11-24 hourly pass
#        cap-archived a tenant repo's origin dev at
#        00fb3e09 and deleted the ref: the cap ranked it
#        as an ordinary lane branch because no derivation
#        could see it. The declaration is deployment data
#        in the same untracked config that names the
#        target set and the caps; the script still
#        carries no name literals, and an undeclared repo
#        behaves exactly as before.
#        The 2026-11-23 hourly pass cap-archived
#        the tenant repo's main — strictly contained in its
#        base, dev — attempted its origin deletion
#        twice, and left a standing cap charge for it;
#        only the remote's own default-branch refusal
#        stood in the way (attempts on main reach back
#        to 2026-11-17), and a cap charge carries no
#        containment verdict the drain could re-verify.
#        A census cannot take its own reference points
#        as material.
#      - checked-out branches: a branch with a live
#        worktree checkout is not directly deletable —
#        git refuses, and the cap never detaches a tree
#        to take its branch (the pre-cure detach form
#        failed against a held tree in the 2026-11-23
#        pass). On the local side the block is resolved
#        through the holding tree's disposition (owner
#        ruling, 2026-12-05): a copy blocked only by its
#        checkout in a non-principal tree is selectable,
#        and before the store's cap execution the holding
#        tree is archived under the archive form (staged
#        state carried as a patch record), freeing the
#        checkout so the copy drops in the same pass. A
#        copy checked out in the principal tree itself
#        has no disposition path and stands, named. On
#        the origin side a checked-out mark still blocks
#        selection: the origin ref's deletion does not
#        ride the local tree's disposition.
#      (A venue-transport branch hold stood here until
#      the 2026-11-26 ruling retired every hold that
#      outranks the cap: a branch a run record names as
#      its transport base is swept, capped, and drained
#      on the same criteria as any other branch.)
#      Blocked branches still count in their side's live
#      population, and unlanded branches count the same
#      way. When the selectable population cannot
#      cover the excess, the pass reports the remainder
#      as BRANCH-CAP-OVER with the survivors' reasons
#      (unlanded among them) and ends partial — the bound
#      is stated honestly rather than met by taking a
#      protected or an unlanded ref. A delete failure records the failure line,
#      marks the pass partial, and the pass continues
#      with the remaining excess — a failure line is an
#      outcome, not an exemption.
#

# Branch cap phase (header point 7): bind each side's
# surviving population to branch_cap_for(). Reads the
# sweep's locals (l_surv, o_surv, l_blocked, o_blocked,
# origin_ok, have_base) through dynamic scoping. Excess
# tips are archived into one verified bundle BEFORE any
# deletion; a verification failure deletes nothing and
# marks the pass partial.
branch_cap_phase() {
  local bcap; bcap="$(branch_cap_for "$slug")"
  case "$bcap" in ""|*[!0-9]*) bcap=10 ;; esac
  local e rest nm
  # The phase is budgeted (owner ruling: a pass
  # never ends in a timeout on a cleaning act): a
  # deadline every step timeout clamps to, and a
  # git-failure flag that short-circuits sibling
  # stores — a group shares its history, so one
  # store's damaged-object failure is every
  # sibling's, and the remaining acts outrank
  # the retries.
  local CAP_DEADLINE_EPOCH=$(( $(date +%s) + ${WT_TRIM_CAP_PHASE_BUDGET:-420} ))
  local CAP_STORE_GIT_FAILED=0
  # --- per-side populations: every surviving
  # branch counts in its side's population, ranked
  # by tip activity. Local rows are
  # epoch|name|sha|store across ALL the group's
  # stores (l_surv, laid by branch_sweep_store);
  # the origin side is the principal's census plus
  # its base row. The excess is drawn from the
  # selectable rows (a principal-blocked row is
  # never selected; a checkout-blocked row is
  # selected with its tree's disposition; an
  # unlanded row is never selected at all, under
  # the verified-landing rule below). An
  # uncoverable remainder reports BRANCH-CAP-OVER
  # and names each survivor kept; the pass ends
  # partial.
  local -a l_pop=() o_pop=()
  for e in "${l_surv[@]:-}"; do
    [ -n "$e" ] && l_pop+=("$e")
  done
  if [ "${#l_pop[@]}" -gt 0 ]; then
    mapfile -t l_pop < <(printf '%s\n' "${l_pop[@]}" | sort -t'|' -k1,1n -k2,2)
  fi
  local live_local=${#l_pop[@]}
  local bsha bepoch
  if [ "$origin_ok" -eq 1 ]; then
    if [ "$have_base" -eq 1 ]; then
      bsha="$($GIT -C "$main_dir" rev-parse --verify --quiet "refs/remotes/origin/$base_branch" 2>/dev/null)"
      if [ -n "$bsha" ]; then
        bepoch="$($GIT -C "$main_dir" for-each-ref --format='%(committerdate:unix)' "refs/remotes/origin/$base_branch" 2>/dev/null)"
        o_pop+=("$bepoch|$base_branch|$bsha")
      fi
    fi
    for e in "${o_surv[@]:-}"; do
      [ -n "$e" ] && o_pop+=("$e")
    done
    if [ "${#o_pop[@]}" -gt 0 ]; then
      mapfile -t o_pop < <(printf '%s\n' "${o_pop[@]}" | sort -t'|' -k1,1n -k2,2)
    fi
  fi
  local live_origin=${#o_pop[@]}
  # --- landing verification (the verified-landing
  # rule, 2026-12-12): a cap row is selectable only
  # when its landing is verified — its tip contained
  # in the side's base, the same containment the sweep
  # computes (cap_landing_local / cap_landing_origin,
  # in the support leaf). An unlanded row is never
  # selected, never dispositioned, and never charged
  # for origin deletion, however old its tip: the
  # pre-cure phase ranked the surviving population by
  # tip activity alone and archived + deleted in-flight
  # branches at their live tips on population count.
  # Verified sets are computed once per over-cap side,
  # keyed as the blocked maps are.
  local -A l_landed=() o_landed=()
  local row_sha row_rest
  if [ "$live_local" -gt "$bcap" ]; then
    for e in "${l_pop[@]:-}"; do
      [ -z "$e" ] && continue
      rest="${e#*|}"; sel_nm="${rest%%|*}"; sel_store="${e##*|}"
      row_rest="${rest#*|}"; row_sha="${row_rest%%|*}"
      cap_landing_local "$sel_store" "$row_sha" \
        && l_landed["$sel_store|$sel_nm"]=1
      # The trim's own residue (cap_residue_local,
      # in the support leaf): an autocommit snapshot
      # whose holding tree no longer stands is
      # selectable on the landed terms. A copy the
      # blocked map names — checked out in a standing
      # tree, or a principal — never reaches this
      # test as residue.
      if [ -z "${l_landed[$sel_store|$sel_nm]:-}" ] \
          && [ -z "${l_blocked[$sel_store|$sel_nm]:-}" ] \
          && cap_residue_local "$sel_nm"; then
        l_landed["$sel_store|$sel_nm"]=1
      fi
    done
  fi
  if [ "$origin_ok" -eq 1 ] && [ "$live_origin" -gt "$bcap" ]; then
    for e in "${o_pop[@]:-}"; do
      [ -z "$e" ] && continue
      rest="${e#*|}"; sel_nm="${rest%%|*}"; row_sha="${rest#*|}"
      cap_landing_origin "$row_sha" && o_landed["$sel_nm"]=1
    done
  fi
  # --- selection: the oldest selectable rows, up to
  # the excess; blocked rows are walked past, never
  # taken, and unlanded rows are walked past the same
  # way — before any blocked handling, so an unlanded
  # checked-out copy is never dispositioned either.
  # over = the excess the selectable population
  # could not cover.
  local -a cap_l_excess=() cap_o_excess=()
  local -a cap_l_disp=() cap_l_disp_failed=()
  local nx sel_nm sel_store l_over=0 o_over=0
  local l_surv_reasons="" o_surv_reasons=""
  if [ "$live_local" -gt "$bcap" ]; then
    nx=$((live_local - bcap))
    for e in "${l_pop[@]:-}"; do
      [ -z "$e" ] && continue
      [ "${#cap_l_excess[@]}" -ge "$nx" ] && break
      rest="${e#*|}"; sel_nm="${rest%%|*}"; sel_store="${e##*|}"
      # landing gate: an unverified row is not cap
      # material — walked past like a blocked row, and
      # named among the survivors when the side ends
      # over cap.
      [ -z "${l_landed[$sel_store|$sel_nm]:-}" ] && continue
      if [ -n "${l_blocked[$sel_store|$sel_nm]:-}" ]; then
        # a copy blocked only by its checkout in a
        # dispositionable tree (any holder but the
        # principal tree itself) is selected together
        # with the tree's disposition; every other
        # blocked row is walked past, never taken.
        if [ "${l_blocked[$sel_store|$sel_nm]}" = "checked-out" ]; then
          local holder="${l_holder[$sel_store|$sel_nm]:-}"
          if [ -n "$holder" ] && [ "$holder" != "$main_dir" ]; then
            cap_l_excess+=("$e")
            cap_l_disp+=("$sel_store|$sel_nm|$holder")
          fi
        fi
        continue
      fi
      cap_l_excess+=("$e")
    done
    l_over=$((live_local - bcap - ${#cap_l_excess[@]}))
    if [ "$l_over" -gt 0 ]; then
      local -a rs=()
      for e in "${l_pop[@]:-}"; do
        [ -z "$e" ] && continue
        rest="${e#*|}"; sel_nm="${rest%%|*}"; sel_store="${e##*|}"
        [ -n "${l_blocked[$sel_store|$sel_nm]:-}" ] && rs+=("${l_blocked[$sel_store|$sel_nm]}")
        if [ -z "${l_landed[$sel_store|$sel_nm]:-}" ] \
            && [ "${l_blocked[$sel_store|$sel_nm]:-}" != "principal" ]; then
          rs+=("unlanded")
        fi
      done
      l_surv_reasons="$(printf '%s\n' "${rs[@]:-}" | grep -v '^$' | sort -u | paste -sd, -)"
    fi
  fi
  if [ "$origin_ok" -eq 1 ] && [ "$live_origin" -gt "$bcap" ]; then
    nx=$((live_origin - bcap))
    for e in "${o_pop[@]:-}"; do
      [ -z "$e" ] && continue
      [ "${#cap_o_excess[@]}" -ge "$nx" ] && break
      rest="${e#*|}"; sel_nm="${rest%%|*}"
      # landing gate, as on the local side.
      [ -z "${o_landed[$sel_nm]:-}" ] && continue
      [ -n "${o_blocked[$sel_nm]:-}" ] && continue
      cap_o_excess+=("$e")
    done
    o_over=$((live_origin - bcap - ${#cap_o_excess[@]}))
    if [ "$o_over" -gt 0 ]; then
      local -a rs=()
      for e in "${o_pop[@]:-}"; do
        [ -z "$e" ] && continue
        rest="${e#*|}"; sel_nm="${rest%%|*}"
        [ -n "${o_blocked[$sel_nm]:-}" ] && rs+=("${o_blocked[$sel_nm]}")
        if [ -z "${o_landed[$sel_nm]:-}" ] \
            && [ "${o_blocked[$sel_nm]:-}" != "principal" ]; then
          rs+=("unlanded")
        fi
      done
      o_surv_reasons="$(printf '%s\n' "${rs[@]:-}" | grep -v '^$' | sort -u | paste -sd, -)"
    fi
  fi
  # --- checkout dispositions: archive each selected
  # copy's holding tree before any cap execution, so the
  # copy's checkout no longer stands when its store's
  # execution runs. A clone disposition removes its
  # store from the execution set whole. A failed
  # disposition unselects its copy, which then stands
  # named among the survivors.
  local -a gone_stores=()
  if [ "${#cap_l_disp[@]}" -gt 0 ]; then
    local de dstore drest dnm dholder
    for de in "${cap_l_disp[@]:-}"; do
      [ -z "$de" ] && continue
      dstore="${de%%|*}"; drest="${de#*|}"; dnm="${drest%%|*}"; dholder="${drest##*|}"
      if [ "$dholder" = "$dstore" ]; then
        if disposition_clone "$dstore" "$dnm"; then
          gone_stores+=("$dstore")
        else
          cap_l_disp_failed+=("$dstore|$dnm")
        fi
      else
        disposition_worktree "$dstore" "$dnm" "$dholder" \
          || cap_l_disp_failed+=("$dstore|$dnm")
      fi
    done
    if [ "${#cap_l_disp_failed[@]}" -gt 0 ]; then
      local -a new_excess=()
      for e in "${cap_l_excess[@]:-}"; do
        [ -z "$e" ] && continue
        rest="${e#*|}"; sel_nm="${rest%%|*}"; sel_store="${e##*|}"
        is_in "$sel_store|$sel_nm" "${cap_l_disp_failed[@]:-}" || new_excess+=("$e")
      done
      cap_l_excess=()
      for e in "${new_excess[@]:-}"; do
        [ -n "$e" ] && cap_l_excess+=("$e")
      done
      l_over=$((live_local - bcap - ${#cap_l_excess[@]}))
      [ "$l_over" -lt 0 ] && l_over=0
      if [ "$l_over" -gt 0 ]; then
        local -a rs=()
        for e in "${l_pop[@]:-}"; do
          [ -z "$e" ] && continue
          rest="${e#*|}"; sel_nm="${rest%%|*}"; sel_store="${e##*|}"
          [ -n "${l_blocked[$sel_store|$sel_nm]:-}" ] && rs+=("${l_blocked[$sel_store|$sel_nm]}")
          if [ -z "${l_landed[$sel_store|$sel_nm]:-}" ] \
              && [ "${l_blocked[$sel_store|$sel_nm]:-}" != "principal" ]; then
            rs+=("unlanded")
          fi
        done
        l_surv_reasons="$(printf '%s\n' "${rs[@]:-}" | grep -v '^$' | sort -u | paste -sd, -)"
      fi
    fi
  fi
  emit_cap_over() {
    # $1 = side, $2 = live, $3 = over, $4 = survivors
    echo "BRANCH-CAP-OVER repo=$slug side=$1 live=$2 cap=$bcap over=$3 survivors=$4" >>"$RESULT_FILE"
    echo "act=branch-cap-over repo=$slug side=$1 live=$2 cap=$bcap over=$3 survivors=$4 epoch=$NOW" >>"$LEDGER_FILE"
  }
  emit_cap_kept() {
    # Name each copy that survives an over-cap side
    # under a hold: a blocked copy with the disposition
    # that holds it, and an unblocked copy whose
    # landing is unverified with reason=unlanded. A
    # verified unblocked copy simply stands under the
    # cap after the cut and is not named.
    local knm kstore krsn kholder
    if [ "$l_over" -gt 0 ]; then
      for e in "${l_pop[@]:-}"; do
        [ -z "$e" ] && continue
        rest="${e#*|}"; knm="${rest%%|*}"; kstore="${e##*|}"
        krsn="${l_blocked[$kstore|$knm]:-}"
        if [ -z "$krsn" ]; then
          [ -n "${l_landed[$kstore|$knm]:-}" ] && continue
          is_in "$e" "${cap_l_excess[@]:-}" && continue
          echo "BRANCH-CAP-KEPT repo=$slug side=local branch=$knm store=$kstore reason=unlanded" >>"$RESULT_FILE"
          continue
        fi
        is_in "$e" "${cap_l_excess[@]:-}" && continue
        kholder="${l_holder[$kstore|$knm]:-}"
        if [ "$krsn" = "checked-out" ] && [ -n "$kholder" ]; then
          echo "BRANCH-CAP-KEPT repo=$slug side=local branch=$knm store=$kstore reason=checked-out holder=$kholder" >>"$RESULT_FILE"
        else
          echo "BRANCH-CAP-KEPT repo=$slug side=local branch=$knm store=$kstore reason=$krsn" >>"$RESULT_FILE"
        fi
      done
    fi
    if [ "$o_over" -gt 0 ]; then
      for e in "${o_pop[@]:-}"; do
        [ -z "$e" ] && continue
        rest="${e#*|}"; knm="${rest%%|*}"
        krsn="${o_blocked[$knm]:-}"
        if [ -z "$krsn" ]; then
          [ -n "${o_landed[$knm]:-}" ] && continue
          is_in "$e" "${cap_o_excess[@]:-}" && continue
          echo "BRANCH-CAP-KEPT repo=$slug side=origin branch=$knm reason=unlanded" >>"$RESULT_FILE"
          continue
        fi
        is_in "$e" "${cap_o_excess[@]:-}" && continue
        echo "BRANCH-CAP-KEPT repo=$slug side=origin branch=$knm reason=$krsn" >>"$RESULT_FILE"
      done
    fi
  }
  local -a residue_stores=()
  cap_collect_residue_stores
  if [ "${#cap_l_excess[@]}" -eq 0 ] && [ "${#cap_o_excess[@]}" -eq 0 ] \
      && [ "${#residue_stores[@]}" -eq 0 ]; then
    # nothing selectable and no residue: a blocked
    # overage is reported and ends the pass partial
    if [ "$l_over" -gt 0 ] || [ "$o_over" -gt 0 ]; then
      [ "$l_over" -gt 0 ] && emit_cap_over local "$live_local" "$l_over" "$l_surv_reasons"
      [ "$o_over" -gt 0 ] && emit_cap_over origin "$live_origin" "$o_over" "$o_surv_reasons"
      emit_cap_kept
      partial=3
    fi
    return 0
  fi
  # --- execution, per store: the archive-before-
  # delete machinery runs in the store that holds
  # the excess (its objects live there), under a
  # per-store cap directory; the origin excess
  # executes in the principal's store. Summaries
  # are group-level, below.
  local -a exec_stores=()
  for e in "${cap_l_excess[@]:-}"; do
    [ -z "$e" ] && continue
    sel_store="${e##*|}"
    is_in "$sel_store" "${gone_stores[@]:-}" && continue
    is_in "$sel_store" "${exec_stores[@]:-}" || exec_stores+=("$sel_store")
  done
  if [ "${#cap_o_excess[@]}" -gt 0 ]; then
    is_in "$main_dir" "${exec_stores[@]:-}" || exec_stores+=("$main_dir")
  fi
  for rstore in "${residue_stores[@]:-}"; do
    [ -n "$rstore" ] && ! is_in "$rstore" "${exec_stores[@]:-}" && exec_stores+=("$rstore")
  done
  local xstore xbase xdir xsuffix
  for xstore in "${exec_stores[@]:-}"; do
    [ -n "$xstore" ] || continue
    EXEC_L_EXCESS=(); EXEC_O_EXCESS=()
    for e in "${cap_l_excess[@]:-}"; do
      [ -z "$e" ] && continue
      [ "${e##*|}" = "$xstore" ] && EXEC_L_EXCESS+=("${e%|*}")
    done
    if [ "$xstore" = "$main_dir" ]; then
      EXEC_O_EXCESS=("${cap_o_excess[@]:-}")
      xdir="$ARCHIVE_ROOT/$TODAY/${slug}-branch-cap"
    else
      xsuffix="$(basename "$xstore" | tr -c 'a-zA-Z0-9._-' '-')"
      xdir="$ARCHIVE_ROOT/$TODAY/${slug}-branch-cap-$xsuffix"
    fi
    xbase="$base_branch"
    if ! $GIT -C "$xstore" show-ref --verify --quiet "refs/heads/$xbase" 2>/dev/null; then
      xbase="$($GIT -C "$xstore" branch --show-current 2>/dev/null)"
    fi
    if [ "$CAP_STORE_GIT_FAILED" = "1" ]; then
      echo "BRANCH-CAP-SKIP repo=$slug store=$(basename "$xstore") reason=store-git-failed" >>"$RESULT_FILE"
      partial=3
      continue
    fi
    if [ "$(date +%s)" -ge "$CAP_DEADLINE_EPOCH" ]; then
      echo "BRANCH-CAP-SKIP repo=$slug store=$(basename "$xstore") reason=phase-budget" >>"$RESULT_FILE"
      partial=3
      continue
    fi
    cap_execute_store "$xstore" "$xdir" "$xbase"
  done
  if [ "${#cap_l_excess[@]}" -gt 0 ]; then
    echo "BRANCH-CAP repo=$slug side=local live=$live_local cap=$bcap archived=${#cap_l_excess[@]}" >>"$RESULT_FILE"
    echo "act=branch-cap repo=$slug side=local live=$live_local cap=$bcap archived=${#cap_l_excess[@]} epoch=$NOW" >>"$LEDGER_FILE"
  fi
  if [ "${#cap_o_excess[@]}" -gt 0 ]; then
    echo "BRANCH-CAP repo=$slug side=origin live=$live_origin cap=$bcap archived=${#cap_o_excess[@]}" >>"$RESULT_FILE"
    echo "act=branch-cap repo=$slug side=origin live=$live_origin cap=$bcap archived=${#cap_o_excess[@]} epoch=$NOW" >>"$LEDGER_FILE"
  fi
  if [ "$l_over" -gt 0 ] || [ "$o_over" -gt 0 ]; then
    [ "$l_over" -gt 0 ] && emit_cap_over local "$live_local" "$l_over" "$l_surv_reasons"
    [ "$o_over" -gt 0 ] && emit_cap_over origin "$live_origin" "$o_over" "$o_surv_reasons"
    emit_cap_kept
    partial=3
  fi
}

# Archive-before-delete execution for ONE store:
# stage the store's excess (EXEC_L_EXCESS, plus
# EXEC_O_EXCESS in the principal's store) into a
# verified bundle, merge it into the standing
# archive set under the lock (the adoption runs
# there), then delete — local refs from this
# store, origin refs through the queue. main_dir
# rebinds to the store for the whole act.
cap_execute_store() {
  local store_dir="$1"
  local cap_dir="$2"
  local store_base="$3"
  local main_dir="$store_dir"
  local -a cap_l_excess=("${EXEC_L_EXCESS[@]:-}")
  local -a cap_o_excess=("${EXEC_O_EXCESS[@]:-}")
  # --- archive-before-delete: one bundle per repo per pass
  local manifest="$cap_dir/manifest.tsv"
  local cap_fail=""
  local cap_err=""
  local cap_err_tmp="$cap_dir/.cap-err.$$"
  # cap_run <cmd...>: a covered command run with its
  # stdout discarded and its stderr captured into
  # cap_err — sanitized to one line of at most 300
  # chars — so the step that sets cap_fail also keeps
  # the command's own error text for the
  # BRANCH-CAP-FAIL line. Returns the command's status.
  cap_run() {
    local raw rc
    raw="$("$@" 2>&1 >/dev/null)"; rc=$?
    cap_err="$(printf '%s' "$raw" | tr '\n' ' ' | cut -c 1-300)"
    return "$rc"
  }
  # cap_err_load: fold the stderr a stdout-carrying
  # covered command (list-heads, for-each-ref) left in
  # cap_err_tmp into cap_err, same sanitization.
  cap_err_load() {
    [ -f "$cap_err_tmp" ] || return 0
    cap_err="$(tr '\n' ' ' <"$cap_err_tmp" | cut -c 1-300)"
  }
  # ref -> this pass's sides ("local", "origin", or
  # "local,origin"); a branch whose local and origin tips
  # differ stages its origin tip under <branch>@origin so
  # both tips survive.
  declare -A new_side=()
  # final archive ref -> this pass's staged "sha|epoch"
  declare -A pass_row=()
  local -a stage_refs=()
  local sha ep ref cur heads_n=""
  # This pass's staging lives in its own ref namespace
  # and its own bundle file, both keyed by the worker's
  # pid: concurrent passes over this repo share neither,
  # so neither can stage over, bundle over, or clean up
  # the other's in-flight archive work.
  local stage_ns="refs/archive-cap-stage-$$"
  local staged_bundle="$cap_dir/branches.bundle.staged-$$"
  mkdir -p "$cap_dir" 2>/dev/null || cap_fail="archive-unwritable"
  [ -z "$cap_fail" ] && : >"$cap_err_tmp"
  if [ -z "$cap_fail" ]; then
    for e in "${cap_l_excess[@]:-}"; do
      [ -z "$e" ] && continue
      ep="${e%%|*}"; rest="${e#*|}"; nm="${rest%%|*}"; sha="${rest#*|}"
      ref="refs/archive-cap/$nm"
      cap_run $GIT -C "$main_dir" update-ref "$stage_ns/$nm" "$sha" || { cap_fail="archive-stage-failed"; break; }
      stage_refs+=("$stage_ns/$nm")
      pass_row["$ref"]="$sha|$ep"
      new_side["$ref"]="local"
    done
  fi
  if [ -z "$cap_fail" ]; then
    for e in "${cap_o_excess[@]:-}"; do
      [ -z "$e" ] && continue
      ep="${e%%|*}"; rest="${e#*|}"; nm="${rest%%|*}"; sha="${rest#*|}"
      ref="refs/archive-cap/$nm"
      if [ -n "${pass_row[$ref]:-}" ] && [ "${pass_row[$ref]%%|*}" != "$sha" ] && [ "${new_side[$ref]:-}" = "local" ]; then
        ref="refs/archive-cap/$nm@origin"
        cap_run $GIT -C "$main_dir" update-ref "$stage_ns/$nm@origin" "$sha" || { cap_fail="archive-stage-failed"; break; }
        stage_refs+=("$stage_ns/$nm@origin")
        pass_row["$ref"]="$sha|$ep"
        new_side["$ref"]="origin"
      else
        # A same-tip branch in excess on both sides
        # stages ONE ref: the local loop already laid
        # it, and a duplicate stage_refs entry makes
        # the bundle's head count fall short of the
        # staged count, failing the pass's own verify
        # below (bundle-verify-failed on every
        # both-sides excess). Only the side bookkeeping
        # moves here.
        if [ -z "${pass_row[$ref]:-}" ]; then
          cap_run $GIT -C "$main_dir" update-ref "$stage_ns/$nm" "$sha" || { cap_fail="archive-stage-failed"; break; }
          stage_refs+=("$stage_ns/$nm")
        fi
        pass_row["$ref"]="$sha|$ep"
        if [ "${new_side[$ref]:-}" = "local" ]; then
          new_side["$ref"]="local,origin"
        else
          new_side["$ref"]="origin"
        fi
      fi
    done
  fi
  # This pass's bundle, staged alone and verified before
  # it touches the standing archive. From here on the
  # staged FILE is this pass's durable copy of its
  # excess; the staging refs are scratch and are dropped
  # whatever the outcome — the file, not the namespace,
  # is what a failure leaves behind, named in the
  # failure line.
  if [ -z "$cap_fail" ] && [ "${#stage_refs[@]}" -gt 0 ]; then
    rm -f "$staged_bundle"
    local -a staged_args=()
    mapfile -t staged_args < <(cap_bundle_args "$main_dir" "$base_branch" "${stage_refs[@]}")
    if ! cap_run timeout "$(cap_bound 300)" $GIT -C "$main_dir" bundle create "$staged_bundle" "${staged_args[@]}"; then
      cap_fail="bundle-create-failed"
    elif ! cap_run timeout "$(cap_bound 300)" $GIT -C "$main_dir" bundle verify "$staged_bundle"; then
      cap_fail="bundle-verify-failed"
    else
      heads_n="$($GIT -C "$main_dir" bundle list-heads "$staged_bundle" 2>"$cap_err_tmp" | wc -l)"
      if [ "$heads_n" -ne "${#stage_refs[@]}" ]; then
        cap_fail="bundle-verify-failed"; cap_err_load
      fi
    fi
    for ref in "${stage_refs[@]:-}"; do
      [ -n "$ref" ] && $GIT -C "$main_dir" update-ref -d "$ref" 2>/dev/null
    done
  fi
  # --- merge into the standing archive, under the
  # per-archive-directory flock: the archive is a SET
  # of per-pass bundle files, never a re-packed union.
  # The staged bundle — created and verified above —
  # is renamed into the set, and the manifest is
  # rewritten (temp file, rename) to row every head
  # against the file that carries it. The earlier form
  # fetched the standing bundle and this pass's staged
  # bundle into refs/archive-cap and re-packed their
  # union from the live store on every pass: the
  # namespace was never cleaned on the failure path,
  # so each failed pass left its staged refs standing
  # in it and the next union had to carry them all —
  # on the derivative store the namespace reached 51
  # refs and the union create died at its bound on
  # every pass while the staged create beside it
  # succeeded. Passes serialize only here, never on
  # bundle creation above.
  local cap_lock="$cap_dir/.merge.lock"
  local manifest_tmp="$cap_dir/.manifest.tsv.merge-$$"
  local cap_lock_fd=""
  local pass_bundle="$cap_dir/branches-$NOW-$$-$(date +%s%N).bundle"
  if [ -z "$cap_fail" ]; then
    if ! : >>"$cap_lock" 2>/dev/null; then
      cap_fail="archive-unwritable"
    else
      exec {cap_lock_fd}>"$cap_lock"
      flock -x "$cap_lock_fd" 2>/dev/null || cap_fail="archive-lock-failed"
    fi
  fi
  # The standing manifest's rows, carried forward
  # (cap_read_prior_manifest, in the support leaf):
  # prior_lines verbatim, prior_file_keys the subset
  # naming a file that stands in the cap dir,
  # old_side a re-staged row's side fallback.
  local -a prior_lines=()
  local -A prior_file_keys=() old_side=()
  if [ -z "$cap_fail" ]; then
    cap_read_prior_manifest
  fi
  # This pass's rows, from the staging bookkeeping:
  # branch, tip sha, tip date, sides, and the pass
  # bundle's name — keyed into pass_keys so a carried
  # prior row for the same branch and tip is
  # superseded by this pass's row (the newest staging
  # wins, as the pre-lock staging order had it).
  local -a pass_rows=()
  local -A pass_keys=()
  local sref ssha sep sside bname
  if [ -z "$cap_fail" ]; then
    for sref in "${!pass_row[@]}"; do
      ssha="${pass_row[$sref]%%|*}"; sep="${pass_row[$sref]##*|}"
      bname="${sref#refs/archive-cap/}"
      sside="${new_side[$sref]:-${old_side[$bname|$ssha]:-prior}}"
      case "$bname" in
        *@origin)
          bname="${bname%@origin}"
          [ "$sside" = "prior" ] && sside="origin"
          ;;
      esac
      pass_rows+=("$bname"$'\t'"$ssha"$'\t'"$(iso_of "$sep")"$'\t'"$sside"$'\t'"$(basename "$pass_bundle")")
      pass_keys["$bname|$ssha"]=1
    done
  fi
  local -a adopt_rows=() adopt_refs=()
  local -A adopt_keys=()
  cap_adopt_namespace
  if [ -z "$cap_fail" ] && [ "${#stage_refs[@]}" -gt 0 ]; then
    mv "$staged_bundle" "$pass_bundle" 2>/dev/null || cap_fail="archive-unwritable"
  fi
  if [ -z "$cap_fail" ]; then
    # Manifest: header carries the restore form; one
    # row per archived head (branch, tip sha, tip date
    # ISO, sides trimmed, the bundle file that carries
    # it). Written to a temp file and renamed over,
    # inside the lock, so the manifest on disk always
    # stands whole beside the set it rows.
    {
      echo "# branch-cap archive repo=$slug epoch=$NOW"
      echo "# bundles: one bundle file per pass in this directory; each row's bundle column names the file that carries it"
      echo "# restore_1=git -C $main_dir fetch <bundle-file> <tip_sha>"
      echo "# restore_2=git -C $main_dir branch <branch> FETCH_HEAD"
      echo "# prerequisites: a bundle's negative refs are ancestors of $base_branch; restore where that history stands"
      printf 'branch\ttip_sha\ttip_date\tsides\tbundle\n'
      local ln pk prest
      for ln in "${prior_lines[@]:-}"; do
        [ -n "$ln" ] || continue
        prest="${ln#*$'\t'}"
        pk="${ln%%$'\t'*}|${prest%%$'\t'*}"
        [ -n "${pass_keys[$pk]:-}" ] && continue
        [ -n "${adopt_keys[$pk]:-}" ] && continue
        printf '%s\n' "$ln"
      done
      for ln in "${pass_rows[@]:-}"; do
        [ -n "$ln" ] && printf '%s\n' "$ln"
      done
      for ln in "${adopt_rows[@]:-}"; do
        [ -n "$ln" ] && printf '%s\n' "$ln"
      done
    } >"$manifest_tmp"
    mv "$manifest_tmp" "$manifest"
  fi
  if [ -n "$cap_fail" ]; then
    # A git-path failure marks the group's history for
    # this pass: sibling stores share it, so the phase
    # skips them by name instead of re-walking the same
    # damaged store until the worker's bound.
    case "$cap_fail" in
      bundle-*|*-bundle-*|archive-stage-failed) CAP_STORE_GIT_FAILED=1 ;;
    esac
    if [ "$CAP_STORE_GIT_FAILED" = "1" ]; then
      # Filesystem escalation for this store's selected
      # local copies (trim_branchesc.sh): preserved-
      # elsewhere copies delete on that preservation;
      # the rest stand named under the failure below.
      cap_escalate_failed_store
    fi
    rm -f "$manifest_tmp" "$cap_err_tmp"
    if [ -n "$cap_lock_fd" ]; then
      flock -u "$cap_lock_fd" 2>/dev/null
      exec {cap_lock_fd}>&-
    fi
    # the staged file, when one stands, is left in place
    # and named: it is this pass's only copy of its
    # excess until a later pass rows it by adoption.
    local fail_line="BRANCH-CAP-FAIL repo=$slug reason=$cap_fail bundle=$cap_dir"
    [ -e "$staged_bundle" ] && fail_line="$fail_line staged=$staged_bundle"
    [ -n "$cap_err" ] && fail_line="$fail_line err=$cap_err"
    echo "$fail_line" >>"$RESULT_FILE"
    local ledger_err=""
    [ -n "$cap_err" ] && ledger_err=" err=$(printf '%s' "$cap_err" | tr ' ' '_' | cut -c 1-120)"
    echo "act=branch-cap-fail repo=$slug reason=$cap_fail epoch=$NOW$ledger_err" >>"$LEDGER_FILE"
    partial=3
    return 0
  fi
  # Rowed namespace refs leave the namespace; a ref
  # rowed against the namespace itself stands.
  for aref in "${adopt_refs[@]:-}"; do
    [ -n "$aref" ] && $GIT -C "$main_dir" update-ref -d "$aref" 2>/dev/null
  done
  local aln
  for aln in "${adopt_rows[@]:-}"; do
    [ -n "$aln" ] || continue
    echo "BRANCH-CAP-ADOPTED repo=$slug branch=$(printf '%s' "$aln" | cut -f1) bundle=$(printf '%s' "$aln" | cut -f5)" >>"$RESULT_FILE"
    echo "act=branch-cap-adopted repo=$slug branch=$(printf '%s' "$aln" | cut -f1) epoch=$NOW" >>"$LEDGER_FILE"
  done
  # The package's purge manifest (owner ruling,
  # 2026-11-26: bundles are inside the trim regime,
  # past their grace like any archive): the clean
  # script purges by the in-dir manifest form, so the
  # branch-cap package carries one — repo and expiry,
  # no branch (its branches are already deleted; the
  # bundle is their record, and the record expires on
  # the archive's own 1-hour grace, refreshed at every
  # archive write).
  {
    echo "repo=$slug"
    echo "tree=${slug}-branch-cap"
    echo "kind=branch-cap"
    echo "expiry_epoch=$EXPIRY_EPOCH"
  } >"$cap_dir/manifest.txt"
  local pln
  for pln in "${pass_rows[@]:-}"; do
    [ -n "$pln" ] || continue
    echo "BRANCH-ARCHIVED repo=$slug branch=$(printf '%s' "$pln" | cut -f1) sides=$(printf '%s' "$pln" | cut -f4) sha=$(printf '%s' "$pln" | cut -f2) bundle=$pass_bundle" >>"$RESULT_FILE"
    echo "act=branch-archived repo=$slug branch=$(printf '%s' "$pln" | cut -f1) sides=$(printf '%s' "$pln" | cut -f4) sha=$(printf '%s' "$pln" | cut -f2) epoch=$NOW" >>"$LEDGER_FILE"
  done
  flock -u "$cap_lock_fd" 2>/dev/null
  exec {cap_lock_fd}>&-
  # merged: the staged file now stands in the archive
  # under its pass name (renamed inside the lock).
  rm -f "$cap_err_tmp"
  # --- deletions, only now that the archive verifies ---
  # No worktree is ever detached to free a ref: a
  # selected copy that was checked out at census had its
  # holding tree archived by the checkout disposition
  # before this execution, so its checkout no longer
  # stands. A branch checked out mid-pass (after the
  # census) fails its delete inside trim_local_branch and
  # records BRANCH-LOCAL-FAIL, as any delete failure
  # does — an outcome, not an exemption.
  for e in "${cap_l_excess[@]:-}"; do
    [ -z "$e" ] && continue
    rest="${e#*|}"; nm="${rest%%|*}"; sha="${rest#*|}"
    TRIM_STORE_DIR="$store_dir" TRIM_STORE_BASE="$store_base" trim_local_branch "$nm" || partial=3
  done
  for e in "${cap_o_excess[@]:-}"; do
    [ -z "$e" ] && continue
    rest="${e#*|}"; nm="${rest%%|*}"; sha="${rest#*|}"
    enqueue_branch "$nm" "$sha" cap
  done
}

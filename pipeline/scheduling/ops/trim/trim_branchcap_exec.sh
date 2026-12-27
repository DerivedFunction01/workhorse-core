# trim_branchcap_exec.sh — the branch cap phase's
# per-store execution: archive-before-delete for one
# store (stage the store's excess into a verified
# bundle, merge it into the standing archive set
# under the lock, then delete). Sourced by
# ops/worktree_trim.sh after trim_branchcap.sh;
# called from branch_cap_phase. Reads the phase's
# locals (EXEC_L_EXCESS, EXEC_O_EXCESS) as its
# arguments' backing arrays and the sweep's state
# through bash dynamic scoping, as the phase does.
#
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
  # on the specimen store the namespace reached 51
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
    echo "BRANCH-ARCHIVED repo=$slug branch=$(printf '%s' "$pln" | cut -f1) sides=$(printf '%s' "$pln" | cut -f4) sha=$(printf '%s' "$pln" | cut -f2) bundle=$pass_bundle cleanup-defect=originating-seat trim-role=backstop" >>"$RESULT_FILE"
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

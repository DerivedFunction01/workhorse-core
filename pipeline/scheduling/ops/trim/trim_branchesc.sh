#!/usr/bin/env bash
# Branch-level filesystem escalation for the branch
# cap phase (owner ruling: rm -rf or mv as last
# resort, without waiting on the git path). Sourced
# by ops/worktree_trim.sh before trim_branchcap.sh;
# called from cap_execute_store when a store's cap
# execution fails on the git path. Reads the caller's
# scope: slug, main_dir (bound to the executing
# store), store_dir, cap_l_excess, cap_fail,
# RESULT_FILE, LEDGER_FILE, NOW.

# branch_tip_preserved <name> <sha> <store>: the
# copy's tip stands outside its own store — the same
# branch at the same tip in another member store of
# the group, or an origin head at the same tip. The
# origin read is an ls-remote through the executing
# store: it talks to the remote and never touches a
# local object store, so it answers for a damaged
# store too.
branch_tip_preserved() {
  local nm="$1" sha="$2" self_store="$3" sroot oref _
  for sroot in "${store_roots[@]:-}"; do
    [ -n "$sroot" ] || continue
    [ "$sroot" = "$self_store" ] && continue
    [ "$($GIT -C "$sroot" rev-parse --verify --quiet "refs/heads/$nm" 2>/dev/null)" = "$sha" ] && return 0
  done
  while IFS=$'\t' read -r oref _; do
    [ "$oref" = "$sha" ] && return 0
  done < <(timeout 60 $GIT -C "$main_dir" ls-remote --heads origin 2>/dev/null)
  return 1
}

# cap_bound <want>: a step timeout clamped to the
# phase's remaining budget (the deadline is the
# caller's CAP_DEADLINE_EPOCH), so no step — and no
# stack of steps — runs past the phase deadline.
cap_bound() {
  local want="$1" left
  left=$(( CAP_DEADLINE_EPOCH - $(date +%s) ))
  [ "$left" -lt 5 ] && left=5
  [ "$want" -gt "$left" ] && want="$left"
  echo "$want"
}

# cap_escalate_failed_store: the archive bundle
# cannot be staged from this store, so each selected
# local copy whose tip is preserved outside the store
# is deleted on that preservation and recorded as an
# fs disposition; a copy preserved nowhere stands,
# named, under the store's failure line.
cap_escalate_failed_store() {
  local erow eparts ename esha
  for erow in "${cap_l_excess[@]:-}"; do
    [ -z "$erow" ] && continue
    eparts="${erow#*|}"; ename="${eparts%%|*}"; esha="${eparts##*|}"
    if branch_tip_preserved "$ename" "$esha" "$store_dir" \
        && $GIT -C "$main_dir" update-ref -d "refs/heads/$ename" 2>/dev/null; then
      echo "BRANCH-ARCHIVED repo=$slug branch=$ename sides=local sha=$esha form=fs-delete store=$store_dir" >>"$RESULT_FILE"
      echo "act=branch-archived repo=$slug branch=$ename sides=local sha=$esha epoch=$NOW" >>"$LEDGER_FILE"
      echo "act=fs-disposition repo=$slug branch=$ename form=fs-delete reason=$cap_fail epoch=$NOW" >>"$LEDGER_FILE"
    else
      echo "BRANCH-CAP-KEPT repo=$slug side=local branch=$ename store=$store_dir reason=store-git-failed" >>"$RESULT_FILE"
    fi
  done
}

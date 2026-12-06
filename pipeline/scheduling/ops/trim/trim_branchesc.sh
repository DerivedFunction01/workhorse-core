#!/usr/bin/env bash
# Branch-level support for the branch cap phase: the
# bundle argument builder, the checkout dispositions,
# and the filesystem escalation (owner ruling: rm -rf
# or mv as last resort, without waiting on the git
# path). Sourced by ops/worktree_trim.sh before
# trim_branchcap.sh; the escalation is called from
# cap_execute_store when a store's cap execution fails
# on the git path. Reads the caller's scope: slug,
# main_dir (bound to the executing store), store_dir,
# cap_l_excess, cap_fail, RESULT_FILE, LEDGER_FILE,
# NOW.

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

# cap_bundle_args <dir> <base> <ref...>: the bundle
# argument list for a cap archive bundle — the refs,
# plus one ^<merge-base> prerequisite per ref whose
# history meets the base, deduplicated. The pack then
# holds each ref's delta against the standing base
# instead of the base's whole history: on a store
# whose branches share a long history, the full form's
# walk exceeds any bound the pass can afford (the
# derivative store's union bundle measured past 900 s
# against seconds for the delta form), and its
# timeout recorded bundle-create-failed while the
# store's whole selection stood. A prerequisite is an
# ancestor of the base by construction, so the bundle
# verifies in the executing store and restores
# wherever the base's history stands. Three refs keep
# the full form for their own closure: one with no
# merge-base (unrelated history), one whose merge-base
# is its own tip (the prerequisite would empty its
# pack), and one whose merge-base is another carried
# ref's tip (a negative ref excludes globally — that
# ref's closure rides through its own head instead).
# The reads ride git directly: the phase's cap_run
# discards stdout by design (it sanitizes stderr), so
# a captured read through it would always come back
# empty.
cap_bundle_args() {
  local dir="$1" base="$2"; shift 2
  local -A tips=() seen=()
  local r mb tip
  for r in "$@"; do
    tip=$($GIT -C "$dir" rev-parse "$r" 2>/dev/null) || tip=""
    [ -n "$tip" ] && tips[$tip]=1
  done
  for r in "$@"; do
    printf '%s\n' "$r"
    mb=$($GIT -C "$dir" merge-base "$base" "$r" 2>/dev/null) || mb=""
    if [ -n "$mb" ] && [ -z "${seen[$mb]:-}" ] \
        && [ -z "${tips[$mb]:-}" ]; then
      seen[$mb]=1
      printf '^%s\n' "$mb"
    fi
  done
}

# Checkout dispositions (owner ruling, 2026-12-05): the
# archive act for the tree holding a selected copy. The
# worktree form binds main_dir to the tree's own store
# (its prune context and manifest principal); the clone
# form archives a member clone root whole — every copy
# it held leaves the standing population with it, its
# refs preserved in the clone's verified bundle. Each
# returns non-zero when the tree still stands, and the
# caller then unselects the copy.
disposition_worktree() {
  local store="$1" nm="$2" holder="$3"
  local main_dir="$store"
  local hh aa mm dd
  hh="$($GIT -C "$store" rev-parse --verify --quiet "refs/heads/$nm" 2>/dev/null)"
  [ -n "$hh" ] || return 1
  aa=0; mm=0
  if $GIT -C "$store" show-ref --verify --quiet "refs/heads/$base_branch" 2>/dev/null; then
    aa="$($GIT -C "$store" rev-list --count "$base_branch..$nm" 2>/dev/null || echo 0)"
    $GIT -C "$store" merge-base --is-ancestor "$nm" "$base_branch" 2>/dev/null && mm=1
  fi
  dd=0; [ -n "$($GIT -C "$holder" status --porcelain 2>/dev/null)" ] && dd=1
  archive_worktree_act "$holder" "$nm" "$hh" "$aa" "$mm" "$dd" "$(basename "$holder")" "branch-disposition"
}

disposition_clone() {
  local store="$1" nm="$2"
  local main_dir="$store"
  local hh aa mm dd
  hh="$($GIT -C "$store" rev-parse HEAD 2>/dev/null)"
  [ -n "$hh" ] || return 1
  aa=0; mm=0
  if $GIT -C "$store" show-ref --verify --quiet "refs/heads/$base_branch" 2>/dev/null; then
    aa="$($GIT -C "$store" rev-list --count "$base_branch..HEAD" 2>/dev/null || echo 0)"
    $GIT -C "$store" merge-base --is-ancestor HEAD "$base_branch" 2>/dev/null && mm=1
  fi
  dd=0; [ -n "$($GIT -C "$store" status --porcelain 2>/dev/null)" ] && dd=1
  trim_clone_target "$store" "$nm" "$hh" "$aa" "$mm" "$dd" "$(basename "$store")"
  [ ! -d "$store" ]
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

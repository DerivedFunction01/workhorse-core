#!/usr/bin/env bash
# Branch-level support for the branch cap phase: the
# landing-verification tests, the bundle argument
# builder, the checkout dispositions, the
# archive-namespace adoption, and the filesystem
# escalation (owner ruling: rm -rf or mv as last
# resort, without waiting on the git path). Sourced
# by ops/worktree_trim.sh before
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

# cap_store_base <store>: the base the sweep judges a
# store against — the group base branch where the store
# carries it, else the store's own checked-out branch
# (the same derivation branch_sweep_store lays its
# survivors against). Empty when neither stands.
cap_store_base() {
  if $GIT -C "$1" show-ref --verify --quiet "refs/heads/$base_branch" 2>/dev/null; then
    echo "$base_branch"
  else
    $GIT -C "$1" branch --show-current 2>/dev/null
  fi
}

# cap_landing_local <store> <sha>: the verified-landing
# test for one local cap-census row (the 2026-12-12
# rule): the row's tip is contained in the store's
# base — the same containment the sweep computes for
# that store. No base standing, no verification: the
# row is not landing-verified.
cap_landing_local() {
  local sb
  sb="$(cap_store_base "$1")"
  [ -n "$sb" ] || return 1
  $GIT -C "$1" merge-base --is-ancestor "$2" "refs/heads/$sb" 2>/dev/null
}

# cap_landing_origin <sha>: the same test for an origin
# cap-census row, against the principal line's origin
# base in the principal's store. No base fetched, no
# verification.
cap_landing_origin() {
  [ "${have_base:-0}" -eq 1 ] || return 1
  $GIT -C "$main_dir" merge-base --is-ancestor "$1" "refs/remotes/origin/$base_branch" 2>/dev/null
}

# cap_residue_local <name>: the trim's own residue
# test for one local cap-census row. A branch in the
# trim's own autocommit namespace (the minting prefix
# in trim_archive.sh) is the trimmer's snapshot of a
# tree's uncommitted state; when the holding tree no
# longer stands, the snapshot is residue the trim
# itself made, and it is selectable on the same
# archive-before-delete terms as a landed branch —
# the bundle preserves it whole, and no programme
# work rides a copy whose tree is gone. A copy still
# checked out in a standing tree is live work, not
# residue, and never qualifies: the caller applies
# this test only to rows the blocked map leaves
# unblocked. The namespace is a property of the
# machinery, not of any programme.
cap_residue_local() {
  case "$1" in
    trim/autocommit-*) return 0 ;;
  esac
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


# cap_store_has_residue <store> <cap_dir>: whether
# the store carries archive residue — any ref
# under refs/archive-cap or
# refs/archive-cap-stage-*, or a manifest row in
# its cap dir naming no file (bundle column
# "namespace"). Residue is a pass trigger in its
# own right: the adoption runs for the store that
# carries it whether or not the store holds
# excess branches this pass.
cap_store_has_residue() {
  local sstore="$1" scap="$2"
  if $GIT -C "$sstore" for-each-ref --format='%(refname)' 2>/dev/null \
      | grep -qE '^refs/archive-cap(/|-stage-)'; then
    return 0
  fi
  if [ -f "$scap/manifest.tsv" ] \
      && awk -F'\t' '$5 == "namespace" { f = 1 } END { exit !f }' "$scap/manifest.tsv"; then
    return 0
  fi
  return 1
}


# cap_collect_residue_stores: append every group
# store carrying archive residue (cap_store_has_
# residue) to the caller's residue_stores. Residue
# is a trigger in its own right: a store carrying
# archive-namespace refs or a file-less manifest
# row runs its adoption this pass whether or not
# it holds excess branches — an at-cap repo's
# residue is otherwise never visited, never
# adopted, never named as failed. Reads the
# caller's scope: store_roots, gone_stores,
# main_dir, ARCHIVE_ROOT, TODAY, slug.
cap_collect_residue_stores() {
  local rstore rdir rsuffix
  for rstore in "${store_roots[@]:-}" "$main_dir"; do
    [ -n "$rstore" ] || continue
    is_in "$rstore" "${residue_stores[@]:-}" && continue
    is_in "$rstore" "${gone_stores[@]:-}" && continue
    if [ "$rstore" = "$main_dir" ]; then
      rdir="$ARCHIVE_ROOT/$TODAY/${slug}-branch-cap"
    else
      rsuffix="$(basename "$rstore" | tr -c 'a-zA-Z0-9._-' '-')"
      rdir="$ARCHIVE_ROOT/$TODAY/${slug}-branch-cap-$rsuffix"
    fi
    cap_store_has_residue "$rstore" "$rdir" && residue_stores+=("$rstore")
  done
}


# cap_read_prior_manifest: read the standing
# manifest into the caller's prior_lines (verbatim
# rows; a legacy four-field row gains the legacy
# bundle name as its bundle column), prior_file_keys
# (the subset naming a file that stands in the cap
# dir and whose heads carry the row's tip — the
# already-preserved test) and old_side
# (a re-staged row's side fallback). Called inside
# the merge lock, so the read is never torn by a
# concurrent pass's rewrite. Reads the caller's
# scope: manifest, cap_dir.
cap_read_prior_manifest() {
  local mb msha mdate mface mbundle
  local -A heads_of=()
  [ -f "$manifest" ] || return 0
  while IFS=$'\t' read -r mb msha mdate mface mbundle; do
    case "$mb" in ""|\#*|branch) continue ;; esac
    [ -n "$mbundle" ] || mbundle="branches.bundle"
    prior_lines+=("$mb"$'\t'"$msha"$'\t'"$mdate"$'\t'"$mface"$'\t'"$mbundle")
    if [ "$mbundle" != "namespace" ] && [ -f "$cap_dir/$mbundle" ]; then
      if [ -z "${heads_of[$mbundle]:-}" ]; then
        heads_of[$mbundle]="$($GIT -C "$main_dir" bundle list-heads "$cap_dir/$mbundle" 2>/dev/null | awk '{print $1}')"
      fi
      case "
${heads_of[$mbundle]}
" in
        *"
$msha
"*) prior_file_keys["$mb|$msha"]=1 ;;
      esac
    fi
    old_side["$mb|$msha"]="$mface"
  done <"$manifest"
}


# cap_adopt_namespace: build the archive for the
# refs standing in refs/archive-cap and
# refs/archive-cap-stage-* — the residue of failed
# unions under the earlier archive form, whose
# branches were deleted on the strength of bundles
# that were never rowed. Each unit (a branch at a
# tip, in either namespace, or a standing manifest
# row that names no standing file) is rowed against
# a bundle file that carries it: a leftover staged
# file or an adopt file whose heads cover it, or
# one bundle built per unit through
# cap_bundle_args. There is no namespace
# disposition: a unit that cannot be built sets
# cap_fail=adopt-bundle-failed and the pass fails
# named, its own deletions unexecuted —
# preservation rides the archive form only. A unit
# whose closure the store itself has lost (a
# damaged object: the bundle cannot be built
# because the object is gone, not because the
# build failed) is the one exception, and it is a
# repair, not a disposition: the unit is recorded
# unbuildable by name, its prior row is dropped
# from the rebuilt manifest, and its namespace
# refs are cleared with the adopted ones — the
# archive for that branch died with the object,
# and carrying the residue as a standing
# inconsistency would leave the state unrepairable
# by any later pass. Live excess selection is
# untouched by this: no branch is ever deleted on
# the strength of an unbuilt bundle.
# Appends to the caller's adopt_rows, adopt_refs
# and adopt_keys (dynamic scope, the leaf's
# standing pattern). Reads the caller's scope:
# cap_dir, staged_bundle, main_dir, base_branch,
# prior_lines, prior_file_keys, pass_keys,
# cap_err_tmp.
cap_adopt_namespace() {
  [ -n "$cap_fail" ] && return 0
  local -A unit_refs=() unit_date=() unit_seeded=()
  local -A cover_file=() cover_new=()
  local -a units=()
  local aref asha aep abase akey ustr lf
  while IFS=$'\t' read -r aref asha aep; do
    case "$aref" in
      refs/archive-cap-stage-*) abase="${aref#refs/archive-cap-stage-*/}" ;;
      refs/archive-cap/*) abase="${aref#refs/archive-cap/}" ;;
      *) continue ;;
    esac
    akey="$abase"; case "$abase" in *@origin) akey="${abase%@origin}" ;; esac
    ustr="$akey|$asha"
    if [ -z "${unit_seeded[$ustr]:-}" ]; then
      units+=("$ustr"); unit_seeded["$ustr"]=1; unit_refs["$ustr"]=""
    fi
    unit_refs["$ustr"]="${unit_refs[$ustr]}$aref "
    unit_date["$ustr"]="$(iso_of "$aep")"
  done < <($GIT -C "$main_dir" for-each-ref --format='%(refname)%09%(objectname)%09%(committerdate:unix)' 2>"$cap_err_tmp")
  local mrow mb msha
  for mrow in "${prior_lines[@]:-}"; do
    [ -n "$mrow" ] || continue
    mb="$(printf '%s' "$mrow" | cut -f1)"; msha="$(printf '%s' "$mrow" | cut -f2)"
    [ -n "${prior_file_keys[$mb|$msha]:-}" ] && continue
    ustr="$mb|$msha"
    if [ -z "${unit_seeded[$ustr]:-}" ]; then
      units+=("$ustr"); unit_seeded["$ustr"]=1; unit_refs["$ustr"]=""
      unit_date["$ustr"]="$(printf '%s' "$mrow" | cut -f3)"
    fi
  done
  for lf in "$cap_dir"/branches.bundle.staged-* "$cap_dir"/branches-adopt-*.bundle; do
    [ -f "$lf" ] || continue
    [ "$lf" = "$staged_bundle" ] && continue
    local lsha lref lbase
    while read -r lsha lref; do
      [ -n "$lsha" ] || continue
      case "$lref" in
        refs/archive-cap-stage-*) lbase="${lref#refs/archive-cap-stage-*/}" ;;
        refs/archive-cap/*) lbase="${lref#refs/archive-cap/}" ;;
        *) lbase="$lref" ;;
      esac
      case "$lbase" in *@origin) lbase="${lbase%@origin}" ;; esac
      cover_file["$lbase|$lsha"]="$lf"
    done < <($GIT -C "$main_dir" bundle list-heads "$lf" 2>/dev/null)
  done
  for ustr in "${units[@]:-}"; do
    [ -n "$ustr" ] || continue
    akey="${ustr%%|*}"; asha="${ustr##*|}"
    if [ -n "${prior_file_keys[$ustr]:-}" ] || [ -n "${pass_keys[$ustr]:-}" ]; then
      for aref in ${unit_refs[$ustr]}; do adopt_refs+=("$aref"); done
      continue
    fi
    lf="${cover_file[$ustr]:-}"
    if [ -n "$lf" ]; then
      if [ -z "${cover_new[$lf]:-}" ]; then
        case "$lf" in
          *branches.bundle.staged-*)
            cover_new[$lf]="branches-adopt-${lf##*staged-}.bundle"
            mv "$lf" "$cap_dir/${cover_new[$lf]}" 2>/dev/null || cover_new[$lf]=""
            ;;
          *) cover_new[$lf]="$(basename "$lf")" ;;
        esac
      fi
      if [ -n "${cover_new[$lf]:-}" ]; then
        adopt_rows+=("$akey"$'\t'"$asha"$'\t'"${unit_date[$ustr]}"$'\t'"prior"$'\t'"${cover_new[$lf]}")
        adopt_keys["$ustr"]=1
        for aref in ${unit_refs[$ustr]}; do adopt_refs+=("$aref"); done
        continue
      fi
    fi
    local slug_branch adopt_file aref_pick=""
    slug_branch="$(printf '%s' "$akey" | tr -c 'a-zA-Z0-9._-' '-')"
    adopt_file="$cap_dir/branches-adopt-$NOW-$$-$slug_branch.bundle"
    for aref in ${unit_refs[$ustr]}; do
      case "$aref" in refs/archive-cap/*) aref_pick="$aref" ;; esac
      [ -z "$aref_pick" ] && aref_pick="$aref"
    done
    # A row-only unit (no standing ref) is staged
    # under a build ref for the create — a bundle
    # cannot be built over a bare sha — and the
    # build ref is deleted on every outcome.
    local build_ok=0
    if [ -z "$aref_pick" ]; then
      aref_pick="refs/archive-cap-adopt/$akey"
      $GIT -C "$main_dir" update-ref "$aref_pick" "$asha" 2>/dev/null
    fi
    local -a uargs=()
    mapfile -t uargs < <(cap_bundle_args "$main_dir" "$base_branch" "$aref_pick")
    if cap_run timeout "$(cap_bound 300)" $GIT -C "$main_dir" bundle create "$adopt_file" "${uargs[@]}" \
        && cap_run timeout "$(cap_bound 300)" $GIT -C "$main_dir" bundle verify "$adopt_file"; then
      build_ok=1
    fi
    case "$aref_pick" in
      refs/archive-cap-adopt/*)
        $GIT -C "$main_dir" update-ref -d "$aref_pick" 2>/dev/null ;;
    esac
    if [ "$build_ok" -eq 1 ]; then
      adopt_rows+=("$akey"$'\t'"$asha"$'\t'"${unit_date[$ustr]}"$'\t'"prior"$'\t'"$(basename "$adopt_file")")
      adopt_keys["$ustr"]=1
      for aref in ${unit_refs[$ustr]}; do adopt_refs+=("$aref"); done
    elif ! $GIT -C "$main_dir" cat-file -e "$asha^{commit}" 2>/dev/null \
        || ! $GIT -C "$main_dir" rev-list --objects "$asha" >/dev/null 2>&1; then
      # The store itself has lost part of this
      # unit's closure (the rev-list walk meets the
      # same hole the bundle build did): no archive
      # form can preserve what the object store no
      # longer holds. Record the unit unbuildable by
      # name, drop its row from the rebuilt manifest
      # (adopt_keys), and clear its refs with the
      # adopted ones (adopt_refs) — the residue is
      # repaired away, not carried as a standing
      # inconsistency. A build failure over an
      # intact closure keeps the cap_fail path
      # below: preservation still rides the archive
      # form only.
      rm -f "$adopt_file"
      echo "BRANCH-CAP-UNBUILDABLE repo=$slug branch=$akey sha=$asha reason=object-store-damaged" >>"$RESULT_FILE"
      echo "act=branch-cap-unbuildable repo=$slug branch=$akey sha=$asha epoch=$NOW" >>"$LEDGER_FILE"
      adopt_keys["$ustr"]=1
      for aref in ${unit_refs[$ustr]}; do adopt_refs+=("$aref"); done
    else
      rm -f "$adopt_file"
      cap_fail="adopt-bundle-failed"
      return 0
    fi
  done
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

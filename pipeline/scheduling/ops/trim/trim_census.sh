# trim_census.sh — the worktree trim's census phase:
# enumerates the group's trees into activity rows
# (flush_row), applies the scope restriction, and in a
# dry run prints the CENSUS lines and ends the pass
# (CENSUS_DONE_EARLY). Sourced by ops/worktree_trim.sh;
# the phase function reads and writes the worker's
# locals (slug, main_dir, base_branch, cap, rows_file,
# census_paths, store_roots) through bash dynamic
# scoping.
#
# Group form (2026-12-05 discovery cure): the census
# covers every store root in the group — the principal
# and each clone — listing each store's registered
# worktrees from that store. The principal itself is
# never a row; a non-principal store root IS a row
# (kind=clone: the clone stands or is archived whole),
# and every worktree row carries kind=worktree. Rows:
# activity<TAB>path<TAB>branch|DETACHED<TAB>head<TAB>
# ahead<TAB>merged<TAB>dirty<TAB>kind. Ahead/merged are
# measured against the store's own base: the group base
# branch where the store carries it, else the store's
# checked-out branch, else unmeasured (-1/0).

trim_census() {
  rows_file="$(mktemp)"
  local store
  for store in "${store_roots[@]:-}"; do
    [ -n "$store" ] || continue
    census_store "$store"
  done

  # Scope restriction (the drain act's seam, supervision
  # plan Step 4): WORKTREE_TRIM_SCOPE_PATHS, a colon list
  # of absolute worktree paths, narrows this pass's census
  # to those trees — rows outside the set are dropped
  # before ranking, so they neither trim nor consume cap.
  # Unset, the pass covers the group exactly as before.
  if [ -n "${WORKTREE_TRIM_SCOPE_PATHS:-}" ]; then
    local scoped_file; scoped_file="$(mktemp)"
    while IFS=$'\t' read -r s_act s_path s_rest; do
      case ":${WORKTREE_TRIM_SCOPE_PATHS}:" in
        *":${s_path}:"*) printf '%s\t%s\t%s\n' "$s_act" "$s_path" "$s_rest" >>"$scoped_file" ;;
      esac
    done <"$rows_file"
    mv "$scoped_file" "$rows_file"
  fi

  if [ "$DRY_RUN" -eq 1 ]; then
    while IFS=$'\t' read -r act p b h a m d k; do
      echo "CENSUS repo=$slug tree=$(basename "$p") branch=$b activity=$(iso_of "$act") ahead=$a merged=$m dirty=$d kind=$k cap=$cap tier=$TIER" >>"$RESULT_FILE"
    done < <(sort -t$'\t' -k1,1rn -k2,2 "$rows_file")
    rm -f "$rows_file"; rows_file=""
    CENSUS_DONE_EARLY=1; return 0
  fi
}

# census_git <secs> <args...>: one git call under
# a timeout (F-06); a timeout logs a CENSUS-SKIP
# line and fails, so standing fallbacks apply.
census_git() {
  local secs="$1"; shift
  local out rc
  out="$(timeout "$secs" $GIT "$@" 2>/dev/null)"; rc=$?
  if [ "$rc" -eq 124 ]; then
    echo "CENSUS-SKIP repo=$slug reason=git-timeout" >>"$RESULT_FILE"
  fi
  printf '%s' "$out"
  return "$rc"
}

# tree_newest_touch <path>: the tree's newest file
# mtime (epoch seconds), read in shallow batches
# (owner ruling, 2026-12-25): the tree's top-level
# files as one batch, then one batch per top-level
# directory, each batch a walk-exclusion-pruned
# find under its own bound
# (WORKTREE_TRIM_TOUCH_BATCH_SECS, default 20)
# streaming into an awk max — a batch that hits
# its bound or fails contributes what it read and
# never aborts the census, so the deep traversal
# of a very large tree is priced per batch rather
# than standing between the pass and its window.
tree_newest_touch() {
  local root="$1" best=0 entry t
  local max_awk='NR==1 || $1 > m { m = $1 } END { if (NR) printf "%d\n", m }'
  walk_prune_args
  t="$(timeout "${WORKTREE_TRIM_TOUCH_BATCH_SECS:-20}" find "$root" -maxdepth 1 -type f ! -name .git -printf '%T@\n' 2>/dev/null | awk "$max_awk")"
  [ -n "$t" ] && best="$t"
  local -a excl_names=()
  while IFS= read -r n; do excl_names+=( "$n" ); done < <(walk_exclude_names)
  while IFS= read -r entry; do
    [ -d "$entry" ] || continue
    # A top-level directory the exclusion set names
    # is never a batch: the set prunes by name at
    # every depth, the batch root included.
    is_in "$(basename "$entry")" "${excl_names[@]:-}" && continue
    t="$(timeout "${WORKTREE_TRIM_TOUCH_BATCH_SECS:-20}" find "$entry" -path '*/.git' -prune -o "${WALK_PRUNE_ARGS[@]}" -o -type f -printf '%T@\n' 2>/dev/null | awk "$max_awk")"
    [ -n "$t" ] && [ "$t" -gt "$best" ] && best="$t"
  done < <(timeout "${WORKTREE_TRIM_TOUCH_BATCH_SECS:-20}" find "$root" -mindepth 1 -maxdepth 1 ! -name .git 2>/dev/null)
  echo "$best"
}

census_store() {
  # $1 = a store root of the group. Appends its rows to
  # $rows_file and its paths to census_paths.
  local store_dir="$1"
  local store_base="$base_branch"
  if ! census_git 15 -C "$store_dir" show-ref --verify --quiet "refs/heads/$store_base" >/dev/null; then
    store_base="$(census_git 15 -C "$store_dir" branch --show-current)"
  fi
  local line
  local cur_path="" cur_branch="DETACHED" cur_head=""
  flush_row() {
    [ -z "$cur_path" ] && return
    local kind="worktree"
    if [ "$cur_path" = "$store_dir" ]; then
      [ "$store_dir" = "$main_dir" ] && return
      kind="clone"
    fi
    census_paths+=("$cur_path")
    local last_commit=0 newest_touch=0 activity ahead=-1 merged=0 dirty=0
    if [ -d "$cur_path" ]; then
      last_commit="$(census_git 15 -C "$cur_path" log -1 --format=%ct HEAD || echo 0)"
      [ -z "$last_commit" ] && last_commit=0
      newest_touch="$(tree_newest_touch "$cur_path")"
      [ -z "$newest_touch" ] && newest_touch=0
      activity=$(( last_commit > newest_touch ? last_commit : newest_touch ))
      if [ "$cur_head" != "" ] && [ -n "$store_base" ]; then
        ahead="$(census_git 15 -C "$cur_path" rev-list --count "$store_base..HEAD" || echo -1)"
        if census_git 15 -C "$cur_path" merge-base --is-ancestor HEAD "$store_base" >/dev/null; then merged=1; fi
      fi
      [ -n "$(census_git 15 -C "$cur_path" status --porcelain)" ] && dirty=1
    else
      activity=0
    fi
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$activity" "$cur_path" "$cur_branch" "$cur_head" "$ahead" "$merged" "$dirty" "$kind" >>"$rows_file"
  }
  while IFS= read -r line; do
    case "$line" in
      "worktree "*) flush_row; cur_path="${line#worktree }"; cur_branch="DETACHED"; cur_head="" ;;
      "HEAD "*) cur_head="${line#HEAD }" ;;
      "branch refs/heads/"*) cur_branch="${line#branch refs/heads/}" ;;
    esac
  done <<EOF
$(census_git 30 -C "$store_dir" worktree list --porcelain)
EOF
  flush_row
}

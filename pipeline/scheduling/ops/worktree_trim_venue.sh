#!/usr/bin/env bash
# Worktree trim, venue form — the same trim system running
# on a local venue (owner ruling, 2026-11-26: the same
# platform repo/cron system maintains the venues' disk
# under the identical rules, so a venue never fills up
# waiting on a manual rescue — a host drive filling is
# this failure's venue form). Dispatched hourly
# by the venue-trim-hourly scheduler entry through the
# venue runner; the script itself runs ON the venue,
# against the venue home it is pointed at.
#
# The venue's surfaces, and the identical rules on each:
#   run trees ($HOME/runs/<run-id>/): the runner's
#     per-fire scratch. Capped by count, ranked by
#     activity (the newest mtime in the tree's top two
#     levels — the root's own mtime freezes near launch
#     while the job works below it); the excess oldest
#     are removed whole. The same store is also capped
#     by bytes: past the count leg, the store's measured
#     total is brought under the byte budget by the
#     same ranked list, cutting oldest-first until the
#     measured cuts cover the excess — the count cap
#     alone cannot see one huge tree, and the byte leg
#     is what binds before the venue's disk warn line
#     does. Run RECORDS live on the controller side
#     permanently; the tree is scratch.
#   clones (every git repo rooted under $HOME, outside
#     runs/ and the cache surface): job clones, mirrors,
#     lane worktrees. A dirty clone is auto-committed in
#     place first — on its checked-out branch, or for a
#     detached clone onto trim/autocommit-<basename> —
#     with the clone's configured identity, never an
#     invented one; the commit covers the whole working
#     state, index included. Then the population ranks
#     by activity (newest of the root, .git/index and
#     .git/FETCH_HEAD mtimes) and the excess oldest are
#     removed. A worktree clone's removal prunes its
#     registration from its main clone.
#   bundles (*.bundle under $HOME, outside runs/):
#     transport copies; a bundle is never a preservation
#     claim, and every bundle the census finds is cut.
#   caches (every sub-store of $HOME/.cache, plus
#     $HOME/.npm/_cacache as one entry; the ms-playwright
#     store enters as its per-build directories):
#     provisioning residue — package and browser caches
#     that regrow with every fire and no other surface
#     bounds. Capped by total bytes; over budget, whole
#     stores are cut oldest-first by newest-content
#     mtime until the total stands under budget.
# No state exempts a surface: not dirty, not unlanded,
# not a live process, not a claimed in-flight run, not
# an unmeasurable tree (a tree whose measure fails is
# cut — its bytes cannot be priced, so it cannot stand
# in a budget the pass must verify). A clone whose
# auto-commit fails is reported by name
# (AUTOCOMMIT-FAILED) and still ranks and cuts like any
# other — the failure is named, the cap still binds.
# Every postcondition is repaired in-pass: the pass
# ends with each population at or under its cap, or
# with a cut the OS itself refused after retries.
#
# Exit codes: 0 = pass complete, every population at
# cap; 3 = a cut failed after in-pass retries (the raw
# act failure, named per tree), or a census walk hit
# its bound and its leg was skipped whole, named on
# the report stream — the population stands unmeasured
# for that pass and the pass never reads clean;
# 2 = refused (bad arguments, no venue home).
#
# Overrides (tests, fixtures): WORKTREE_TRIM_VENUE_HOME,
# WT_TRIM_VENUE_RUN_CAP (default 150),
# WT_TRIM_VENUE_RUN_BYTES (default 77309411328),
# WT_TRIM_VENUE_RUN_BYTES_JOBS (measure parallelism;
# default nproc), WT_TRIM_VENUE_CLONE_CAP (default 40),
# WT_TRIM_VENUE_CACHE_BYTES (default 8589934592),
# WT_TRIM_VENUE_CENSUS_TIMEOUT_SECS (default 600),
# WORKTREE_TRIM_NOW (epoch seconds, the fake-clock seam).
set -uo pipefail

GIT="git -c core.fsync=none"
NOW="${WORKTREE_TRIM_NOW:-$(date +%s)}"
VENUE_HOME="${WORKTREE_TRIM_VENUE_HOME:-$HOME}"

# The PATH anchor's value (ops/paths.sh SCHED_PATH), derived
# from this script's own home seam: the venue job copies this
# file out of the tree and runs it detached, so the shared
# module cannot be sourced here.
export PATH="$VENUE_HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
RUN_CAP="${WT_TRIM_VENUE_RUN_CAP:-150}"
RUN_BYTES="${WT_TRIM_VENUE_RUN_BYTES:-77309411328}"
RUN_BYTES_JOBS="${WT_TRIM_VENUE_RUN_BYTES_JOBS:-}"
CLONE_CAP="${WT_TRIM_VENUE_CLONE_CAP:-40}"
CACHE_BYTES="${WT_TRIM_VENUE_CACHE_BYTES:-8589934592}"
# The whole-home census walks (clones, bundles) run
# under this bound. The unbounded form let one wedged
# walk consume the run's entire window — the
# 2026-12-28 21:50Z run died at its 1800s limit with
# no output at all. 600s is the controller trim's
# priced cap for a whole-estate walk (measured there
# at ~29s under load average ~20 over ~126k entries);
# the seam overrides it.
CENSUS_TIMEOUT="${WT_TRIM_VENUE_CENSUS_TIMEOUT_SECS:-600}"

case "$VENUE_HOME" in
  ""|/) echo "REFUSED venue home: '$VENUE_HOME'"; exit 2 ;;
esac
[ -d "$VENUE_HOME" ] || { echo "REFUSED venue home missing: $VENUE_HOME"; exit 2; }
case "$RUN_CAP$CLONE_CAP$RUN_BYTES$CACHE_BYTES" in
  *[!0-9]*) echo "REFUSED non-numeric cap"; exit 2 ;;
esac
case "$CENSUS_TIMEOUT" in
  ""|*[!0-9.]*) echo "REFUSED non-numeric census timeout"; exit 2 ;;
esac

partial=0

mtime_of() { stat -c %Y "$1" 2>/dev/null || echo 0; }

# cut_tree <path> — remove a tree, retrying in-pass: a
# handle that clears a second later is repaired here,
# not reported. Returns 0 when the path is gone, 1
# when the OS refused every attempt.
cut_tree() {
  local attempt
  for attempt in 1 2 3; do
    rm -rf "$1" 2>/dev/null
    [ ! -e "$1" ] && return 0
    sleep 1
  done
  return 1
}

# run_activity_of <dir> — a run tree's activity
# epoch: the newest mtime among its top two levels
# (the root, its children, its grandchildren). A
# run's root mtime freezes near launch — the job's
# later work lands inside existing subdirectories,
# and appending output.log creates no directory
# entry — while the tree accumulates without bound
# below it, so the root alone reads a live,
# actively written tree as old (the d1g7 vanishing:
# a ~120 GB tree in its merge phase cut as one of
# the "oldest"). The top two levels carry the
# truth — output.log's appends, the shard dirs'
# fresh files — at a bounded census cost.
run_activity_of() {
  local newest
  newest="$(find "$1" -maxdepth 2 -printf '%T@\n' 2>/dev/null | awk 'NR==1 || $1 > m { m = $1 } END { if (NR) printf "%d\n", m }')"
  case "$newest" in ""|*[!0-9-]*) newest="$(mtime_of "$1")" ;; esac
  printf '%s\n' "$newest"
}

# du_bytes <path> <timeout-secs> — the path's total in
# bytes (du -sb: apparent size, the figure a budget is
# stated in), measured under a timeout so a wedged walk
# can never wedge the trim; prints nothing and returns
# 1 when the measurement fails or times out.
du_bytes() {
  local out
  out="$(timeout "$2" du -sb "$1" 2>/dev/null)" || return 1
  out="${out%%$'\t'*}"
  case "$out" in ""|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$out"
}

# measure_bytes <path> — du_bytes with in-pass retries:
# a transient measure failure is repaired here. Prints
# the bytes, or nothing when every attempt fails.
measure_bytes() {
  local attempt bytes
  for attempt in 1 2 3; do
    if bytes="$(du_bytes "$1" 60)"; then
      printf '%s\n' "$bytes"
      return 0
    fi
    sleep 1
  done
  return 1
}

# measure_run_tree <path> — the run byte leg's per-tree
# measure worker, run under xargs parallelism (exported
# for the child shells, with du_bytes). Prints one
# line: "<bytes><TAB><path>" on a measure,
# "GONE<TAB><path>" when the tree vanished between
# census and measure, or "UNMEASURED<TAB><path>" when
# the measure fails.
measure_run_tree() {
  local path="$1" bytes
  if [ ! -d "$path" ]; then
    printf 'GONE\t%s\n' "$path"
    return 0
  fi
  if bytes="$(du_bytes "$path" 30)"; then
    printf '%s\t%s\n' "$bytes" "$path"
  else
    printf 'UNMEASURED\t%s\n' "$path"
  fi
}

# auto_commit_clone <path> — the controller trim's
# auto-commit, venue form. Prints "<branch><TAB><head>"
# on success; on failure prints "step=<step>
# reason=<reason>" and returns 1. The commit covers
# the whole working state — index and worktree alike:
# add -A stages everything, so state staged before the
# pass is preserved by the same commit as the rest.
auto_commit_clone() {
  local path="$1" branch head newname admin
  branch="$(timeout 60 $GIT -C "$path" symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
  if [ -z "$branch" ]; then
    newname="trim/autocommit-$(basename "$path")"
    if $GIT -C "$path" show-ref --verify --quiet "refs/heads/$newname"; then
      if [ "$(timeout 60 $GIT -C "$path" rev-parse "$newname")" = "$(timeout 60 $GIT -C "$path" rev-parse HEAD)" ]; then
        branch="$newname"
      else
        admin="$(printf %s "$path" | md5sum | cut -c1-8)"
        newname="trim/autocommit-$(basename "$path")-$admin"
        if $GIT -C "$path" show-ref --verify --quiet "refs/heads/$newname"; then
          echo "step=switch reason=branch-exists"; return 1
        fi
        branch="$newname"
      fi
    else
      branch="$newname"
    fi
    if ! $GIT -C "$path" switch -c "$branch" >/dev/null 2>&1 \
        && ! $GIT -C "$path" switch "$branch" >/dev/null 2>&1; then
      echo "step=switch reason=switch-failed"; return 1
    fi
  fi
  if ! $GIT -C "$path" add -A >/dev/null 2>&1; then
    echo "step=add reason=add-failed"; return 1
  fi
  local cerr
  if ! cerr="$(timeout 120 $GIT -C "$path" commit -m "worktree-trim: auto-commit of uncommitted work in $(basename "$path") (venue pass)" 2>&1 >/dev/null)"; then
    if [ -n "$(timeout 60 $GIT -C "$path" status --porcelain 2>/dev/null)" ]; then
      case "$cerr" in
        *"unable to auto-detect"*|*"empty ident"*|*"no name was provided"*)
          echo "step=commit reason=no-identity" ;;
        *) echo "step=commit reason=commit-failed" ;;
      esac
      return 1
    fi
  fi
  head="$(timeout 60 $GIT -C "$path" rev-parse HEAD 2>/dev/null || echo unknown)"
  printf '%s\t%s\n' "$branch" "$head"
}

# --- run trees ------------------------------------------------
runs_dir="$VENUE_HOME/runs"
if [ -d "$runs_dir" ]; then
  declare -a run_rows=()
  for d in "$runs_dir"/*/; do
    [ -d "$d" ] || continue
    run_rows+=("$(run_activity_of "$d")"$'\t'"${d%/}")
  done
  run_before=${#run_rows[@]}
  declare -a run_sorted=()
  declare -A count_cut_map=()
  if [ "$run_before" -gt 0 ]; then
    mapfile -t run_sorted < <(printf '%s\n' "${run_rows[@]}" | sort -t$'\t' -k1,1n)
  fi
  if [ "$run_before" -gt "$RUN_CAP" ]; then
    cut_n=$((run_before - RUN_CAP))
    cut_done=0
    for ((i = 0; i < run_before && cut_done < cut_n; i++)); do
      victim="${run_sorted[$i]#*$'\t'}"
      if cut_tree "$victim"; then
        echo "RUN-TREE-CUT path=$victim"
        count_cut_map["$victim"]=1
        cut_done=$((cut_done + 1))
      else
        echo "RUN-TREE-CUT-FAILED path=$victim"
        partial=3
      fi
    done
  fi
  # Byte leg: the same ranked list, continuing past the
  # count leg's survivors. One measure per tree, taken
  # in parallel, serves every figure the leg uses: the
  # store total is the sum of the per-tree measures,
  # and the cuts walk the ranked list against that sum.
  # A tree whose measure fails is cut in the same walk
  # (named RUN-BYTES-UNMEASURED-CUT): its bytes cannot
  # be priced, so the budget cannot be verified with it
  # standing. Trees born during the pass join the
  # census before the walk, measured and named.
  if [ "$run_before" -gt 0 ]; then
    declare -a survivor_paths=()
    for ((i = 0; i < run_before; i++)); do
      p="${run_sorted[$i]#*$'\t'}"
      [ -n "${count_cut_map[$p]:-}" ] && continue
      survivor_paths+=("$p")
    done
    declare -A census_paths=()
    for row in "${run_rows[@]}"; do
      census_paths["${row#*$'\t'}"]=1
    done
    declare -a born_rows=()
    declare -A tree_bytes=() tree_gone=()
    declare -a unmeasured=()
    if [ "${#survivor_paths[@]}" -gt 0 ]; then
      export -f du_bytes measure_run_tree
      jobs="$RUN_BYTES_JOBS"
      [ -n "$jobs" ] || jobs="$(nproc 2>/dev/null || echo 4)"
      case "$jobs" in *[!0-9]*|0) jobs=1 ;; esac
      while IFS=$'\t' read -r mfig mpath; do
        case "$mfig" in
          GONE) tree_gone["$mpath"]=1 ;;
          UNMEASURED) unmeasured+=("$mpath") ;;
          ""|*[!0-9]*) ;;
          *) tree_bytes["$mpath"]="$mfig" ;;
        esac
      done < <(printf '%s\0' "${survivor_paths[@]}" \
        | xargs -0 -P "$jobs" -n 1 bash -c 'measure_run_tree "$1"' _)
    fi
    run_bytes_total=0
    for p in "${survivor_paths[@]}"; do
      [ -n "${tree_gone[$p]:-}" ] && continue
      [ -n "${tree_bytes[$p]:-}" ] && run_bytes_total=$((run_bytes_total + tree_bytes[$p]))
    done
    cut_bytes=0
    if [ "${#unmeasured[@]}" -gt 0 ] || [ "$run_bytes_total" -gt "$RUN_BYTES" ]; then
      excess=$((run_bytes_total - RUN_BYTES))
      [ "$excess" -lt 0 ] && excess=0
      for p in "${survivor_paths[@]}"; do
        [ -n "${tree_gone[$p]:-}" ] && continue
        if [ -z "${tree_bytes[$p]:-}" ]; then
          if cut_tree "$p"; then
            echo "RUN-BYTES-UNMEASURED-CUT path=$p"
          else
            echo "RUN-TREE-CUT-FAILED path=$p"
            partial=3
          fi
          continue
        fi
        [ "$cut_bytes" -ge "$excess" ] && break
        if cut_tree "$p"; then
          echo "RUN-TREE-CUT path=$p"
          cut_bytes=$((cut_bytes + tree_bytes[$p]))
        else
          echo "RUN-TREE-CUT-FAILED path=$p"
          partial=3
        fi
      done
    fi
    run_bytes_after=$((run_bytes_total - cut_bytes))
    # Trees born during the pass were not in the
    # census: census again now that the walk is done,
    # and measure and name each — never silently
    # absorbed.
    while IFS= read -r d; do
      [ -n "${census_paths[$d]:-}" ] && continue
      if bbytes="$(du_bytes "$d" 30)"; then
        echo "RUN-TREE-BORN path=$d bytes=$bbytes"
        born_rows+=("$bbytes"$'\t'"$d")
      else
        echo "RUN-TREE-BORN path=$d bytes=unmeasured"
        born_rows+=("unmeasured"$'\t'"$d")
      fi
    done < <(find "$runs_dir" -mindepth 1 -maxdepth 1 -type d 2>/dev/null)
    # Born trees count in the after figure, and the
    # budget binds them in the same pass: measured
    # born bytes land in the total, and while the
    # total stands over budget the born trees cut
    # (an unmeasured born tree cuts with them — its
    # bytes cannot be priced either).
    for row in "${born_rows[@]:-}"; do
      [ -n "$row" ] || continue
      bfig="${row%%$'\t'*}"
      bpath="${row#*$'\t'}"
      if [ "$bfig" = "unmeasured" ]; then
        if cut_tree "$bpath"; then
          echo "RUN-BYTES-UNMEASURED-CUT path=$bpath"
        else
          echo "RUN-TREE-CUT-FAILED path=$bpath"
          partial=3
        fi
        continue
      fi
      run_bytes_after=$((run_bytes_after + bfig))
      if [ "$run_bytes_after" -gt "$RUN_BYTES" ]; then
        if cut_tree "$bpath"; then
          echo "RUN-TREE-CUT path=$bpath"
          run_bytes_after=$((run_bytes_after - bfig))
        else
          echo "RUN-TREE-CUT-FAILED path=$bpath"
          partial=3
        fi
      fi
    done
    echo "RUN-BYTES before=$run_bytes_total after=$run_bytes_after budget=$RUN_BYTES"
  fi
  # Closing count enforcement: trees born during the
  # pass stand in the final count too — the cap binds
  # the population as it stands at pass end, ranked
  # the same way.
  run_after="$(find "$runs_dir" -mindepth 1 -maxdepth 1 -type d | wc -l)"
  if [ "$run_after" -gt "$RUN_CAP" ]; then
    declare -a final_rows=()
    for d in "$runs_dir"/*/; do
      [ -d "$d" ] || continue
      final_rows+=("$(run_activity_of "$d")"$'\t'"${d%/}")
    done
    mapfile -t final_sorted < <(printf '%s\n' "${final_rows[@]}" | sort -t$'\t' -k1,1n)
    cut_n=$((run_after - RUN_CAP))
    cut_done=0
    for ((i = 0; i < ${#final_sorted[@]} && cut_done < cut_n; i++)); do
      victim="${final_sorted[$i]#*$'\t'}"
      if cut_tree "$victim"; then
        echo "RUN-TREE-CUT path=$victim"
        cut_done=$((cut_done + 1))
      else
        echo "RUN-TREE-CUT-FAILED path=$victim"
        partial=3
      fi
    done
    run_after="$(find "$runs_dir" -mindepth 1 -maxdepth 1 -type d | wc -l)"
  fi
  echo "RUN-TREES before=$run_before after=$run_after cap=$RUN_CAP"
fi

# --- clones -----------------------------------------------------
# clone_census <file>: the population's .git markers,
# written to the file under the census bound; returns
# the walk's exit code. The file form is what makes
# the bound enforceable — a walk streamed through a
# process substitution cannot report its own timeout
# to the caller at all.
clone_census() {
  timeout "$CENSUS_TIMEOUT" find "$VENUE_HOME" \( -path "$runs_dir" -o -path "$VENUE_HOME/.cache" \) -prune -o \( -name .git -type d -o -name .git -type f \) -print >"$1" 2>/dev/null
}
# clone_census_dirs <file>: the census's repo dirs,
# the standing exclusions applied, one marker/dir
# pair per line.
clone_census_dirs() {
  local gitmark repo_dir
  while IFS= read -r gitmark; do
    repo_dir="$(dirname "$gitmark")"
    case "$repo_dir" in
      "$runs_dir"|"$runs_dir"/*) continue ;;
      "$VENUE_HOME/.cache"|"$VENUE_HOME/.cache"/*) continue ;;
      "$VENUE_HOME") continue ;;
    esac
    printf '%s\t%s\n' "$gitmark" "$repo_dir"
  done <"$1"
}
# census_walk_skips <rc>: the returns on which a
# census walk's list cannot be dispositioned — 124
# (the bound killed the walk; its list is cut
# short) and 125-127 (timeout could not run the
# walk at all; no list was produced). Every other
# return is a walk that ran to completion, partial
# errors and all — find exits 1 when an entry
# vanishes mid-descent, and the home mutates under
# the walk — so its leg proceeds with the list it
# printed (the discovery walk's precedent: only
# its timeout skips).
census_walk_skips() {
  case "$1" in 124|125|126|127) return 0 ;; *) return 1 ;; esac
}
# census_skip <surface> <rc>: name a skipped census
# leg and close the pass partial on it.
census_skip() {
  if [ "$2" -eq 124 ]; then
    echo "$1-CENSUS-SKIP root=$VENUE_HOME reason=walk-timeout bound=${CENSUS_TIMEOUT}s"
  else
    echo "$1-CENSUS-SKIP root=$VENUE_HOME reason=walk-failed rc=$2 bound=${CENSUS_TIMEOUT}s"
  fi
  partial=3
}
declare -a clone_rows=()
clone_list="$(mktemp)"
clone_census "$clone_list"; clone_rc=$?
clone_census_failed=0
if census_walk_skips "$clone_rc"; then
  # Skipped whole: no ranked cuts from a census
  # whose list the bound cut short or that never
  # ran — the population stands unmeasured and
  # the next pass retries it.
  census_skip CLONE "$clone_rc"
  clone_census_failed=1
else
  while IFS=$'\t' read -r gitmark repo_dir; do
    act="$(mtime_of "$repo_dir")"
    for probe in "$gitmark/index" "$gitmark/FETCH_HEAD"; do
      pm="$(mtime_of "$probe")"; [ "$pm" -gt "$act" ] && act="$pm"
    done
    clone_rows+=("$act"$'\t'"$repo_dir")
  done < <(clone_census_dirs "$clone_list")
fi
rm -f "$clone_list"

if [ "$clone_census_failed" -eq 1 ]; then
  clone_before=unmeasured
else
  clone_before=${#clone_rows[@]}
fi
declare -a clone_ranked=()
for row in "${clone_rows[@]:-}"; do
  [ -n "$row" ] || continue
  cdir="${row#*$'\t'}"
  if [ -n "$(timeout 60 $GIT -C "$cdir" status --porcelain 2>/dev/null)" ]; then
    if ac_out="$(auto_commit_clone "$cdir")"; then
      ac_branch="${ac_out%%$'\t'*}"
      echo "AUTOCOMMIT clone=$cdir branch=$ac_branch"
      row="$(mtime_of "$cdir")"$'\t'"$cdir"
    else
      # Named, and the clone still ranks: the cap
      # binds whether or not its work could be
      # preserved by a commit.
      echo "AUTOCOMMIT-FAILED clone=$cdir ${ac_out:-step=commit reason=commit-failed}"
    fi
  fi
  clone_ranked+=("$row")
done
if [ "${#clone_ranked[@]}" -gt "$CLONE_CAP" ]; then
  mapfile -t clone_sorted < <(printf '%s\n' "${clone_ranked[@]}" | sort -t$'\t' -k1,1n)
  cut_n=$((${#clone_ranked[@]} - CLONE_CAP))
  cut_done=0
  for ((i = 0; i < ${#clone_sorted[@]} && cut_done < cut_n; i++)); do
    victim="${clone_sorted[$i]#*$'\t'}"
    main_gitdir=""
    if [ -f "$victim/.git" ]; then
      main_gitdir="$(sed -n 's/^gitdir: //p' "$victim/.git" | head -1)"
      case "$main_gitdir" in
        /*) : ;;
        *) main_gitdir="$victim/$main_gitdir" ;;
      esac
      main_gitdir="$(dirname "$(dirname "$main_gitdir")")"
    fi
    if cut_tree "$victim"; then
      echo "CLONE-CUT path=$victim"
      cut_done=$((cut_done + 1))
      if [ -n "$main_gitdir" ] && [ -d "$main_gitdir" ]; then
        $GIT --git-dir="$main_gitdir" worktree prune >/dev/null 2>&1 || true
      fi
    else
      echo "CLONE-CUT-FAILED path=$victim"
      partial=3
    fi
  done
fi
clone_after=unmeasured
if [ "$clone_census_failed" -eq 0 ]; then
  clone_list_after="$(mktemp)"
  clone_census "$clone_list_after"; clone_rc_after=$?
  if census_walk_skips "$clone_rc_after"; then
    census_skip CLONE "$clone_rc_after"
  else
    clone_after=$(( $(clone_census_dirs "$clone_list_after" | wc -l) ))
  fi
  rm -f "$clone_list_after"
fi
echo "CLONES before=$clone_before after=$clone_after cap=$CLONE_CAP"

# --- bundles ----------------------------------------------------
# The bundle census walk carries the same bound and
# the same skip rule as the clone census: a walk
# whose list the bound cut short, or that never
# ran, cuts nothing; a completed walk's list
# dispositions whole whatever find returned over
# entries that vanished mid-descent.
bundle_list="$(mktemp)"
timeout "$CENSUS_TIMEOUT" find "$VENUE_HOME" -path '*/.git' -prune -o -name '*.bundle' -type f -print >"$bundle_list" 2>/dev/null
bundle_rc=$?
if census_walk_skips "$bundle_rc"; then
  census_skip BUNDLE "$bundle_rc"
else
  while IFS= read -r bf; do
    case "$bf" in "$runs_dir"/*) continue ;; esac
    bmt="$(mtime_of "$bf")"
    if cut_tree "$bf"; then
      echo "BUNDLE-CUT path=$bf age_h=$(( (NOW - bmt) / 3600 ))"
    else
      echo "BUNDLE-CUT-FAILED path=$bf"
      partial=3
    fi
  done <"$bundle_list"
fi
rm -f "$bundle_list"

# --- caches -----------------------------------------------------
# Every sub-store of $HOME/.cache, plus $HOME/.npm/_cacache
# as one entry, under one byte budget — except
# ms-playwright, which enters as its per-build
# directories, each a candidate like any other store.
# Each store is measured once (with in-pass retries);
# a store that cannot be measured is cut — its bytes
# cannot be priced, so the budget cannot be verified
# with it standing. Over budget, stores cut oldest-first
# by newest-content mtime until the total stands under
# budget.
cache_root="$VENUE_HOME/.cache"
declare -a cache_paths=()
if [ -d "$cache_root" ]; then
  for d in "$cache_root"/*/; do
    [ -d "$d" ] || continue
    if [ "$(basename "${d%/}")" = "ms-playwright" ]; then
      for b in "${d%/}"/*/; do
        [ -d "$b" ] && cache_paths+=("${b%/}")
      done
    else
      cache_paths+=("${d%/}")
    fi
  done
fi
if [ -d "$VENUE_HOME/.npm/_cacache" ]; then
  cache_paths+=("$VENUE_HOME/.npm/_cacache")
fi
if [ "${#cache_paths[@]}" -gt 0 ]; then
  declare -a cache_rows=()
  cache_before=0
  for p in "${cache_paths[@]}"; do
    if pbytes="$(measure_bytes "$p")"; then
      newest="$(timeout 60 find "$p" -printf '%T@\n' 2>/dev/null | awk 'NR==1 || $1 > m { m = $1 } END { if (NR) printf "%d\n", m }')"
      case "$newest" in ""|*[!0-9-]*) newest="$(mtime_of "$p")" ;; esac
      cache_rows+=("$newest"$'\t'"$p"$'\t'"$pbytes")
      cache_before=$((cache_before + pbytes))
    else
      if cut_tree "$p"; then
        echo "CACHE-MEASURE-CUT path=$p"
      else
        echo "CACHE-CUT-FAILED path=$p"
        partial=3
      fi
    fi
  done
  cache_cut=0
  if [ "$cache_before" -gt "$CACHE_BYTES" ] && [ "${#cache_rows[@]}" -gt 0 ]; then
    mapfile -t cache_sorted < <(printf '%s\n' "${cache_rows[@]}" | sort -t$'\t' -k1,1n)
    for row in "${cache_sorted[@]}"; do
      [ $((cache_before - cache_cut)) -le "$CACHE_BYTES" ] && break
      rest="${row#*$'\t'}"
      p="${rest%%$'\t'*}"
      pbytes="${rest#*$'\t'}"
      if cut_tree "$p"; then
        echo "CACHE-CUT path=$p bytes=$pbytes"
        cache_cut=$((cache_cut + pbytes))
      else
        echo "CACHE-CUT-FAILED path=$p"
        partial=3
      fi
    done
  fi
  cache_after=$((cache_before - cache_cut))
  echo "CACHE before=$cache_before after=$cache_after budget=$CACHE_BYTES"
fi

exit "$partial"

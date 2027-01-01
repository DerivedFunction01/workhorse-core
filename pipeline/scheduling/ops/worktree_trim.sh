#!/usr/bin/env bash
# Worktree trim — the deterministic, scripted worktree cap job.
#
# One pass, per group: the population is derived from
# the workspace itself (ops/trim/trim_discovery.sh —
# every checkout under the workspace root, worktrees
# folded into their principals, standalone clones
# grouped with their origin's other checkouts; the
# configured slug set survives only as the
# WORKTREE_TRIM_REPOS test seam and as the source of
# caps and declared principals, read by group slug):
#   1. clean: worktree_archive_clean.sh permanently removes
#      every archive whose 1-hour expiry has passed;
#   2. rank + cut: lane worktrees rank by last activity (the
#      newest of last commit time and latest file touch — a
#      progress checkpoint is a file touch in the tree, so it
#      counts by construction); the newest up to the tier cap
#      make the cut, every older tree is trimmed. No held set
#      outranks the cut — see the contract below.
#
# No held set (owner ruling, 2026-11-26, final form):
# the cap binds the whole population. No state outranks
# the cut — not uncommitted or unlanded work, not a live
# process in the tree, not a run record naming the tree
# or its branch, not an explicit .trim-hold or holds.txt
# entry. Every exemption ever added here (dirty and
# unlanded in the 2026-11-21 cure, the venue-transport
# branch hold in the 2026-11-23 cure) became a way to
# keep a surface up indefinitely by claiming it, and the
# population grew behind each one. Preservation rides
# the trim's own mechanisms only:
#   - uncommitted work on a tree the cut selects is
#     AUTO-COMMITTED in place before the archive act: the
#     trim commits the selected tree's full working
#     state (git add -A under the trim's own capture
#     exclusions and noise bound — trim_archive.sh) on
#     its checked-out branch — for
#     a detached tree, on trim/autocommit-<tree> (the
#     deterministic branch the trim names for that tree;
#     a same-named branch standing at another tip moves
#     the name to trim/autocommit-<tree>-<admin-id>) —
#     with the repo's configured identity and a commit
#     message naming the trim as the actor. The commit
#     covers the working state only: an index already
#     carrying staged changes when the pass arrives —
#     state staged by anyone else, a staged revert the
#     classic specimen — is foreign state the trim never
#     commits. On a non-principal tree that state is a
#     disposition, not a refusal: the tree enters the
#     cut in the same pass and its staged diff rides the
#     archive as a patch record (staged.patch in the
#     archive package, named in the manifest and the
#     ARCHIVED line). The principal is never a census
#     row, so its own staged state never reaches this
#     phase at all. A tree that
#     cannot be auto-committed (no identity configured,
#     a switch or commit failure) is reported by name —
#     AUTOCOMMIT-FAILED with its step and reason — and
#     the pass ends partial; its state then rides the
#     archive whole, as the archive always carries the
#     tree.
#   - what the cut takes rides the archive: the tree,
#     its admin directory and index move whole, the
#     branch stands while the archive stands, and
#     restoration inside the grace window is mechanical
#     (ops/worktree_restore.sh).
# Every tree ranks by activity alike, on the state it
# stands in: the newest up to the tier cap stand, every
# older tree is trimmed. A tree the cut does not take is
# never committed by the trim — the auto-commit reaches
# the trim set alone, so standing lane work is never
# captured mid-flight by a pass that leaves the tree up. A repo still over cap when the pass
# completes (an archive act failed) is reported by name
# — CAP-OVER — and the pass ends partial: an over-cap
# population is a defect in the trim, never a standing
# condition awaiting an order. The drain act caller
# (WORKTREE_TRIM_DRAIN_ACT=1, supervision plan Step 4)
# is an ordinary caller under this rule.
# Silent when nothing happens. Exit codes: 0 = every repo
# complete; 3 = at least one repo partial (archive failure,
# branch deletion failure, auto-commit failure) with the
# rest complete; 1 = no
# repo could be censused. Both are normal outcomes declared
# in the entries' ok_exit_codes.
#
# Parallelism is processes: the parent backgrounds one worker
# process per repo (this script re-invoked with --worker) and
# merges their result files in fixed repo order, so the
# report is identical regardless of completion order. All
# acts inside a repo are serial in its worker.
#
# A pass is a singleton (2026-11-24 cure): the parent holds
# an flock on $STATE_DIR/trim-pass.lock from before the
# clean until it exits, and a second parent finding it held
# exits 0 silently — one census stands at a time, whatever
# fired the overlap. Workers never take the lock (they are
# the standing pass's own children), and dry runs never
# take it (a read-only census, manually invoked).
#

set -uo pipefail
export GIT_TERMINAL_PROMPT=0

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=paths.sh
. "$OPS_DIR/paths.sh"
export PATH="$SCHED_PATH"

WS_ROOT="$SCHED_WS_ROOT"
ARCHIVE_ROOT="${WORKTREE_ARCHIVE_ROOT:-$WS_ROOT/worktree-archive}"
STATE_DIR="${WORKTREE_TRIM_STATE_DIR:-$SCHED_STATE_DIR/worktree-trim}"
NOW="${WORKTREE_TRIM_NOW:-$(date +%s)}"
TODAY="$(date -d "@$NOW" +%F)"
EXPIRY_EPOCH=$((NOW + 3600))
EXPIRY_ISO="$(date -u -d "@$EXPIRY_EPOCH" +%Y-%m-%dT%H:%M:%SZ)"
REPO_TIMEOUT="${WT_TRIM_REPO_TIMEOUT_SECS:-1200}"
# Branch-deletion kill-switch: WT_TRIM_BRANCH_TRIM=off
# stands the whole branch leg down (no local deletion, no
# queue seeding, no queue draining); tree archiving is not
# affected. Stood down briefly on 2026-11-15 after an
# incident report, then lifted; the default is on.
BRANCH_TRIM="${WT_TRIM_BRANCH_TRIM:-on}"
# The drain act's seam (supervision plan Step 4):
# WORKTREE_TRIM_DRAIN_ACT=1 marks a pass as the workbench
# drain detector's archive act rather than the standing
# census. The pass no longer varies by caller —
# the variable is carried for the drain detector's own
# accounting; see the no-held-set contract in the header.
DRAIN_ACT="${WORKTREE_TRIM_DRAIN_ACT:-}"

# The trim's shared foundation — configuration
# resolution and the config accessors — is sourced
# from ops/trim/; the phase modules follow the argv
# block below.
# shellcheck source=trim/trim_common.sh
. "$OPS_DIR/trim/trim_common.sh"


# Argument surface, declared once and parsed by the
# unified argv contract's bash adapter (contract home:
# pipeline/platform/argv.py; adapter: argv.sh in the
# same home, resolved from this script's own location).
# Both --flag value and --flag=value are the same flag;
# an unknown flag or a value flag missing its value is
# a usage refusal (exit 2); --dry-run is a safety flag
# and is honoured in any position; --help prints the
# usage generated from this declaration.
. "$OPS_DIR/../../platform/argv.sh"
argv_tool worktree_trim.sh "Worktree trim: the deterministic, scripted worktree cap job."
argv_global_flag tier value default=soft
argv_global_flag dry-run bool safety
argv_global_flag worker value
argv_global_flag principal value
argv_global_flag members value
argv_global_flag result-file value
argv_global_flag ledger-file value
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0

TIER="${ARGV_FLAGS[tier]}"
DRY_RUN=0; [ "${ARGV_FLAGS[dry-run]}" = true ] && DRY_RUN=1
WORKER_REPO="${ARGV_FLAGS[worker]}"
WORKER_PRINCIPAL="${ARGV_FLAGS[principal]}"
WORKER_MEMBERS="${ARGV_FLAGS[members]}"
RESULT_FILE="${ARGV_FLAGS[result-file]}"
LEDGER_FILE="${ARGV_FLAGS[ledger-file]}"


# Phase modules: discovery, census, archive, branch
# transport, and the branch cap phase. They define
# functions only; the worker below calls them per group.
# shellcheck source=trim/trim_discovery.sh
. "$OPS_DIR/trim/trim_discovery.sh"
# shellcheck source=trim/trim_census.sh
. "$OPS_DIR/trim/trim_census.sh"
# shellcheck source=trim/trim_archive.sh
. "$OPS_DIR/trim/trim_archive.sh"
# shellcheck source=trim/trim_transport.sh
. "$OPS_DIR/trim/trim_transport.sh"
# shellcheck source=trim/trim_branchesc.sh
. "$OPS_DIR/trim/trim_branchesc.sh"
# shellcheck source=trim/trim_branchcap.sh
. "$OPS_DIR/trim/trim_branchcap.sh"
# shellcheck source=trim/trim_branchcap_exec.sh
. "$OPS_DIR/trim/trim_branchcap_exec.sh"
# shellcheck source=trim/trim_verify.sh
. "$OPS_DIR/trim/trim_verify.sh"

# ------------------------------------------------------------------
# Worker: one repo's whole pass, serial. Appends report lines
# to $RESULT_FILE and ledger lines to $LEDGER_FILE.
# Exit: 0 complete, 3 partial, 2 census error.
# The phase functions (ops/trim/) read the worker's locals (slug,
# main_dir, base_branch, partial) through bash dynamic scoping.
# ------------------------------------------------------------------
run_worker() {
  local slug="$1"
  local main_dir="$2"
  local members_csv="$3"
  local partial=0
  : >>"$RESULT_FILE"; : >>"$LEDGER_FILE"
  # The group's store roots: member checkouts carrying
  # their own .git directory (the principal and every
  # clone). Worktree members carry a .git file and are
  # censused from their store root.
  local -a member_dirs=() store_roots=()
  local md
  local old_ifs="$IFS"; IFS=':'; read -ra member_dirs <<< "$members_csv"; IFS="$old_ifs"
  for md in "${member_dirs[@]:-}"; do
    [ -n "$md" ] && [ -d "$md/.git" ] && store_roots+=("$md")
  done
  is_in "$main_dir" "${store_roots[@]:-}" || store_roots=("$main_dir" "${store_roots[@]:-}")

  if [ ! -d "$main_dir" ] || ! $GIT -C "$main_dir" rev-parse --git-dir >/dev/null 2>&1; then
    echo "CENSUS-ERROR repo=$slug reason=not-a-git-repo" >>"$RESULT_FILE"
    return 2
  fi
  local base_branch
  base_branch="$($GIT -C "$main_dir" branch --show-current 2>/dev/null)"
  [ -z "$base_branch" ] && base_branch="main"
  local cap; cap="$(cap_for "$slug")"

  # No key is named here: the trim carries no specific
  # ssh key path, tracked or workspace-linked. What it
  # does cure is a stale inherited pin: a GIT_SSH_COMMAND
  # handed down by the caller's environment whose key or
  # known-hosts file no longer exists fails every remote
  # op with host-key verification errors, so such a pin
  # is dropped and git falls back to its own configured
  # ssh command (the GitHub wiring lives in that config,
  # not in this script).
  if [ -n "${GIT_SSH_COMMAND:-}" ]; then
    local -a ssh_words=()
    read -ra ssh_words <<< "$GIT_SSH_COMMAND"
    local ssh_i ssh_missing=0
    for ((ssh_i=0; ssh_i<${#ssh_words[@]}; ssh_i++)); do
      case "${ssh_words[ssh_i]}" in
        -i) [ -f "${ssh_words[ssh_i+1]:-}" ] || ssh_missing=1 ;;
        UserKnownHostsFile=*) [ -f "${ssh_words[ssh_i]#UserKnownHostsFile=}" ] || ssh_missing=1 ;;
      esac
    done
    [ "$ssh_missing" = 1 ] && unset GIT_SSH_COMMAND
  fi

  # Principal branches (2026-11-23 cure): the refs the
  # branch leg must never charge, derived from the repo
  # itself at pass start — never a name list in the
  # script. The set is the base branch (the main
  # worktree's own checkout, the ref containment is
  # measured against) plus the remote's default branch
  # (the origin/HEAD symref target, read locally where
  # the clone recorded it, else from the remote itself).
  # In a main-base repo the two coincide; in a dev-base
  # repo they are the two standing refs — main is
  # contained in dev by construction, so without this
  # derivation the sweep and the cap treat the remote's
  # default as ordinary landed material. A third source
  # joins below (2026-11-24): branches the deployment
  # config declares for the repo, for the standing ref
  # neither derivation can see.
  local origin_default=""
  origin_default="$($GIT -C "$main_dir" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null)"
  origin_default="${origin_default#origin/}"
  if [ -z "$origin_default" ] && $GIT -C "$main_dir" remote get-url origin >/dev/null 2>&1; then
    origin_default="$(timeout 60 $GIT -C "$main_dir" ls-remote --symref origin HEAD 2>/dev/null | awk '$1 == "ref:" { sub("^refs/heads/", "", $2); print $2; exit }')"
  fi
  # Declared principals (2026-11-24 cure): the derived
  # pair above cannot see a standing integration branch
  # that is neither the base nor the remote's default —
  # a tenant repo lands through dev while both derivations
  # resolve to main, and the 2026-11-24 hourly pass
  # cap-archived origin dev at 00fb3e09 and deleted the
  # ref. The deployment declares such branches in
  # repos.conf's 4th field (principals_for); they join
  # the principal set for every phase below.
  local -a declared_principals=()
  local dpb
  for dpb in $(principals_for "$slug"); do
    [ -n "$dpb" ] && declared_principals+=("$dpb")
  done


  # Cross-phase state the sourced phase functions
  # share through dynamic scoping: the census row
  # file and its path set (trim_census), the trim set
  # (trim_rank_cut), and the census early-exit flag
  # (a dry-run census ends the worker pass there).
  local rows_file=""
  local -a census_paths=()
  local -a trimset=()
  CENSUS_DONE_EARLY=0

  # --- pass facts (per pass, before the census) -----------------
  # Origin tips for the manifest's record (one read per pass;
  # an unreachable origin simply leaves the map empty).
  declare -A origin_tips=()
  local ob os
  while IFS=$'\t' read -r os ob; do
    [ -n "$ob" ] && origin_tips["${ob#refs/heads/}"]="$os"
  done < <($GIT -C "$main_dir" ls-remote --heads origin 2>/dev/null | head -200)
  # auto_commit_tree <path> <branch>: commits the tree's

  # --- census (ops/trim/trim_census.sh) ------------------------
  trim_census
  [ "$CENSUS_DONE_EARLY" = 1 ] && return 0

  # --- rank + cut selection (ops/trim/trim_archive.sh) ---------
  # Selection runs before the branch phases: the sweep's
  # checked-out block is computed against the post-cut
  # standing set, so a branch checked out only in a tree
  # this pass archives does not block its own cap
  # selection. The archive acts themselves run after the
  # branch phases, as before.
  if [ "$BRANCH_TRIM" = "on" ]; then
    seed_branch_queue
  fi
  trim_rank_cut

  # --- branch trims owed from earlier archives ------------------
  if [ "$BRANCH_TRIM" = "on" ]; then
    branch_sweep
    drain_queue
    # Self-verification: the pass proves its own
    # postconditions and repairs what fails in-pass;
    # the verdict lands in the ledger as act=verify.
    verify_and_repair_group
  else
    echo "act=branch-standdown repo=$slug epoch=$NOW" >>"$LEDGER_FILE"
  fi

  # --- trim each target -----------------------------------------
  trim_targets

  # --- cap proof ------------------------------------------------
  # The pass ends with the population at cap, or it says
  # so by name: a group still over cap here (an archive
  # act failed above) is a defect in the trim, reported
  # as CAP-OVER and partial — never a standing condition.
  # The recount is group-wide: every standing store's
  # registered worktrees plus the standing clone roots,
  # less the principal itself.
  local standing=0
  local sroot
  for sroot in "${store_roots[@]:-}"; do
    [ -n "$sroot" ] && [ -d "$sroot" ] || continue
    standing=$(( standing + $($GIT -C "$sroot" worktree list --porcelain 2>/dev/null | grep -c '^worktree ') ))
  done
  standing=$(( standing - 1 ))
  if [ "$standing" -gt "$cap" ]; then
    echo "CAP-OVER repo=$slug live=$standing cap=$cap tier=$TIER" >>"$RESULT_FILE"
    echo "act=cap-over repo=$slug live=$standing cap=$cap tier=$TIER epoch=$NOW" >>"$LEDGER_FILE"
    partial=3
  fi

  # --- origin deletions queued by purges / earlier seeds --------
  if [ "$BRANCH_TRIM" = "on" ]; then
    drain_queue
  fi

  # --- population proof ----------------------------------
  # The pass report states the counts it leaves behind,
  # every pass, per repo: a post-pass recount from the
  # live repo (worktrees standing, local branches, and
  # the origin population), so at-or-under cap is
  # proven in the report itself rather than reconstructed
  # from the act lines — a pass with nothing to act on
  # still proves its populations. The origin population
  # is the principal's tracking refs (origin/HEAD
  # excluded): the same set the branch phase censuses
  # after its fetch --prune, so this line proves the
  # population the cap acts on. (A live ls-remote read
  # diverges for a path origin: it returns the source
  # repo's own local heads, which are that repo's local
  # population, counted in its own group.) A store that
  # does not answer reads na; the sweep's
  # BRANCH-REMOTE-FAIL already ends such a pass partial.
  local pop_lb pop_ob pop_bcap pop_raw pop_ref
  pop_lb=0
  for sroot in "${store_roots[@]:-}"; do
    [ -n "$sroot" ] && [ -d "$sroot" ] || continue
    pop_lb=$(( pop_lb + $($GIT -C "$sroot" for-each-ref refs/heads 2>/dev/null | wc -l) ))
  done
  pop_bcap="$(branch_cap_for "$slug")"
  case "$pop_bcap" in ""|*[!0-9]*) pop_bcap=10 ;; esac
  if ! $GIT -C "$main_dir" remote get-url origin >/dev/null 2>&1; then
    pop_ob="na"
  elif pop_raw="$($GIT -C "$main_dir" for-each-ref --format='%(refname)' refs/remotes/origin 2>/dev/null)"; then
    pop_ob=0
    for pop_ref in $pop_raw; do
      [ "$pop_ref" = "refs/remotes/origin/HEAD" ] || pop_ob=$(( pop_ob + 1 ))
    done
  else
    pop_ob="na"
  fi
  echo "POPULATION repo=$slug worktrees=$standing/$cap branches_local=$pop_lb/$pop_bcap branches_origin=$pop_ob/$pop_bcap tier=$TIER" >>"$RESULT_FILE"
  echo "act=population repo=$slug worktrees=$standing/$cap branches_local=$pop_lb/$pop_bcap branches_origin=$pop_ob/$pop_bcap tier=$TIER epoch=$NOW" >>"$LEDGER_FILE"

  return "$partial"
}

# ------------------------------------------------------------------
# Worker mode: single group, results straight to stdout files.
# ------------------------------------------------------------------
if [ -n "$WORKER_REPO" ]; then
  run_worker "$WORKER_REPO" "${WORKER_PRINCIPAL:-$WS_ROOT/$WORKER_REPO}" "${WORKER_MEMBERS:-$WS_ROOT/$WORKER_REPO}"
  exit $?
fi

# ------------------------------------------------------------------
# Parent: clean first, then one worker process per repo.
# ------------------------------------------------------------------
mkdir -p "$STATE_DIR"
# Singleton (header note): the lock fd stays open for the
# pass's whole life and closes with the process, so the
# lock releases exactly when the pass ends; the worker
# invocation closes the fd, so no orphan holds it either.
if [ "$DRY_RUN" -eq 0 ]; then
  exec {PASS_LOCK_FD}>"$STATE_DIR/trim-pass.lock"
  if ! flock -n "$PASS_LOCK_FD"; then
    # The blocked branch records itself (decision-tree
    # completeness): a pass that never starts leaves
    # its own line, so the record distinguishes a
    # running pass from a vanished one.
    echo "act=pass-blocked epoch=$(date +%s) reason=singleton-held" >>"$STATE_DIR/ledger.jsonl"
    exit 0
  fi
fi
# Pass pairing (silent-launch cure): the pass is
# on its own record from its first seconds — the
# start line goes direct to the standing ledger,
# not through the per-group tmpdir merge a killed
# pass never reaches. A predecessor that never
# completed is superseded by this pass's own work:
# every group is verified and repaired afresh, so
# no naming act stands between the record and the
# repair.
if [ "$DRY_RUN" -eq 0 ]; then
  # A predecessor that died without its terminal
  # line is terminalized by its successor before
  # this pass starts, so every started pass ends
  # with a completion record on the ledger.
  ledger="$STATE_DIR/ledger.jsonl"
  active_pass="$STATE_DIR/active-pass.json"
  # The dead pass's epoch stands in the state
  # file, read in O(1); the ledger tail read is
  # the fallback for a pass that predates it.
  dead_epoch=""
  if [ -f "$active_pass" ]; then
    dead_epoch="$(sed -n 's/.*"epoch": *\([0-9][0-9]*\).*/\1/p' "$active_pass" | head -n 1)"
  fi
  if [ -z "$dead_epoch" ] && [ -f "$ledger" ]; then
    dead_epoch="$(tail -n 2000 "$ledger" | awk '
      /^act=pass-start / { for (i=1;i<=NF;i++) if ($i ~ /^epoch=/) { split($i,a,"="); last=a[2]; term=0 } }
      /^act=pass-(complete|failed) / { term=1 }
      END { if (last != "" && term == 0) print last }')"
  fi
  if [ -n "$dead_epoch" ] && [ "$dead_epoch" != "$NOW" ]; then
    echo "act=pass-failed epoch=$dead_epoch reason=no-completion-record" >>"$ledger"
  fi
  # Rotation (F-02): an oversized ledger is
  # renamed into a compressed archive and
  # recreated at the same path, before this pass.
  rotate_bytes="${WORKTREE_TRIM_LEDGER_ROTATE_BYTES:-52428800}"
  if [ -f "$ledger" ] \
      && [ "$(stat -c %s "$ledger" 2>/dev/null || echo 0)" -gt "$rotate_bytes" ] \
      && mv "$ledger" "$STATE_DIR/ledger-$NOW.jsonl"; then
    if gzip -f "$STATE_DIR/ledger-$NOW.jsonl" 2>/dev/null; then
      rotated_to="$STATE_DIR/ledger-$NOW.jsonl.gz"
    else
      rotated_to="$STATE_DIR/ledger-$NOW.jsonl"
    fi
    : >>"$ledger"
    echo "act=ledger-rotated archive=$rotated_to epoch=$NOW" >>"$ledger"
  fi
  # This pass's identity, written atomically; the
  # completion write at the pass's end removes it.
  printf '{"epoch": %s, "tier": "%s"}\n' "$NOW" "$TIER" >"$active_pass.tmp.$$"
  mv "$active_pass.tmp.$$" "$active_pass"
  echo "act=pass-start epoch=$NOW tier=$TIER" >>"$ledger"
fi
export WORKTREE_TRIM_WALK_EXCLUDES="$(walk_exclude_names | paste -sd' ' -)"
if [ "$DRY_RUN" -eq 0 ]; then
  bash "$OPS_DIR/worktree_archive_clean.sh"
else
  bash "$OPS_DIR/worktree_archive_clean.sh" --dry-run
fi

# Scratch lives on disk-backed workspace storage,
# never /tmp: the tmpfs wipes without warning, and a
# run whose scratch vanishes mid-pass loses its
# census whole — the pass exits on a list file it
# cannot create in a directory that no longer
# exists. Every mktemp in this script roots under
# the scratch root.
scratch_root="${WORKTREE_TRIM_SCRATCH:-$WS_ROOT/tmp-gate/worktree-trim}"
mkdir -p "$scratch_root"
tmpdir="$(mktemp -d "$scratch_root/run.XXXXXX")"
# The pass population: groups derived by discovery
# (ops/trim/trim_discovery.sh) — every checkout under
# the workspace root, grouped by origin. The configured
# set (WORKTREE_TRIM_REPOS) remains the test seam: when
# it is set, the population is exactly the named slugs,
# each its own single-checkout group, as before the
# discovery cure.
declare -a unit_slugs=()
declare -A unit_principal=() unit_members=()
if [ -n "${WORKTREE_TRIM_REPOS:-}" ]; then
  for slug in $REPOS; do
    unit_slugs+=("$slug")
    unit_principal["$slug"]="$WS_ROOT/$slug"
    unit_members["$slug"]="$WS_ROOT/$slug"
  done
else
  groups_file="$tmpdir/groups.tsv"
  discovery_rc=0
  discover_groups "$groups_file" || discovery_rc=$?
  while IFS=$'\t' read -r g_slug g_principal g_members; do
    [ -n "$g_slug" ] || continue
    unit_slugs+=("$g_slug")
    unit_principal["$g_slug"]="$g_principal"
    unit_members["$g_slug"]="$(printf '%s' "$g_members" | tr ' ' ':')"
  done <"$groups_file"
  if [ "$DRY_RUN" -eq 0 ] \
      && { [ "$discovery_rc" -ne 0 ] || [ "${#unit_slugs[@]}" -eq 0 ]; }; then
    # A discovery that fails or finds nothing is a
    # failed pass, recorded as one: no vacuous
    # pass-complete may clear the staleness measure
    # for a pass that trimmed nothing.
    echo "DISCOVERY-FAILED rc=$discovery_rc groups=${#unit_slugs[@]}"
    echo "act=pass-failed epoch=$NOW reason=discovery rc=$discovery_rc" >>"$STATE_DIR/ledger.jsonl"
    rm -f "$STATE_DIR/active-pass.json"
    rm -rf "$tmpdir"
    exit 3
  fi
fi
declare -A wpids=()
for slug in "${unit_slugs[@]:-}"; do
  [ -n "$slug" ] || continue
  dry_arg=""
  [ "$DRY_RUN" -eq 1 ] && dry_arg="--dry-run"
  # Ledger target (verify-durability cure): in a live
  # pass the workers append their ledger lines direct
  # to the standing ledger — the pass pair's own form
  # (see trim_verify.sh) extended to the group lines —
  # so a pass killed mid-flight (with its serve, past
  # its kill, lost with its host) still leaves every
  # completed group's verify verdict on the record
  # the sweep reads, instead of sequestered in a
  # tmpdir file the dead parent never merges. The
  # per-group tmpdir file remains the dry-run target
  # only: a read-only census writes nothing to the
  # standing record. The result files keep the tmpdir
  # merge below — the report's order is fixed
  # regardless of completion order.
  ledger_target="$tmpdir/$slug.ledger"
  [ "$DRY_RUN" -eq 0 ] && ledger_target="$STATE_DIR/ledger.jsonl"
  # A live pass's worker invocation closes the
  # pass lock fd: an orphaned worker must not hold
  # the singleton past its parent's death (F-10).
  if [ "$DRY_RUN" -eq 0 ]; then
    timeout -k 30 "$REPO_TIMEOUT" bash "${BASH_SOURCE[0]}" --worker "$slug" --tier "$TIER" \
      --principal "${unit_principal[$slug]}" --members "${unit_members[$slug]}" \
      --result-file "$tmpdir/$slug.out" --ledger-file "$ledger_target" {PASS_LOCK_FD}>&- &
  else
    timeout -k 30 "$REPO_TIMEOUT" bash "${BASH_SOURCE[0]}" --worker "$slug" --tier "$TIER" \
      --principal "${unit_principal[$slug]}" --members "${unit_members[$slug]}" \
      $dry_arg \
      --result-file "$tmpdir/$slug.out" --ledger-file "$ledger_target" &
  fi
  wpids["$slug"]=$!
done

any_partial=0
any_ok=0
for slug in "${unit_slugs[@]:-}"; do
  [ -n "$slug" ] || continue
  rc=0
  wait "${wpids[$slug]}" || rc=$?
  if [ ! -f "$tmpdir/$slug.out" ]; then
    echo "WORKER-TIMEOUT repo=$slug reason=no-result-file"
    [ "$DRY_RUN" -eq 0 ] && echo "act=worker-timeout repo=$slug reason=no-result-file epoch=$NOW" >>"$STATE_DIR/ledger.jsonl"
    any_partial=3
    continue
  fi
  cat "$tmpdir/$slug.out"
  case "$rc" in
    0) any_ok=1 ;;
    3) any_ok=1; any_partial=3 ;;
    *) any_partial=3 ;;
  esac
  # The pass outcome's cause stands in the ledger, not
  # only on the report stream: a worker's nonzero exit
  # is a named line in the trim's own store, so a later
  # reader can attribute a partial pass to its group
  # without the run's stdout.
  if [ "$rc" -ne 0 ] && [ "$DRY_RUN" -eq 0 ]; then
    echo "act=worker-exit repo=$slug rc=$rc epoch=$NOW" >>"$STATE_DIR/ledger.jsonl"
  fi
  # No ledger merge: a live pass's workers wrote
  # direct to the standing ledger (see the spawn
  # loop), and a dry run's per-group files are
  # discarded with the tmpdir, as before.
done
rm -rf "$tmpdir"

# --- bundle census (workspace / venue scratch) --------------
# Transport bundles are inside the trim regime (owner
# ruling, 2026-11-26): a bundle is a transport copy, never
# a preservation claim that keeps work outside the branch
# and worktree census — work that exists only inside a
# bundle is unlanded surface, and it lands or is cut at
# its turn like any other. Roots: the venue scratch
# (.wv-scratch, recursive) and the workspace itself to
# depth 3 (top-level bundles and repo scratch such as
# var/), pruning .git internals; the archive root is
# excluded — its packages carry their own expiry. A
# bundle older than the grace (default 24h: transport is
# consumed in minutes; a day-old bundle is dead
# transport) is cut and reported by name. Seams:
# WORKTREE_TRIM_BUNDLE_ROOTS (colon list, replaces both
# roots), WORKTREE_TRIM_BUNDLE_GRACE_SECS.
if [ "$DRY_RUN" -eq 0 ]; then
  bundle_grace="${WORKTREE_TRIM_BUNDLE_GRACE_SECS:-86400}"
  bundle_roots="${WORKTREE_TRIM_BUNDLE_ROOTS:-$WS_ROOT/.wv-scratch:$WS_ROOT}"
  # The bound is priced from the measured estate walk
  # (2026-12-28, from the serve tree): the workspace
  # depth-3 census covers ~126k entries and completes
  # in ~3s warm and ~29s at load average ~20; the old
  # 300s price was still exceeded by a live pass under
  # heavier contention (its census skipped whole and
  # the pass closed with no hard item anywhere). 600s
  # is the discovery walk's priced cap for the same
  # estate; the seam overrides it.
  bundle_census_timeout="${WORKTREE_TRIM_BUNDLE_CENSUS_TIMEOUT_SECS:-600}"
  old_ifs="$IFS"; IFS=':'; read -ra broots <<< "$bundle_roots"; IFS="$old_ifs"
  # The census carries its own scratch dir: the
  # worker tmpdir above is already removed by the
  # time this leg runs, and a list file written
  # into it failed every pass — the census never
  # ran and every root read walk-incomplete. The
  # leg's dir roots under the same disk-backed
  # scratch root as the worker tmpdir and is
  # removed when the leg ends, on the skip paths
  # as on the disposition path.
  bundle_tmpdir="$(mktemp -d "$scratch_root/census.XXXXXX")"
  blist="$bundle_tmpdir/bundle-census.txt"
  bundle_census_skip() {
    echo "act=bundle-census-skip root=$broot reason=$1 epoch=$NOW" >>"$STATE_DIR/ledger.jsonl"
    any_partial=3
  }
  for broot in "${broots[@]}"; do
    [ -d "$broot" ] || continue
    bdepth=8; [ "$broot" = "$WS_ROOT" ] && bdepth=3
    # The census walk is bounded (verify-durability
    # cure): this leg is the pass's last work before
    # pass-complete, and an unbounded find over a
    # contended workspace held the completion record
    # past the pass's kill window. A root whose walk
    # exceeds the bound is skipped whole for this
    # pass — no partial disposition — and named on
    # the report stream; the next pass retries it.
    # Two walk failures skip, and they are the two
    # whose list cannot be trusted as the root's
    # population: the timeout (124 — the bound cut
    # the walk short, so its list is partial by
    # construction) and the never-ran returns
    # (125-127 — timeout itself could not run the
    # walk, so no list was produced at all). The
    # no-partial-disposition rule binds exactly
    # those. A walk that runs to completion with
    # any other non-zero return — find exits 1
    # when an entry vanishes mid-descent, and this
    # pass and its neighbours mutate the estate
    # under the walk — still printed every bundle
    # it read, so its list stands as the root's
    # population at walk time and disposition
    # proceeds from it (the discovery walk's
    # precedent: only its timeout skips). A skip
    # names its actual failure: the list file
    # unwritable, the walk over its bound, or the
    # walk never running. A skip is also a hard
    # item in the pass's own accounting (the
    # silent-skip cure):
    # the root's population went unmeasured, so the
    # pass records the skip in the ledger and closes
    # partial — a pass whose census skipped never
    # reads as a clean pass.
    # The walk prunes the archive root where it
    # stands under the root: disposition excludes
    # it wholesale (its packages carry their own
    # expiry), so enumerating it was pure cost on
    # the one subtree that grows with every pass.
    if ! : >"$blist" 2>/dev/null; then
      echo "BUNDLE-CENSUS-SKIP root=$broot reason=output-unavailable bound=${bundle_census_timeout}s"
      bundle_census_skip output-unavailable
      continue
    fi
    walk_prune_args
    bprune_archive=()
    case "$ARCHIVE_ROOT" in
      "$broot"|"$broot"/*)
        bprune_archive=( -path "$ARCHIVE_ROOT" -prune -o -path "$ARCHIVE_ROOT/*" -prune -o ) ;;
    esac
    timeout "$bundle_census_timeout" find "$broot" -maxdepth "$bdepth" -path '*/.git' -prune -o "${bprune_archive[@]}" "${WALK_PRUNE_ARGS[@]}" -o -name '*.bundle' -type f -print >"$blist" 2>/dev/null
    brc=$?
    if [ "$brc" -eq 124 ]; then
      echo "BUNDLE-CENSUS-SKIP root=$broot reason=walk-timeout bound=${bundle_census_timeout}s"
      bundle_census_skip walk-timeout
      continue
    fi
    case "$brc" in
      125|126|127)
        echo "BUNDLE-CENSUS-SKIP root=$broot reason=walk-failed rc=$brc bound=${bundle_census_timeout}s"
        bundle_census_skip walk-failed
        continue ;;
    esac
    while IFS= read -r bf; do
      case "$bf" in "$ARCHIVE_ROOT"*) continue ;; esac
      bmt="$(stat -c %Y "$bf" 2>/dev/null || echo 0)"
      if [ $((NOW - bmt)) -gt "$bundle_grace" ]; then
        if rm -f "$bf"; then
          echo "BUNDLE-CUT path=$bf age_h=$(( (NOW - bmt) / 3600 ))"
        else
          echo "BUNDLE-CUT-FAILED path=$bf"
          [ "$DRY_RUN" -eq 0 ] && echo "act=bundle-cut-failed path=$bf epoch=$NOW" >>"$STATE_DIR/ledger.jsonl"
          any_partial=3
        fi
      fi
    done <"$blist"
  done
  rm -rf "$bundle_tmpdir"
fi

if [ "$DRY_RUN" -eq 0 ]; then
  echo "act=pass-complete epoch=$NOW groups=${#unit_slugs[@]} partial=$any_partial" >>"$STATE_DIR/ledger.jsonl"
  rm -f "$STATE_DIR/active-pass.json"
fi

if [ "$any_partial" -ne 0 ]; then exit 3; fi
if [ "$any_ok" -eq 0 ]; then exit 1; fi
exit 0

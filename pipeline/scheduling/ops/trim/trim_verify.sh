# trim_verify.sh — the pass's self-verification:
# after the branch phase, the worker measures its
# own postconditions for the group, repairs what
# fails inside the same pass, and records the
# verdict in the ledger (act=verify). The trim
# manages itself: every postcondition it verifies
# is one it repairs in-pass, and the verdict is
# computed from the final measured counts — ok
# when the first measure was clean, repaired when
# the repair acted and the final measure stands
# clean. One verdict is a failure form (owner
# ruling, 2026-12-24): a group whose branch counts
# still stand over cap at pass end reads over-cap,
# a failed pass on that group, and the record
# stays a defect on the ledger until a later
# pass's counts read at cap. A state the current
# repair does not cover is a missing repair,
# built into the repair family. The
# record names the measured counts and the pass's
# pruned sets, and the sweep's class-10 measure
# consumes it. Sourced by
# ops/worktree_trim.sh; reads the worker's scope
# (slug, store_roots, main_dir, base_branch,
# RESULT_FILE, LEDGER_FILE, NOW, ARCHIVE_ROOT,
# TODAY, BRANCH_TRIM, REPO_TIMEOUT, partial).

# trim_ns_count <store>: refs standing under the
# archive namespaces (refs/archive-cap and
# refs/archive-cap-stage-*) in one store.
trim_ns_count() {
  $GIT -C "$1" for-each-ref --format='%(refname)' 2>/dev/null \
    | grep -cE '^refs/archive-cap(/|-stage-)' || true
}

# trim_manifest_bad <store> <cap_dir>: the count
# of inconsistent rows in the store's cap-dir
# manifest — a row naming the namespace, a row
# whose named file does not stand in the dir, or
# a row whose tip the named file's heads do not
# carry. A row whose tip stands again as a local
# head is not an inconsistency: a live programme
# re-minting its branch at the same commit leaves
# the archive record true — the standing head is
# the population's business, not the manifest's.
# No manifest is consistent (nothing was ever
# archived for the store).
trim_manifest_bad() {
  local store="$1" man="$2/manifest.tsv"
  [ -f "$man" ] || { echo 0; return 0; }
  local bad=0 mb msha mdate mface mbundle heads
  local -A heads_of=()
  while IFS=$'\t' read -r mb msha mdate mface mbundle; do
    case "$mb" in ""|\#*|branch) continue ;; esac
    [ -n "$mbundle" ] || mbundle="branches.bundle"
    if [ "$mbundle" = "namespace" ] || [ ! -f "$2/$mbundle" ]; then
      bad=$(( bad + 1 )); continue
    fi
    if [ -z "${heads_of[$mbundle]:-}" ]; then
      heads_of[$mbundle]="$($GIT -C "$store" bundle list-heads "$2/$mbundle" 2>/dev/null | awk '{print $1}')"
    fi
    heads="${heads_of[$mbundle]}"
    case "
$heads
" in
      *"
$msha
"*) ;;
      *) bad=$(( bad + 1 )); continue ;;
    esac
  done <"$man"
  echo "$bad"
}

# measure_group_postconditions: set the V_*
# measurements and V_FAILS (the failing
# postconditions, space-joined) from the group's
# live state and this pass's own result record.
# An over-cap population is a failing
# postcondition whether or not the pass's record
# names it: naming an overage (an OVER, FAIL, or
# SKIP line) reports it, it does not excuse it —
# the population enters the repair loop's work
# every pass until its counts read at cap.

measure_group_postconditions() {
  V_NS=0; V_MAN_BAD=0; V_POP_L=0
  local sroot sdir ssuffix
  local -A seen=()
  for sroot in "${store_roots[@]:-}" "$main_dir"; do
    [ -n "$sroot" ] && [ -d "$sroot" ] || continue
    [ -n "${seen[$sroot]:-}" ] && continue
    seen[$sroot]=1
    V_NS=$(( V_NS + $(trim_ns_count "$sroot") ))
    if [ "$sroot" = "$main_dir" ]; then
      sdir="$ARCHIVE_ROOT/$TODAY/${slug}-branch-cap"
    else
      ssuffix="$(basename "$sroot" | tr -c 'a-zA-Z0-9._-' '-')"
      sdir="$ARCHIVE_ROOT/$TODAY/${slug}-branch-cap-$ssuffix"
    fi
    V_MAN_BAD=$(( V_MAN_BAD + $(trim_manifest_bad "$sroot" "$sdir") ))
    V_POP_L=$(( V_POP_L + $($GIT -C "$sroot" for-each-ref refs/heads 2>/dev/null | wc -l) ))
  done
  V_BCAP="$(branch_cap_for "$slug")"
  case "$V_BCAP" in ""|*[!0-9]*) V_BCAP=10 ;; esac
  if ! $GIT -C "$main_dir" remote get-url origin >/dev/null 2>&1; then
    V_POP_O="na"
  else
    # A path origin's tracking refs mirror the source
    # store's live heads, a population that store's
    # own group manages; the sweep skips the origin
    # census for a path origin (BRANCH-REMOTE-SKIP),
    # so align the mirror here before counting — the
    # prune is the local form of the fetch --prune the
    # sweep runs for a network origin — and the
    # measure reads the population that stands, not
    # the one that stood at the mirror's last fetch.
    # Without this the mirror's staleness is an
    # overage no phase of the pass can name or cut,
    # and the verdict hard-fails on a state the trim
    # was never given the means to repair.
    if origin_is_nonbare_path "$(push_url)"; then
      timeout 60 $GIT -C "$main_dir" remote prune origin >/dev/null 2>&1 || true
    fi
    V_POP_O=0
    local pop_ref
    for pop_ref in $($GIT -C "$main_dir" for-each-ref --format='%(refname)' refs/remotes/origin 2>/dev/null); do
      [ "$pop_ref" = "refs/remotes/origin/HEAD" ] || V_POP_O=$(( V_POP_O + 1 ))
    done
  fi
  V_UNBUILDABLE="$(grep -cE "BRANCH-CAP-(FAIL|UNBUILDABLE) repo=$slug " "$RESULT_FILE" 2>/dev/null || true)"
  V_FAILS=""
  [ "$V_NS" -gt 0 ] && V_FAILS="${V_FAILS}namespaces "
  [ "$V_MAN_BAD" -gt 0 ] && V_FAILS="${V_FAILS}manifest "
  if [ "$V_POP_L" -gt "$V_BCAP" ]; then
    V_FAILS="${V_FAILS}branches_local "
  fi
  if [ "$V_POP_O" != "na" ] && [ "$V_POP_O" -gt "$V_BCAP" ]; then
    V_FAILS="${V_FAILS}branches_origin "
  fi
  V_FAILS="${V_FAILS% }"
}

# repair_group_once: the in-pass repair. The
# adoption re-executes (empty selection) for
# every store still carrying residue or a bad
# manifest; an unnamed over-cap population gets
# one full branch-sweep retry (the sweep lays
# the phase's census context), only while the
# worker's budget still holds a phase budget —
# the repair never trades a named failure for a
# worker timeout.
repair_group_once() {
  CAP_DEADLINE_EPOCH=$(( $(date +%s) + ${WT_TRIM_CAP_PHASE_BUDGET:-420} ))
  CAP_STORE_GIT_FAILED=0
  local sroot sdir ssuffix sbase
  local -A seen=()
  for sroot in "${store_roots[@]:-}" "$main_dir"; do
    [ -n "$sroot" ] && [ -d "$sroot" ] || continue
    [ -n "${seen[$sroot]:-}" ] && continue
    seen[$sroot]=1
    if [ "$sroot" = "$main_dir" ]; then
      sdir="$ARCHIVE_ROOT/$TODAY/${slug}-branch-cap"
    else
      ssuffix="$(basename "$sroot" | tr -c 'a-zA-Z0-9._-' '-')"
      sdir="$ARCHIVE_ROOT/$TODAY/${slug}-branch-cap-$ssuffix"
    fi
    if cap_store_has_residue "$sroot" "$sdir" \
        || [ "$(trim_manifest_bad "$sroot" "$sdir")" -gt 0 ]; then
      sbase="$base_branch"
      $GIT -C "$sroot" show-ref --verify --quiet "refs/heads/$sbase" 2>/dev/null \
        || sbase="$($GIT -C "$sroot" branch --show-current 2>/dev/null)"
      EXEC_L_EXCESS=(); EXEC_O_EXCESS=()
      cap_execute_store "$sroot" "$sdir" "$sbase"
    fi
  done
  case " $V_FAILS " in
    *" branches_local "*|*" branches_origin "*)
      # A cap phase that already executed this pass
      # and named its survivors (a BRANCH-CAP-OVER
      # record in the pass's own output) addressed
      # the population: its blocking dispositions are
      # pass-stable census facts, and re-running the
      # sweep against the state that execution
      # consumed — holding trees archived by the
      # branch dispositions — takes branches the
      # phase deliberately kept. The overage stands
      # as the over-cap verdict and the next pass
      # censuses afresh. The retry remains for an
      # overage no cap execution addressed this pass.
      if ! grep -q "^BRANCH-CAP-OVER repo=$slug " "$RESULT_FILE" 2>/dev/null; then
        if [ $(( SECONDS + ${WT_TRIM_CAP_PHASE_BUDGET:-420} + 60 )) -lt "$REPO_TIMEOUT" ]; then
          branch_sweep
        fi
      fi
      ;;
  esac
}

# last_cut_complete <side>: the pass's last
# BRANCH-CAP record for the side left it
# at-or-under cap by its own count (live minus
# archived). A residual overage after a complete
# cut is re-growth — a live programme minting
# inside the pass — not a cut the trim missed.
last_cut_complete() {
  local line live arch
  line="$(grep "BRANCH-CAP repo=$slug side=$1 " "$RESULT_FILE" 2>/dev/null | tail -1)"
  [ -n "$line" ] || return 1
  live="$(printf '%s' "$line" | sed -n 's/.* live=\([0-9]*\) .*/\1/p')"
  arch="$(printf '%s' "$line" | sed -n 's/.* archived=\([0-9]*\)$/\1/p')"
  [ -n "$live" ] && [ -n "$arch" ] && [ $(( live - arch )) -le "$V_BCAP" ]
}

# account_regrown_overages: a branches failure
# whose side's last cut was complete is accounted
# in the pass's own record (the BRANCH-CAP-OVER
# form, survivors=regrown-after-cut) and struck
# from V_FAILS; the worker ends partial, as the
# phase's own blocked-overage accounting does.
# A side whose last cut was incomplete keeps its
# failure in V_FAILS and the repair loop works it.
account_regrown_overages() {
  local kept="" cause over live_now
  for cause in $V_FAILS; do
    case "$cause" in
      branches_local|branches_origin)
        if [ "$cause" = "branches_local" ]; then
          live_now="$V_POP_L"
        else
          live_now="$V_POP_O"
        fi
        if last_cut_complete "${cause#branches_}"; then
          over=$(( live_now - V_BCAP ))
          echo "BRANCH-CAP-OVER repo=$slug side=${cause#branches_} live=$live_now cap=$V_BCAP over=$over survivors=regrown-after-cut" >>"$RESULT_FILE"
          echo "act=branch-cap-over repo=$slug side=${cause#branches_} live=$live_now cap=$V_BCAP over=$over survivors=regrown-after-cut epoch=$NOW" >>"$LEDGER_FILE"
          partial=3
        else
          kept="${kept}${cause} "
        fi
        ;;
      *) kept="${kept}${cause} " ;;
    esac
  done
  V_FAILS="${kept% }"
}

# verify_and_repair_group: measure, account any
# re-grown overage, repair while a postcondition
# stands (bounded by the phase budget), re-measure
# and account again, then record the verdict. The
# verdict is ok when the first measure was clean
# and repaired when the pass's repair acted and
# the final measure stands clean; a group whose
# branch counts still stand over cap at the end
# reads over-cap — the repair continues next
# pass, and the record carries the failure until
# the counts read at cap. The record also
# carries the pass's pruned sets for the group —
# the branch and tree names this pass removed,
# read back from the pass's own ledger acts
# (act=branch-trim, act=trim at this pass's epoch)
# — so the consuming measure reads what was pruned
# from the verdict record itself, not from count
# deltas between passes.
verify_and_repair_group() {
  [ "$BRANCH_TRIM" = "on" ] || return 0
  local verdict="ok"
  measure_group_postconditions
  account_regrown_overages
  if [ -n "$V_FAILS" ]; then
    verdict="repaired"
    local round=0
    while [ -n "$V_FAILS" ] && [ "$round" -lt 3 ] \
        && [ $(( SECONDS + ${WT_TRIM_CAP_PHASE_BUDGET:-420} + 60 )) -lt "$REPO_TIMEOUT" ]; do
      repair_group_once
      measure_group_postconditions
      account_regrown_overages
      round=$(( round + 1 ))
    done
  fi
  if [ "$V_POP_L" -gt "$V_BCAP" ] \
      || { [ "$V_POP_O" != "na" ] && [ "$V_POP_O" -gt "$V_BCAP" ]; }; then
    verdict="over-cap"
  fi
  local pruned_b pruned_w
  pruned_b="$(awk -v r="repo=$slug" -v e="epoch=$NOW" \
    '$1=="act=branch-trim" && $2==r && $NF==e { for (i=1; i<=NF; i++) if ($i ~ /^branch=/) { sub(/^branch=/, "", $i); print $i } }' \
    "$LEDGER_FILE" 2>/dev/null | sort -u | paste -sd, -)"
  pruned_w="$(awk -v r="repo=$slug" -v e="epoch=$NOW" \
    '$1=="act=trim" && $2==r && $NF==e { for (i=1; i<=NF; i++) if ($i ~ /^tree=/) { sub(/^tree=/, "", $i); print $i } }' \
    "$LEDGER_FILE" 2>/dev/null | sort -u | paste -sd, -)"
  [ -n "$pruned_b" ] || pruned_b="-"
  [ -n "$pruned_w" ] || pruned_w="-"
  local vline="repo=$slug verdict=$verdict ns=$V_NS manifest_bad=$V_MAN_BAD branches_local=$V_POP_L/$V_BCAP branches_origin=$V_POP_O/$V_BCAP unbuildable=$V_UNBUILDABLE pruned_branches=$pruned_b pruned_worktrees=$pruned_w"
  echo "TRIM-VERIFY $vline" >>"$RESULT_FILE"
  echo "act=verify $vline epoch=$NOW" >>"$LEDGER_FILE"
}

# ------------------------------------------------------------------
# Pass pairing (silent-launch cure): a fired pass
# writes act=pass-start on taking the lock and
# act=pass-complete at its end, both direct to the
# standing ledger — never through the per-group
# tmpdir merge, which a killed pass never reaches.
# The group ledger lines follow the same form in a
# live pass (verify-durability cure): the parent
# hands each worker the standing ledger as its
# ledger file, so a group that finishes leaves its
# verdict on the record even when the pass dies
# before its merge step; only a dry run's workers
# write per-group files, discarded unmerged.
# A predecessor that started and never completed
# (killed with its serve, stalled past its kill,
# lost with its host) is superseded, not named:
# the live pass verifies every group itself, which
# is the repair — there is no failure record for a
# dead pass to carry. History before the pairing
# form carries no pass-start lines and reads
# silent.
# ------------------------------------------------------------------

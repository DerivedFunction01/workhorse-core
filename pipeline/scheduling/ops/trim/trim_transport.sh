# trim_transport.sh — the worktree trim's branch
# transport: the origin-deletion queue and its drain,
# the containment sweep, and the archive-manifest
# seeding. Sourced by ops/worktree_trim.sh; the
# functions read and write the worker's locals (slug,
# main_dir, base_branch, partial) through bash dynamic
# scoping. The branch cap phase lives in
# trim_branchcap.sh (sourced after this file;
# branch_sweep calls it).
#
#      its origin deletion in the same act as the archive,
#      which killed the registration and turned every
#      restore into a drill). The branch trim lands at
#      purge time instead: the clean script, before
#      removing an expired archive, enqueues the branch in
#      the per-repo origin-deletion retry queue
#      (state/worktree-trim/remote-pending-<repo>.txt) and
#      deletes the local branch when it still points at
#      the manifest's recorded head (a branch a seat moved
#      since is left standing, and the PURGED line says
#      so). The queue drains at worker start and end — a
#      failed origin deletion stays queued and is retried
#      next pass. Queue line forms (2026-11-23): a guarded
#      charge is branch<TAB>evaluated-tip<TAB>class, class
#      sweep, seed, or cap; a bare branch name is the
#      purge's legacy charge — the clean script's form —
#      and drains unconditionally, as it always has. One
#      outstanding charge per branch: a fresh enqueue
#      replaces any older line for the same branch, and
#      the drain takes the first standing line for a
#      branch as its governing charge. The queue seeds
#      from archive manifests
#      only when the archive itself no longer stands (the
#      crash window: a tree removed by hand without a
#      purge); a standing archive's manifest seeds nothing.
#      A tree restored inside the hour is a rescue: its
#      manifest is skipped while its path stands as a
#      registered worktree again. Restoration is mechanical
#      — ops/worktree_restore.sh <archive-dir> performs the
#      whole sequence (branch re-created at the recorded
#      head when missing, tree and admin directory moved
#      back, registration and head verified) and prints
#      RESTORED or the exact failing step.
#      Restore semantics (2026-11-18): the move-back in
#      point 3 is a complete restore only while the tree's
#      registration survives. Where the registration is
#      dropped in the same act — the branch deleted locally
#      under point 4, the admin entry gone with the archive —
#      move-back alone does NOT restore the worktree. The
#      restore guarantee in that case is the shared object
#      store's retention of the tip commit: recovery is
#      re-creating the branch at its exact recorded tip
#      (the manifest's restore_3) and pushing it to origin.
#      Proven by a program Stage 4 restoration: four
#      live formation worktrees archived by the trim, their
#      registrations dead with the archive, recovered from
#      the four tips surviving as unreferenced commits in
#      the shared object store.
#      Second instance (2026-11-18, a program deep-trim
#      archive): the archive package itself (tree/ +
#      manifest.txt + worktree-admin/) does not restore as
#      a worktree by move-back — the .git file inside tree/
#      arrives broken. Restoration is re-registration
#      against the branch: the branch re-created at its
#      recorded tip from the object store, the archive tree
#      verified byte-identical against it (diff 0), then
#      the redundant archive copy removed. The archive is
#      a comparison copy, not a restorable worktree.
#   5. no branch is exempt by NAME: whatever their name or
#      state, branches trim when their trees' archives
#      expire — a formation that needs its branch lands it.
#      (A keeper exemption for formation union branches plus
#      a pins file stood briefly on 2026-11-15 and was
#      removed the same day by the owner's ruling: no
#      carve-out.) There is no held set above the cap
#      either: no state a tree or branch can be claimed
#      to be in exempts it — the contract at the head of
#      this file. The
#      branch leg carries a kill-switch
#      (WT_TRIM_BRANCH_TRIM, default on): it stood the leg
#      down on 2026-11-15 after an incident report until
#      the flip back; setting it to off re-imposes the
#      stand-down (no purge-time branch acts, no queue
#      seeding or draining; tree archiving is unaffected).
#   6. branch sweep (2026-11-22, owner's ruling: the
#      hourly pass takes no exemptions when it comes to
#      trimming): every pass, per repo, the worker censuses
#      ALL branches — not only the archives' own. Branches
#      pushed by lanes whose trees never stood in the local
#      census (venue/session clones) otherwise accumulate
#      forever (a tenant repo: 144 origin branches, 111 of
#      them fully contained in main). One fetch --prune
#      refreshes origin truth (an unreachable origin fails
#      the origin half only; the local half still runs);
#      the ONLY trim criterion is containment — the branch
#      tip is an ancestor of the default branch (the local
#      base branch locally, origin/<base> on origin).
#      Contained local branches delete through
#      trim_local_branch, except the default branch itself
#      and any branch checked out in a worktree (mechanical:
#      git refuses those). Contained origin branches
#      enqueue and the standing drain discharges them. No
#      provenance, no held set, no name carve-outs: an
#      uncontained branch is not trim material, a contained
#      one trims. The principal branches (point 7) stand
#      outside the candidate set entirely, in both scopes:
#      the base branch is the criterion's own reference,
#      and the remote's default branch — in a dev-base
#      repo, contained by construction — is never enqueued.
#      Two refinements bind the sweep's verdict to the
#      moment of the act (2026-11-23):
#      - tip-equal exclusion: a branch whose tip EQUALS
#        the default branch's tip at census is not swept
#        at all, on either side — the exclusion keys on
#        the ref's position, not its name. A tip-equal ref
#        is where the default branch itself stands (in a
#        dev-flow repo, the standing integration point);
#        the sweep's 'landed and spent' assertion does not
#        hold there. It draws a BRANCH-CONTAINED-SKIP-EQUAL
#        line and stays in the cap census, cap-eligible
#        exactly as any other branch. A branch that moves
#        off tip-equal is judged by plain containment at
#        the next census.
#      - drain re-verification: a containment verdict is
#        computed against a census-time snapshot, and a
#        branch can advance before the drain discharges
#        its charge. The queue therefore carries the
#        evaluated tip with each guarded charge, and the
#        drain (and the local deletion path) re-evaluates
#        containment against the LIVE tip whenever the
#        ref has moved: a branch is deleted only when the
#        tip actually deleted is itself contained, and
#        every BRANCH-TRIMMED record carries that tip as
#        sha=. A moved, no-longer-contained branch is
#        kept and draws a BRANCH-DRAIN-SKIP line naming
#        both tips. Charges whose preservation already
#        happened by another mechanism — the cap phase's
#        archive-before-delete, the purge's bare queue
#        lines — carry no containment verdict and drain
#        as they always have.
#   7. branch cap (2026-11-22, owner's correction:
#      containment is not the end state): the configured
#      max binds the branch POPULATION — 10 branches per
#      repo per side (local, origin) — and the hourly pass
#      takes no exemptions. After the containment sweep,
#      per repo per side, any population still over the cap
#      sheds its excess by ARCHIVE-BEFORE-DELETE, oldest
#      tip activity (tip committer epoch) first — drawn
#      only from landing-verified branches (2026-12-12
#      rule): a branch whose tip is not contained in the
#      side's base is never cap-selected, never locally
#      deleted by the cap leg, and never charged for
#      origin deletion; when the unlanded population
#      alone exceeds the cap, the side reports
#      BRANCH-CAP-OVER and cuts nothing unlanded. Every
#      excess tip is preserved in ONE bundle per repo per
#      pass at $ARCHIVE_ROOT/<date>/<slug>-branch-cap/
#      branches.bundle under refs/archive-cap/<branch>,
#      with a manifest.tsv beside it (branch, tip sha, tip
#      date, sides trimmed) whose header carries the exact
#      restore commands; a same-day bundle from an earlier
#      pass is unioned in, never clobbered. The bundle is
#      verified (git bundle verify, and its head count
#      equals the manifest row count) BEFORE any ref is
#      deleted; on verification failure nothing is deleted
#      on either side, the failure is recorded, and the
#      pass is partial. The write protocol is safe
#      against concurrent passes over the same repo (an
#      hourly pass and a deep pass): a pass first bundles
#      its own excess alone — staged in a per-pass ref

# --- branch-trim queue helpers -------------------------------
queue_file() { echo "$STATE_DIR/remote-pending-$slug.txt"; }

# The queue's in-process form (F-05): charges
# accumulate in memory and the file is written
# once, under flock, when the drain consumes it.
declare -A queue_charges=()
declare -a queue_order=()
queue_loaded_for=""
queue_dirty=0

# The load keeps the file's standing semantics:
# the first line for a branch governs; a fresh
# enqueue replaces it at the tail position.
queue_load() {
  local qf; qf="$(queue_file)"
  [ "$queue_loaded_for" = "$qf" ] && return 0
  queue_charges=(); queue_order=(); queue_dirty=0
  queue_loaded_for="$qf"
  [ -f "$qf" ] || return 0
  local ql qb
  while IFS= read -r ql; do
    [ -z "$ql" ] && continue
    qb="${ql%%$'\t'*}"
    [ -n "${queue_charges[$qb]:-}" ] && continue
    queue_charges["$qb"]="$ql"
    queue_order+=("$qb")
  done <"$qf"
}

queue_flush() {
  [ "$queue_dirty" -eq 1 ] || return 0
  [ "$queue_loaded_for" = "$(queue_file)" ] || return 0
  local qf; qf="$(queue_file)"
  mkdir -p "$STATE_DIR"
  touch "$qf"
  local tmp; tmp="$(mktemp)"
  local b
  for b in "${queue_order[@]:-}"; do
    [ -n "$b" ] && [ -n "${queue_charges[$b]:-}" ] || continue
    printf '%s\n' "${queue_charges[$b]}" >>"$tmp"
  done
  ( flock -x 9; mv "$tmp" "$qf" ) 9>"$qf.lock"
  queue_dirty=0
}

queue_invalidate() {
  queue_charges=(); queue_order=(); queue_dirty=0
  queue_loaded_for=""
}

enqueue_branch() {
  # $1 = branch, $2 = evaluated tip (optional), $3 =
  # charge class (sweep|seed|cap, default sweep). With
  # a tip, the line is the guarded form
  # branch<TAB>tip<TAB>class; without one it is the
  # bare legacy line, a local-scope obligation only —
  # the origin drain refuses it unguarded (see
  # drain_queue). One outstanding charge per
  # branch: any older line for the same branch (a bare
  # purge line included) is replaced — the freshest
  # evaluation governs. The charge lands in the
  # in-process queue; queue_flush writes it out.
  queue_load
  local line
  if [ -n "${2:-}" ]; then
    printf -v line '%s\t%s\t%s' "$1" "$2" "${3:-sweep}"
  else
    line="$1"
  fi
  if [ -n "${queue_charges[$1]:-}" ]; then
    local -a kept=()
    local ob
    for ob in "${queue_order[@]:-}"; do
      [ -n "$ob" ] && [ "$ob" != "$1" ] && kept+=("$ob")
    done
    queue_order=()
    for ob in "${kept[@]:-}"; do
      [ -n "$ob" ] && queue_order+=("$ob")
    done
  fi
  queue_charges["$1"]="$line"
  queue_order+=("$1")
  queue_dirty=1
}

# The push target for origin deletions: the origin URL with
# any github.com HTTPS form rewritten to the SSH form this
# machine pushes over; anything else (SSH form, local path)
# passes through unchanged. Empty when the repo has no
# origin — remote trimming is then vacuous.
push_url() {
  local u
  u="$($GIT -C "$main_dir" remote get-url origin 2>/dev/null)" || { echo ""; return; }
  case "$u" in
    git@github.com:*) echo "$u" ;;
    https://github.com/*)
      local p="${u#https://github.com/}"; p="${p%.git}"
      echo "git@github.com:${p}.git" ;;
    *) echo "$u" ;;
  esac
}

# A local-path origin whose target is a non-bare working
# repo is not a remote population: its heads are that
# repo's own local branches, governed by that repo's
# group, and no act of this group reaches through the
# path to cut them. Returns 0 when the URL is such a
# source. A bare path target is a remote store by
# construction and runs the origin scope as usual; an
# unreadable target also falls through, and the scope's
# own fetch failure names it.
origin_is_nonbare_path() {
  local u="$1" target=""
  case "$u" in
    file://*) target="${u#file://}" ;;
    /*|./*|../*) target="$u" ;;
    *://*|*:*) return 1 ;;
    *) target="$u" ;;
  esac
  case "$target" in
    /*) ;;
    *) target="$main_dir/$target" ;;
  esac
  [ -d "$target" ] || return 1
  [ "$($GIT -C "$target" rev-parse --is-bare-repository 2>/dev/null)" = "false" ]
}

# Principal membership (see the derivation at worker
# start): the base branch or the remote's default
# branch, in either scope — a local branch carrying the
# default's name is the same standing ref the remote
# protects, and the local census has no separate
# derivation for it — or a branch the deployment
# config declares for this repo (repos.conf field 4,
# the 2026-11-24 cure). No name literals in the script:
# the derived pair comes from the repo, the declared
# names live only in the untracked config.
is_principal() {
  [ "$1" = "$base_branch" ] && return 0
  [ -n "$origin_default" ] && [ "$1" = "$origin_default" ] && return 0
  is_in "$1" "${declared_principals[@]:-}" && return 0
  return 1
}

# Set by trim_local_branch when it keeps a moved branch:
# the ref's live tip, for the caller's survivor census.
TLB_LIVE_SHA=""

trim_local_branch() {
  # $1 = branch, $2 = evaluated tip (optional): the tip
  # a containment verdict was computed against. Silent
  # success when the ref is already gone. When the ref
  # has moved since that verdict, containment is
  # re-evaluated against the live tip before any
  # delete — a branch is never deleted on a stale tip's
  # verdict (2026-11-23). Returns 0 deleted (or already
  # gone), 1 delete failed, 2 kept: moved and no longer
  # contained (BRANCH-DRAIN-SKIP emitted, TLB_LIVE_SHA
  # set). With no evaluated tip the delete is the
  # caller's own charge (the cap phase's archived
  # excess) and proceeds as it always has. Every
  # deletion records the tip actually deleted as sha=.
  TLB_LIVE_SHA=""
  local store_dir="${TRIM_STORE_DIR:-$main_dir}"
  local store_base="${TRIM_STORE_BASE:-$base_branch}"
  local cur
  cur="$($GIT -C "$store_dir" rev-parse --verify --quiet "refs/heads/$1" 2>/dev/null)"
  [ -z "$cur" ] && return 0
  if [ -n "${2:-}" ] && [ "$cur" != "$2" ]; then
    if [ -z "$store_base" ] || ! $GIT -C "$store_dir" merge-base --is-ancestor "refs/heads/$1" "refs/heads/$store_base" 2>/dev/null; then
      TLB_LIVE_SHA="$cur"
      echo "BRANCH-DRAIN-SKIP repo=$slug branch=$1 scope=local reason=tip-moved-not-contained evaluated=$2 live=$cur" >>"$RESULT_FILE"
      return 2
    fi
  fi
  if $GIT -C "$store_dir" branch -D "$1" >/dev/null 2>&1; then
    echo "BRANCH-TRIMMED repo=$slug branch=$1 scope=local sha=$cur" >>"$RESULT_FILE"
    echo "act=branch-trim repo=$slug branch=$1 scope=local sha=$cur epoch=$NOW" >>"$LEDGER_FILE"
    return 0
  fi
  echo "BRANCH-LOCAL-FAIL repo=$slug branch=$1 reason=branch-delete-failed" >>"$RESULT_FILE"
  return 1
}

drain_queue() {
  queue_flush
  local qf; qf="$(queue_file)"
  [ -f "$qf" ] && [ -s "$qf" ] || return 0
  local url; url="$(push_url)"
  if [ -z "$url" ]; then : >"$qf"; queue_invalidate; return 0; fi
  local keep; keep="$(mktemp)"
  # One charge per branch: the first standing line for
  # a branch governs; later lines for the same branch
  # (a bare purge charge beside a guarded line, in
  # either order of writing) are subsumed by its
  # outcome. A charge that cannot discharge is kept
  # verbatim for the next pass.
  local -a q_lines=()
  local ql qb
  declare -A q_seen=()
  while IFS= read -r ql; do
    [ -z "$ql" ] && continue
    qb="${ql%%$'\t'*}"
    [ -n "${q_seen[$qb]:-}" ] && continue
    q_seen["$qb"]=1
    q_lines+=("$ql")
  done <"$qf"
  local line b sha class rest live vb vbase contained
  # One remote census for the whole drain (F-05):
  # a single ls-remote --heads fills the tip map,
  # loaded lazily at the first guarded charge.
  local -A remote_tips=()
  local remote_state=""
  local remote_out remote_rc rsha rref
  for line in "${q_lines[@]:-}"; do
    [ -z "$line" ] && continue
    b="${line%%$'\t'*}"; rest="${line#*$'\t'}"
    if [ "$rest" = "$line" ]; then
      sha=""; class=""
    else
      sha="${rest%%$'\t'*}"; class="${rest#*$'\t'}"
      [ "$class" = "$rest" ] && class=""
    fi
    if is_principal "$b"; then
      # A principal branch is never charged (2026-11-23
      # cure): a standing charge naming one — of any
      # class, a legacy bare charge included, written
      # by any older code — is refused and dropped,
      # never discharged. Before this, the remote's
      # own default-branch refusal was the only thing
      # standing between a queued cap charge and the
      # delete.
      echo "BRANCH-DRAIN-SKIP repo=$slug branch=$b scope=origin reason=principal" >>"$RESULT_FILE"
      continue
    fi
    if [ -z "$sha" ]; then
      # A bare charge carries no evaluated tip: it is
      # a local-scope obligation whose local half its
      # writer already discharged (the seed trims
      # locally itself; the purge deletes locally
      # itself). It never discharges on origin — an
      # origin ref is deleted only against the tip a
      # charge was proved on, re-verified below, so a
      # name alone cannot strike a standing ref whose
      # live tip no evaluation ever covered (the
      # finalized strike, 2026-12-06: a purge's bare
      # charge for a local namesake deleted the
      # origin program branch at an unrelated tip).
      echo "BRANCH-DRAIN-SKIP repo=$slug branch=$b scope=origin reason=unguarded-charge" >>"$RESULT_FILE"
      continue
    fi

    if [ -z "$remote_state" ]; then
      remote_out="$(timeout 60 $GIT -C "$main_dir" ls-remote --heads "$url" 2>/dev/null)"; remote_rc=$?
      if [ "$remote_rc" -ne 0 ]; then
        remote_state=failed
      else
        remote_state=ok
        while IFS=$'\t' read -r rsha rref; do
          case "$rref" in
            refs/heads/*) remote_tips["${rref#refs/heads/}"]="$rsha" ;;
          esac
        done <<<"$remote_out"
      fi
    fi
    if [ "$remote_state" = "failed" ]; then
      echo "$line" >>"$keep"
      echo "BRANCH-REMOTE-FAIL repo=$slug branch=$b reason=origin-unreachable" >>"$RESULT_FILE"
      echo "act=branch-remote-fail repo=$slug branch=$b reason=origin-unreachable epoch=$NOW" >>"$LEDGER_FILE"
      partial=3
      continue
    fi
    live="${remote_tips[$b]:-}"
    if [ -z "$live" ]; then
      # already gone on origin: the local tracking ref
      # is stale by the same proof — drop it, so the
      # pass's own recounts read the remote's truth
      $GIT -C "$main_dir" update-ref -d "refs/remotes/origin/$b" 2>/dev/null
      continue
    fi
    # Every guarded charge, whatever its class,
    # re-verifies on tip movement (extended to cap
    # charges by the guarded-charge cure, 2026-12-06:
    # a charge proves the tip it was evaluated on,
    # and only that tip — or a live tip proved
    # contained in the live base — may be deleted).
    if [ "$live" != "$sha" ]; then
          # The tip moved after the containment
          # verdict: re-evaluate against the LIVE tip
          # and the LIVE base before deleting — never
          # delete on a stale verdict (2026-11-23).
          vb="refs/trim-drain/$b"; vbase="refs/trim-drain/$base_branch"
          if ! timeout 120 $GIT -C "$main_dir" fetch --quiet "$url" "+refs/heads/$b:$vb" "+refs/heads/$base_branch:$vbase" >/dev/null 2>&1; then
            # The branch stood in this drain's census,
            # so it is not gone: keep the charge and
            # mark the pass partial.
            echo "$line" >>"$keep"
            echo "BRANCH-REMOTE-FAIL repo=$slug branch=$b reason=origin-unreachable" >>"$RESULT_FILE"
            echo "act=branch-remote-fail repo=$slug branch=$b reason=origin-unreachable epoch=$NOW" >>"$LEDGER_FILE"
            partial=3
            continue
          fi
          contained=0
          $GIT -C "$main_dir" merge-base --is-ancestor "$vb" "$vbase" 2>/dev/null && contained=1
          $GIT -C "$main_dir" update-ref -d "$vb" 2>/dev/null
          $GIT -C "$main_dir" update-ref -d "$vbase" 2>/dev/null
          if [ "$contained" -eq 0 ]; then
            echo "BRANCH-DRAIN-SKIP repo=$slug branch=$b scope=origin reason=tip-moved-not-contained evaluated=$sha live=$live" >>"$RESULT_FILE"
            continue
          fi
    fi
    if timeout 120 $GIT -C "$main_dir" push "$url" --delete "$b" >/dev/null 2>&1; then
      # A push to a raw URL does not maintain the
      # local tracking refs (a named-remote push
      # would): drop the deleted branch's tracking
      # ref here, or every later tracking-ref reader
      # in the pass — the population recount, the
      # self-verification measure — reads the
      # pre-delete population and reports the cut
      # side as still over cap (regrown-after-cut
      # misread, transport-pin specimen).
      $GIT -C "$main_dir" update-ref -d "refs/remotes/origin/$b" 2>/dev/null
      echo "BRANCH-TRIMMED repo=$slug branch=$b scope=origin sha=$live" >>"$RESULT_FILE"
      echo "act=branch-trim repo=$slug branch=$b scope=origin sha=$live epoch=$NOW" >>"$LEDGER_FILE"
    else
      echo "$line" >>"$keep"
      echo "BRANCH-REMOTE-FAIL repo=$slug branch=$b reason=origin-delete-failed" >>"$RESULT_FILE"
      echo "act=branch-remote-fail repo=$slug branch=$b reason=origin-delete-failed epoch=$NOW" >>"$LEDGER_FILE"
      partial=3
    fi
  done
  mv "$keep" "$qf"
  queue_invalidate
}

# Branch sweep (header points 6 and 7): census every
# branch in both scopes against the containment criterion,
# then bind the surviving population to the branch cap.
# Runs after the manifest seeding, before the drain, so
# the origin branches it enqueues discharge in this same
# pass. Counts feed one BRANCH-SWEEP summary line, emitted
# only when the sweep acted (the pass stays silent when
# nothing happens). Survivors are recorded as
# epoch|name|sha rows (tip committer epoch, tip sha) —
# the cap phase's activity ranking and archive record.
# A tip-equal branch (its tip is the base's tip) is a
# survivor by position, drawn as BRANCH-CONTAINED-SKIP-
# EQUAL, and enters the cap census like any survivor.
#
# Group form (2026-12-05 discovery cure): the local
# scope censuses EVERY store root of the group, not
# only the principal's — a clone's local branches are
# the same population as the principal's, in another
# ref store. Local survivors carry their store as a
# fourth field (epoch|name|sha|store) and the cap
# phase ranks them group-wide. The origin scope is
# censused once, through the principal. The checked-out
# block is computed against the post-cut standing set:
# branch_sweep runs after trim_rank_cut has selected
# the trim set, and a branch checked out only in a
# tree this pass archives does not block — its tree
# goes in this same pass, and the branch follows it.
branch_sweep() {
  local swept_local=0 swept_origin=0 kept=0
  local -a l_surv=() o_surv=()
  local -A l_blocked=() o_blocked=()
  local -A l_holder=()
  local -a standing_branches=()
  local origin_ok=0 have_base=0
  # Standing checkouts across the group's stores: every
  # registered worktree path that is not in this pass's
  # trim set. Their branches block cap selection.
  local -a standing_paths=()
  local sp swl
  for sp in "${store_roots[@]:-}"; do
    [ -n "$sp" ] || continue
    while IFS= read -r swl; do
      case "$swl" in
        "worktree "*) standing_paths+=("${swl#worktree }") ;;
      esac
    done < <($GIT -C "$sp" worktree list --porcelain 2>/dev/null)
  done
  local -a trim_paths=()
  local te tpath
  for te in "${trimset[@]:-}"; do
    [ -z "$te" ] && continue
    tpath="$(printf '%s' "$te" | cut -d'|' -f2)"
    trim_paths+=("$tpath")
  done
  local -a standing_kept=()
  for sp in "${standing_paths[@]:-}"; do
    [ -n "$sp" ] || continue
    is_in "$sp" "${trim_paths[@]:-}" || standing_kept+=("$sp")
  done
  # Per-store local sweep.
  local store
  for store in "${store_roots[@]:-}"; do
    [ -n "$store" ] || continue
    branch_sweep_store "$store"
  done
  # Origin scope, through the principal (main_dir).
  local wl lb ob oname url lsha osha oepoch
  local base_osha
  url="$(push_url)"
  if [ -n "$url" ]; then
    if origin_is_nonbare_path "$url"; then
      echo "BRANCH-REMOTE-SKIP repo=$slug scope=origin reason=path-origin" >>"$RESULT_FILE"
    elif ! timeout 120 $GIT -C "$main_dir" fetch --prune origin >/dev/null 2>&1; then
      echo "BRANCH-REMOTE-FAIL repo=$slug scope=origin reason=origin-unreachable" >>"$RESULT_FILE"
      echo "act=branch-remote-fail repo=$slug scope=origin reason=origin-unreachable epoch=$NOW" >>"$LEDGER_FILE"
      partial=3
    else
      origin_ok=1
      $GIT -C "$main_dir" show-ref --verify --quiet "refs/remotes/origin/$base_branch" && have_base=1
      base_osha=""
      if [ "$have_base" -eq 1 ]; then
        base_osha="$($GIT -C "$main_dir" rev-parse --verify --quiet "refs/remotes/origin/$base_branch" 2>/dev/null)"
      fi
      # Origin blocked marks: principals, plus branches
      # checked out in a standing tree of any store.
      local cb dpb2
      for cb in "${standing_branches[@]:-}"; do
        [ -n "$cb" ] && o_blocked["$cb"]="checked-out"
      done
      o_blocked["$base_branch"]="principal"
      if [ -n "$origin_default" ]; then
        o_blocked["$origin_default"]="principal"
      fi
      for dpb2 in "${declared_principals[@]:-}"; do
        [ -n "$dpb2" ] && o_blocked["$dpb2"]="principal"
      done
      while IFS=$'\t' read -r ob osha oepoch; do
        oname="${ob#origin/}"
        case "$oname" in ""|HEAD) continue ;; esac
        if is_principal "$oname"; then
          [ "$oname" = "$base_branch" ] && continue
          kept=$((kept+1)); o_surv+=("$oepoch|$oname|$osha"); continue
        fi
        if [ "$have_base" -eq 1 ] && [ -n "$base_osha" ] && [ "$osha" = "$base_osha" ]; then
          echo "BRANCH-CONTAINED-SKIP-EQUAL repo=$slug branch=$oname sha=$osha" >>"$RESULT_FILE"
          kept=$((kept+1)); o_surv+=("$oepoch|$oname|$osha"); continue
        fi
        if [ "$have_base" -eq 1 ] && $GIT -C "$main_dir" merge-base --is-ancestor "refs/remotes/origin/$oname" "refs/remotes/origin/$base_branch" 2>/dev/null; then
          enqueue_branch "$oname" "$osha" sweep; swept_origin=$((swept_origin+1))
        else
          kept=$((kept+1)); o_surv+=("$oepoch|$oname|$osha")
        fi
      done < <($GIT -C "$main_dir" for-each-ref --format='%(refname:short)%09%(objectname)%09%(committerdate:unix)' refs/remotes/origin 2>/dev/null)
    fi
  fi
  if [ "$swept_local" -gt 0 ] || [ "$swept_origin" -gt 0 ]; then
    echo "BRANCH-SWEEP repo=$slug local=$swept_local origin=$swept_origin kept=$kept" >>"$RESULT_FILE"
    echo "act=branch-sweep repo=$slug local=$swept_local origin=$swept_origin kept=$kept epoch=$NOW" >>"$LEDGER_FILE"
  fi
  branch_cap_phase
}

# One store's local scope for branch_sweep: containment
# sweep + survivor census against the store's own base
# (the group base where the store carries it, else the
# store's checked-out branch, else no containment leg).
# Appends survivors to l_surv as epoch|name|sha|store
# and lays this store's blocked marks in l_blocked
# under "store|name" keys. Reads branch_sweep's locals
# (swept_local, kept, standing_kept) through dynamic
# scoping, and records the standing trees' branches in
# standing_branches for the origin block.
branch_sweep_store() {
  local store_dir="$1"
  local store_base="$base_branch"
  if ! $GIT -C "$store_dir" show-ref --verify --quiet "refs/heads/$store_base" 2>/dev/null; then
    store_base="$($GIT -C "$store_dir" branch --show-current 2>/dev/null)"
  fi
  # This store's checked-out branches, in two sets: every
  # registered tree's branches (the containment sweep
  # never takes a checked-out branch — its tree stands
  # at sweep time, and git refuses the delete) and the
  # post-cut standing set's (the cap phase's block: a
  # branch checked out only in a tree this pass
  # archives does not block).
  local -a store_checked=() store_checked_all=()
  local wl wp wb
  local curp=""
  while IFS= read -r wl; do
    case "$wl" in
      "worktree "*) curp="${wl#worktree }" ;;
      "branch refs/heads/"*)
        wb="${wl#branch refs/heads/}"
        store_checked_all+=("$wb")
        if is_in "$curp" "${standing_kept[@]:-}"; then
          store_checked+=("$wb")
          standing_branches+=("$wb")
          l_holder["$store_dir|$wb"]="$curp"
        fi
        ;;
    esac
  done < <($GIT -C "$store_dir" worktree list --porcelain 2>/dev/null)
  local cb dpb2
  for cb in "${store_checked[@]:-}"; do
    [ -n "$cb" ] && l_blocked["$store_dir|$cb"]="checked-out"
  done
  l_blocked["$store_dir|$base_branch"]="principal"
  if [ -n "$origin_default" ]; then
    l_blocked["$store_dir|$origin_default"]="principal"
  fi
  if [ -n "$store_base" ]; then
    l_blocked["$store_dir|$store_base"]="principal"
  fi
  for dpb2 in "${declared_principals[@]:-}"; do
    [ -n "$dpb2" ] && l_blocked["$store_dir|$dpb2"]="principal"
  done
  local base_lsha=""
  [ -n "$store_base" ] && base_lsha="$($GIT -C "$store_dir" rev-parse --verify --quiet "refs/heads/$store_base" 2>/dev/null)"
  local lb lsha lepoch lep2 trc
  while IFS=$'\t' read -r lb lsha lepoch; do
    [ -z "$lb" ] && continue
    if is_principal "$lb" || [ "$lb" = "$store_base" ]; then
      # a principal or the store's own base stands as a
      # survivor, blocked at census — the cap phase adds
      # no base rows of its own in the group form.
      kept=$((kept+1)); l_surv+=("$lepoch|$lb|$lsha|$store_dir"); continue
    fi
    if [ -n "$base_lsha" ] && [ "$lsha" = "$base_lsha" ]; then
      echo "BRANCH-CONTAINED-SKIP-EQUAL repo=$slug branch=$lb sha=$lsha" >>"$RESULT_FILE"
      kept=$((kept+1)); l_surv+=("$lepoch|$lb|$lsha|$store_dir"); continue
    fi
    if is_in "$lb" "${store_checked_all[@]:-}"; then
      kept=$((kept+1)); l_surv+=("$lepoch|$lb|$lsha|$store_dir"); continue
    fi
    if [ -n "$store_base" ] && $GIT -C "$store_dir" merge-base --is-ancestor "refs/heads/$lb" "refs/heads/$store_base" 2>/dev/null; then
      TRIM_STORE_DIR="$store_dir" TRIM_STORE_BASE="$store_base" trim_local_branch "$lb" "$lsha"; trc=$?
      case "$trc" in
        0) swept_local=$((swept_local+1)) ;;
        2)
          kept=$((kept+1))
          lep2="$($GIT -C "$store_dir" for-each-ref --format='%(committerdate:unix)' "refs/heads/$lb" 2>/dev/null)"
          l_surv+=("$lep2|$lb|$TLB_LIVE_SHA|$store_dir")
          ;;
        *) partial=3 ;;
      esac
    else
      kept=$((kept+1)); l_surv+=("$lepoch|$lb|$lsha|$store_dir")
    fi
  done < <($GIT -C "$store_dir" for-each-ref --format='%(refname:short)%09%(objectname)%09%(committerdate:unix)' refs/heads 2>/dev/null)
}

# Seed the queue from archive manifests whose archive no
# longer stands (both the sibling manifests and the
# in-tree manifests of the retired bundle format): the
# archive's purge is what normally discharges the branch
# trim (the clean script enqueues before removing), so a
# manifest whose archive still stands seeds NOTHING —
# its rescue window is open and its branch stands with
# it (2026-11-21 cure). Seeding remains for the crash
# window: an archive removed by hand, unpurged, its
# branch still owed the trim — unless the owner rescued
# the tree, in which case its path stands registered
# again and the manifest is skipped. Runs against the
# census path set, so it executes after the census
# below; declared here with the helpers.
seed_branch_queue() {
  local mf b mp mh adir src mk mval
  for mf in "$ARCHIVE_ROOT"/*/"${slug}__"*/manifest.txt "$ARCHIVE_ROOT"/*/"${slug}__"*.manifest.txt; do
    [ -f "$mf" ] || continue
    case "$mf" in
      *.manifest.txt) adir="${mf%.manifest.txt}" ;;
      *) adir="$(dirname "$mf")" ;;
    esac
    [ -d "$adir" ] && continue  # archive stands: rescue window open
    # The manifest's three keys in one builtin
    # pass (F-05): the first standing line for
    # each key governs.
    b=""; mp=""; mh=""
    local seen_b=0 seen_p=0 seen_h=0
    while IFS='=' read -r mk mval || [ -n "$mk" ]; do
      case "$mk" in
        branch) [ "$seen_b" -eq 0 ] && { b="$mval"; seen_b=1; } ;;
        path) [ "$seen_p" -eq 0 ] && { mp="$mval"; seen_p=1; } ;;
        head) [ "$seen_h" -eq 0 ] && { mh="$mval"; seen_h=1; } ;;
      esac
    done <"$mf"
    case "$b" in ""|DETACHED) continue ;; esac
    # a principal branch is never charged (2026-11-23
    # cure) — the principal union set (is_principal:
    # the derived pair plus any deployment-declared
    # principals; the seed acts on both scopes, so it
    # tests the same set as the sweep, the cap, and
    # the drain)
    is_principal "$b" && continue
    if [ -n "$mp" ] && is_in "$mp" "${census_paths[@]:-}"; then continue; fi
    if [ -n "$mh" ]; then
      # the manifest's recorded head is the evaluation
      # the trim is charged against: the local delete
      # re-verifies a moved ref against it, and the
      # origin charge carries it as a guarded seed
      trim_local_branch "$b" "$mh"; src=$?
      if [ "$src" -ne 0 ] && [ "$src" -ne 2 ]; then partial=3; fi
      enqueue_branch "$b" "$mh" seed
    else
      # No recorded head: no evaluated object exists
      # to charge origin with. The local delete is
      # the seed's whole act; the origin namesake
      # awaits an origin-scope evaluation (the
      # sweep's containment census or the cap) and
      # is never charged on a name alone.
      trim_local_branch "$b" || partial=3
    fi
  done
}

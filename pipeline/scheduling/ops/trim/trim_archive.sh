# trim_archive.sh — the worktree trim's archive phase:
# the auto-commit of dirty trees, the rank + cut, and
# the archive of each trimmed tree. Sourced by
# ops/worktree_trim.sh; the phase functions read and
# write the worker's locals (slug, main_dir,
# base_branch, partial, trimset, origin_tips) through
# bash dynamic scoping.
#
#   3. trim = move the worktree directory itself into the
#      archive folder with mv, together with its git admin
#      directory (.git/worktrees/<id> — it holds the index,
#      so staged state moves too, and moving both back is a
#      complete restore; a bare mv + prune would orphan the
#      admin entry and destroy the index). The archive is a
#      folder holding tree/, worktree-admin/, and a
#      manifest.txt carrying expiry = now + 1 hour. No
#      merging anywhere: no union tree, no bundle. A tree
#      carrying staged state also carries a staged.patch
#      record in the package — the staged diff, preserved
#      as a record, never committed over in place. Each
#      archived tree prints one ARCHIVED
#      line — the archive ping's content: the owning lane
#      has that hour to move back what it actually needs.
#      Every cut line (ARCHIVED, BRANCH-ARCHIVED, PRUNED,
#      AUTOCOMMIT) carries the attribution
#      cleanup-defect=originating-seat trim-role=backstop:
#      a trimmer cut is the originating seat's missed
#      cleanup, booked against that seat's repo — the
#      trim is the backstop, never the mechanism of
#      record for a seat's own cleanup (the rule's home
#      is the workspace AGENTS.md cleanup entry).
#   4. branches: an archived tree's branch is NOT trimmed
#      while its archive stands (2026-11-21 cure — the
#      pre-cure trim deleted the branch locally and queued

# The capture noise bound: the most files one
# auto-commit may stage. Lane work state is tens of
# files; the noise captures on record ran to
# thousands. A capture over the bound is refused by
# name (capture-noise-bound), never committed.
AUTOCOMMIT_MAX_FILES=300

# full working state in place, on its checked-out
# branch — for a detached tree, on the deterministic
# trim/autocommit-<tree> branch (suffixed with the
# tree's admin id when that name already stands at
# another tip). On success prints "<branch><TAB><head>";
# on failure prints "step=<step> reason=<reason>" and
# returns 1. The commit carries the repo's configured
# identity and a message naming the trim as the actor;
# no identity is ever invented here — its absence is
# the no-identity failure the caller reports by name.
auto_commit_tree() {
  local ac_path="$1" ac_branch="$2"
  local ac_tname; ac_tname="$(basename "$ac_path")"
  if [ "$ac_branch" = "DETACHED" ]; then
    local ac_name="trim/autocommit-$ac_tname"
    if $GIT -C "$ac_path" show-ref --verify --quiet "refs/heads/$ac_name"; then
      if [ "$($GIT -C "$ac_path" rev-parse "$ac_name" 2>/dev/null)" = "$($GIT -C "$ac_path" rev-parse HEAD 2>/dev/null)" ]; then
        $GIT -C "$ac_path" switch "$ac_name" >/dev/null 2>&1 || { echo "step=switch reason=switch-failed"; return 1; }
      else
        local ac_gitdir ac_admin
        ac_gitdir="$(sed -n 's/^gitdir: //p' "$ac_path/.git" 2>/dev/null | head -1)"
        ac_admin="$(basename "$ac_gitdir")"
        ac_name="trim/autocommit-$ac_tname-$ac_admin"
        if $GIT -C "$ac_path" show-ref --verify --quiet "refs/heads/$ac_name"; then
          echo "step=switch reason=branch-exists"; return 1
        fi
        $GIT -C "$ac_path" switch -c "$ac_name" >/dev/null 2>&1 || { echo "step=switch reason=switch-failed"; return 1; }
      fi
    else
      $GIT -C "$ac_path" switch -c "$ac_name" >/dev/null 2>&1 || { echo "step=switch reason=switch-failed"; return 1; }
    fi
    ac_branch="$ac_name"
  fi
  # Foreign staged state is never committed: an index that
  # already differs from HEAD carries changes staged before
  # this pass — another seat's git add, a staged revert —
  # and committing them under the trim's name would land
  # state the trim never made, invisibly (the AUTOCOMMIT
  # line names only tree, branch, head). Refuse by name;
  # the tree still ranks, and the archive preserves its
  # index if the cut takes it.
  if $GIT -C "$ac_path" rev-parse --verify --quiet HEAD >/dev/null 2>&1 \
     && ! $GIT -C "$ac_path" diff --cached --quiet >/dev/null 2>&1; then
    echo "step=add reason=staged-state-present"; return 1
  fi
  # The capture set is the trim's own rule, never the
  # worktree's ignore state: the trim-owned excludes
  # file names the standing noise classes (dependency
  # trees, bytecode caches, build products), so
  # untracked byproducts a lane's repo does not ignore
  # are never swept into the preservation commit. The
  # same file rides the status read in the commit
  # branch below, so a noise-only tree reads as the
  # clean capture it is.
  local ac_excludes="$OPS_DIR/trim/trim_autocommit_excludes.txt"
  $GIT -C "$ac_path" -c core.excludesFile="$ac_excludes" add -A >/dev/null 2>&1 || { echo "step=add reason=add-failed"; return 1; }
  # Noise bound: a capture staging more than
  # AUTOCOMMIT_MAX_FILES files is not lane work state,
  # whatever its composition — refuse it by name and
  # unstage, so the tree ranks with its state
  # uncommitted and the archive preserves it if the
  # cut takes it.
  local ac_staged
  ac_staged="$($GIT -C "$ac_path" diff --cached --name-only 2>/dev/null | wc -l | tr -d '[:space:]')"
  if [ "$ac_staged" -gt "$AUTOCOMMIT_MAX_FILES" ]; then
    $GIT -C "$ac_path" reset >/dev/null 2>&1
    echo "step=add reason=capture-noise-bound-$ac_staged"; return 1
  fi
  local ac_err
  if ! ac_err="$($GIT -C "$ac_path" commit -m "worktree-trim: auto-commit of uncommitted work in $ac_tname (tier $TIER pass)" 2>&1)"; then
    if [ -n "$($GIT -C "$ac_path" -c core.excludesFile="$ac_excludes" status --porcelain 2>/dev/null)" ]; then
      case "$ac_err" in
        *"unable to auto-detect"*|*"empty ident"*|*"no name was provided"*)
          echo "step=commit reason=no-identity" ;;
        *) echo "step=commit reason=commit-failed" ;;
      esac
      return 1
    fi
    # the state raced clean between census and commit:
    # nothing to commit is the success outcome
  fi
  printf '%s\t%s\n' "$ac_branch" "$($GIT -C "$ac_path" rev-parse HEAD 2>/dev/null)"
}

trim_rank_cut() {
  # --- rank + cut ----------------------------------------------
  # The whole population ranks on the state it stands in:
  # the cap binds every tree alike, and no state holds a
  # tree out of the ranking (the header's no-held-set
  # contract). The trim touches a tree's content only once
  # the cut has selected it: the auto-commit serves the
  # trim set alone, so a tree the cut does not take is
  # never committed by the trim and a lane's standing work
  # is never captured mid-flight. A failed auto-commit on
  # a selected tree is reported by name as a record and
  # nothing more: the tree is still trimmed, its dirty
  # state riding the archive, and the pass does not end
  # partial for it.
  #
  # One failure class is a disposition, not a refusal
  # (owner ruling, 2026-12-05): foreign staged state on a
  # non-principal tree. The staged state is never
  # committed over, but the tree does not stand as a
  # permanent refusal either — it enters the trim set in
  # this same selection, and the archive act preserves
  # its staged diff as a patch record in the archive
  # package. (The principal is never a census row, so it
  # never reaches this phase; the main_dir guard in the
  # staged read is the backstop, not the mechanism.)
  local -a ranked_rows=()
  local -a staged_paths=()
  while IFS=$'\t' read -r act p b h a m d k; do
    if [ "$d" = "1" ] && [ -d "$p" ] && [ "$p" != "$main_dir" ] \
       && tree_has_staged "$p"; then
      staged_paths+=("$p")
    fi
    ranked_rows+=("$act|$p|$b|$h|$a|$m|$d|$k")
  done <"$rows_file"
  rm -f "$rows_file"

  # keep set: newest CAP trees (activity desc, path asc).
  local -a keep=()
  local n=0
  while IFS='|' read -r act p b h a m d k; do
    n=$((n+1))
    [ "$n" -le "$cap" ] && keep+=("$p")
  done < <(printf '%s\n' "${ranked_rows[@]:-}" | grep -v '^$' | sort -t'|' -k1,1rn -k2,2)

  # trim set: every ranked tree not kept, plus every
  # staged-disposition tree, acted on oldest first.
  trimset=()
  while IFS='|' read -r act p b h a m d k; do
    if ! is_in "$p" "${keep[@]:-}" || is_in "$p" "${staged_paths[@]:-}"; then trimset+=("$act|$p|$b|$h|$a|$m|$d|$k"); fi
  done < <(printf '%s\n' "${ranked_rows[@]:-}" | grep -v '^$' | sort -t'|' -k1,1n -k2,2)

  # auto-commit the trim set's dirty trees, in place, so
  # each archived tree's state stands committed on its
  # branch (a detached tree on the deterministic
  # trim/autocommit-<tree> branch auto_commit_tree names).
  # Staged-disposition trees are skipped: their staged
  # diff rides the archive as its patch record.
  local i t
  for i in "${!trimset[@]}"; do
    t="${trimset[$i]}"
    local act p b h a m d k rest
    act="${t%%|*}"; rest="${t#*|}"
    p="${rest%%|*}"; rest="${rest#*|}"
    b="${rest%%|*}"; rest="${rest#*|}"
    h="${rest%%|*}"; rest="${rest#*|}"
    a="${rest%%|*}"; rest="${rest#*|}"
    m="${rest%%|*}"; rest="${rest#*|}"
    d="${rest%%|*}"; k="${rest##*|}"
    [ "$d" = "1" ] && [ -d "$p" ] || continue
    is_in "$p" "${staged_paths[@]:-}" && continue
    local ac_out
    if ac_out="$(auto_commit_tree "$p" "$b")"; then
      b="${ac_out%%$'\t'*}"; h="${ac_out##*$'\t'}"
      a="$($GIT -C "$p" rev-list --count "$base_branch..HEAD" 2>/dev/null || echo -1)"
      m=0; $GIT -C "$p" merge-base --is-ancestor HEAD "$base_branch" 2>/dev/null && m=1
      d=0
      echo "AUTOCOMMIT repo=$slug tree=$(basename "$p") branch=$b head=$h cleanup-defect=originating-seat trim-role=backstop" >>"$RESULT_FILE"
      echo "act=autocommit repo=$slug tree=$(basename "$p") branch=$b head=$h epoch=$NOW" >>"$LEDGER_FILE"
      trimset[$i]="$act|$p|$b|$h|$a|$m|$d|$k"
    else
      local ac_step="${ac_out%% *}" ac_reason="${ac_out##* }"
      if [ "$ac_step" = "step=add" ] \
         && [ "$ac_reason" = "reason=staged-state-present" ] \
         && [ "$p" != "$main_dir" ]; then
        # Staged state arrived between the census and
        # here: the disposition form takes it — the tree
        # is already in the trim set and its staged diff
        # rides the archive.
        staged_paths+=("$p")
      else
        echo "AUTOCOMMIT-FAILED repo=$slug tree=$(basename "$p") branch=$b $ac_step $ac_reason" >>"$RESULT_FILE"
        echo "act=autocommit-failed repo=$slug tree=$(basename "$p") branch=$b $ac_step $ac_reason epoch=$NOW" >>"$LEDGER_FILE"
      fi
    fi
  done
}

trim_targets() {
  # --- trim each target ----------------------------------------
  local t act p b h a m d k rest
  for t in "${trimset[@]:-}"; do
    [ -z "$t" ] && continue
    act="${t%%|*}"; rest="${t#*|}"; p="${rest%%|*}"; rest="${rest#*|}"; b="${rest%%|*}"; rest="${rest#*|}"; h="${rest%%|*}"; rest="${rest#*|}"; a="${rest%%|*}"; rest="${rest#*|}"; m="${rest%%|*}"; rest="${rest#*|}"; d="${rest%%|*}"; k="${rest##*|}"
    local tname; tname="$(basename "$p")"
    if [ ! -d "$p" ]; then
      $GIT -C "$main_dir" worktree prune >/dev/null 2>&1
      echo "PRUNED repo=$slug tree=$tname reason=path-missing cleanup-defect=originating-seat trim-role=backstop" >>"$RESULT_FILE"
      echo "act=prune repo=$slug tree=$tname epoch=$NOW" >>"$LEDGER_FILE"
      continue
    fi
    if [ "$k" = "clone" ]; then
      trim_clone_target "$p" "$b" "$h" "$a" "$m" "$d" "$tname"
      continue
    fi
    archive_worktree_act "$p" "$b" "$h" "$a" "$m" "$d" "$tname" ""
  done
}

# tree_has_staged <path>: the tree's index differs from
# its HEAD — foreign staged state the auto-commit never
# takes. Such state rides an archive as a patch record
# (the preservation form): the staged diff,
# captured into the archive package before the move and
# named in the manifest and the ARCHIVED line.
tree_has_staged() {
  $GIT -C "$1" diff --cached --quiet >/dev/null 2>&1
  [ $? -eq 1 ]
}

# capture_staged_patch <path> <adir>: write the tree's
# staged diff to <adir>/staged.patch. Returns 0 with the
# patch in place, 1 when the tree carries no staged
# state, 2 when the capture failed — the caller treats
# 2 as an archive failure: never remove what cannot be
# preserved whole.
capture_staged_patch() {
  tree_has_staged "$1" || return 1
  if ! $GIT -C "$1" diff --cached --binary >"$2/staged.patch" 2>/dev/null \
     || [ ! -s "$2/staged.patch" ]; then
    return 2
  fi
  return 0
}

# clone_tips_preserved <clone>: every local branch tip
# of the clone already stands in the principal — an
# ancestor of the principal's base branch, or the tip
# of an origin tracking ref there — so the clone's
# content survives its removal. Probed under short
# timeouts; any doubt (an unreadable ref list, a probe
# failure) answers no, and the caller falls to the
# move form.
clone_tips_preserved() {
  local p="$1" tips tip
  tips="$($GIT -C "$p" for-each-ref --format='%(objectname)' refs/heads 2>/dev/null)" || return 1
  [ -n "$tips" ] || return 1
  for tip in $tips; do
    if timeout 30 $GIT -C "$main_dir" merge-base --is-ancestor "$tip" "$base_branch" >/dev/null 2>&1; then
      continue
    fi
    if [ "$($GIT -C "$main_dir" for-each-ref --format='%(objectname)' refs/remotes/origin 2>/dev/null | grep -c "^$tip$")" -gt 0 ]; then
      continue
    fi
    return 1
  done
  return 0
}

# archive_worktree_act <p> <b> <h> <a> <m> <d> <tname> <via>:
# the archive of one worktree — mv the tree into the
# archive folder together with its git admin directory
# (parsed from the tree's .git file), the admin directory
# holding the index, so staged state moves too. Called by
# the tree phase (via="") and by the branch cap phase's
# checkout disposition (via="branch-disposition"), which
# frees an over-cap branch copy by archiving its holding
# tree. Manifest first: if the admin directory cannot be
# identified or the manifest cannot be written, the
# tree is not touched — never remove what cannot be
# restored whole. A staged patch the store cannot
# capture does not refuse the act: the move preserves
# the index in place and the manifest notes the form.
# On success sets last_archive_dir; the ARCHIVED line and
# the ledger act are written here. The branch is NOT
# trimmed while the archive stands (2026-11-21 cure): it
# is the restore's registration and the purge's charge —
# except under via=branch-disposition, where the cap
# phase deletes the copy in the same pass and the
# manifest's restore_3 re-creates it at restore time.
archive_worktree_act() {
  local p="$1" b="$2" h="$3" a="$4" m="$5" d="$6" tname="$7" via="$8"
  last_archive_dir=""
  local gitdir_path=""
  if [ -f "$p/.git" ]; then
    gitdir_path="$(sed -n 's/^gitdir: //p' "$p/.git" | head -1)"
  fi
  if [ -z "$gitdir_path" ] || [ ! -d "$gitdir_path" ]; then
    echo "ARCHIVE-FAIL repo=$slug tree=$tname branch=$b reason=admin-dir-unidentified" >>"$RESULT_FILE"
    partial=3
    return 1
  fi
  local admin_id; admin_id="$(basename "$gitdir_path")"
  local adir="$ARCHIVE_ROOT/$TODAY/${slug}__${tname}"
  local suffix=2
  while [ -e "$adir" ]; do adir="$ARCHIVE_ROOT/$TODAY/${slug}__${tname}-${suffix}"; suffix=$((suffix+1)); done
  local plan=""
  plan="$(grep -l "$b" "$main_dir"/.plans/*.md 2>/dev/null | head -1 | xargs -r basename)"
  local staged_patch=""
  tree_has_staged "$p" && staged_patch="$adir/staged.patch"
  if ! mkdir -p "$adir" || ! {
    echo "repo=$slug"; echo "tree=$tname"; echo "path=$p"; echo "branch=$b"
    echo "head=$h"; echo "base=$base_branch"; echo "ahead=$a"; echo "merged=$m"
    echo "dirty=$d"; echo "origin_tip=${origin_tips[$b]:-}"
    echo "principal=$main_dir"
    echo "plan=$plan"; echo "admin_id=$admin_id"; echo "admin_path=$gitdir_path"
    if [ -n "$staged_patch" ]; then echo "staged_patch=$staged_patch"; fi
    echo "restore_1=mv $adir/tree $p"
    echo "restore_2=mv $adir/worktree-admin $gitdir_path"
    if [ "$b" != "DETACHED" ]; then echo "restore_3=git -C $main_dir branch $b $h"; fi
    echo "restore_cmd=ops/worktree_restore.sh $adir"
    echo "trimmed_epoch=$NOW"; echo "expiry_epoch=$EXPIRY_EPOCH"
  } >"$adir/manifest.txt"; then
    rm -rf "$adir"
    echo "ARCHIVE-FAIL repo=$slug tree=$tname branch=$b reason=manifest-unwritable" >>"$RESULT_FILE"
    partial=3
    return 1
  fi
  if [ -n "$staged_patch" ]; then
    if ! timeout 60 $GIT -C "$p" diff --cached --binary >"$staged_patch" 2>/dev/null \
       || [ ! -s "$staged_patch" ]; then
      # The move preserves the index in place, so a
      # capture the store cannot serve does not refuse
      # the act (owner ruling: a pass never ends on a
      # cleaning act's git path): the staged state
      # rides inside the moved tree, noted in the
      # manifest, and no patch file stands.
      rm -f "$staged_patch"
      staged_patch=""
      sed -i '/^staged_patch=/d' "$adir/manifest.txt" 2>/dev/null
      echo "staged_patch=uncaptured-in-tree" >>"$adir/manifest.txt"
    fi
  fi
  if ! mv "$p" "$adir/tree" || ! mv "$gitdir_path" "$adir/worktree-admin"; then
    # roll back whatever moved, so the tree stands whole
    [ -d "$adir/tree" ] && [ ! -e "$p" ] && mv "$adir/tree" "$p"
    [ -d "$adir/worktree-admin" ] && [ ! -e "$gitdir_path" ] && mv "$adir/worktree-admin" "$gitdir_path"
    if [ -d "$p" ] && [ -d "$gitdir_path" ]; then
      rm -rf "$adir"
      echo "ARCHIVE-FAIL repo=$slug tree=$tname branch=$b reason=move-failed" >>"$RESULT_FILE"
    else
      echo "ARCHIVE-FAIL repo=$slug tree=$tname branch=$b reason=move-failed-rollback-incomplete archive=$adir" >>"$RESULT_FILE"
    fi
    partial=3
    return 1
  fi
  timeout 30 $GIT -C "$main_dir" worktree prune >/dev/null 2>&1
  last_archive_dir="$adir"
  local note="branch-kept-until-purge"
  [ "$via" = "branch-disposition" ] && note="branch-drops-this-pass"
  local line="ARCHIVED repo=$slug tree=$tname branch=$b archive=$adir expires=$EXPIRY_ISO note=$note restore=ops/worktree_restore.sh cleanup-defect=originating-seat trim-role=backstop"
  [ -n "$staged_patch" ] && line="$line staged_patch=$staged_patch"
  [ "$via" = "branch-disposition" ] && line="$line via=branch-disposition"
  echo "$line" >>"$RESULT_FILE"
  echo "act=trim repo=$slug tree=$tname branch=$b archive=$adir expiry_epoch=$EXPIRY_EPOCH epoch=$NOW" >>"$LEDGER_FILE"
  return 0
}

trim_clone_target() {
  # Archive one standalone clone whole (2026-12-05
  # discovery cure): the clone's .git directory travels
  # inside the tree, so the archive is the directory
  # itself plus a verified bundle of all its refs — the
  # bundle is the branch preservation the worktree form
  # gets from its standing registration. A clone whose
  # store still has registered worktrees standing is
  # skipped by name this pass (their registrations live
  # inside the clone's .git; they rank and cut as their
  # own rows, and a later pass takes the clone once
  # they are gone). Manifest first, bundle verified,
  # then the move — never remove what cannot be
  # restored whole. A bundle the store cannot create
  # or verify escalates to filesystem disposition in
  # the same act (form=fs-remove where every tip is
  # preserved elsewhere, else form=fs-move of the
  # whole clone), recorded in the ledger as
  # act=fs-disposition.
  local p="$1" b="$2" h="$3" a="$4" m="$5" d="$6" tname="$7"
  local wp
  while IFS= read -r wp; do
    case "$wp" in
      "worktree "*)
        local wpath="${wp#worktree }"
        if [ "$wpath" != "$p" ] && [ -d "$wpath" ]; then
          echo "ARCHIVE-SKIP repo=$slug tree=$tname branch=$b reason=clone-worktrees-standing" >>"$RESULT_FILE"
          partial=3
          return
        fi
        ;;
    esac
  done < <($GIT -C "$p" worktree list --porcelain 2>/dev/null)
  local adir="$ARCHIVE_ROOT/$TODAY/${slug}__${tname}"
  local suffix=2
  while [ -e "$adir" ]; do adir="$ARCHIVE_ROOT/$TODAY/${slug}__${tname}-${suffix}"; suffix=$((suffix+1)); done
  local staged_patch=""
  tree_has_staged "$p" && staged_patch="$adir/staged.patch"
  if ! mkdir -p "$adir" || ! {
    echo "repo=$slug"; echo "tree=$tname"; echo "path=$p"; echo "branch=$b"
    echo "head=$h"; echo "base=$base_branch"; echo "ahead=$a"; echo "merged=$m"
    echo "dirty=$d"; echo "origin_tip=${origin_tips[$b]:-}"
    echo "kind=clone"; echo "principal=$main_dir"
    if [ -n "$staged_patch" ]; then echo "staged_patch=$staged_patch"; fi
    echo "restore_1=mv $adir/tree $p"
    echo "restore_cmd=ops/worktree_restore.sh $adir"
    echo "trimmed_epoch=$NOW"; echo "expiry_epoch=$EXPIRY_EPOCH"
  } >"$adir/manifest.txt"; then
    rm -rf "$adir"
    echo "ARCHIVE-FAIL repo=$slug tree=$tname branch=$b reason=manifest-unwritable" >>"$RESULT_FILE"
    partial=3
    return
  fi
  if [ -n "$staged_patch" ]; then
    if ! timeout 60 $GIT -C "$p" diff --cached --binary >"$staged_patch" 2>/dev/null \
       || [ ! -s "$staged_patch" ]; then
      # As the worktree form: the move preserves the
      # index in place, so an unservable capture is
      # noted, not a refusal.
      rm -f "$staged_patch"
      staged_patch=""
      sed -i '/^staged_patch=/d' "$adir/manifest.txt" 2>/dev/null
      echo "staged_patch=uncaptured-in-tree" >>"$adir/manifest.txt"
    fi
  fi
  if ! timeout 120 $GIT -C "$p" bundle create "$adir/branches.bundle" --all >/dev/null 2>&1 \
    || ! timeout 120 $GIT -C "$p" bundle verify "$adir/branches.bundle" >/dev/null 2>&1; then
    # Filesystem escalation (owner ruling: rm -rf or
    # mv as last resort, without waiting on the git
    # path): the bundle cannot preserve this clone's
    # refs, so the disposition is direct — the clone is
    # removed where every tip is preserved elsewhere,
    # else moved whole into the package, its .git
    # travelling inside it. The escalation and its form
    # are recorded in the manifest, the ARCHIVED line,
    # and the ledger.
    rm -f "$adir/branches.bundle"
    local fs_form=""
    if clone_tips_preserved "$p"; then fs_form="fs-remove"; else fs_form="fs-move"; fi
    {
      echo "form=$fs_form"
      echo "escalation_reason=bundle-unverified"
      [ "$fs_form" = "fs-remove" ] && echo "restore_note=content preserved in the principal (base/origin); no tree stands in this package"
    } >>"$adir/manifest.txt"
    if [ "$fs_form" = "fs-remove" ]; then
      rm -rf "$p"
    elif ! mv "$p" "$adir/tree"; then
      echo "ARCHIVE-FAIL repo=$slug tree=$tname branch=$b reason=move-failed" >>"$RESULT_FILE"
      partial=3
      return
    fi
    local eline="ARCHIVED repo=$slug tree=$tname branch=$b kind=clone form=$fs_form archive=$adir expires=$EXPIRY_ISO note=branch-kept-until-purge restore=ops/worktree_restore.sh"
    [ -n "$staged_patch" ] && eline="$eline staged_patch=$staged_patch"
    echo "$eline" >>"$RESULT_FILE"
    echo "act=trim repo=$slug tree=$tname branch=$b kind=clone archive=$adir expiry_epoch=$EXPIRY_EPOCH epoch=$NOW" >>"$LEDGER_FILE"
    echo "act=fs-disposition repo=$slug tree=$tname form=$fs_form reason=bundle-unverified epoch=$NOW" >>"$LEDGER_FILE"
    return
  fi
  if ! mv "$p" "$adir/tree"; then
    if [ -d "$adir/tree" ] && [ ! -e "$p" ]; then
      mv "$adir/tree" "$p"
      rm -rf "$adir"
      echo "ARCHIVE-FAIL repo=$slug tree=$tname branch=$b reason=move-failed" >>"$RESULT_FILE"
    else
      echo "ARCHIVE-FAIL repo=$slug tree=$tname branch=$b reason=move-failed-rollback-incomplete archive=$adir" >>"$RESULT_FILE"
    fi
    partial=3
    return
  fi
  local aline="ARCHIVED repo=$slug tree=$tname branch=$b kind=clone archive=$adir expires=$EXPIRY_ISO note=branch-kept-until-purge restore=ops/worktree_restore.sh"
  [ -n "$staged_patch" ] && aline="$aline staged_patch=$staged_patch"
  echo "$aline" >>"$RESULT_FILE"
  echo "act=trim repo=$slug tree=$tname branch=$b kind=clone archive=$adir expiry_epoch=$EXPIRY_EPOCH epoch=$NOW" >>"$LEDGER_FILE"
}

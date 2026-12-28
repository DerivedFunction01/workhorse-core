# trim_discovery.sh — the worktree trim's discovery
# phase: derive the pass population from the workspace
# itself. Sourced by ops/worktree_trim.sh; defines
# discover_groups, which writes the group table the
# parent fans workers over.
#
# Why discovery (owner ruling, 2026-12-05): the pass
# population was repos.conf's slug list, one directory
# per slug, and the census was that directory's worktree
# list — standalone clones (own .git directory, never a
# registered worktree of the configured principal) were
# invisible by construction, and the caps bound one
# ref-store at a time while the population that grew
# was clones of a shared origin. The population is now
# derived, not listed: every checkout under the
# workspace root, grouped by origin, one worker per
# group. repos.conf keeps only caps and declared
# principals, read by the group's slug.
#
# Walk: checkouts at depth <= 3 under $WS_ROOT (their
# .git entries at depth <= 4), pruning .git interiors,
# node_modules, the archive root, the trim state dir,
# and .tmp-* scratch roots. The depth bound is the
# fixture line: test-fixture mini-repos live deeper
# (pytest tmp trees), substantive checkouts — clones
# nested one level (specimen-ci/<name>,
# lane02-scratch/<name>, .rvcs-study/<name>) — live at
# depth <= 2, and depth 3 leaves one level of headroom.
# A checkout whose path carries a space cannot ride
# the group table's field form; it is reported
# DISCOVERY-SKIP by name and never silently dropped.
#
# Grouping: a worktree folds into its principal via
# the common git dir. Store roots (own .git directory)
# group by normalized origin URL (transport syntax
# stripped, trailing .git stripped, lowercased); a
# store root with no origin groups by its own common
# dir. The group's principal is the member store root
# whose workspace-relative path is a repos.conf slug
# when one is a member; otherwise the deterministic
# first store root (shortest path, then name). The
# group slug is that repos.conf slug, or derived from
# the principal's relative path (path separators and
# leading dots folded to dashes) — the slug keys caps,
# principals, archives, and queues exactly as a
# configured slug did.
#
# Group table line: slug<TAB>principal_dir<TAB>members
# (members space-separated: every checkout in the
# group, store roots and worktrees alike).

discover_groups() {
  # $1 = output file. Prints DISCOVERY-SKIP lines to
  # stdout for the parent's report; returns 0.
  local out="$1"
  : >"$out"
  local tmp; tmp="$(mktemp -d)"
  local -a checkouts=()
  local p find_rc
  # The walk runs under a timeout (F-06): a timed-out
  # walk is a logged skip, and the partial population
  # it read still groups. Two forms make that true in
  # the live estate, both learned from the 2026-12-28
  # discovery failures: the output streams line-buffered
  # (stdbuf), because find block-buffers when stdout is
  # a file and a kill then discards everything it read;
  # and the cap is priced for the whole estate's walk
  # (the seam overrides it), because a cap the healthy
  # walk cannot meet converts the skip into an empty
  # population and the pass fails vacuous.
  timeout "${WORKTREE_TRIM_DISCOVERY_FIND_SECS:-600}" stdbuf -oL find "$WS_ROOT" -maxdepth 4 \
    \( -name node_modules -o -name 'pytest-of-*' -o -name '.tmp-*' \) -prune -o \
    \( -path "$ARCHIVE_ROOT" -o -path "$ARCHIVE_ROOT/*" \
       -o -path "$STATE_DIR" -o -path "$STATE_DIR/*" \) -prune -o \
    -name .git -print 2>/dev/null >"$tmp/find.out"
  find_rc=$?
  [ "$find_rc" -eq 124 ] && echo "DISCOVERY-SKIP reason=find-timeout"
  while IFS= read -r p; do
    checkouts+=("${p%/.git}")
  done < <(sort "$tmp/find.out")
  # Resolve each checkout: common dir + store root.
  local -A store_of=()      # checkout -> store root dir
  local -A group_of_store=() # store root -> group key
  local -a stores=()
  local co common store key crc urc
  for co in "${checkouts[@]:-}"; do
    [ -n "$co" ] || continue
    case "$co" in *" "*) echo "DISCOVERY-SKIP path=$co reason=space-in-path"; continue ;; esac
    common="$(timeout 15 $GIT -C "$co" rev-parse --git-common-dir 2>/dev/null)"; crc=$?
    if [ "$crc" -eq 124 ]; then
      echo "DISCOVERY-SKIP path=$co reason=git-timeout"
      continue
    fi
    [ "$crc" -eq 0 ] || continue
    [ -n "$common" ] || continue
    case "$common" in
      /*) : ;;
      *) common="$co/$common" ;;
    esac
    common="$(cd "$common" 2>/dev/null && pwd -P)" || continue
    store="$(dirname "$common")"
    store_of["$co"]="$store"
    if [ -z "${group_of_store[$store]:-}" ]; then
      stores+=("$store")
      local url norm
      url="$(timeout 15 $GIT -C "$store" remote get-url origin 2>/dev/null)"; urc=$?
      [ "$urc" -eq 124 ] && echo "DISCOVERY-SKIP path=$store reason=git-timeout"
      if [ -n "$url" ]; then
        norm="$(printf '%s' "$url" | sed -e 's#^[a-zA-Z][a-zA-Z0-9+.-]*://##' \
          -e 's#^[^@/]*@##' -e 's#:#/#' -e 's#\.git$##' -e 's#/*$##' | tr 'A-Z' 'a-z')"
        key="origin:$norm"
      else
        key="path:$common"
      fi
      group_of_store["$store"]="$key"
    fi
  done
  # Assemble groups: key -> store roots, members.
  local -A group_stores=() group_members=()
  for store in "${stores[@]:-}"; do
    [ -n "$store" ] || continue
    key="${group_of_store[$store]}"
    group_stores["$key"]="${group_stores[$key]:-} $store"
  done
  for co in "${!store_of[@]}"; do
    key="${group_of_store[${store_of[$co]}]}"
    group_members["$key"]="${group_members[$key]:-} $co"
  done
  # Configured slugs, for principal election.
  local -a slugs=()
  if [ -f "$CONFIG_FILE" ]; then
    while IFS= read -r s; do [ -n "$s" ] && slugs+=("$s"); done \
      < <(grep -v '^[[:space:]]*#' "$CONFIG_FILE" | awk 'NF {print $1}')
  fi
  local gkey principal slug rel members srel
  for gkey in "${!group_stores[@]}"; do
    principal=""
    for store in ${group_stores[$gkey]}; do
      rel="${store#$WS_ROOT/}"
      for s in "${slugs[@]:-}"; do
        if [ "$rel" = "$s" ]; then principal="$store"; slug="$s"; break 2; fi
      done
    done
    if [ -z "$principal" ]; then
      principal="$(printf '%s\n' ${group_stores[$gkey]} | awk '{print length($0), $0}' | sort -n -k1,1 -k2,2 | head -1 | cut -d' ' -f2-)"
      rel="${principal#$WS_ROOT/}"
      slug="$(printf '%s' "$rel" | sed -e 's#^\.##' -e 's#[/.]#-#g')"
    fi
    members="$(printf '%s\n' ${group_members[$gkey]} | sort | paste -sd' ' -)"
    printf '%s\t%s\t%s\n' "$slug" "$principal" "$members" >>"$out"
  done
  rm -rf "$tmp"
  sort -o "$out" "$out"
  return 0
}

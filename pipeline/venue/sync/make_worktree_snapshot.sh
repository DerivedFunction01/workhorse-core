#!/usr/bin/env bash
# Build a snapshot commit of a worktree's CURRENT state (staged,
# unstaged, and untracked-but-not-ignored files) for venue transport.
#
# This is the working-tree companion to make_snapshot_bundle.sh, which
# ships only a committed HEAD tree. The snapshot commit's parent is the
# worktree's HEAD and its tree is written from the worktree's REAL
# index after a full `git add -A` — never from a fresh temp index. A
# temp index silently drops tracked-but-gitignored files (they are in
# no status listing the recipe author thinks to stage), which is the
# defect this script exists to close: before printing its manifest it
# asserts that every tracked-but-gitignored path in the source is
# present in the snapshot tree, and that the tree's file count equals
# the index's tracked count. A failed assertion refuses loudly and no
# snapshot is announced.
#
# Env: VENUE_REPO_SRC (required — the source worktree's local path),
# SNAPSHOT_PARENT (default: the worktree's HEAD). Prints a JSON
# manifest: {snapshot_commit, tree, parent, files}.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Argument surface: none (configuration rides the environment, above).
# Parsed by the unified argv contract's bash adapter, as in
# make_snapshot_bundle.sh: any argument is a usage refusal (exit 2).
. "$REPO_ROOT/../platform/argv.sh"
argv_tool make_worktree_snapshot.sh "Build a snapshot commit of a worktree's current state for venue transport."
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0

SRC="${VENUE_REPO_SRC:-}"
if [ -z "$SRC" ]; then
  echo "make_worktree_snapshot: VENUE_REPO_SRC is not set (pass the source worktree's local path)" >&2; exit 2
fi
# Git identity: the deployment's own, read from the untracked identity
# config, exactly as make_snapshot_bundle.sh resolves it — never a
# literal in tracked code. Absent config, or a config with no name:
# refuse by name.
IDENTITY_FILE="${VENUE_IDENTITY_CONFIG:-$REPO_ROOT/config/identity.json}"
if [ ! -f "$IDENTITY_FILE" ]; then
  echo "make_worktree_snapshot: no git identity config at $IDENTITY_FILE (copy config/identity.example.json to config/identity.json and supply this deployment's identity)" >&2; exit 2
fi
{ read -r ID_NAME; read -r ID_EMAIL; } < <(python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); print(d.get("name", "")); print(d.get("email", ""))' "$IDENTITY_FILE")
if [ -z "$ID_NAME" ]; then
  echo "make_worktree_snapshot: git identity config at $IDENTITY_FILE carries no name" >&2; exit 2
fi

TS="$(date -u +%Y%m%dT%H%M%SZ)"
PARENT="${SNAPSHOT_PARENT:-$(git -C "$SRC" rev-parse HEAD)}"

# The tracked-but-gitignored set, read from the real index before
# staging: these are the paths a temp-index recipe drops.
IGNORED_TRACKED="$(git -C "$SRC" ls-files -c -i --exclude-standard)"

# Stage the whole worktree state into its REAL index and write the
# tree from it. No GIT_INDEX_FILE override exists in this script.
git -C "$SRC" add -A
TREE="$(git -C "$SRC" write-tree)"

# Tree-equality assertion: the snapshot tree must carry every
# tracked-but-gitignored path, and its file count must equal the
# index's tracked count. Any miss refuses before a snapshot exists.
TREE_FILES="$(git -C "$SRC" ls-tree -r --name-only "$TREE")"
INDEX_COUNT="$(git -C "$SRC" ls-files -c | wc -l)"
TREE_COUNT="$(printf '%s\n' "$TREE_FILES" | grep -c . || true)"
# Membership is tested against an associative array, never a
# `grep -q` pipe: under pipefail a `grep -q` early exit SIGPIPEs the
# producer and the pipeline reports failure for a path that is
# present — a race, not a reading.
declare -A IN_TREE=()
while IFS= read -r path; do
  [ -n "$path" ] && IN_TREE["$path"]=1
done <<EOF
$TREE_FILES
EOF
MISSING=""
while IFS= read -r path; do
  [ -z "$path" ] && continue
  if [ -z "${IN_TREE[$path]:-}" ]; then
    MISSING="${MISSING} $path"
  fi
done <<EOF
$IGNORED_TRACKED
EOF
if [ -n "$MISSING" ] || [ "$INDEX_COUNT" != "$TREE_COUNT" ]; then
  echo "make_worktree_snapshot: tree-equality assertion failed for $SRC" >&2
  echo "  index tracked files: $INDEX_COUNT; snapshot tree files: $TREE_COUNT" >&2
  [ -n "$MISSING" ] && echo "  tracked-but-gitignored paths missing from the tree:$MISSING" >&2
  exit 3
fi

SNAPSHOT="$(git -C "$SRC" -c user.name="$ID_NAME" -c user.email="$ID_EMAIL" commit-tree "$TREE" -p "$PARENT" -m "venue-runner worktree snapshot $TS (tree $TREE)")"
python3 - "$SNAPSHOT" "$TREE" "$PARENT" "$TREE_COUNT" <<'EOF'
import json, sys
snap, tree, parent, files = sys.argv[1:5]
print(json.dumps({"snapshot_commit": snap, "tree": tree,
                  "parent": parent, "files": int(files)}, indent=2))
EOF

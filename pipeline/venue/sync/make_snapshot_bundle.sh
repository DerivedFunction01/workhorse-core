#!/usr/bin/env bash
# Build an origin-lineage snapshot bundle of the tree being shipped.
#
# The snapshot commit's parent is the CURRENT origin/main and its tree is the
# current HEAD tree of the source repo — never a bundle on the local lineage
# (local main is hundreds of commits diverged from origin; such a bundle
# cannot fast-forward a fresh origin clone).
#
# Env: VENUE_REPO_SRC (required — the source checkout's local path, taken by
# callers from the selected repo's registry entry; there is no default, and
# no repo is named here), BUNDLE_OUT (default
# <venue-runner>/var/snapshot-<ts>.bundle). Prints a JSON manifest and writes
# <bundle>.manifest.json beside the bundle.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Argument surface: none (configuration rides the
# environment, above). The empty declaration is parsed
# by the unified argv contract's bash adapter
# (contract home: pipeline/platform/argv.py; adapter:
# argv.sh in the same home, resolved from this script's
# own location): any argument is a usage refusal
# (exit 2); --help prints the generated usage.
. "$REPO_ROOT/../platform/argv.sh"
argv_tool make_snapshot_bundle.sh "Build an origin-lineage snapshot bundle of the tree being shipped."
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0

SRC="${VENUE_REPO_SRC:-}"
if [ -z "$SRC" ]; then
  echo "make_snapshot_bundle: VENUE_REPO_SRC is not set (pass the registry entry's local_path)" >&2; exit 2
fi
# Git identity: the deployment's own, read from the untracked
# identity config (config/identity.json beside this repo's
# config examples, seeded from the tracked
# config/identity.example.json) — never a literal in tracked
# code. VENUE_IDENTITY_CONFIG names another file (the tests
# supply a fixture identity this way). The email half may be
# intentionally empty (the anonymized snapshot convention);
# the name half may not. Absent config, or a config with no
# name: refuse by name — there is no fallback identity.
IDENTITY_FILE="${VENUE_IDENTITY_CONFIG:-$REPO_ROOT/config/identity.json}"
if [ ! -f "$IDENTITY_FILE" ]; then
  echo "make_snapshot_bundle: no git identity config at $IDENTITY_FILE (copy config/identity.example.json to config/identity.json and supply this deployment's identity)" >&2; exit 2
fi
{ read -r ID_NAME; read -r ID_EMAIL; } < <(python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); print(d.get("name", "")); print(d.get("email", ""))' "$IDENTITY_FILE")
if [ -z "$ID_NAME" ]; then
  echo "make_snapshot_bundle: git identity config at $IDENTITY_FILE carries no name" >&2; exit 2
fi

TS="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="${BUNDLE_OUT:-$REPO_ROOT/var/snapshot-$TS.bundle}"
mkdir -p "$(dirname "$OUT")"

ORIGIN_TIP="$(git -C "$SRC" rev-parse origin/main)"
TREE="$(git -C "$SRC" rev-parse 'HEAD^{tree}')"
SNAPSHOT="$(git -C "$SRC" -c user.name="$ID_NAME" -c user.email="$ID_EMAIL" commit-tree "$TREE" -p "$ORIGIN_TIP" -m "venue-runner snapshot $TS (tree $TREE)")"
# git bundle refuses a bare SHA ("Refusing to create empty bundle"); it
# needs a ref. Create a scratch ref, bundle it, then drop the ref.
REF="refs/colab-snapshot/$TS"
git -C "$SRC" update-ref "$REF" "$SNAPSHOT"
# Bundle through a scratch repo so the bundle carries a HEAD
# naming the snapshot commit: a plain `git clone` of the bundle
# then materializes the snapshot tree instead of checking out
# nothing (the bundle's only ref is not a HEAD symref), while
# the manifest's fetch-the-commit apply route is unchanged.
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"; git -C "$SRC" update-ref -d "$REF"' EXIT
git init -q "$SCRATCH/repo"
git -C "$SCRATCH/repo" fetch -q "$SRC" "$REF"
git -C "$SCRATCH/repo" update-ref "$REF" FETCH_HEAD
git -C "$SCRATCH/repo" symbolic-ref HEAD "$REF"
git -C "$SCRATCH/repo" bundle create "$OUT" HEAD "$REF" >/dev/null
git -C "$SRC" update-ref -d "$REF"
trap - EXIT
rm -rf "$SCRATCH"
BYTES="$(stat -c %s "$OUT")"
SHA="$(sha256sum "$OUT" | cut -d' ' -f1)"
python3 - "$OUT" "$BYTES" "$SHA" "$SNAPSHOT" "$ORIGIN_TIP" "$TREE" <<'EOF'
import json, sys
out, b, sha, snap, parent, tree = sys.argv[1:7]
m = {"bundle": out, "bytes": int(b), "sha256": sha, "snapshot_commit": snap,
     "parent_origin_tip": parent, "tree": tree,
     "apply": f"git fetch {out} {snap} && git merge --ff-only FETCH_HEAD"}
open(out + ".manifest.json", "w").write(json.dumps(m, indent=2))
print(json.dumps(m, indent=2))
EOF

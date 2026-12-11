#!/usr/bin/env bash
# ui/deploy.sh — deploy or check the Colab Lease artifact.
# Contract and deploy story: ui/README.md. `check` is read-only and
# exits 3 on any drift. A full deploy syncs sources to
# $LEASE_UI_RUNTIME_DIR, then publishes via the builder CLI when
# present; without one it prints the builder request and exits 4.
# Deploy never runs tests: the suite runs on Colab and gates the
# commit long before a deploy happens.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUNTIME="${LEASE_UI_RUNTIME_DIR:-}"
if [ -z "$RUNTIME" ]; then
  echo "deploy: LEASE_UI_RUNTIME_DIR is not set — point it at the deployed runtime dir" >&2
  exit 2
fi
BUILDER_CLI="${BUILDER_CLI:-}"

# Argument surface: one optional positional, declared
# and parsed by the unified argv contract's bash
# adapter (contract home: pipeline/platform/argv.py;
# adapter: argv.sh in the same home, resolved from this
# script's own location). A surplus argument or any
# flag is a usage refusal (exit 2); --help prints the
# usage generated from this declaration.
. "$HERE/../../platform/argv.sh"
argv_tool deploy.sh "Deploy or check the Colab Lease artifact."
argv_global_positional mode
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0

CHECK=0
if [ "${ARGV_POSITIONALS[mode]}" = "check" ]; then
  CHECK=1
elif [ -n "${ARGV_POSITIONALS[mode]}" ]; then
  echo "usage: ui/deploy.sh [check]" >&2
  exit 2
fi

step() { echo; echo "==> deploy: $1"; }

space_json() {
  cat <<'JSON'
{
  "entry": "client/index.html",
  "managedCronJobs": [],
  "name": "Colab Lease",
  "platformVersion": 25,
  "runtime": "typescript",
  "slug": "venue-lease-2"
}
JSON
}

CLIENT_FILES="index.html theme.css app.css app.js logs.js controls.js poll.js theme.js orphans.js venue-icon.svg"
# Generated icon PNGs (ui/make-icon-png.sh) ship when they exist; the
# SVG is the tracked source and the only required icon file.
OPTIONAL_CLIENT_FILES="venue-icon-192.png venue-icon-512.png venue-icon-180.png"

if [ "$CHECK" -eq 1 ]; then
  DRIFT=0
  for f in $CLIENT_FILES; do
    if [ ! -f "$RUNTIME/client/$f" ]; then
      echo "check: MISSING client/$f (not deployed)"; DRIFT=1
    elif cmp -s "$HERE/static/$f" "$RUNTIME/client/$f"; then
      echo "check: in sync  client/$f"
    else
      echo "check: DRIFTED client/$f"; DRIFT=1
    fi
  done
  for f in $OPTIONAL_CLIENT_FILES; do
    if [ -f "$HERE/static/$f" ] && [ ! -f "$RUNTIME/client/$f" ]; then
      echo "check: MISSING client/$f (generated locally, not deployed)"; DRIFT=1
    elif [ -f "$HERE/static/$f" ] && ! cmp -s "$HERE/static/$f" "$RUNTIME/client/$f"; then
      echo "check: DRIFTED client/$f"; DRIFT=1
    fi
  done
  for f in "$RUNTIME/client"/*; do
    [ -e "$f" ] || continue
    base="$(basename "$f")"
    case " $CLIENT_FILES $OPTIONAL_CLIENT_FILES " in
      *" $base "*) ;;
      *) echo "check: DRIFTED client/$base (deployed, not a repo source)"; DRIFT=1 ;;
    esac
  done
  if [ ! -f "$RUNTIME/space.json" ]; then
    echo "check: MISSING space.json (not deployed)"; DRIFT=1
  elif space_json | cmp -s - "$RUNTIME/space.json"; then
    echo "check: in sync  space.json"
  else
    echo "check: DRIFTED space.json"; DRIFT=1
  fi
  if [ "$DRIFT" -eq 0 ]; then
    echo "check: deployed sources match the repo"
    exit 0
  fi
  echo "check: drift present — run ui/deploy.sh to re-sync" >&2
  exit 3
fi

step "deploy — sync artifact sources to $RUNTIME"
mkdir -p "$RUNTIME/client"
for f in $CLIENT_FILES; do
  cp "$HERE/static/$f" "$RUNTIME/client/"
done
for f in $OPTIONAL_CLIENT_FILES; do
  if [ -f "$HERE/static/$f" ]; then
    cp "$HERE/static/$f" "$RUNTIME/client/"
  fi
done
space_json > "$RUNTIME/space.json"
echo "deploy: sources synced (client/, space.json)"

step "publish — builder pass over the runtime space"
if command -v "$BUILDER_CLI" >/dev/null 2>&1; then
  "$BUILDER_CLI" artifact publish --space "$RUNTIME" --slug venue-lease-2
  echo "deploy: published via $BUILDER_CLI"
else
  cat >&2 <<'EOF'
deploy: no builder CLI on PATH — source is deployed but
NOT published. Run the builder pass with the artifact tool:
  first publish: artifact.create_web_fullstack, name "Colab Lease",
  goal_id goal_e56641726a1f (the builder assigned slug venue-lease-2);
  later updates: artifact.edit on slug venue-lease-2. Either way the
  deployed source in the runtime dir (LEASE_UI_RUNTIME_DIR) is the input
  (client/ is the design source; the data-plane contract lives in
  ui/README.md).
EOF
  exit 4
fi

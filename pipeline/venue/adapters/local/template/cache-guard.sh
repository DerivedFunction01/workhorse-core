#!/bin/bash
# Instance-side guard for the offline-recovery plant:
# the stack's image archives in this instance's cache/,
# which the purge recovery loads instead of pulling or
# building. setup.sh plants the archives on every run
# that builds — but a formation that predates the plant,
# or an image rebuilt after it, leaves the recovery
# reading an empty glob (LOAD-ABSENT) and falling back
# to the network build (larger local host, 2026-12-13), whose rebuild
# ran hours before setup carried the save leg, so the
# owner's live purge restore found cache/*.tar empty
# and only the surviving images saved the restore.
# This guard is the standing cure: on its cron cadence
# it compares the cache's manifest against the engine's
# standing image IDs and re-saves, in setup's own form,
# whatever is missing or stale, refreshing the reset
# kit's copies when the kit stands. The plant is kept,
# not just formed.
# Cron: */15 * * * *  <instance>/cache-guard.sh
set -u
# Argument surface: none. This is the vendored
# refuse-any-argument guard of the unified argv
# contract (contract home: pipeline/platform/argv.py;
# bash adapter: argv.sh in the same home) — vendored,
# not sourced, because setup.sh copies this file OUT
# of the checkout into the instance directory, where
# no adapter stands beside it. Any argument is a usage
# refusal (exit 2); --help prints usage. Sync
# obligation: if the contract's no-argument guard form
# changes in argv.sh, this block changes with it.
if [ $# -gt 0 ]; then
  case "$1" in
    --help|-h)
      echo "usage: cache-guard.sh"
      exit 0
      ;;
    *)
      echo "cache-guard: unexpected argument: $1" >&2
      echo "usage: cache-guard.sh" >&2
      exit 2
      ;;
  esac
fi
DIR="$(cd "$(dirname "$0")" && pwd)"
LOG="$DIR/cache-guard.log"
log() { echo "$(date -Is) $*" >> "$LOG"; }

# The engine's face: with no engine answering there is
# nothing to price the plant against — the guard skips
# and names it; the recovery's LOAD-ABSENT line remains
# the fallback's named face, never a silent one.
if ! (cd "$DIR" && docker compose version >/dev/null 2>&1); then
  log "SKIP reason=no-compose"
  exit 0
fi
images=$(cd "$DIR" && docker compose config --images 2>/dev/null || true)
if [ -z "$images" ]; then
  log "SKIP reason=engine-unreachable"
  exit 0
fi

mkdir -p "$DIR/cache"
changed=0
manifest_tmp="$DIR/cache/manifest.guard-tmp"
: > "$manifest_tmp"
while IFS= read -r img; do
  [ -n "$img" ] || continue
  fname=$(printf '%s' "$img" | tr '/:' '__')
  iid=$(docker image inspect --format '{{.Id}}' "$img" 2>/dev/null || echo unknown)
  recorded=$(grep -oP "^image=\Q$img\E archive=\K[^ ]*" "$DIR/cache/manifest" 2>/dev/null || true)
  recorded_id=$(grep -oP "^image=\Q$img\E .* id=\K[^ ]*" "$DIR/cache/manifest" 2>/dev/null || true)
  if [ ! -f "$DIR/cache/$fname.tar" ] || [ "$recorded" != "$fname.tar" ] || [ "$recorded_id" != "$iid" ]; then
    if (cd "$DIR" && docker save "$img" -o "cache/$fname.tar.tmp" && mv "cache/$fname.tar.tmp" "cache/$fname.tar"); then
      log "PLANTED image=$img archive=$fname.tar id=$iid size_b=$(stat -c %s "$DIR/cache/$fname.tar" 2>/dev/null || echo 0)"
      changed=1
    else
      log "WARN SAVE-FAILED image=$img (the plant stays incomplete; the recovery's LOAD-ABSENT names it)"
      rm -f "$manifest_tmp"
      exit 0
    fi
  fi
  printf 'image=%s archive=%s id=%s saved_at=%s\n' "$img" "$fname.tar" "$iid" "$(date -u +%FT%TZ)" >> "$manifest_tmp"
done <<EOF2
$images
EOF2
mv "$manifest_tmp" "$DIR/cache/manifest"

if [ "$changed" = "1" ]; then
  # The reset kit carries copies, so a kit reset is
  # equally offline; refresh them when the kit stands.
  venue_name=""
  if [ -f "$DIR/.env" ]; then
    venue_name=$(grep -oP '^TS_HOSTNAME=\K.+' "$DIR/.env" || true)
  fi
  kit="$HOME/reset-kit-$venue_name"
  if [ -n "$venue_name" ] && [ -d "$kit" ]; then
    mkdir -p "$kit/cache"
    for f in "$DIR/cache"/*.tar "$DIR/cache/manifest"; do
      [ -f "$f" ] && cp "$f" "$kit/cache/$(basename "$f")"
    done
    log "KIT-REFRESHED kit=$kit"
  fi
else
  log "OK plant=current"
fi
exit 0

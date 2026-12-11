#!/usr/bin/env bash
# Restore the host-local HostBroker on a local venue: rebuild
# its home from the keeper's staging bundle and relaunch.
# Generalized from the runner seat's one-shot restore of
# 2026-12-07 (which named the dead resident's pid literally):
# the residents to stop are whoever the home's pid file names
# and any run_broker.py process still standing — the orphan
# case is exactly a resident whose home (and pid file) is
# already gone. Run venue-side by pipeline/venue/bin/
# broker-keeper; the staging it consumes ($HOME/broker-
# restore) is the keeper's mirror of the bundle of record.
set -u
SRC="$HOME/broker-restore"
DST="$HOME/venue-broker"

# The bundle's manifest (broker-bundle.json in the staging,
# mirrored by the keeper) names the file set, the package
# tarball, and the restored package's module paths — the
# bundle's own deployment data, never literals here.
MANIFEST="$SRC/broker-bundle.json"
[ -f "$MANIFEST" ] || { echo "broker-restore: staging incomplete: $MANIFEST missing"; exit 1; }
manifest_get() {
  python3 -c "
import json, sys
data = json.load(open('$MANIFEST'))
value = data.get('$1')
print(' '.join(value) if isinstance(value, list) else (value or ''))
"
}
for f in $(manifest_get files); do
  [ -f "$SRC/$f" ] || { echo "broker-restore: staging incomplete: $SRC/$f missing"; exit 1; }
done
PKG_TARBALL="$(manifest_get package_tarball)"

pids=""
[ -f "$DST/broker.pid" ] && pids="$(cat "$DST/broker.pid" 2>/dev/null || true)"
for p in $(pgrep -f "run_broker.py" 2>/dev/null || true); do
  case " $pids " in *" $p "*) : ;; *) pids="$pids $p" ;; esac
done
for p in $pids; do
  case "$p" in *[!0-9]*|"") continue ;; esac
  kill "$p" 2>/dev/null || true
done
for i in $(seq 1 20); do
  pgrep -f "run_broker.py" >/dev/null 2>&1 || break
  sleep 1
done
for p in $(pgrep -f "run_broker.py" 2>/dev/null || true); do
  kill -9 "$p" 2>/dev/null || true
done
pgrep -f "run_broker.py" >/dev/null 2>&1 && { echo "broker-restore: a broker resident survives the stop"; exit 1; }
echo "broker-restore: prior resident stopped"

rm -rf "$DST"
mkdir -p "$DST/pkg"
chmod 700 "$DST"
tar xzf "$SRC/$PKG_TARBALL" -C "$DST/pkg" || exit 1
tar xzf "$SRC/pylibs.tar.gz" -C "$DST" || exit 1
cp "$SRC/run_broker.py" "$DST/run_broker.py"

cd "$DST" || exit 1
python3 -c "
import importlib, json, sys
sys.path.insert(0, 'pylibs')
sys.path.insert(0, 'pkg')
data = json.load(open('$MANIFEST'))
server = getattr(importlib.import_module(data['server_module']), data['server_class'])
client = getattr(importlib.import_module(data['http_client_module']), data['http_client_class'])
print('broker-restore: imports ok')
" || exit 1

setsid nohup python3 run_broker.py > broker.log 2>&1 &
echo "broker-restore: launched"
for i in $(seq 1 60); do
  [ -S "$DST/broker.sock" ] && break
  sleep 2
done
[ -S "$DST/broker.sock" ] || { echo "broker-restore: no socket after launch"; cat "$DST/broker.log" 2>/dev/null; exit 1; }
echo "broker-restore: socket stands, pid $(cat "$DST/broker.pid" 2>/dev/null || echo unknown)"

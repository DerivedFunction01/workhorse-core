#!/usr/bin/env bash
# The process actuator's supervisor: one per supervised
# unit, started under setsid by actuators/process.sh, so
# the supervisor leads the process group the actuator
# signals. It replaces the systemd Restart= form: it
# runs the unit's descriptor command (registry.d, read
# through unitreg.py), appends output to the
# descriptor's log, and relaunches it after the
# descriptor's backoff — always, for a service, or on a
# poller's cadence (each pass runs once, then sleeps the
# descriptor's poll_interval_s). After `burst` exits
# inside `interval_s` it writes the burst-exhaustion
# marker var/proc/<id>.failed (the StartLimitBurst
# analogue the ladder's failed-unit rung reads) and
# exits. The pidfile var/proc/<id>.pid carries the
# supervisor's own pid and is removed on exit.
set -u

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT="${1:-}"
if [ -z "$UNIT" ]; then
    echo "supervise: usage: supervise.sh <unit-id>" >&2
    exit 2
fi
ROOT="$(cd "$OPS_DIR/../../.." && pwd)"
VAR_DIR="$ROOT/pipeline/platform/var"
PROC_DIR="${WORKHORSE_PROC_DIR:-$VAR_DIR/proc}"
mkdir -p "$PROC_DIR"
PIDFILE="$PROC_DIR/$UNIT.pid"
MARKER="$PROC_DIR/$UNIT.failed"

if [ -x /usr/bin/python3 ]; then
    SPEC_PYTHON=/usr/bin/python3
else
    SPEC_PYTHON="$(command -v python3 || true)"
fi
UNITREG="$OPS_DIR/unitreg.py"

# One resolved-descriptor read, rendered to shell
# assignments by a single interpreter pass — the
# supervisor starts on the ladder's restore window, so
# its startup cost is one unitreg dump plus this parse.
DUMP="$("$SPEC_PYTHON" "$UNITREG" dump "$UNIT" 2>/dev/null)"
if [ -z "$DUMP" ]; then
    echo "supervise: no descriptor for $UNIT" >&2
    exit 1
fi
VARS_FILE="$PROC_DIR/.supervise-$UNIT.vars"
SUPERVISE_DUMP="$DUMP" "$SPEC_PYTHON" - > "$VARS_FILE" <<'PY'
import json, os, shlex
desc = json.loads(os.environ["SUPERVISE_DUMP"])
restart = desc.get("restart") or {}
fields = {
    "KIND": desc.get("kind", ""),
    "LOG": desc.get("log", ""),
    "CWD": desc.get("cwd", ""),
    "POLICY": restart.get("policy", ""),
    "BACKOFF": restart.get("backoff_s", ""),
    "BURST": restart.get("burst", ""),
    "INTERVAL": restart.get("interval_s", ""),
    "POLL_INTERVAL": desc.get("poll_interval_s", ""),
}
for key, value in fields.items():
    print(f"{key}={shlex.quote(str(value))}")
tokens = " ".join(shlex.quote(str(token))
                  for token in desc.get("command", []))
print(f"COMMAND_TOKENS=({tokens})")
PY
. "$VARS_FILE"
rm -f "$VARS_FILE"
[ -n "$LOG" ] || LOG="$VAR_DIR/$UNIT.log"
mkdir -p "$(dirname "$LOG")"
case "$BACKOFF" in *[!0-9]*|"") BACKOFF=2 ;; esac
case "$BURST" in *[!0-9]*|"") BURST=5 ;; esac
case "$INTERVAL" in *[!0-9]*|"") INTERVAL=300 ;; esac
case "$POLL_INTERVAL" in *[!0-9]*|"") POLL_INTERVAL=120 ;; esac
if [ "${#COMMAND_TOKENS[@]}" -eq 0 ]; then
    echo "supervise: descriptor $UNIT has no command" >&2
    exit 1
fi
[ -n "$CWD" ] || CWD="$ROOT"

echo $$ > "$PIDFILE"
cleanup() {
    if [ -f "$PIDFILE" ] && \
            [ "$(cat "$PIDFILE" 2>/dev/null)" = "$$" ]; then
        rm -f "$PIDFILE"
    fi
}
trap cleanup EXIT
trap 'exit 0' TERM INT

exits=0
window_start="$(date +%s)"
while true; do
    run_start="$(date +%s)"
    ( cd "$CWD" && exec "${COMMAND_TOKENS[@]}" ) >>"$LOG" 2>&1
    rc=$?
    now="$(date +%s)"
    if [ $((now - window_start)) -gt "$INTERVAL" ]; then
        exits=0
        window_start="$now"
    fi
    exits=$((exits + 1))
    if [ "$exits" -ge "$BURST" ] && \
            [ $((now - window_start)) -le "$INTERVAL" ]; then
        echo "supervise: $UNIT exhausted its burst " \
            "($BURST exits inside ${INTERVAL}s)" >>"$LOG"
        touch "$MARKER"
        exit 1
    fi
    if [ "$KIND" = "poller" ]; then
        sleep "$POLL_INTERVAL"
        continue
    fi
    if [ "$POLICY" = "on-failure" ] && [ "$rc" -eq 0 ]; then
        exit 0
    fi
    [ "$BACKOFF" -gt 0 ] && sleep "$BACKOFF"
    [ $(( $(date +%s) - run_start )) -ge 0 ] || true
done

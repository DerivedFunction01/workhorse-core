# The process actuator: supervision with no systemd.
# Presence is the descriptor (registry.d is the set of
# record); motion is supervise.sh under setsid, one
# process group per unit; state is pidfiles and
# burst-exhaustion markers under var/proc/. Sourced by
# the ladder (and the VM boot check), never executed.

ACT_OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACT_ROOT="$(cd "$ACT_OPS_DIR/../../.." && pwd)"
ACT_VAR_DIR="$ACT_ROOT/pipeline/platform/var"
ACT_PROC_DIR="${WORKHORSE_PROC_DIR:-$ACT_VAR_DIR/proc}"
ACT_UNITREG="$ACT_OPS_DIR/unitreg.py"
if [ -x /usr/bin/python3 ]; then
    ACT_PYTHON=/usr/bin/python3
else
    ACT_PYTHON="$(command -v python3 || true)"
fi

_act_pidfile() { echo "$ACT_PROC_DIR/$1.pid"; }
_act_marker() { echo "$ACT_PROC_DIR/$1.failed"; }

_act_pid() {
    local pidfile
    pidfile="$(_act_pidfile "$1")"
    [ -f "$pidfile" ] || return 1
    local pid
    pid="$(cat "$pidfile" 2>/dev/null || echo "")"
    case "$pid" in *[!0-9]*|"") return 1 ;; esac
    echo "$pid"
}

act_set_names() {
    "$ACT_PYTHON" "$ACT_UNITREG" list --kind service 2>/dev/null
    "$ACT_PYTHON" "$ACT_UNITREG" list --kind poller 2>/dev/null
}

act_set_check() {
    case "$1" in
        *.service|*.timer) return 1 ;;
        *) [ -f "$ACT_OPS_DIR/registry.d/$1.json" ] ;;
    esac
}

act_set_install() {
    return 0
}

act_check() {
    if [ -f "$ACT_OPS_DIR/registry.d/$1.json" ]; then
        echo "$1: current"
    else
        echo "$1: missing"
    fi
}

act_install() {
    [ -f "$ACT_OPS_DIR/registry.d/$1.json" ]
}

act_loaded() {
    [ -f "$(_act_pidfile "$1")" ]
}

act_loadable() {
    [ -f "$ACT_OPS_DIR/registry.d/$1.json" ]
}

act_active() {
    local pid
    pid="$(_act_pid "$1")" || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    # The pid must lead its own process group (setsid)
    # and be this unit's supervisor — a recycled pid
    # belonging to another program reads not-active.
    local pgid cmdline
    pgid="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ')"
    [ "$pgid" = "$pid" ] || return 1
    cmdline="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null)"
    case "$cmdline" in
        *supervise.sh*"$1"*) return 0 ;;
        *) return 1 ;;
    esac
}

act_failed() {
    [ -f "$(_act_marker "$1")" ]
}

act_reset_failed() {
    rm -f "$(_act_marker "$1")"
}

act_start() {
    if act_active "$1"; then
        return 0
    fi
    mkdir -p "$ACT_PROC_DIR"
    rm -f "$(_act_pidfile "$1")"
    setsid bash "$ACT_OPS_DIR/supervise.sh" "$1" \
        >/dev/null 2>&1 </dev/null &
    local tries=0
    while [ "$tries" -lt 50 ]; do
        if act_loaded "$1"; then
            return 0
        fi
        tries=$((tries + 1))
        sleep 0.1
    done
    return 1
}

act_stop() {
    local pid
    pid="$(_act_pid "$1")" || { rm -f "$(_act_pidfile "$1")"; return 0; }
    if kill -0 "$pid" 2>/dev/null; then
        kill -TERM -- "-$pid" 2>/dev/null \
            || kill -TERM "$pid" 2>/dev/null
        local tries=0
        while kill -0 "$pid" 2>/dev/null && [ "$tries" -lt 50 ]; do
            tries=$((tries + 1))
            sleep 0.1
        done
        if kill -0 "$pid" 2>/dev/null; then
            kill -KILL -- "-$pid" 2>/dev/null \
                || kill -KILL "$pid" 2>/dev/null
        fi
    fi
    rm -f "$(_act_pidfile "$1")"
    return 0
}

act_restart() {
    act_stop "$1"
    act_start "$1"
}

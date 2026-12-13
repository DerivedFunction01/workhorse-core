# The systemd actuator: the ladder's host calls in
# their standing form — systemctl and install-units.sh,
# moved verbatim from watchdog.sh. Sourced by the
# ladder, never executed. The ladder's seams stand:
# SYSTEMCTL, UNIT_DIR, SPEC and SPEC_PYTHON are read at
# call time from the ladder's environment.

act_set_names() {
    "$SPEC_PYTHON" - "$SPEC" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    entries = json.load(fh)
for entry in entries:
    print(entry["out"])
PY
}

act_set_check() {
    [ -f "$UNIT_DIR/$1" ]
}

act_set_install() {
    "$OPS_DIR/install-units.sh" >/dev/null 2>&1
}

act_check() {
    "$OPS_DIR/install-units.sh" --check "$1"
}

act_install() {
    "$OPS_DIR/install-units.sh" "$1" >/dev/null 2>&1
}

act_loaded() {
    [ "$("$SYSTEMCTL" show -p LoadState --value "$1" \
        2>/dev/null)" = "loaded" ]
}

act_loadable() {
    "$SYSTEMCTL" cat "$1" >/dev/null 2>&1
}

act_active() {
    "$SYSTEMCTL" is-active --quiet "$1" 2>/dev/null
}

act_failed() {
    "$SYSTEMCTL" is-failed --quiet "$1" 2>/dev/null
}

act_reset_failed() {
    "$SYSTEMCTL" reset-failed "$1" 2>/dev/null
}

act_start() {
    "$SYSTEMCTL" start "$1" 2>/dev/null
}

act_restart() {
    "$SYSTEMCTL" restart "$1" 2>/dev/null
}

act_stop() {
    "$SYSTEMCTL" stop "$1" 2>/dev/null
}

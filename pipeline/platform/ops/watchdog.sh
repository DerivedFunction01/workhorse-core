#!/usr/bin/env bash
# The per-unit watchdog ladder: one ladder per systemd
# unit (core, workbench, venue), selected by
# CORE_UNIT, each with its own episode marker and
# its own health verdict (healthcheck.py --unit). The
# ladder's verdict is supervision itself — an answering
# port never counts as recovered unless the responder is
# the supervised unit's own process.
#
# Doctrine change (the survival build, 2026-11-15): the
# S11 ladder refused to render units — a missing unit
# file was a fail-loud freeze act, because the render
# carried the ATTENTION_DATA binding. That refusal is
# retired. The render's values are not freeze-time
# literals: install-units.sh derives every one of them
# from its own location and the environment (ROOT,
# PYTHON, HOME, and ATTENTION_DATA as the platform's own
# state path under ROOT), exactly as the originals'
# installers did, so a render made at any time from this
# tree is the render the freeze would have made. The
# refusal's cost was measured: a VM replacement wipes
# /etc, every unit vanished, and nothing re-rendered
# them — detection reported LOST and stopped there.
#
# Rungs, in order:
#   set survival (before the per-unit rungs, on every
#     invocation): the nine unit files of units-spec.json
#     stand in the unit dir, or they do not. Presence is
#     the sentinel — file existence only, one spec read
#     plus one stat per unit, silent when whole. On any
#     absence: the full install pass (install-units.sh,
#     no unit argument — every missing/stale entry
#     installed, current ones untouched), then every
#     watchdog timer not active is started (a mid-life
#     install enables timers but does not start them).
#     This rung starts no service: a service whose file
#     was missing is classified and acted on by its own
#     unit's ladder, driven by its now-armed timer
#     within one tick. A failed install pass is UNKNOWN
#     state — fail loud, supervise nothing against it.
#     Why this rung exists: the 2026-11-16 reboot
#     (05:05Z) wiped /etc; the only boot-reachable
#     driver, the scheduler keeper hook, invokes this
#     ladder bare (its own unit, core), so the
#     per-unit rung below healed core and nothing
#     else — workbench, venue, and all six watchdog
#     units (the per-unit drivers are /etc units
#     themselves) stayed missing until a hand restore
#     at 05:16Z. Any invocation now heals the set it
#     belongs to, the keeper's bare call above all.
#   unit survival (before any health classification,
#     the originals' presence-before-health):
#       missing -> quiet install via install-units.sh
#                  (render + staged install + enable),
#                  then classification continues
#       stale   -> re-render/reinstall the same way
#       unknown -> fail loud (1): a unit whose state
#                  cannot be classified, or whose
#                  reinstall failed, is never restarted
#                  against and never read as supervised
#   healthy + supervised        -> silent 0 (the
#                                  core ladder also
#                                  heals the short
#                                  command names,
#                                  install-links.sh)
#   a surface answers but the   -> FOREIGN: fail loud
#     unit is not active          (1); never race a
#                                  foreign process for
#                                  the ports
#   unit in the failed state    -> FAILED-UNIT
#     (start-limit exhaustion     recovery: reset-failed,
#      is the measured case)       then start, confirmed
#                                  on the restore window;
#                                  NOT gated by the
#                                  episode marker — a
#                                  bare restart cannot
#                                  clear start-limit
#                                  state, and gating this
#                                  rung behind the marker
#                                  would leave a settled
#                                  tree unstarted for the
#                                  whole episode; the
#                                  driver cadence (one act
#                                  per tick) is the gate
#   unit not active (and not    -> NOT-ACTIVE recovery:
#     failed)                       start when the unit
#                                  was never loaded at
#                                  this pass's entry,
#                                  restart when it stood
#                                  loaded (the originals'
#                                  load-state verb keying,
#                                  survival-contract v1
#                                  rung 6), confirmed on
#                                  the restore window,
#                                  one attempt per repair
#                                  episode. NOT gated by
#                                  the down streak: the
#                                  streak protects a
#                                  running serve whose
#                                  probe is merely silent;
#                                  a unit with no process
#                                  is systemd's own hard
#                                  signal, the same class
#                                  as the failed state.
#                                  The shape that turns
#                                  on it is the survival
#                                  rungs' own product: a
#                                  freshly installed unit
#                                  is enabled, not started
#                                  (install is presence),
#                                  and under the streak
#                                  alone it counted probe
#                                  failures until a hand
#                                  start (2026-11-18).
#   down + unit loaded          -> ONE restart per
#                                  episode (per-unit
#                                  marker, 900s,
#                                  boot-scoped),
#                                  confirmed against the
#                                  unit's own surfaces
#                                  on the 60s restore
#                                  window; a pass inside
#                                  a fresh episode
#                                  escalates (1) instead
#                                  of re-running the
#                                  repair. The down path
#                                  is reached only after
#                                  DOWN_STREAK_REQUIRED
#                                  consecutive failed
#                                  probes (the down-streak
#                                  rung at the act site):
#                                  one slow probe never
#                                  restarts a live unit.
#
# Values derive from this script's own location. The
# driver is systemd itself: each unit's watchdog timer
# (rendered by the same unit machinery, units-spec.json)
# starts this ladder for its own unit every 60s. The
# driver form before this cure — scheduler registry
# entries — ran inside core.service, so that unit's
# failure silenced every unit's ladder at once
# (2026-11-16: no ladder ran 01:32–01:36Z while the unit
# sat in start-limit exhaustion, and recovery waited on
# a hand-issued reset-failed). A per-unit lock makes the
# ladder single-flight: overlapping invocations (a timer
# tick against a manual run) stand down silently.
set -u

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Argument surface: none (the unit rides CORE_UNIT).
# The empty declaration is parsed by the unified argv
# contract's bash adapter (contract home:
# pipeline/platform/argv.py; adapter: argv.sh in the
# same home, resolved from this script's own location):
# any argument is a usage refusal (exit 2); --help
# prints the generated usage.
. "$OPS_DIR/../argv.sh"
argv_tool watchdog.sh "The per-unit watchdog ladder: one ladder per systemd unit, selected by CORE_UNIT."
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0

ROOT="$(cd "$OPS_DIR/../../.." && pwd)"
UNIT="${CORE_UNIT:-core}"
STATE_DIR="$ROOT/pipeline/platform/var"
MARKER="$STATE_DIR/watchdog-episode-$UNIT"
STREAK="$STATE_DIR/watchdog-downstreak-$UNIT"
EPISODE_S="${WORKHORSE_WATCHDOG_EPISODE_S:-900}"
# The repair episode is scoped to the boot that spent
# it: the marker carries the boot id beside the epoch
# ("<epoch> <boot-id>"; the id is read through the
# WORKHORSE_WATCHDOG_BOOT_ID_FILE seam, defaulting to
# the kernel's boot id). A marker from another boot
# never gates — a host replacement is a new world,
# and an attempt spent under the old boot says
# nothing about this one (2026-12-02: replacements
# at 22:22Z and 22:32Z fell inside one 900s episode;
# the first boot's attempt gated the second boot's
# restore of workbench and venue until the episode
# expired near 22:40Z, while core — restored
# under the keeper's separate scheduler ladder — was
# up at 22:35Z). A marker with no boot field predates
# this form and carries no provenance, so it never
# gates either; the first write under this form
# re-arms the gate for the current boot. An
# unreadable boot id reads as the fixed token
# "unknown", so runs that all fail to read it still
# share one boot scope and the time gate stands.
BOOT_ID_FILE="${WORKHORSE_WATCHDOG_BOOT_ID_FILE:-/proc/sys/kernel/random/boot_id}"
BOOT_ID="$(tr -d '[:space:]' < "$BOOT_ID_FILE" 2>/dev/null || echo "")"
[ -n "$BOOT_ID" ] || BOOT_ID="unknown"
LAST_ATTEMPT=0

episode_spent() {
    # 0 when this boot's episode already had its
    # repair attempt inside EPISODE_S (the caller
    # passes the current epoch); sets LAST_ATTEMPT
    # for the escalation messages.
    [ -f "$MARKER" ] || return 1
    local raw epoch boot
    raw="$(cat "$MARKER" 2>/dev/null || echo "")"
    epoch="${raw%% *}"
    case "$epoch" in *[!0-9]*|"") return 1 ;; esac
    boot=""
    case "$raw" in *" "*) boot="${raw#* }" ;; esac
    [ "$boot" = "$BOOT_ID" ] || return 1
    LAST_ATTEMPT="$epoch"
    [ $(( $1 - epoch )) -lt "$EPISODE_S" ]
}

episode_mark() {
    printf '%s %s\n' "$1" "$BOOT_ID" > "$MARKER"
}
RESTORE_WINDOW_S="${WORKHORSE_WATCHDOG_RESTORE_WINDOW_S:-60}"
DOWN_STREAK_REQUIRED="${WORKHORSE_WATCHDOG_DOWN_STREAK:-3}"
PYTHON="${WORKHORSE_PYTHON:-python3}"
# The ladder's probe budget, exported for its own
# healthcheck invocations only (a hand-run probe keeps
# the probe's 5s default). 5s is an interactive budget:
# a supervised serve mid-assembly on a contended box
# can take longer than that to answer a health route
# that itself never computes — the answer queues for a
# thread slice behind the assembly's fan-out — and one
# such answer over budget read as death (2026-11-16:
# the workbench ladder restarted its unit 28 times in
# a day, 26 of them "restored" by the restart itself,
# including a clean stop of a mid-assembly serve at
# 23:50Z). 20s stands over ten times the worst healthy
# answer measured under assembly load (1.91s of 90
# probes at load 7–11) and still lands well inside the
# 60s driver tick. An explicit value in the environment
# wins, as with every seam in this file.
export WORKHORSE_HEALTH_TIMEOUT_S="${WORKHORSE_HEALTH_TIMEOUT_S:-20}"
# The installer's drill seams, adopted by the ladder so
# one override governs the whole machinery (a rehearsal
# that stubs the installer but not the ladder would
# rehearse against the live systemctl): inert unset.
UNIT_DIR="${WORKHORSE_UNIT_DIR:-/etc/systemd/system}"
SYSTEMCTL="${WORKHORSE_SYSTEMCTL:-systemctl}"
SPEC="$OPS_DIR/units-spec.json"
# The set read below parses the spec with the same
# interpreter resolution install-units.sh uses — NOT
# the WORKHORSE_PYTHON seam, which exists to simulate
# the health probe only.
if [ -x /usr/bin/python3 ]; then
    SPEC_PYTHON=/usr/bin/python3
else
    SPEC_PYTHON="$(command -v python3 || true)"
fi

# Actuator resolution (keeper bootstrap GB-3): the
# ladder's host calls go through the verbs in
# actuators/<name>.sh. The choice is configuration, not
# branching — WORKHORSE_ACTUATOR wins, then the live
# platform config's actuator key, then systemd, so an
# unconfigured host keeps today's path exactly. Ladder
# values likewise come from the unit's registry
# descriptor (registry.d) when the env seams are unset;
# the env seams still win.
ACTUATOR="${WORKHORSE_ACTUATOR:-}"
if [ -z "$ACTUATOR" ] && \
        [ -f "$STATE_DIR/config/platform.json" ]; then
    ACTUATOR="$("$SPEC_PYTHON" - \
        "$STATE_DIR/config/platform.json" <<'PY' 2>/dev/null
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    print(json.load(fh).get("actuator") or "")
PY
)" || ACTUATOR=""
fi
[ -n "$ACTUATOR" ] || ACTUATOR="systemd"
if [ ! -f "$OPS_DIR/actuators/$ACTUATOR.sh" ]; then
    echo "watchdog: unknown actuator '$ACTUATOR' — state UNKNOWN; failing loud" >&2
    exit 1
fi
. "$OPS_DIR/actuators/$ACTUATOR.sh"

_desc_ladder() {
    "$SPEC_PYTHON" "$OPS_DIR/unitreg.py" get "$UNIT" \
        "ladder.$1" 2>/dev/null || true
}
if [ -z "${WORKHORSE_WATCHDOG_EPISODE_S:-}" ]; then
    _v="$(_desc_ladder episode_s)"
    [ -n "$_v" ] && EPISODE_S="$_v"
fi
if [ -z "${WORKHORSE_WATCHDOG_RESTORE_WINDOW_S:-}" ]; then
    _v="$(_desc_ladder restore_window_s)"
    [ -n "$_v" ] && RESTORE_WINDOW_S="$_v"
fi
if [ -z "${WORKHORSE_WATCHDOG_DOWN_STREAK:-}" ]; then
    _v="$(_desc_ladder down_streak)"
    [ -n "$_v" ] && DOWN_STREAK_REQUIRED="$_v"
fi

mkdir -p "$STATE_DIR"

# Single-flight: one ladder run per unit at a time. A
# tick that finds its unit's ladder already running
# stands down silently (exit 0) — the running instance
# owns this tick's verdict, and a healthy tick is
# silent by design.
if command -v flock >/dev/null 2>&1; then
    exec 9>"$STATE_DIR/watchdog-$UNIT.lock"
    flock -n 9 || exit 0
fi

healthy() {
    "$PYTHON" "$OPS_DIR/healthcheck.py" --unit "$UNIT" \
        >/dev/null 2>&1
}

unit_active() {
    act_active "$UNIT"
}

unit_loaded() {
    act_loaded "$UNIT"
}

# Load state at entry — read before any rung acts,
# because the survival rungs below can install the
# unit during this very pass and change it. The
# originals key the repair verb on this reading: a
# unit systemd had never loaded when the pass began
# is the fresh-restore shape even though it stands
# loaded by the time anything acts.
LOADED_AT_ENTRY=0
unit_loaded && LOADED_AT_ENTRY=1

# Set survival rung — before the per-unit rungs, on
# every invocation, under this unit's flock. The unit
# set of record is units-spec.json; its installed names
# are read from the spec here (never a second hardcoded
# list that could drift from it). Presence is the whole
# sentinel: a stat per unit file. When the set is whole
# the rung is silent and costs that one read — the
# per-unit rung below still owns its own unit's
# missing/stale/unknown classification, staleness
# included; absence was the gap, because an absent
# unit's own ladder has no driver left to run it.
set_names="$(act_set_names)" || set_names=""
if [ -z "$set_names" ]; then
    echo "watchdog: the unit set could not be read from $SPEC — state UNKNOWN; failing loud" >&2
    exit 1
fi
set_missing=""
for set_out in $set_names; do
    act_set_check "$set_out" || set_missing="$set_missing $set_out"
done
if [ -n "$set_missing" ]; then
    echo "watchdog: unit set incomplete (missing:$set_missing); running the full install pass" >&2
    if ! act_set_install; then
        echo "watchdog: unit set incomplete (missing:$set_missing) and the install pass failed — state UNKNOWN; failing loud instead of supervising against it" >&2
        exit 1
    fi
    # Arm the drivers: a mid-life install enables the
    # watchdog timers but does not start them, and an
    # enabled-but-unstarted timer drives nothing. An
    # already-active timer makes the start a no-op.
    # Services are deliberately NOT started here — each
    # service is classified and acted on by its own
    # unit's ladder, which its now-armed timer drives
    # within one tick (OnBootSec/OnUnitActiveSec=60).
    for set_out in $set_names; do
        case "$set_out" in
            *.timer)
                if ! act_active "$set_out"; then
                    if ! act_start "$set_out"; then
                        echo "watchdog: timer $set_out could not be started after the install pass — the driver set is incomplete; failing loud" >&2
                        exit 1
                    fi
                    echo "watchdog: timer $set_out armed" >&2
                fi
                ;;
        esac
    done
    echo "watchdog: unit set restored (missing was:$set_missing); the full set stands installed" >&2
fi

# Unit survival rungs — before any health classification.
# install-units.sh --check prints "<unit>: <state>"; the
# state word is the classification. A check that cannot
# classify (its output names nothing) reads unknown. The
# check's stderr is captured, never discarded: an empty
# classification used to reach this rung with its cause
# thrown away (the 2026-11-20 outage's UNKNOWN verdicts),
# so the fail-loud line below carries the check's own
# error text.
check_err="$STATE_DIR/.check-stderr-$UNIT"
unit_state="$(act_check "$UNIT" \
    2>"$check_err" | sed -n "s/^$UNIT: //p")"
if [ -z "$unit_state" ]; then
    # The direct check died without a verdict. In the
    # keeper/agent process class the host's intermittent
    # write-denial wave kills install-units' Python steps
    # while the unit being classified is healthy — the
    # false "server down" wake shape (three on 2026-11-21
    # alone). Re-run the same check through the scheduler
    # ops route: the scheduler server process is never
    # denied, so a healthy server's check classifies.
    # Only a check that yields nothing there too is
    # UNKNOWN. Under the systemd driver the direct check
    # classifies and this fallback never runs.
    SCHED="${WORKHORSE_SCHED:-$ROOT/pipeline/scheduling/bin/sched}"
    if [ -x "$SCHED" ]; then
        unit_state="$("$SCHED" exec \
            --caller "${WORKHORSE_SCHED_CALLER:-workhorse}" \
            --timeout 120 -- \
            bash "$OPS_DIR/install-units.sh" --check "$UNIT" \
            2>>"$check_err" | sed -n "s/^$UNIT: //p")"
    fi
fi
case "$unit_state" in
    current)
        ;;
    missing|stale)
        if ! act_install "$UNIT"; then
            echo "watchdog: unit $UNIT is $unit_state and its reinstall failed — state UNKNOWN; failing loud instead of restarting against it" >&2
            exit 1
        fi
        echo "watchdog: unit $UNIT was $unit_state; reinstalled from its tracked template render" >&2
        ;;
    *)
        err_tail="$(tail -n 3 "$check_err" 2>/dev/null \
            | tr '\n' ' ')"
        echo "watchdog: unit $UNIT state could not be classified (install-units --check gave '${unit_state:-nothing}'; its stderr: ${err_tail:-none captured}) — state UNKNOWN; failing loud" >&2
        exit 1
        ;;
esac

if healthy; then
    # Any answering verdict clears the down streak: the
    # count below is consecutive failures, never a
    # cumulative tally across recoveries.
    rm -f "$STREAK"
    if unit_active; then
        # The short command names (install-links.sh)
        # heal on the core ladder's cadence only:
        # a missing or stale link is repaired in place,
        # speaking only when it acts. A heal failure is
        # noted on stderr, never a ladder verdict — the
        # ladder's verdict is supervision of the service
        # itself.
        if [ "$UNIT" = core ]; then
            "$OPS_DIR/install-links.sh" --quiet || \
                echo "watchdog: link heal failed; run install-links.sh for the naming" >&2
        fi
        exit 0
    fi
    echo "watchdog: surfaces answer but unit $UNIT is not active — foreign process holds the ports; refusing to race it" >&2
    exit 1
fi

# Failed-unit rung — before the down path, and not
# gated by its episode marker. A unit systemd has
# marked failed — above all a unit in start-limit
# exhaustion, its StartLimitBurst spent inside
# StartLimitIntervalSec — cannot be recovered by the
# down path's act: a bare restart or start is refused
# ("start request repeated too quickly") until the
# failed state is reset, and the refused attempt would
# still burn the repair episode, suppressing retries
# for 900s. The act here is the manual recovery,
# mechanized: reset-failed, then start, confirmed
# against the unit's own surfaces on the restore
# window. systemd has already applied its own backoff
# (the burst limit is what produced this state), so
# the rung is gated only by the driver cadence — one
# act per tick: a tree still broken fails again and is
# retried next tick; a tree that has settled recovers
# on the first tick that sees it whole.
if act_failed "$UNIT"; then
    echo "watchdog: unit $UNIT is in the failed state; resetting the failed state and starting it (failed-unit recovery)" >&2
    if ! act_reset_failed "$UNIT"; then
        echo "watchdog: reset-failed failed for unit $UNIT" >&2
        exit 1
    fi
    if ! act_start "$UNIT"; then
        echo "watchdog: start failed for unit $UNIT after reset-failed" >&2
        exit 1
    fi
    deadline=$(( $(date +%s) + RESTORE_WINDOW_S ))
    while [ "$(date +%s)" -lt "$deadline" ]; do
        if healthy; then
            echo "watchdog: unit $UNIT restored; its surfaces answer" >&2
            exit 0
        fi
        sleep 3
    done
    echo "watchdog: unit $UNIT did not answer within ${RESTORE_WINDOW_S}s of the failed-unit recovery" >&2
    exit 1
fi

# Not-active rung — before the down-streak rung, and
# not gated by it, for the failed-unit rung's reason:
# systemd's state is a hard signal, not the ladder's
# inference from a silent probe. The streak below
# protects a RUNNING serve whose health answer may
# only be slow — mid-assembly, the answer queues
# behind the fan-out — and for that shape three
# consecutive silent probes are the price of acting.
# A unit that is not active has no serve to protect:
# no process exists whose answer could be queued.
# The shape that turns on it is the survival rungs'
# own product — a host replacement wipes the unit
# set, the rungs above reinstall and enable it, and
# install is presence, not motion: the service
# stands loaded and enabled but never started, and
# under the streak alone it counted probe failures
# ("consecutive failure 1 of 3; not acting") until a
# hand start recovered it (2026-11-18, boot
# ab0acf72; core started by hand at 15:29:24Z).
# The originals' shape separation (the starter kit's
# ladder; survival-contract v1 rung 6, the
# load-state repair verb) classifies this shape from
# systemd's state and acts on the pass that sees it:
# a unit that was never loaded at this pass's entry
# is STARTED, a unit that stood loaded is RESTARTED
# — restarting a unit that was never loaded is spent
# motion — confirmed against the unit's own surfaces
# on the restore window. One attempt per repair
# episode, like the down path's act: a start that
# does not take is escalated inside the episode, not
# retried into a start loop.
if ! unit_active; then
    now="$(date +%s)"
    if episode_spent "$now"; then
        echo "watchdog: unit $UNIT is not active and this episode already had its repair attempt (last attempt ${LAST_ATTEMPT}); escalating instead of re-running" >&2
        exit 1
    fi
    if ! act_loadable "$UNIT"; then
        echo "watchdog: unit $UNIT is not loaded although its file stands — state UNKNOWN; failing loud" >&2
        exit 1
    fi
    episode_mark "$now"
    if [ "$LOADED_AT_ENTRY" -eq 1 ]; then
        verb=restart
    else
        verb=start
    fi
    echo "watchdog: unit $UNIT is not active; ${verb}ing it (not-active recovery — a unit with no process is acted on, not streak-counted)" >&2
    verb_ok=1
    if [ "$verb" = restart ]; then
        act_restart "$UNIT" || verb_ok=0
    else
        act_start "$UNIT" || verb_ok=0
    fi
    if [ "$verb_ok" != 1 ]; then
        echo "watchdog: $verb failed for unit $UNIT" >&2
        exit 1
    fi
    deadline=$(( $(date +%s) + RESTORE_WINDOW_S ))
    while [ "$(date +%s)" -lt "$deadline" ]; do
        if healthy; then
            echo "watchdog: unit $UNIT restored; its surfaces answer" >&2
            exit 0
        fi
        sleep 3
    done
    echo "watchdog: unit $UNIT did not answer within ${RESTORE_WINDOW_S}s of the not-active recovery" >&2
    exit 1
fi

# Down-streak rung — before the down path's act, and
# deliberately NOT before the failed-unit rung above:
# a unit systemd has marked failed is a hard signal
# (a crash loop that spent its start limit), recovered
# per tick exactly as before. What is gated here is
# the ladder's own inference from a silent probe. A
# probe reads a serve's worst moment, not its state:
# mid-assembly the health answer queues behind the
# fan-out on a contended box, and the 2026-11-16
# ladder — one failed probe, one restart — killed
# healthy serves all day, each restart "restoring" a
# process that had never been dead (and the fresh
# process's own warm-up assembly then failed further
# probes inside the episode). So the down act now
# requires DOWN_STREAK_REQUIRED consecutive failed
# probes across driver ticks (~65s apart): a serve
# that answers even once inside that window is never
# restarted, and a truly dead serve — which answers
# never — is acted on after ~3 ticks of sustained
# silence, the named trade against the old ~1 tick.
streak=0
if [ -f "$STREAK" ]; then
    streak="$(cat "$STREAK" 2>/dev/null || echo 0)"
    case "$streak" in *[!0-9]*) streak=0 ;; esac
fi
streak=$((streak + 1))
echo "$streak" > "$STREAK"
if [ "$streak" -lt "$DOWN_STREAK_REQUIRED" ]; then
    echo "watchdog: unit $UNIT surfaces down (consecutive failure $streak of $DOWN_STREAK_REQUIRED); not acting — a slow-but-alive serve is not restarted" >&2
    exit 1
fi
rm -f "$STREAK"

# Down. One repair attempt per episode.
now="$(date +%s)"
if episode_spent "$now"; then
    echo "watchdog: still down inside the repair episode (last attempt ${LAST_ATTEMPT}); escalating instead of re-running" >&2
    exit 1
fi

if ! act_loadable "$UNIT"; then
    echo "watchdog: unit $UNIT is not loaded although its file stands — state UNKNOWN; failing loud" >&2
    exit 1
fi

episode_mark "$now"
echo "watchdog: unit $UNIT surfaces down; restarting unit $UNIT (one attempt this episode)" >&2
act_restart "$UNIT" || \
    act_start "$UNIT" || {
        echo "watchdog: restart command failed for unit $UNIT" >&2
        exit 1
    }

deadline=$((now + RESTORE_WINDOW_S))
while [ "$(date +%s)" -lt "$deadline" ]; do
    if healthy; then
        echo "watchdog: unit $UNIT restored; its surfaces answer" >&2
        exit 0
    fi
    sleep 3
done
echo "watchdog: unit $UNIT did not answer within ${RESTORE_WINDOW_S}s of the restart" >&2
exit 1

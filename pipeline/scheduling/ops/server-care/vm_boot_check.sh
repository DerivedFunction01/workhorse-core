#!/usr/bin/env bash
# VM restart detector: compare the kernel boot id
# (/proc/sys/kernel/random/boot_id) with the value recorded by the
# previous run in this job's state file. A reboot or a VM replacement
# always changes the boot id; a scheduler-server restart never does.
#
# Exit codes: 0 = same boot (silence), baseline adopted (silence), or
# boot changed (exactly one RESTART line, plus one LOST line per
# environment probe that fails); 3 = the boot-id source is unreadable
# on this host, so the check cannot run — a distinct outcome the
# entry declares, so a platform change is loud rather than silently
# never firing.
#
# On a detected boot change the same run probes what a replacement
# drops outside the persisted home: the fleet's systemd units (files
# present, units active) and the four surfaces the two units serve.
# Enablement is deliberately not probed:
# core.service is active but disabled on this machine —
# the runtime starts it after each boot — so a disabled verdict
# would false-fire on every real restart. Python installs are not
# probed either — every one the fleet depends on lives in the
# persisted home and survives a replacement by construction.
#
# Paths are derived from this script's own location (portability
# rule: no hardcoded home/workspace paths in tracked files);
# SCHEDULER_VM_BOOT_STATE / SCHEDULER_VM_BOOT_ID_FILE override.
set -uo pipefail

. "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/paths.sh"
export PATH="$SCHED_PATH"

# Argument surface: none. The empty declaration is
# parsed by the unified argv contract's bash adapter
# (contract home: pipeline/platform/argv.py; adapter:
# argv.sh in the same home, resolved from this script's
# own location): any argument is a usage refusal
# (exit 2); --help prints the generated usage. The
# refusal stands apart from this script's own verdict
# exits (0 / 3) documented above.
. "$SCHED_OPS_DIR/../../platform/argv.sh"
argv_tool vm_boot_check.sh "VM restart detector: compare the kernel boot id with the previous run's record."
argv_parse "$@" || exit 2
[ "$ARGV_HELP" = 1 ] && exit 0
REPO_ROOT="$SCHED_REPO_ROOT"
STATE_FILE="${SCHEDULER_VM_BOOT_STATE:-$REPO_ROOT/state/vm-boot/last_boot_id}"
BOOT_ID_FILE="${SCHEDULER_VM_BOOT_ID_FILE:-/proc/sys/kernel/random/boot_id}"
UNITS="core.service workbench.service venue.service"
# The three units serve three surfaces (the scheduler on
# core.service; the workbench on workbench.service —
# the folded attention surface's home, so its health is
# the workbench probe's; the lease panel on venue.service
# — process boundaries follow coupling, 2026-11-15); a
# unit that is up with a dead surface is a loss the boot
# report should name.
# The scheduler surface's port is the scheduler's own
# resolved port — the config's precedence (SCHEDULER_PORT
# override, then the live config's port at the scheduling
# root) — never a standing literal: an unresolved port
# leaves that one surface unprobed, and the boot report
# names it in the LOST vocabulary below.
SCHED_PORT="${SCHEDULER_PORT:-$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["port"])' "$REPO_ROOT/config.json" 2>/dev/null || true)}"
if [ -n "$SCHED_PORT" ]; then
  SURFACES="scheduler:$SCHED_PORT:/health workbench:8902:/api/health lease-panel:8903:/"
else
  SURFACES="workbench:8902:/api/health lease-panel:8903:/"
fi
# The unit and surface sets are registry data (keeper
# bootstrap GB-2): the platform unit registry
# (pipeline/platform/ops/unitreg.py) names the services
# and their surfaces, so a new service joins this report
# by descriptor, not by an edit here. A tree with no
# readable registry (a fixture copy standing alone)
# keeps the standing sets above.
PLATFORM_OPS="$SCHED_OPS_DIR/../../platform/ops"
UNITREG="$PLATFORM_OPS/unitreg.py"
if [ -f "$UNITREG" ]; then
  reg_units="$(python3 "$UNITREG" list --kind service 2>/dev/null || true)"
  if [ -n "$reg_units" ]; then
    reg_unit_list=""
    reg_surface_list=""
    for reg_id in $reg_units; do
      reg_unit_list="$reg_unit_list $reg_id.service"
      while read -r reg_name reg_port reg_path; do
        [ -n "$reg_name" ] || continue
        if [ "$reg_port" = "config" ]; then
          if [ -n "$SCHED_PORT" ]; then
            reg_surface_list="$reg_surface_list $reg_name:$SCHED_PORT:$reg_path"
          fi
        else
          reg_surface_list="$reg_surface_list $reg_name:$reg_port:$reg_path"
        fi
      done <<EOF_REG
$(python3 "$UNITREG" surfaces "$reg_id" 2>/dev/null)
EOF_REG
    done
    UNITS="${reg_unit_list# }"
    SURFACES="${reg_surface_list# }"
  fi
fi

if [ ! -r "$BOOT_ID_FILE" ]; then
  echo "vm-boot-check: boot id source unreadable: $BOOT_ID_FILE"
  exit 3
fi
CURRENT="$(tr -d '[:space:]' < "$BOOT_ID_FILE")"
if [ -z "$CURRENT" ]; then
  echo "vm-boot-check: boot id source unreadable: $BOOT_ID_FILE"
  exit 3
fi

RECORDED=""
if [ -r "$STATE_FILE" ]; then
  RECORDED="$(head -n 1 "$STATE_FILE" | tr -d '[:space:]')"
fi

record() {
  local dir tmp
  dir="$(dirname "$STATE_FILE")"
  mkdir -p "$dir"
  tmp="$STATE_FILE.tmp.$$"
  printf '%s\n' "$CURRENT" > "$tmp"
  mv "$tmp" "$STATE_FILE"
}

if [ -z "$RECORDED" ]; then
  record
  exit 0
fi

if [ "$RECORDED" = "$CURRENT" ]; then
  exit 0
fi

record
BOOTED="$(uptime -s 2>/dev/null || echo unknown)"
echo "RESTART: boot changed $RECORDED -> $CURRENT (booted $BOOTED)"
# Presence is read through the host's actuator: the
# systemd form reads unit files and is-active (the
# standing form); the process form reads the
# supervisor's pidfile through the actuator verbs — a
# process host reports a missing pidfile, not a missing
# /etc file.
VM_ACTUATOR="${WORKHORSE_ACTUATOR:-}"
if [ -z "$VM_ACTUATOR" ] && [ -f "$PLATFORM_OPS/../var/config/platform.json" ]; then
  VM_ACTUATOR="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("actuator") or "")' "$PLATFORM_OPS/../var/config/platform.json" 2>/dev/null || true)"
fi
[ -n "$VM_ACTUATOR" ] || VM_ACTUATOR="systemd"
if [ "$VM_ACTUATOR" = "process" ] && [ -f "$PLATFORM_OPS/actuators/process.sh" ]; then
  . "$PLATFORM_OPS/actuators/process.sh"
  for unit in $UNITS; do
    reg_id="${unit%.service}"
    case "$reg_id" in *-watchdog|*-timer) continue ;; esac
    if ! act_loaded "$reg_id"; then
      echo "LOST: supervised process pidfile missing: $reg_id"
    elif ! act_active "$reg_id"; then
      echo "LOST: supervised process not active: $reg_id"
    fi
  done
else
  for unit in $UNITS; do
    if [ ! -f "/etc/systemd/system/$unit" ]; then
      echo "LOST: systemd unit file missing: $unit"
    elif ! systemctl is-active --quiet "$unit" 2>/dev/null; then
      echo "LOST: systemd unit not active: $unit"
    fi
  done
fi
if [ -z "$SCHED_PORT" ]; then
  echo "LOST: scheduler surface not probed: port unresolved (SCHEDULER_PORT unset and no port in $REPO_ROOT/config.json)"
fi
for spec in $SURFACES; do
  name="${spec%%:*}"; rest="${spec#*:}"; port="${rest%%:*}"; path="${rest#*:}"
  if ! curl -sf --max-time 5 "http://127.0.0.1:$port$path" >/dev/null 2>&1; then
    echo "LOST: surface not answering: $name http://127.0.0.1:$port$path"
  fi
done
exit 0

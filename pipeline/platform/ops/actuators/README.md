# Actuators

The watchdog ladder's host seam. The ladder
(`../watchdog.sh`) keeps every rung, message and exit
code; each direct host call it used to make is a verb
here, implemented per actuator. Which actuator a host
uses is configuration, not branching:
`WORKHORSE_ACTUATOR` in the environment wins, then the
`actuator` key of `pipeline/platform/var/config/platform.json`,
then the default `systemd`. The seed is
`../platform.example.json`.

## Verbs

Every verb takes the unit id as its first argument
unless noted. Exit 0 means the verb's affirmative
answer or a completed act; nonzero otherwise.

- `act_set_names` (no argument): print the supervised
  set's names, one per line — the systemd form prints
  the installed names in `units-spec.json`; the process
  form prints the registry's service and poller ids.
- `act_set_check <name>`: exit 0 when that set member
  stands present (an installed unit file; a descriptor).
- `act_set_install` (no argument): the full set install
  pass (systemd: `install-units.sh` with no argument;
  process: a no-op — the registry is the presence).
- `act_check <unit>`: print `<unit>: <state>` with the
  state word `current|missing|stale|unknown` (systemd:
  `install-units.sh --check`; process: descriptor
  presence, always `current` when present).
- `act_install <unit>`: install that unit (systemd:
  `install-units.sh <unit>`; process: a no-op).
- `act_loaded <unit>`: the unit stood loaded at read
  time (systemd: `show LoadState` is `loaded`; process:
  a pidfile stands).
- `act_loadable <unit>`: the unit's definition can be
  loaded (systemd: `systemctl cat` succeeds; process: a
  descriptor stands).
- `act_active <unit>`: the unit's process is running
  (systemd: `is-active`; process: the pidfile's pid is
  alive, leads its process group, and its command line
  is this unit's supervisor).
- `act_failed <unit>`: the unit is in the failed state
  (systemd: `is-failed`; process: the supervisor's
  burst-exhaustion marker stands).
- `act_reset_failed <unit>`: clear the failed state.
- `act_start <unit>`, `act_restart <unit>`,
  `act_stop <unit>`: the motion verbs. The process form
  starts `supervise.sh` under `setsid`, stops by
  signalling the supervisor's whole process group, and
  restarts as stop-then-start.

State homes: the systemd form keeps the host's unit dir
and `systemctl` (the ladder's `WORKHORSE_UNIT_DIR` /
`WORKHORSE_SYSTEMCTL` seams stand); the process form
keeps pidfiles and markers under
`pipeline/platform/var/proc/` (the `WORKHORSE_PROC_DIR`
seam re-points it).

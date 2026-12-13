# Keeper setup

The portable runbook for putting the platform's keeper
(survival machinery, contract 04; wake machinery,
contract 05) on a host, including a host with no
systemd. Harness-specific forms — a harness's routine
manifest, its setup skill — live with that harness
under `harness/<id>/keeper/` and
`harness/<id>/skills/`; this runbook is the
harness-neutral procedure both forms execute. Every
step is idempotent and safe to re-run.

## Concepts

- **The unit registry** (`pipeline/platform/ops/registry.d/`)
  is the unit set of record: one descriptor per
  supervised service, poller, and host dependency.
  Adding a service is dropping in a descriptor and
  running the bootstrap — no other file edits.
- **The actuator** is how units are supervised on this
  host: `systemd` where systemd runs, `process`
  (pidfile, process group, supervisor loop) where it
  does not. The choice is written once, by setup, into
  the untracked live config
  (`pipeline/platform/var/config/platform.json`).
- **The bootstrap** (`pipeline/platform/ops/bootstrap.py`)
  is the single entry point every keeper fire runs: it
  installs missing dependencies in registry order,
  records a boot change, and starts each enabled unit
  through the actuator, confirmed by the unit's ladder.
  A run that acted on nothing prints nothing.
- **The stall watch** is the zero-token wake: box-side
  scripts (`pipeline/platform/ops/status_sweep.py`)
  publish a status file — heartbeat, per-unit progress,
  `needs_agent` with its reason — and the harness's
  event-driven routine wakes an agent only when the
  heartbeat goes stale or `needs_agent` turns true. A
  scheduled keeper routine is the daily backstop, not
  the main wake.
- **Host bindings are setup state.** Anything that
  binds this machinery to a specific deployment — the
  status-publish target, a denylist provisioned for a
  specific repo, keys, routine ids and URLs, the owner
  zone — lives only in untracked state under
  `pipeline/platform/var/` (config and keeper homes),
  is active only when setup enabled it, and is referred
  to in tracked files only generically or by a sample
  path. A sample binding, for shape only:
  `{"enabled": false, "repo": "/workspace/repos/example-status-repo", "remote": "origin", "branch": "main"}`
  in `var/keeper/publish.json`.

## Fresh setup

From a new account and an empty box:

1. Generate the host's SSH key into an untracked,
   owner-only folder under the workspace (never inside
   a repo), mode 600, and write the SSH config for the
   code host's SSH-over-443 endpoint. A human adds the
   public key to the account that owns the repos — the
   one human-only step besides routine cards. No script
   ever generates or replaces the key.
2. Clone this repo and the spec repo into the
   workspace.
3. Run setup:
   `python3 pipeline/platform/ops/bootstrap.py --setup --owner-tz <owner zone>`
   It detects the actuator, writes the live config and
   host files, installs the declared dependencies
   (interpreter venv, frontend builds, the harness's
   setup skill), and starts the units and the sweep.
   Verify: `bootstrap.py --report` prints `"ok": true`.
4. Load the harness's keeper-setup skill and follow it:
   it plans the routine application with
   `keeper_setup.py plan`, applies exactly the printed
   actions through the harness's routines tool
   (recording ids only through `keeper_setup.py record`),
   establishes the sender secret, and runs a test wake.
5. Verify the finished setup:
   `python3 pipeline/platform/ops/keeper_setup.py --harness <id> doctor`
   exits 0, and its printed behavior fingerprint equals
   the tracked `harness/<id>/keeper/fingerprint.txt`.
   Two setups with the same fingerprint and a clean
   doctor behave identically — same registry, routine
   set and prompts, cadences, ladder values, and
   escalation paths.

## Adding a service

Write one descriptor in
`pipeline/platform/ops/registry.d/` (shape:
`pipeline/platform/ops/unitreg.py`), then run
`bootstrap.py`. The health probe, the boot check, the
ladder, and the doctor all read the registry, so the
new service is probed, supervised, and reported with no
other edit. If the service has a systemd form, name its
`units-spec.json` entries in the descriptor — the gate
fails when the registry and the spec disagree.

## Day to day

Nothing: the supervisor loops, the scheduler's scripted
jobs, and the status sweep run without agent tokens.
An agent is woken only by the stall watch (a stale
heartbeat, a `needs_agent` transition) or the daily
backstop, and its whole job is to run `bootstrap.py`
and relay what it reports.

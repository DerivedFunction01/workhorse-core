"""The liveness registry's legacy entries and the records
read the generic checker consumes. Built-in liveness is
one generic scheduler entry running bin/venue-liveness
--all over the live lease records; the per-session entries
the lease core used to mint into the scheduler registry
are legacy, and this module carries only their
retirement: the --sync janitor deletes every standing
entry, and a gone session's own check deletes its entry
and state. load_records is the fleet's target-set read.
"""
from __future__ import annotations

import importlib.util as _ilu
import sys
import json
import os
from pathlib import Path
_env_spec = _ilu.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "env.py"))
env_home = _ilu.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)

# The paths spine (paths.py at the package root) owns the
# root derivation; bound by path — the bootstrap form.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent / "paths.py")
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

# The shared writer route (contract 15): the one home for
# the sync package's non-lease writes, loaded by path.
_route_spec = _ilu.spec_from_file_location(
    "venue_writer_route", Path(__file__).resolve().parent / "writer_route.py")
_route = _ilu.module_from_spec(_route_spec)
_route_spec.loader.exec_module(_route)

ENTRY_PREFIX = "venue-liveness-"
_MODULE_REPO = _paths.REPO_RESOLVED


def jobs_dir(repo: Path) -> Path | None:
    env = env_home.get("VENUE_LIVENESS_JOBS_DIR")
    if env:
        return Path(env)
    if env_home.get("PYTEST_CURRENT_TEST"):
        return None
    if Path(repo).resolve() != _MODULE_REPO:
        return None
    # Composed from _MODULE_REPO at call time, not bound
    # from the spine: the module root is a patchable seam
    # (the suite points it at a miniature pipeline tree),
    sibling = _MODULE_REPO.parent / "scheduling" / "jobs"
    return sibling if sibling.is_dir() else None


def entry_id(session: str) -> str:
    return ENTRY_PREFIX + session


def entry_path(repo: Path, session: str) -> Path | None:
    jd = jobs_dir(repo)
    return (jd / f"{entry_id(session)}.yaml") if jd else None


def render_entry(session: str) -> str:
    eid = entry_id(session)
    return f"""id: {eid}
title: 'Liveness check - Colab session {session}'
kind: scripted
status: active
cadence:
  type: interval
  every: 15m
owner: none
owner_reason: 'Machine-written by the venue lease core for one live lease; the lease record is the record of truth and this entry is its derived schedule.'
run:
  argv:
    - python3
    - ${{REPO}}/../venue/bin/venue-liveness
    - {session}
timeout_secs: 120
report:
  when: on_failure
  ok_exit_codes:
    - 0
escalate_body: bodies/venue-liveness.md
state_paths:
  - ${{REPO}}/../venue/var/liveness-{session}.json
classification: 'fixed command (bin/venue-liveness <session>); local file reads only, never dials the session; exit 0 healthy, cleared, or gone (self-disarmed), exit 3 with one LIVENESS line per finding it must speak; when it speaks is fully determined by its state file and the exit code, no content judgment'
lifetime: until_complete
self_removal: 'the lease core deletes this entry in the same call that deletes the lease record; the checker deletes it itself on the first run that finds no live record, and the reaper hook reconciliation retires any orphan'
"""


def write_state(path: Path, state: dict) -> None:
    """Write one checker's state file through the writer
    seam (register E5): the liveness-<session>.json file is
    shared with bin/colab-sh's cache writer, and both stage
    """
    _route.staged_write(path, json.dumps(state, indent=1).encode())


def remove_for_session(repo: Path, session: str) -> str:
    """Disarm: delete the entry and the checker's state file.
    Never raises."""
    try:
        path = entry_path(repo, session)
        if path is not None:
            path.unlink(missing_ok=True)
        state = var_dir(repo) / f"liveness-{session}.json"
        state.unlink(missing_ok=True)
        return "removed"
    except OSError as exc:
        return f"error: {exc}"


def reconcile(repo: Path, records: list) -> dict:
    """The janitor pass: every standing per-session entry
    is legacy under the generic liveness job, so each one
    is retired, live session or not. Returns what changed;
    armed is always empty - nothing mints entries."""
    jd = jobs_dir(repo)
    if jd is None:
        return {"armed": [], "removed": [], "unavailable": True}
    removed = []
    for path in sorted(jd.glob(f"{ENTRY_PREFIX}*.yaml")):
        session = path.name[len(ENTRY_PREFIX):-len(".yaml")]
        remove_for_session(repo, session)
        removed.append(session)
    return {"armed": [], "removed": removed}


def var_dir(repo: Path) -> Path:
    """The repo's var dir, honoring the same VENUE_RUNNER_VAR
    seam the lease core uses."""
    return Path(env_home.get("VENUE_RUNNER_VAR", Path(repo) / "var"))


def load_records(repo: Path) -> list:
    """The repo's lease records, read plainly (this module is
    imported by the lease core, so it cannot import it back).
    Mirrors the core's record-file rules: lease-*.json plus
    """
    var = var_dir(repo)
    files = sorted(var.glob("lease-*.json"))
    legacy = var / "lease.json"
    if legacy.exists():
        files.append(legacy)
    records = []
    for f in files:
        if f.name in ("lease-spend.json", "lease-request.json", "lease-handover.json"):
            continue
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(rec, dict) and rec.get("session"):
            records.append(rec)
    return records

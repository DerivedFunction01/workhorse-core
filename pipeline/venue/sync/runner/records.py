#!/usr/bin/env python3
"""Run records: persistence, terminal states, the outbox event.

A run's record is the runner's state of record, held in
the runs database (results/runs.db) behind the store
wrapper (records_store), the only door.
"""

import sys
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .foundation import REPO, now
from . import records_store
from .records_store import TerminalWriteRefused
from .records_face import (
    WRITE_OFF_CLOCK_S,
    _prepare,
    checkpoint_terminal_face,
    evidence_face,
    merge_standing_evidence,
    stamp_evidence,
    venue_write_off_s,
)
from .records_shards import (
    SHARD_ENV_KEYS,
    TERMINAL_STATES,
    is_shard,
    is_shard_parent,
    shard_set_state,
    shard_stamp_from_env,
    stamp_parent,
)
from .records_share import live_share_census, live_share_workers
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


def is_terminal_face(rec: dict) -> bool:
    """A record's terminal face: its state is terminal,
    or it carries finished_at. A disposition can stamp
    the terminal facts (finished_at, error, a verdict)
    """
    return rec.get("state") in TERMINAL_STATES or bool(
        rec.get("finished_at"))


# The terminal pair: the fields a terminal transition
# stamps and no later write rewinds — state, its error
# and exit code, the finish stamp, the terminal-event
TERMINAL_PAIR = ("state", "error", "exit_code", "finished_at", "terminal_event_state", "terminal_event_at", "outcome_class")


def stamp_route_degradation(rec: dict, *, route: str, reason: str, fallback_route: str, reset_s=None) -> None:
    """The route-degradation stamp (venue-refresh Step
    3): a bucket leg refused or rate-limited degrades to
    a declared exception route, stamped here, in the"""
    from . import bucket as _bucket_mod

    _bucket_mod.stamp_route_degradation(
        rec, route=route, reason=reason, fallback_route=fallback_route, reset_s=reset_s)


def write_record(rec: dict) -> None:
    """Write one record into the record store: the
    wrapper's save. The database is the sole record
    form — no per-run record directory is written, and"""
    records_store.save_record(rec)


def save_record(rec: dict) -> None:
    # Through the unified writer (S5, plan §4.15): the plain
    # in-place write this was is exactly the truncate-then-
    # denied class the writer's protocol makes impossible —
    write_record(rec)


# A fresh launch's id is minted from a second-resolution
# timestamp, so two launches of the same job inside one
# second mint the same id — and with unconditional saves,


def claim_first_save(rec: dict) -> str:
    """Write a fresh run's record for the first time, claiming
    its run_id atomically; returns the claimed id (rec updated
    to match). Raises RuntimeError when no suffix within
    """
    # The birth face (birth.py): the claim stamps the
    # claiming process's pid and the form the record was
    # claimed under — the claim site's own declaration
    rec["birth_pid"] = os.getpid()
    rec.setdefault("birth_form", "foreground")
    # Claim-to-advance binding (consolidation C2): the
    # claim carries its launch-confirmation deadline,
    # priced from the venue type's write-off clock
    born_epoch = datetime.fromisoformat(
        str(rec.get("started_at") or now())).timestamp()
    rec["advance_deadline_s"] = venue_write_off_s(rec.get("venue"))
    rec["advance_deadline"] = datetime.fromtimestamp(
        born_epoch + rec["advance_deadline_s"], tz=timezone.utc).isoformat()
    _prepare(rec)
    return records_store.claim_first_save(rec)


def settle_from_terminal_face(rec: dict, face: "dict | None") -> bool:
    """Settle a record from a venue-side terminal face
    (checkpoint_terminal_face): the face's state and
    exit code land through mark_terminal, with the
    """
    if not face:
        return False
    stamp_evidence(rec, face.get("leg") or "checkpoint",
                   at=face.get("sampled_at"))
    rec["venue_terminal_face"] = face
    mark_terminal(rec, face["state"], exit_code=face["exit_code"],
                  finished_at=face.get("sampled_at"))
    return True


# The collector-evidence family stands in
# records_collector (its seam); records re-exports its
# names and injects the layer's verbs it calls back.
from .records_collector import (
    collector_stale,
    progress_units,
    save_collector_evidence,
    stamp_collector,
    stamp_consumption,
    stamp_progress,
)


def load_run_record(run_id: str) -> dict | None:
    return records_store.load_run_record(run_id)


from . import records_collector as _records_collector

_records_collector.save_record = save_record
_records_collector.load_run_record = load_run_record
_records_collector.TERMINAL_PAIR = TERMINAL_PAIR


def newest_record_for_job(job_name: str) -> dict | None:
    """The newest run record a job name resolves to, across
    every venue kind in the core store: greatest started_at
    wins, run id breaks a tie. The attach verb's target
    """
    return records_store.newest_record_for_job(job_name)


# Shard composition: a long job's work splits into a SET of
# solo runs under one parent record, so the set fails — and
# re-fires — at shard granularity. The stamps are the


# Venue fragility and failure-history pricing live in
# records_history.py (leafed along the history seam, the
# records_shards.py precedent) and are re-exported here,
from .records_history import (  # noqa: E402
    HISTORY_FRAGILE_MIN_EVENTS,
    HISTORY_FRAGILE_MIN_RATE,
    HISTORY_STEADY_MIN_RUNS,
    VENUE_FRAGILITY,
    failure_history,
    job_family,
    venue_fragility,
)
def store_failure_history(**scope) -> dict:
    """failure_history over the run-record store itself
    (the records_history leaf's read, over the store's
    database)."""
    return records_store.store_failure_history(**scope)



def _pass_records():
    """Yield every record a store-wide pass reads: the
    database's assembled records."""
    yield from records_store.iter_records()


_PRELAUNCH_CLASSES = ("launch", "dispatch-blocked", "manifest", "transport")


def _prelaunch_class(rec: dict) -> "str | None":
    """The record's pre-launch outcome class, or None:
    no launch evidence, and the class (stamped, else
    classified) is one in which no payload ran."""
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return None
    cls = rec.get("outcome_class")
    if cls is None:
        from .outcome import classify_outcome

        cls = classify_outcome(rec)
    return cls if cls in _PRELAUNCH_CLASSES else None


def stamp_terminal_consumption_evidence(collector: str, deadline: "float | None" = None) -> list:
    """The collector's consumption backstop, over the
    record store: a terminal record carrying pulled
    outputs, or a pre-launch-class record, is stamped."""
    stamped = []
    for rec in _pass_records():
        if deadline is not None and time.monotonic() >= deadline:
            break
        if rec.get("state") not in TERMINAL_STATES:
            continue
        if rec.get("collected_at"):
            continue
        names = []
        pulled = rec.get("pulled")
        if isinstance(pulled, list):
            names = [str(e["path"]) for e in pulled if isinstance(e, dict) and e.get("path")]
        prelaunch = None if names else _prelaunch_class(rec)
        if not names and prelaunch is None:
            continue
        try:
            if names:
                note = (
                    f"closed by venue-runner (collector backstop): terminal {rec.get('state')} "
                    f"record carries pulled outputs on record ({', '.join(names)}) — "
                    "the collection stands on the record; "
                    "no separate consumption account was recorded")
            else:
                note = (
                    f"closed by venue-runner (collector backstop): terminal {rec.get('state')} "
                    f"record is {prelaunch}-class with no launch evidence — "
                    "no payload ran, so no outputs exist to pull; "
                    "the collection stands on the record")
            if stamp_consumption(rec, note, collector=collector):
                stamped.append(str(rec.get("run_id")))
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
    return stamped


def outbox_path() -> Path:
    # The UI outbox lives in the runner var dir (the panel's own
    # var_dir() convention: $VENUE_RUNNER_VAR, else the repo's var).
    return records_store.outbox_path()


def emit_terminal_event(rec: dict) -> bool:
    """Append the run's one run-terminal event to the UI outbox.
    The lease core already appends its own kinds there (the
    lease-extended chain the adoption census reads is the
    """
    if rec.get("terminal_event_state") == rec.get("state"):
        return False
    return records_store.emit_terminal_event(rec)


# Post-terminal hooks: work a terminal transition itself
# triggers, registered by the module that owns the work
# (pull registers the collection contention re-offer). A
_TERMINAL_HOOKS: list = []


def register_terminal_hook(hook) -> None:
    """Register a callable(rec) run on every terminal
    transition mark_terminal performs."""
    _TERMINAL_HOOKS.append(hook)


def mark_terminal(rec: dict, state: str, **fields) -> None:
    """Move a launched run to a terminal state: record update,
    save, and its exactly-one run-terminal outbox event. The
    transition stamps finished_at itself when neither the
    """
    if not fields.get("finished_at") and not rec.get("finished_at"):
        fields["finished_at"] = now()
    rec.update(state=state, **fields)
    save_record(rec)
    if emit_terminal_event(rec):
        save_record(rec)
    for hook in list(_TERMINAL_HOOKS):
        try:
            hook(rec)
        except Exception:  # noqa: BLE001 — a hook never breaks the terminal write it rides
            pass


def correct_terminal(rec: dict, state: str, *, evidence: str, exit_code=None) -> None:
    """Correct a terminal record's verdict on named
    evidence: the standing terminal state was the
    machinery's own error (a collector or harvest miss
    """
    standing = rec.get("state")
    if standing not in TERMINAL_STATES:
        raise ValueError(f"record {rec.get('run_id')}: correct_terminal on a non-terminal record (state {standing!r})")
    if state not in TERMINAL_STATES or state == standing:
        raise ValueError(f"record {rec.get('run_id')}: correction target {state!r} is not a different terminal state")
    if not evidence:
        raise ValueError(f"record {rec.get('run_id')}: a terminal correction carries its evidence")
    rec["terminal_correction"] = {
        "from_state": standing,
        "from_error": rec.get("error"),
        "evidence": evidence,
        "at": now(),
    }
    rec.pop("terminal_event_state", None)
    rec.pop("terminal_event_at", None)
    rec.pop("error", None)
    mark_terminal(rec, state, exit_code=exit_code)


def finalize_local_record(rec: dict, reading: dict) -> str:
    """Finalize one local-venue record from its container
    reading (an "exit" reading): the terminal state derives
    from the exit code, the completion time is the exit
    """
    code = reading["exit_code"]
    state = "complete" if code == 0 else "failed"
    mark_terminal(rec, state, exit_code=code, output_tail=reading.get("output_tail", ""), finished_at=reading.get("finished_at") or now())
    # The declared-output pull (venue-parity census 3.5):
    # a settled local run's declared outputs land in
    # results/<run_id>/ through the pull leaf, with the
    try:
        from . import local_pull

        local_pull.finalize_pull(rec)
    except Exception:  # noqa: BLE001 — never break the hosting finalize
        pass
    # The consumption stamp (records.stamp_consumption):
    # this finalize is a local record's collection point —
    # the declared outputs it pulled into results/<run_id>/
    try:
        from . import local_pull
        from .pull import declared_outputs

        _job = local_pull.local_job(rec.get("job"))
        if _job is not None:
            _declared = declared_outputs(_job)
            _pulled = rec.get("pulled") or []
            if not _declared:
                stamp_consumption(
                    rec,
                    f"closed by venue-runner: local finalize settled the run ({state}); "
                    "the job declares no outputs, so the finalize itself is the delivery "
                    "to the owning caller",
                    collector=rec.get("caller"))
            elif _pulled:
                stamp_consumption(
                    rec,
                    f"closed by venue-runner: local finalize pulled {len(_pulled)} declared "
                    f"output(s) into results/{rec['run_id']}/ — the collection the owning "
                    "caller polls",
                    collector=rec.get("caller"))
    except Exception:  # noqa: BLE001 — never break the hosting finalize
        pass
    if rec.get("surrogate"):
        # The surrogate bridge's lifetime is the run's: the
        # settle that finalizes the record stops it (the
        # self-expire bound is the backstop for a record no
        try:
            from . import surrogate_bridge

            alive = surrogate_bridge.stop_bridge(REPO, rec)
            if alive is not None:
                rec["surrogate"]["bridge_alive_at_settle"] = alive
                save_record(rec)
        except Exception:  # noqa: BLE001 — never break the hosting finalize
            pass
    return state

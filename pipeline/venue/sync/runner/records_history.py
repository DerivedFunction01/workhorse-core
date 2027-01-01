#!/usr/bin/env python3
"""Venue fragility and failure-history pricing: the
venue class is the prior, the run-record store's own
history is the evidence. Leafed out of records.py along
the history seam (the records_shards.py precedent);
"""

import importlib.util as _tunables_ilu
import os
import sys
from datetime import datetime, timezone

from .records_shards import TERMINAL_STATES

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


# Venue fragility classes: the shard form's trigger is
# the venue's fragility, never job length alone. A
# persistent venue — the local machines: standing hosts,
VENUE_FRAGILITY = {"local": "persistent", "colab": "fragile"}


def venue_fragility(venue) -> str:
    """The fragility class of a venue kind: "fragile" for
    the session-deadline classes, "persistent" otherwise."""
    return VENUE_FRAGILITY.get(venue or "", "persistent")


# Failure-history pricing: the venue class is the prior;
# the run-record store's own history is the evidence, and
# evidence outranks the prior. A venue or session that
HISTORY_FRAGILE_MIN_EVENTS = 2
HISTORY_FRAGILE_MIN_RATE = 0.25
HISTORY_STEADY_MIN_RUNS = 3


def job_family(job_name: str) -> str:
    """A job's family: its name with a trailing variant
    number stripped (gate2 -> gate), so sibling jobs of
    one commission read as one family's history."""
    stem = job_name.rstrip("0123456789")
    return stem[:-1] if stem.endswith("-") and stem != job_name else stem


def failure_history(records, *, job=None, venue=None, session=None,
                    target=None, days=None, now_dt=None) -> dict:
    """The failure-history reading over a record set:
    records in scope (same job family; venue, session, or
    target when named) inside the recent window, counted
    """
    if days is None:
        days = tunables.value("history_window_days")
    if now_dt is None:
        now_dt = datetime.now(timezone.utc)
    cutoff = now_dt.timestamp() - days * 86400
    family = job_family(job) if job else None
    runs = complete = failed = orphaned = running = 0
    for rec in records:
        if family is not None and job_family(str(rec.get("job") or "")) != family:
            continue
        if venue is not None and rec.get("venue") != venue:
            continue
        if session is not None and rec.get("session") != session:
            continue
        if target is not None and rec.get("target") != target:
            continue
        started = rec.get("started_at")
        try:
            started_ts = datetime.fromisoformat(str(started)).timestamp()
        except (TypeError, ValueError):
            continue
        if started_ts < cutoff:
            continue
        runs += 1
        state = rec.get("state")
        if state == "complete":
            complete += 1
        elif state == "failed":
            failed += 1
        elif state == "orphaned":
            orphaned += 1
        elif state not in TERMINAL_STATES:
            running += 1
    events = failed + orphaned
    rate = round(events / runs, 3) if runs else 0.0
    if runs == 0:
        history_class = "no-history"
    elif events >= HISTORY_FRAGILE_MIN_EVENTS and rate >= HISTORY_FRAGILE_MIN_RATE:
        history_class = "fragile"
    elif runs >= HISTORY_STEADY_MIN_RUNS and events == 0:
        history_class = "steady"
    else:
        history_class = "mixed"
    return {
        "history_class": history_class,
        "job_family": family,
        "venue": venue,
        "session": session,
        "target": target,
        "window_days": days,
        "runs": runs,
        "complete": complete,
        "failed": failed,
        "orphaned": orphaned,
        "running": running,
        "events": events,
        "event_rate": rate,
    }


def store_failure_history(runs_dir, **scope) -> dict:
    """failure_history over a run-record store itself:
    every record the store carries, read for the reading
    (an unreadable record is skipped, never fatal). The
    """
    if __package__:
        from . import records_store
        return records_store.store_failure_history(**scope)
    return failure_history([], **scope)

#!/usr/bin/env python3
"""Venue fragility and failure-history pricing: the
venue class is the prior, the run-record store's own
history is the evidence. Leafed out of records.py along
the history seam (the records_shards.py precedent);
records re-exports every name here, so existing
importers of records.<name> are unchanged. The store
read takes its directory from the caller — records
passes its own RUNS — so the leaf never reaches back
into the module it was leafed from."""

import json
from datetime import datetime, timezone

from .records_shards import TERMINAL_STATES


# Venue fragility classes: the shard form's trigger is
# the venue's fragility, never job length alone. A
# persistent venue — the local machines: standing hosts,
# no session deadline, no drop horizon — never triggers
# the form, whatever a job's duration; native local work
# fires whole and the machinery does not tax it with a
# shard form. A fragile venue — a Colab-class session,
# with a deadline and observed drop/restart behaviour —
# is where a caller declares granularity, priced against
# that horizon. Venue kinds outside the mapping are
# persistent by default: the form is opt-in per class,
# never assumed.
VENUE_FRAGILITY = {"local": "persistent", "colab": "fragile"}


def venue_fragility(venue) -> str:
    """The fragility class of a venue kind: "fragile" for
    the session-deadline classes, "persistent" otherwise."""
    return VENUE_FRAGILITY.get(venue or "", "persistent")


# Failure-history pricing: the venue class is the prior;
# the run-record store's own history is the evidence, and
# evidence outranks the prior. A venue or session that
# has dropped similar work repeatedly prices as fragile
# whatever its class; a clean recent history prices down.
# The seam serves the reading — counts, rates, and a
# derived class with its thresholds named here — and the
# caller's granularity price stands on it; the price is
# never a guess where a record exists.
HISTORY_WINDOW_DAYS = 7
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
                    target=None, days=HISTORY_WINDOW_DAYS, now_dt=None) -> dict:
    """The failure-history reading over a record set:
    records in scope (same job family; venue, session, or
    target when named) inside the recent window, counted
    by outcome. Orphaned records are the pure drop signal
    — the venue vanished under the run; failed records
    count as events beside them. The derived class:
    fragile when the event count and rate both clear
    their floors, steady when enough runs completed with
    no events, no-history when the window holds nothing,
    mixed otherwise."""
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
    (an unreadable record is skipped, never fatal). Under
    the database backend the read rides the store's own
    iteration; runs_dir names the file store's form."""
    if __package__:
        from . import records_store
        if records_store.backend() == "db":
            return records_store.store_failure_history(**scope)
    records = []
    if runs_dir.exists():
        for path in runs_dir.glob("*.json"):
            try:
                records.append(json.loads(path.read_text()))
            except (ValueError, OSError):
                continue
    return failure_history(records, **scope)

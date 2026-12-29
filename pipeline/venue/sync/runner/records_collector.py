"""The records layer's collector-evidence family:
touches, evidence saves, progress and consumption
stamps, and the staleness read. records.py re-exports
every name and injects the verbs it calls back."""

import time
from datetime import datetime, timezone

from .foundation import now
from .records_shards import TERMINAL_STATES

# A non-terminal record untouched in this bound reads
# as unattended (collector_stale) — the display bound.
COLLECTOR_STALE_S = 600

save_record = None
load_run_record = None
TERMINAL_PAIR = ()


def stamp_collector(rec: dict, caller: "str | None" = None) -> None:
    """One collector touch: every process working the
    record toward terminal stamps when it touched it
    and, when it knows its name, who it is."""
    rec["collector_at"] = now()
    if caller:
        rec["collector"] = caller


def save_collector_evidence(rec: dict, caller: "str | None" = None) -> dict:
    """The collector's write: attendance stamped, the
    write merges against the standing record — against
    a terminal record the terminal pair holds from the
    standing side. Returns the record as saved."""
    stamp_collector(rec, caller)
    standing = load_run_record(rec["run_id"])
    if standing is None:
        save_record(rec)
        return rec
    if standing.get("state") in TERMINAL_STATES:
        if rec.get("state") == standing.get("state"):
            save_record(rec)
            return rec
        merged = dict(standing)
        for key, value in rec.items():
            if key not in TERMINAL_PAIR:
                merged[key] = value
        stamp_collector(merged, caller)
        save_record(merged)
        return merged
    for key, value in standing.items():
        rec.setdefault(key, value)
    save_record(rec)
    return rec


def progress_units(rec: dict) -> "int | None":
    """The record's progress counter: progress_units when
    stamped, else last_checkpoint_units, else None —
    never 0, so no-signal stays distinct from zero."""
    for key in ("progress_units", "last_checkpoint_units"):
        value = rec.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def stamp_progress(rec: dict, units, *, at: "str | None" = None) -> bool:
    """Advance the record's progress counter to units,
    stamping progress_at with the evidence time. The
    counter is monotonic: a stamp at or below the standing
    counter (a stale reader reporting late) is a no-op
    returning False, as is a non-integer stamp."""
    try:
        units = int(units)
    except (TypeError, ValueError):
        return False
    standing = progress_units(rec)
    if standing is not None and units <= standing:
        return False
    rec["progress_units"] = units
    rec["progress_at"] = at or now()
    return True


def stamp_consumption(rec: dict, note: str, *, collector: "str | None" = None, save: bool = True) -> bool:
    """The consumption stamp pair (collected_at +
    closure_note): first stamp wins, terminal records
    only — delivery points call it, mark_terminal never."""
    if rec.get("state") not in TERMINAL_STATES:
        return False
    if rec.get("collected_at"):
        return False
    rec["collected_at"] = now()
    rec["closure_note"] = note
    if collector:
        rec["collector"] = collector
    if save:
        save_record(rec)
    return True


def collector_stale(rec: dict, at: "float | None" = None) -> bool:
    """Derived, never stored: a non-terminal record is
    collector-stale when its freshest collector stamp
    (collector_at, falling back through last_evidence_at
    to started_at for pre-cure records) is older than
    COLLECTOR_STALE_S. Staleness names ATTENDANCE only —
    the job's truth stays session-side, resolved by a poll."""
    if rec.get("state") in TERMINAL_STATES:
        return False
    stamp = rec.get("collector_at") or rec.get("last_evidence_at") or rec.get("started_at")
    if not stamp:
        return False
    try:
        epoch = datetime.fromisoformat(str(stamp)).timestamp()
    except ValueError:
        return False
    return (time.time() if at is None else at) - epoch > COLLECTOR_STALE_S


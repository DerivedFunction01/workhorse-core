"""The records layer's collector-evidence family,
split from records.py along its seam: the collector's
touches, evidence saves, progress and consumption
stamps, and the staleness read. records.py re-exports
every name and injects the two verbs the family calls
back into the layer (save_record, load_run_record)
after its own definitions, the claims_manifest form.
"""

import time
from datetime import datetime, timezone

from .foundation import now
from .records_shards import TERMINAL_STATES

# A non-terminal record whose collector has not touched
# it in this bound reads as unattended (collector_stale)
# — the display bound; the scheduler's restart sweep
# applies its own longer escalation bound to the stamps.
COLLECTOR_STALE_S = 600

save_record = None
load_run_record = None


def stamp_collector(rec: dict, caller: "str | None" = None) -> None:
    """One collector touch: the launching poll loop, a --poll
    reconcile, a finalize — every process that works the
    record toward its terminal state stamps when it touched
    the record and, when it knows its name, who it is. A
    record frozen after its collector's death (the VM
    restart class) is then self-describing: who was
    collecting, and when they stopped."""
    rec["collector_at"] = now()
    if caller:
        rec["collector"] = caller


def save_collector_evidence(rec: dict, caller: "str | None" = None) -> dict:
    """The collector's write, replacing the bare save at
    every collector/finalize write path: attendance is
    stamped (stamp_collector) and the write MERGES
    against the standing record instead of replacing it,
    so a collector carrying a stale in-memory dict —
    loaded before a settle landed, or before another
    writer's stamp — cannot displace what it never saw.
    Against a standing terminal record, the writer's
    evidence lands on the standing record with the
    terminal pair (TERMINAL_PAIR) held from the standing
    side — the post-terminal landing the write layer's
    guard names — and the merged record is what saves
    (a same-state terminal write, which the guard
    passes). Against a live record, fields the writer's
    dict lacks are preserved from the standing side.
    Returns the record as saved."""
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
    stamped, else the legacy checkpoint-units stamp the
    poll legs write (last_checkpoint_units), else None —
    a record that has never reported progress reads None,
    never 0, so "no progress signal" stays distinguishable
    from "progress at zero"."""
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
    """The consumption stamp pair: collected_at + closure_note.

    Distinct from stamp_collector (attendance): a terminal
    record is consumed when its verdict or outputs are
    delivered to / collected by the caller that owns it —
    a poll returning the verdict, a finalize returning its
    result, a dispatch handing its launch failure to the
    launching caller. Terminal is not consumed (the
    supervision measure's own rule: the collector's stamp
    is the recording, and recording is not consumption), so
    mark_terminal never calls this; the delivery points do.

    First stamp wins: a record already carrying collected_at
    is a no-op returning False, so every delivery point may
    call it without coordinating with the others. Stamps
    only a terminal record — a non-terminal record has no
    verdict to consume yet. The note names the consumption
    evidence (who consumed, what landed or was acted on)."""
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


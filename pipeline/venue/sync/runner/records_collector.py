"""The records layer's collector-evidence family:
touches, evidence saves, progress and consumption
stamps, and the staleness read. records.py re-exports
every name and injects the verbs it calls back."""

import json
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
    write merges against the standing record. Returns
    the record as saved."""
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
    stamping progress_at. Monotonic: a stamp at or below
    the standing counter is a no-op returning False."""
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


def settle_from_bucket(rec: dict, backend=None, retries: int = 2, sleep=time.sleep):
    """The bucket rendezvous' record-side settle leg
    (venue-refresh Step 5, challenge surviving form):
    read the run's marker and catalog through the
    adapter verbs — a direct get of the marker object,
    never a listing — and stamp the bucket face onto
    the record. Returns the marker dict when one
    stands, else None. A rate-limited read retries on
    the refusal's stated reset (bounded), then degrades
    with the stamp on the record; an absent adapter
    degrades the same way. No venue exec rides this
    read."""
    from . import bucket as _bucket_mod

    stamp = rec.get("results") or {}
    prefix = stamp.get("prefix") if isinstance(stamp, dict) else None
    if not prefix:
        return None
    if backend is None:
        backend = _bucket_mod.load_backend()
    if backend is None:
        _bucket_mod.stamp_route_degradation(
            rec, route="bucket", reason="adapter-absent", fallback_route="pull")
        save_collector_evidence(rec, rec.get("caller"))
        return None
    marker = None
    catalog = None
    for attempt in range(retries + 1):
        try:
            marker = backend.read_marker(prefix)
            raw = backend.read_output(prefix, _bucket_mod.CATALOG_NAME)
            if raw is not None:
                try:
                    parsed = json.loads(raw)
                    catalog = parsed if isinstance(parsed, dict) else None
                except ValueError:
                    catalog = None
            break
        except _bucket_mod.BucketUnavailable as exc:
            if exc.reason == "rate-limited" and attempt < retries:
                sleep(exc.reset_s if exc.reset_s is not None else 5 * (attempt + 1))
                continue
            _bucket_mod.stamp_route_degradation(
                rec, route="bucket", reason=exc.reason,
                fallback_route="pull", reset_s=exc.reset_s)
            save_collector_evidence(rec, rec.get("caller"))
            return None
    rec["bucket_face"] = {
        "prefix": prefix,
        "marker": marker,
        "catalog_state": catalog.get("state") if catalog else None,
        "read_at": now(),
    }
    save_collector_evidence(rec, rec.get("caller"))
    return marker


def bucket_heartbeat_stale(rec: dict, backend, at: "float | None" = None) -> bool:
    """The rendezvous' death read: the run's heartbeat
    object is stale past the write-off clock (the
    standing 900 s machinery's bound), read by a direct
    get. No heartbeat object at all is not staleness —
    the write-off clock runs from the record's own
    stamps in that case, as it does for every route."""
    from . import bucket as _bucket_mod
    from .records_face import WRITE_OFF_CLOCK_S

    stamp = rec.get("results") or {}
    prefix = stamp.get("prefix") if isinstance(stamp, dict) else None
    if not prefix or backend is None:
        return False
    raw = backend.read_output(prefix, _bucket_mod.HEARTBEAT_NAME)
    if raw is None:
        return False
    try:
        heartbeat = json.loads(raw)
        epoch = datetime.fromisoformat(str(heartbeat["at"])).timestamp()
    except (ValueError, KeyError, TypeError):
        return False
    return (time.time() if at is None else at) - epoch > WRITE_OFF_CLOCK_S


def collector_stale(rec: dict, at: "float | None" = None) -> bool:
    """Derived, never stored: a non-terminal record is
    collector-stale when its freshest collector stamp is
    older than COLLECTOR_STALE_S (attendance only)."""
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


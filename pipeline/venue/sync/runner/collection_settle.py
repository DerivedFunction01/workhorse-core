#!/usr/bin/env python3
"""The stale collection-hold settle. A record in a
collection hold (collection_pending non-empty) is
non-terminal by design while a live poller retries the
pull — the foreground poller bounds its own hold and
closes with the failure named. A record whose poller
died mid-hold has no such driver: the hold's retry
depends on a poll arriving, the standing collector owes
only detached records, and the never-evidenced pass
cannot see an evidenced record — so the record stands
polling forever over a finished payload (specimen: a
battery run whose misplaced pull mismatched a stale
probe, five of six outputs collected, the successor run
completed and landed around it, and the record's face
still frozen at polling a sweep later).

The settle is decidable from the record's own stamps:
the hold has stood past the foreground hold bound
(VENUE_RUN_COLLECTION_HOLD_S, default 900) AND no
collector has touched the record inside that bound —
a live hold retries on its poll cadence and stamps its
collector each pass, so a fresh collector stamp is the
live hold's own alibi. Each candidate (stalest hold
first, capped per pass) is driven through one poll with
the hold declined: the poll re-reads the session and
retries the pull on fresh probes — a residue settled
since the stale probe collects at its settled size and
the record closes clean — and only a residue that still
cannot collect closes with the collection failure named
on the record, apart from the payload's outcome. Local
records are out of this pass: their reconcile is the
local leg's own every-read path. The pass rides the
standing collector's reap cycle (sweep.collect_stale_
detached) and is per-record non-raising, like every
settle on that heartbeat.
"""

import contextlib
import io
import json
from datetime import datetime, timezone

from .foundation import RUNS, env
from .records import TERMINAL_STATES, load_run_record


def _store_records():
    """Every record the pass reads, from the active
    backend: the wrapper's iteration under the database,
    else the store's files in name order, unreadable skipped."""
    from . import records_store
    if records_store.backend() == "db":
        yield from records_store.iter_records()
        return
    if not RUNS.exists():
        return
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(rec, dict):
            yield rec


def _hold_bound_s() -> int:
    try:
        return int(env.get("VENUE_RUN_COLLECTION_HOLD_S") or "900")
    except (TypeError, ValueError):
        return 900


def _stamp_age_s(rec: dict, key: str) -> float | None:
    raw = rec.get(key)
    if not raw:
        return None
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(raw))).total_seconds()
    except ValueError:
        return None


def settle_stale_collection_holds(max_records: int | None = None) -> list[dict]:
    """One bounded settle pass over stale collection
    holds; returns a finding per record the pass closed."""
    from .sweep import COLLECTOR_CALLER, COLLECT_PASS_MAX  # lazy: sweep imports this module
    from .verbs import poll_run  # lazy: verbs imports sweep

    cap = COLLECT_PASS_MAX if max_records is None else max_records
    bound = _hold_bound_s()
    candidates = []
    for rec in _store_records():
        if rec.get("state") in TERMINAL_STATES:
            continue
        if rec.get("venue") == "local":
            continue
        if not rec.get("collection_pending"):
            continue
        hold_age = _stamp_age_s(rec, "collection_since")
        if hold_age is None or hold_age <= bound:
            continue
        touched_age = _stamp_age_s(rec, "collector_at")
        if touched_age is None:
            touched_age = _stamp_age_s(rec, "last_evidence_at")
        if touched_age is not None and touched_age <= bound:
            continue
        candidates.append((hold_age, rec))
    candidates.sort(key=lambda pair: -pair[0])
    findings = []
    previous_caller = env.get("VENUE_CALLER")
    env.put("VENUE_CALLER", COLLECTOR_CALLER)
    try:
        for _age, rec in candidates[:cap]:
            run_id = str(rec.get("run_id"))
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    poll_run(run_id, decline_hold=True)
            except Exception:  # noqa: BLE001 — per-record isolation
                continue
            after = load_run_record(run_id)
            if after is None:
                continue
            if after.get("state") in TERMINAL_STATES:
                findings.append({
                    "run_id": run_id,
                    "job": rec.get("job"),
                    "action": f"stale collection hold settled by the standing collector: hold stood {int(_age // 60)} min past its bound with no collector activity; one decline-hold poll closed the record {after['state']} (collection residue named on the record: {after.get('collection_failed') or 'none — the residue collected on the settle poll'})",
                })
    finally:
        if previous_caller is None:
            env.unset("VENUE_CALLER")
        else:
            env.put("VENUE_CALLER", previous_caller)
    return findings

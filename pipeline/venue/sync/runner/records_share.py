#!/usr/bin/env python3
"""The record store's co-tenancy reading: the workers
already committed on one venue binding, summed from the
standing records. Split from records.py in its own
records_* family form (records_face, records_shards,
records_history) — the store module stands at the file
cap and this reading is its own seam: births price
their parallelism share against it (venue_actuate.
share_for's division), and the store is the runner's
own, so the reading is fresh at every birth even when
the sampler's venue-state file is stale.
"""

import json
from pathlib import Path

from . import records_store
from .outcome import TERMINAL_STATES


def live_share_census(runs_dir, *, target=None, session=None, exclude_run_id=None) -> dict:
    """The co-tenancy census on one venue binding:
    {workers, stamped, unstamped, unreadable, tenants,
    claiming} over the
    store's non-terminal, non-held records on the binding
    (a target names a local host; a session names a Colab
    assignment — a record carrying a target is matched on
    it, else on its session). Held records hold no
    workers — they have not launched; terminal records
    have released theirs. The counts beside the sum are
    the exactness evidence a birth prices against: a live
    record with no numeric share stamp (unstamped), or a
    record file that cannot be read at all (unreadable),
    is tenancy the sum cannot see — the census names it
    instead of folding it into a silent zero, and the
    birth falls back to the conservative chunked share
    while any stands (venue_actuate.share_for)."""
    if records_store.backend() == "db":
        return records_store.default_store().share_census(
            target=target, session=session,
            exclude_run_id=exclude_run_id)
    census = {"workers": 0, "stamped": 0, "unstamped": 0, "unreadable": 0,
              "tenants": 0, "claiming": 0}
    runs_dir = Path(runs_dir)
    if not runs_dir.exists():
        return census
    for path in runs_dir.glob("*.json"):
        try:
            rec = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            census["unreadable"] += 1
            continue
        if not isinstance(rec, dict):
            census["unreadable"] += 1
            continue
        if rec.get("state") in TERMINAL_STATES or rec.get("state") == "held":
            continue
        if exclude_run_id is not None and rec.get("run_id") == exclude_run_id:
            continue
        if target is not None and rec.get("target") is not None:
            if rec.get("target") != target:
                continue
        elif session is not None:
            if rec.get("session") != session:
                continue
        elif target is not None:
            continue
        workers = (rec.get("share") or {}).get("workers")
        if isinstance(workers, (int, float)) and workers > 0:
            census["workers"] += int(workers)
            census["stamped"] += 1
        else:
            census["unstamped"] += 1
        census["tenants"] += 1
        if rec.get("state") == "claiming":
            census["claiming"] += 1
    return census


def live_share_workers(runs_dir, *, target=None, session=None, exclude_run_id=None) -> int:
    """The workers already committed on one venue binding:
    the census's summed share.workers (live_share_census,
    whose counts carry the reading's exactness)."""
    return live_share_census(
        runs_dir, target=target, session=session, exclude_run_id=exclude_run_id)["workers"]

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

from .outcome import TERMINAL_STATES


def live_share_workers(runs_dir, *, target=None, session=None, exclude_run_id=None) -> int:
    """The workers already committed on one venue binding:
    the sum of share.workers over the store's non-terminal,
    non-held records on that binding (a target names a local
    host; a session names a Colab assignment — a record
    carrying a target is matched on it, else on its
    session). Held records hold no workers — they have not
    launched; terminal records have released theirs.
    Unreadable records and unparsed shares count as zero:
    a birth prices on the evidence the store can actually
    show."""
    total = 0
    runs_dir = Path(runs_dir)
    if not runs_dir.exists():
        return 0
    for path in runs_dir.glob("*.json"):
        try:
            rec = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rec, dict):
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
            total += int(workers)
    return total

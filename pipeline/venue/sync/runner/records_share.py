#!/usr/bin/env python3
"""The record store's co-tenancy reading, split from
records.py in its records_* family form: births price
their parallelism share against it (venue_actuate.
share_for's division), fresh at every birth.
"""

import json
from pathlib import Path

from .outcome import TERMINAL_STATES


def live_share_census(runs_dir, *, target=None, session=None, exclude_run_id=None) -> dict:
    """The co-tenancy census on one venue binding:
    {workers, stamped, unstamped, unreadable, tenants,
    claiming} over its non-terminal, non-held records."""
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

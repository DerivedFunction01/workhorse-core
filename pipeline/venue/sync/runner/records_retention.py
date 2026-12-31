#!/usr/bin/env python3
"""Run-record retention: the age-and-count cap the
records store's maintenance verb enforces.

Only terminal rows are removable, and a row's satellite
rows (children, lists, residue, events) leave with it.
Non-terminal rows are never removed, so a store whose
live set alone exceeds the count cap reports the excess
standing rather than dropping live records.

The pass reads only the columns it decides on, streamed
from the store: run id, state, and the two stamps. Whole
records are never assembled here.
"""

import time
from datetime import datetime, timezone

from .records_shards import TERMINAL_STATES

RETENTION_MAX_AGE_DAYS = 30
RETENTION_MAX_RUNS = 5000

_SATELLITE_TABLES = ("run_children", "run_lists", "run_residue", "events")


def _stamp_epoch(finished_at, started_at) -> "float | None":
    """A row's retention stamp as epoch seconds: its
    finish stamp, else its start stamp, else None."""
    for value in (finished_at, started_at):
        if not value:
            continue
        try:
            when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when.timestamp()
    return None


def enforce_retention(store, *, max_age_days=RETENTION_MAX_AGE_DAYS,
                      max_runs=RETENTION_MAX_RUNS, now_epoch=None) -> dict:
    """Enforce the cap on one store: terminal rows past
    the age bound leave first, then the oldest terminal
    rows until the count cap holds. Returns the removed
    and standing counts with the caps applied."""
    from . import records_store

    now_epoch = time.time() if now_epoch is None else now_epoch
    age_cutoff = now_epoch - max_age_days * 86400
    marks = ",".join("?" for _ in TERMINAL_STATES)
    total = 0
    removable = []
    terminal = []
    conn = store._ro()
    if conn is None:
        return {"removed": 0, "kept": 0,
                "max_age_days": max_age_days, "max_runs": max_runs}
    try:
        total = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        rows = conn.execute(
            "SELECT run_id, finished_at, started_at FROM runs "
            f"WHERE state IN ({marks})", tuple(TERMINAL_STATES))
        for run_id, finished_at, started_at in rows:
            epoch = _stamp_epoch(finished_at, started_at)
            if epoch is not None and epoch < age_cutoff:
                removable.append(run_id)
            else:
                terminal.append((epoch or 0.0, run_id))
    finally:
        conn.close()
    excess = total - len(removable) - max_runs
    if excess > 0:
        terminal.sort()
        removable.extend(run_id for _, run_id in terminal[:excess])

    def _attempt():
        conn = records_store.connect(store.db_path)
        try:
            with records_store._tx(conn):
                for run_id in removable:
                    conn.execute(
                        "DELETE FROM runs WHERE run_id = ?", (run_id,))
                    for table in _SATELLITE_TABLES:
                        conn.execute(
                            f"DELETE FROM {table} WHERE run_id = ?",
                            (run_id,))
        finally:
            conn.close()

    if removable:
        store._mutate(_attempt)
    return {"removed": len(removable),
            "kept": total - len(removable),
            "max_age_days": max_age_days, "max_runs": max_runs}

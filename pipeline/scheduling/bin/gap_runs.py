#!/usr/bin/env python3
"""The overview's run-record population: one store-aware
read shared by the runs measure and the session tenant
census.

The runner's live store is the SQLite runs database
beside the runs directory: when it exists and the runs
directory has not been written since the database was,
the population is read from the store — the runs table's
typed columns, its child tables for the stable nested
shapes, its list table, and its residue table for the
rest, reassembled into the record dicts the file form
carries. A file-backend writer (the soak rollback form)
touches the directory on every birth, so a directory
fresher than the database means the per-run JSON files
are the current population and they are the source. An
unreadable database, or one with no runs table, falls
back to the files the same way: the store's absence is
never a pass failure.

Each record rides with its source: the file's path on
the file form, the database's path on the store form —
the flagged entries name where their record came from.
"""

import json
import sqlite3
from pathlib import Path

# The store's boolean columns (records_store.BOOL_COLS,
# their home): reassembled as booleans, as the file
# form's records carry them.
_BOOL_COLS = ("resumed", "collection_failed", "sealed")

# The store's share columns (records_store.SHARE_COLS,
# their home): folded back into the record's share dict.
_SHARE_COLS = {"workers": "share_workers", "basis": "share_basis",
               "free_fraction": "share_free_fraction"}


def _store_records(db_path):
    """Assembled record dicts from the runs store, in
    run_id order, or None when it cannot be read as one
    (unreadable, or a table missing): the caller falls
    back to the file population."""
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY run_id").fetchall()
            children = conn.execute(
                "SELECT run_id, kind, key, value"
                " FROM run_children").fetchall()
            lists = conn.execute(
                "SELECT run_id, kind, idx, value FROM run_lists"
                " ORDER BY run_id, kind, idx").fetchall()
            residue = conn.execute(
                "SELECT run_id, key, value FROM run_residue"
            ).fetchall()
        finally:
            conn.close()
        by_id = {}
        ordered = []
        for row in rows:
            keys = row.keys()
            nulls = set(json.loads(row["null_keys"])) \
                if "null_keys" in keys else set()
            rec = {"run_id": row["run_id"]}
            share = {}
            for col in keys:
                if col in ("run_id", "null_keys") \
                        or col in _SHARE_COLS.values():
                    continue
                value = row[col]
                if value is not None:
                    rec[col] = bool(value) \
                        if col in _BOOL_COLS else value
                elif col in nulls:
                    rec[col] = None
            for key, col in _SHARE_COLS.items():
                if col in keys and row[col] is not None:
                    share[key] = row[col]
                elif f"share.{key}" in nulls:
                    share[key] = None
            if share:
                rec["share"] = share
            by_id[rec["run_id"]] = rec
            ordered.append(rec)
        for row in children:
            rec = by_id.get(row["run_id"])
            if rec is not None:
                rec.setdefault(row["kind"], {})[row["key"]] = \
                    json.loads(row["value"])
        for row in lists:
            rec = by_id.get(row["run_id"])
            if rec is not None:
                rec.setdefault(row["kind"], []).append(
                    json.loads(row["value"]))
        for row in residue:
            rec = by_id.get(row["run_id"])
            if rec is not None:
                rec[row["key"]] = json.loads(row["value"])
        return ordered
    except (OSError, sqlite3.Error, ValueError, TypeError,
            KeyError):
        return None


def records(runs_dir):
    """(record, source) pairs over the run-record
    population for runs_dir: the store's records when
    the store is the live source for the directory, else
    its per-run JSON files in name order, an unreadable
    file skipped as the measures have always skipped
    it."""
    runs_dir = Path(runs_dir)
    db_path = runs_dir.parent / "runs.db"
    try:
        stale_dir = runs_dir.stat().st_mtime_ns \
            <= db_path.stat().st_mtime_ns
    except OSError:
        stale_dir = False
    if stale_dir:
        stored = _store_records(db_path)
        if stored is not None:
            return [(rec, str(db_path)) for rec in stored]
    pairs = []
    for path in sorted(runs_dir.glob("*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                rec = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        pairs.append((rec, str(path)))
    return pairs

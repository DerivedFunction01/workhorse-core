#!/usr/bin/env python3
"""The overview's run-record population: one store-only read shared by the runs measure and the session tenant census.
The only source is the runner's live SQLite runs database at the venue results root: runs table typed columns, child tables for stable nested shapes, list table, and residue table for the rest, reassembled into record dicts. There is no file fallback.
A missing, unreadable, or runs-table-less store raises RunsStoreError: a pass that cannot read the store of record fails loud, never silently measures a stale tree.
Each record rides with its source, the database path, which flagged entries name.
"""

import json
import sqlite3
from pathlib import Path


class RunsStoreError(Exception):
    """The runs store cannot be read as the store of
    record: missing, unreadable, or a table absent. The
    overview surfaces it as its store-defect exit."""


# The store's boolean columns (records_store.BOOL_COLS,
# their home): reassembled as booleans, the form the
# measures read.
_BOOL_COLS = ("resumed", "collection_failed", "sealed")

# The store's share columns (records_store.SHARE_COLS,
# their home): folded back into the record's share dict.
_SHARE_COLS = {"workers": "share_workers", "basis": "share_basis",
               "free_fraction": "share_free_fraction"}


def _store_records(db_path):
    """Assembled record dicts from the runs store, in run_id order, streamed: the runs cursor is read row by row and each run's child, list, and residue rows are read by bounded per-run queries; no table is materialized whole.
    Any failure to read the store as the store of record raises RunsStoreError naming the cause."""
    if not Path(db_path).is_file():
        raise RunsStoreError(
            f"runs store missing: {db_path}")
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            runs = conn.execute(
                "SELECT * FROM runs ORDER BY run_id")
            for row in runs:
                run_id = row["run_id"]
                keys = row.keys()
                nulls = set(json.loads(row["null_keys"])) \
                    if "null_keys" in keys else set()
                rec = {"run_id": run_id}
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
                for crow in conn.execute(
                        "SELECT kind, key, value FROM run_children"
                        " WHERE run_id = ?", (run_id,)):
                    rec.setdefault(crow["kind"], {})[crow["key"]] = \
                        json.loads(crow["value"])
                for lrow in conn.execute(
                        "SELECT kind, value FROM run_lists"
                        " WHERE run_id = ? ORDER BY kind, idx",
                        (run_id,)):
                    rec.setdefault(lrow["kind"], []).append(
                        json.loads(lrow["value"]))
                for rrow in conn.execute(
                        "SELECT key, value FROM run_residue"
                        " WHERE run_id = ?", (run_id,)):
                    rec[rrow["key"]] = json.loads(rrow["value"])
                yield rec
        finally:
            conn.close()
    except (OSError, sqlite3.Error, ValueError, TypeError,
            KeyError) as exc:
        raise RunsStoreError(
            f"runs store unreadable: {db_path}: {exc}"
        ) from exc


def records(db_path):
    """(record, source) pairs over the run-record population, from the SQLite runs database at db_path, in run_id order. The store is the only source; its absence is a RunsStoreError, never an empty population."""
    for rec in _store_records(db_path):
        yield rec, str(db_path)

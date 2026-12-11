"""Attention items: per-item reads and writes.

One slice of lib/attention: get by id, list by
triage/handle/kind, upsert with version-CAS, settle, and
archive. No whole-dataset load anywhere in this API.
Archived is orthogonal to the record: triage=done rows
carry archived=1 and never appear in live list reads
unless explicitly requested.
"""
from pathlib import Path

from .constants import ITEM_KINDS, TRIAGE_STATES, AttentionError
from .store import _check_version, _tx, connect, connect_readonly, dump_record, load_record, stamp


def item_dict(row) -> dict:
    out = load_record(row["record"]) or {}
    out["id"] = row["id"]
    out["archived"] = bool(row["archived"])
    out["archived_at"] = row["archived_at"]
    out["version"] = row["version"]
    return out


def _row(conn, item_id):
    row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise AttentionError(f"unknown item: {item_id}")
    return row


def get_item(db_path, item_id):
    if not Path(db_path).is_file():
        raise AttentionError(f"attention store not initialized: {db_path}")
    conn = connect_readonly(db_path)
    try:
        return item_dict(_row(conn, item_id))
    finally:
        conn.close()


def list_items(db_path, *, triage=None, handle=None, kind=None, archived=None, include_archived=False):
    if not Path(db_path).is_file():
        return []
    if archived is None and not include_archived:
        archived = False
    conn = connect_readonly(db_path)
    try:
        sql, args = "SELECT * FROM items", []
        where = []
        if archived is not None:
            where.append("archived = ?"); args.append(1 if archived else 0)
        if triage is not None:
            where.append("triage = ?"); args.append(triage)
        if handle is not None:
            where.append("handle = ?"); args.append(handle)
        if kind is not None:
            where.append("kind = ?"); args.append(kind)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id"
        return [item_dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def upsert_item(db_path, record, *, expect_version=None):
    record = dict(record)
    item_id = record.get("id")
    if not item_id:
        raise AttentionError("item requires an id")
    if record.get("kind") is not None and record["kind"] not in ITEM_KINDS:
        raise AttentionError(f"kind must be one of {ITEM_KINDS}")
    if record.get("triage") is not None and record["triage"] not in TRIAGE_STATES:
        raise AttentionError(f"triage must be one of {TRIAGE_STATES}")
    archived = record.pop("archived", None)
    record.pop("version", None)
    archived_at = record.pop("archived_at", None)
    if archived is None:
        archived = record.get("triage") == "done"
    if archived and not archived_at:
        archived_at = stamp()
    if not archived:
        archived_at = None
    conn = connect(db_path, create=True)
    try:
        with _tx(conn):
            existing = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            if existing is None:
                if expect_version is not None:
                    raise AttentionError(f"unknown item: {item_id}")
                version = 1
            else:
                _check_version(existing, expect_version, item_id)
                version = existing["version"] + 1
            conn.execute(
                "INSERT INTO items (id, handle, kind, triage, status_code, due_at, waiting_since, archived, archived_at, version, record)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET handle=excluded.handle, kind=excluded.kind, triage=excluded.triage,"
                " status_code=excluded.status_code, due_at=excluded.due_at, waiting_since=excluded.waiting_since,"
                " archived=excluded.archived, archived_at=excluded.archived_at, version=excluded.version, record=excluded.record",
                (item_id, record.get("handle"), record.get("kind"), record.get("triage"), record.get("status_code"),
                 record.get("due_at"), record.get("waiting_since"), 1 if archived else 0, archived_at, version, dump_record(record)))
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return item_dict(row)
    finally:
        conn.close()


def settle_item(db_path, item_id, *, expect_version=None, reason=None):
    conn = connect(db_path)
    try:
        with _tx(conn):
            row = _row(conn, item_id)
            _check_version(row, expect_version, item_id)
            record = load_record(row["record"]) or {}
            record["triage"] = "done"
            record["status_code"] = None
            record["due_at"] = None
            if reason is not None:
                record["settled_reason"] = reason
            at = stamp()
            conn.execute("UPDATE items SET triage='done', status_code=NULL, due_at=NULL, archived=1, archived_at=?, version=version+1, record=? WHERE id=?",
                         (at, dump_record(record), item_id))
        return item_dict(_row(conn, item_id))
    finally:
        conn.close()


def archive_item(db_path, item_id, *, expect_version=None):
    conn = connect(db_path)
    try:
        with _tx(conn):
            row = _row(conn, item_id)
            _check_version(row, expect_version, item_id)
            conn.execute("UPDATE items SET archived=1, archived_at=?, version=version+1 WHERE id=?", (stamp(), item_id))
        return item_dict(_row(conn, item_id))
    finally:
        conn.close()

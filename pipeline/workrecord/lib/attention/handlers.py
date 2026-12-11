"""Attention handlers: handler rows, status, freshness.

One slice of lib/attention: the data layer for the B3
handler registry + freshness API - handlers,
handler_status (dict by handle), handler_freshness
(dict by handle), and the freshness registry vocabulary
(carried as a shape row named 'freshness').
"""
from pathlib import Path

from .constants import AttentionError
from .store import _tx, connect, connect_readonly, dump_record, load_record


def _get_one(db_path, table, key_col, key):
    if not Path(db_path).is_file():
        return None
    conn = connect_readonly(db_path)
    try:
        row = conn.execute(f"SELECT record FROM {table} WHERE {key_col} = ?", (key,)).fetchone()
        return load_record(row["record"]) if row else None
    finally:
        conn.close()


def _list(db_path, table):
    if not Path(db_path).is_file():
        return []
    conn = connect_readonly(db_path)
    try:
        return [load_record(r["record"]) for r in conn.execute(f"SELECT record FROM {table} ORDER BY 1")]
    finally:
        conn.close()


def _put(db_path, sql, args):
    conn = connect(db_path, create=True)
    try:
        with _tx(conn):
            conn.execute(sql, args)
    finally:
        conn.close()


def put_handler(db_path, record):
    record = dict(record)
    handle = record.get("handle")
    if not handle:
        raise AttentionError("handler requires a handle")
    retired = 1 if record.get("retired") else 0
    _put(db_path, "INSERT INTO handlers (handle, retired, record) VALUES (?, ?, ?) ON CONFLICT(handle) DO UPDATE SET retired=excluded.retired, record=excluded.record",
         (handle, retired, dump_record(record)))
    return record


def get_handler(db_path, handle):
    return _get_one(db_path, "handlers", "handle", handle)


def list_handlers(db_path):
    return _list(db_path, "handlers")


def put_handler_status(db_path, handle, record):
    _put(db_path, "INSERT INTO handler_status (handle, record) VALUES (?, ?) ON CONFLICT(handle) DO UPDATE SET record=excluded.record",
         (handle, dump_record(dict(record))))
    return dict(record)


def get_handler_status(db_path, handle):
    return _get_one(db_path, "handler_status", "handle", handle)


def list_handler_status(db_path):
    if not Path(db_path).is_file():
        return {}
    conn = connect_readonly(db_path)
    try:
        return {r["handle"]: load_record(r["record"]) for r in conn.execute("SELECT handle, record FROM handler_status ORDER BY handle")}
    finally:
        conn.close()


def put_handler_freshness(db_path, handle, record):
    record = dict(record)
    _put(db_path, "INSERT INTO handler_freshness (handle, verdict, record) VALUES (?, ?, ?) ON CONFLICT(handle) DO UPDATE SET verdict=excluded.verdict, record=excluded.record",
         (handle, record.get("verdict"), dump_record(record)))
    return record


def get_handler_freshness(db_path, handle):
    return _get_one(db_path, "handler_freshness", "handle", handle)


def list_handler_freshness(db_path):
    if not Path(db_path).is_file():
        return {}
    conn = connect_readonly(db_path)
    try:
        return {r["handle"]: load_record(r["record"]) for r in conn.execute("SELECT handle, record FROM handler_freshness ORDER BY handle")}
    finally:
        conn.close()

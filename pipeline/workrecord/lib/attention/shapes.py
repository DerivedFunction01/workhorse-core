"""Attention shapes and kv: single-row snapshots.

One slice of lib/attention: the shapestore idiom inside
the same DB - put_shape/get_shape for digest_assembly,
presence, and every measure snapshot (one row per name,
replaced per pass), owner_actions (append-only audit),
and the kv table for the small dict/scalar keys.
Payloads ride as JSON bytes; a bytes payload is stored
verbatim and returned unparsed as payload_bytes only.
"""
import json
from pathlib import Path

from .constants import AttentionError
from .store import _tx, connect, connect_readonly, dump_record, load_record, stamp


def _encode(payload):
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload)
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")


def _decode(raw):
    if raw is None:
        return None
    try:
        return json.loads(bytes(raw).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def put_shape(db_path, name, payload, *, assembled_at=None, fingerprint=None):
    conn = connect(db_path, create=True)
    try:
        with _tx(conn):
            conn.execute("INSERT INTO shapes (name, payload, assembled_at, fingerprint, stored_at) VALUES (?, ?, ?, ?, ?)"
                         " ON CONFLICT(name) DO UPDATE SET payload=excluded.payload, assembled_at=excluded.assembled_at, fingerprint=excluded.fingerprint, stored_at=excluded.stored_at",
                         (name, _encode(payload), assembled_at, fingerprint, stamp()))
    finally:
        conn.close()
    return get_shape(db_path, name)


def get_shape(db_path, name):
    if not Path(db_path).is_file():
        return None
    conn = connect_readonly(db_path)
    try:
        row = conn.execute("SELECT * FROM shapes WHERE name=?", (name,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return {"name": row["name"], "payload": _decode(row["payload"]), "payload_bytes": bytes(row["payload"]) if row["payload"] is not None else None,
            "assembled_at": row["assembled_at"], "fingerprint": row["fingerprint"], "stored_at": row["stored_at"]}


def list_shape_names(db_path):
    if not Path(db_path).is_file():
        return []
    conn = connect_readonly(db_path)
    try:
        return [r["name"] for r in conn.execute("SELECT name FROM shapes ORDER BY name")]
    finally:
        conn.close()


def append_owner_action(db_path, record):
    record = dict(record)
    if not record.get("id"):
        raise AttentionError("owner_action requires an id")
    conn = connect(db_path, create=True)
    try:
        with _tx(conn):
            conn.execute("INSERT INTO owner_actions (id, at, handle, item_id, record) VALUES (?, ?, ?, ?, ?)",
                         (record["id"], record.get("at"), record.get("handle"), record.get("item_id"), dump_record(record)))
    finally:
        conn.close()
    return record


def list_owner_actions(db_path):
    if not Path(db_path).is_file():
        return []
    conn = connect_readonly(db_path)
    try:
        return [load_record(r["record"]) for r in conn.execute("SELECT record FROM owner_actions ORDER BY id")]
    finally:
        conn.close()


def put_kv(db_path, key, value):
    conn = connect(db_path, create=True)
    try:
        with _tx(conn):
            conn.execute("INSERT INTO kv (key, record) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET record=excluded.record",
                         (key, dump_record(value)))
    finally:
        conn.close()
    return value


def get_kv(db_path, key):
    if not Path(db_path).is_file():
        return None
    conn = connect_readonly(db_path)
    try:
        row = conn.execute("SELECT record FROM kv WHERE key=?", (key,)).fetchone()
        return load_record(row["record"]) if row else None
    finally:
        conn.close()


def list_kv(db_path):
    if not Path(db_path).is_file():
        return {}
    conn = connect_readonly(db_path)
    try:
        return {r["key"]: load_record(r["record"]) for r in conn.execute("SELECT key, record FROM kv ORDER BY key")}
    finally:
        conn.close()

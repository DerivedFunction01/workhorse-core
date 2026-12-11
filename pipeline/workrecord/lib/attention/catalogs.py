"""Attention catalogs: reference rows and programs.

One slice of lib/attention: rules, status_codes, fields,
wait_classes, templates, item_kinds, action_rules, and
programs - all in the catalogs table keyed by
(kind, id). Stored rows are operator data: put replaces
one row, replace_catalog replaces one kind whole, and
nothing here re-seeds over stored rows.

This module is also the vocabulary's home for consumers
that used to read the seed state out of the retired
file store (the workbench feeds document's status
vocabulary): `status_codes` serves the stored rows,
falling back to the seed rows only when the store
carries none — the seed file stays the provenance for a
fresh store (census B1), never a live read path.
"""
import json
from pathlib import Path

from ..paths import PIPELINE_ROOT
from .constants import CATALOG_ID_FIELDS, AttentionError
from .store import _tx, connect, connect_readonly, dump_record, load_record

SEEDS_PATH = PIPELINE_ROOT / "attention" / "attstore_seeds.json"


def seed_rows(kind):
    """The seed rows for one catalog kind, from the
    seed file that provisions a fresh store."""
    if kind not in CATALOG_ID_FIELDS:
        raise AttentionError(f"unknown catalog kind: {kind}")
    try:
        data = json.loads(SEEDS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get(kind)
    return rows if isinstance(rows, list) else []


def status_codes(db_path):
    """The status vocabulary: the stored catalog rows,
    or the seed rows when the store carries none."""
    rows = list_catalog(db_path, "status_codes")
    return rows if rows else seed_rows("status_codes")


def catalog_id(kind, record):
    field = CATALOG_ID_FIELDS.get(kind)
    if field is None:
        raise AttentionError(f"unknown catalog kind: {kind}")
    value = record.get(field)
    if value is None:
        raise AttentionError(f"catalog {kind} row requires {field}")
    return str(value)


def put_catalog_row(db_path, kind, record):
    record = dict(record)
    row_id = catalog_id(kind, record)
    conn = connect(db_path, create=True)
    try:
        with _tx(conn):
            conn.execute("INSERT INTO catalogs (kind, id, record) VALUES (?, ?, ?) ON CONFLICT(kind, id) DO UPDATE SET record=excluded.record",
                         (kind, row_id, dump_record(record)))
    finally:
        conn.close()
    return record


def get_catalog_row(db_path, kind, row_id):
    if kind not in CATALOG_ID_FIELDS:
        raise AttentionError(f"unknown catalog kind: {kind}")
    if not Path(db_path).is_file():
        return None
    conn = connect_readonly(db_path)
    try:
        row = conn.execute("SELECT record FROM catalogs WHERE kind=? AND id=?", (kind, str(row_id))).fetchone()
        return load_record(row["record"]) if row else None
    finally:
        conn.close()


def list_catalog(db_path, kind):
    if kind not in CATALOG_ID_FIELDS:
        raise AttentionError(f"unknown catalog kind: {kind}")
    if not Path(db_path).is_file():
        return []
    conn = connect_readonly(db_path)
    try:
        return [load_record(r["record"]) for r in conn.execute("SELECT record FROM catalogs WHERE kind=? ORDER BY id", (kind,))]
    finally:
        conn.close()


def replace_catalog(db_path, kind, rows):
    if kind not in CATALOG_ID_FIELDS:
        raise AttentionError(f"unknown catalog kind: {kind}")
    rows = [dict(r) for r in rows]
    ids = [catalog_id(kind, r) for r in rows]
    conn = connect(db_path, create=True)
    try:
        with _tx(conn):
            conn.execute("DELETE FROM catalogs WHERE kind=?", (kind,))
            conn.executemany("INSERT INTO catalogs (kind, id, record) VALUES (?, ?, ?)",
                             [(kind, i, dump_record(r)) for i, r in zip(ids, rows)])
    finally:
        conn.close()
    return rows


# Program convenience wrappers (programs are a catalog kind).
def list_programmes(db_path):
    return list_catalog(db_path, "programmes")


def get_programme(db_path, slug):
    return get_catalog_row(db_path, "programmes", slug)


def put_programme(db_path, record):
    return put_catalog_row(db_path, "programmes", record)

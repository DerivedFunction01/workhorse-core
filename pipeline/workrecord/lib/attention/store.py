"""Attention store: connections, migration, transactions.

One slice of lib/attention: opening the attention DB
(WAL + busy_timeout, PRAGMA user_version migration), the
one-transaction context, version-CAS check, and the JSON
record helpers every mutation builds on. Form copied
from lib/registry/store.py.
"""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..util import now_iso
from .constants import SCHEMA_V1, SCHEMA_VERSION, AttentionError, VersionConflict


def connect(db_path, *, busy_timeout_ms: int = 5000, create: bool = False):
    db_path = Path(db_path)
    if create:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=busy_timeout_ms / 1000.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    conn.execute("PRAGMA journal_mode = WAL")
    _migrate(conn)
    return conn


def connect_readonly(db_path, *, busy_timeout_ms: int = 250):
    db_path = Path(db_path)
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=busy_timeout_ms / 1000.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    return conn


def _migrate(conn):
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.executescript(SCHEMA_V1)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    elif version != SCHEMA_VERSION:
        raise AttentionError(f"unsupported attention schema version {version}")


@contextmanager
def _tx(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _check_version(row, expect_version, subject):
    if expect_version is not None and row["version"] != expect_version:
        raise VersionConflict(subject, expect_version, row["version"])


def dump_record(record) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=False, default=str)


def load_record(raw):
    return json.loads(raw) if raw else None


def stamp() -> str:
    return now_iso()

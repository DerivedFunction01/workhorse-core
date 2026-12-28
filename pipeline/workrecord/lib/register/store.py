"""Work-register store: connections, migration, transactions.

The register (work-register plan §2) on the
attention store's form: stdlib sqlite3, WAL +
busy_timeout, PRAGMA user_version migration, one short
BEGIN IMMEDIATE per mutation. The store autoinits
(plan §2.5): opening with create=True makes the parent
dir, the DB, and the schema when absent, and migrates
when behind — a missing register is a boot state, not
an installation task.
"""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..util import now_iso

SCHEMA_VERSION = 2

SCHEMA_V1 = """
CREATE TABLE programmes (
    slug TEXT PRIMARY KEY,
    discovered_at TEXT NOT NULL
);
CREATE TABLE items (
    id TEXT PRIMARY KEY,
    programme TEXT NOT NULL,
    family TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    state TEXT NOT NULL,
    prereq_ids TEXT NOT NULL DEFAULT '[]',
    claim_lane TEXT,
    claimed_at TEXT,
    checkpoint_due TEXT,
    expected_output TEXT NOT NULL DEFAULT '',
    evidence_ref TEXT,
    source_ref TEXT,
    created_at TEXT NOT NULL,
    closed_at TEXT,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX idx_items_programme_state ON items (programme, state);
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_events_item ON events (item_id, id);
"""

SCHEMA_V2 = """
CREATE TABLE item_prereqs (
    item_id TEXT NOT NULL,
    prereq_id TEXT NOT NULL,
    PRIMARY KEY (item_id, prereq_id)
);
CREATE INDEX idx_item_prereqs_prereq ON item_prereqs (prereq_id, item_id);
"""


class RegisterError(Exception):
    """A register refusal with its wire status: 400 for a
    malformed or invalid write, 404 for a missing row,
    409 for a state conflict (a lost claim race, an
    illegal transition)."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def connect(db_path, *, busy_timeout_ms: int = 5000, create: bool = True):
    db_path = Path(db_path)
    if create:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(db_path), timeout=busy_timeout_ms / 1000.0,
        isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    conn.execute("PRAGMA journal_mode = WAL")
    _migrate(conn)
    return conn


def connect_readonly(db_path, *, busy_timeout_ms: int = 250):
    db_path = Path(db_path)
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(
        uri, uri=True, timeout=busy_timeout_ms / 1000.0,
        isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
    return conn


def _backfill_prereqs(conn):
    """The v2 backfill: one dependent-index row per
    (item, prereq) pair a standing item's prereq_ids
    names, derived from the JSON the writer maintains."""
    for row in conn.execute("SELECT id, prereq_ids FROM items"):
        for pid in json.loads(row["prereq_ids"]):
            conn.execute(
                "INSERT OR IGNORE INTO item_prereqs"
                " (item_id, prereq_id) VALUES (?, ?)",
                (row["id"], pid))


def _migrate(conn):
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.executescript(SCHEMA_V1)
        version = 1
    if version == 1:
        conn.executescript(SCHEMA_V2)
        _backfill_prereqs(conn)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    elif version != SCHEMA_VERSION:
        raise RegisterError(
            500, f"unsupported register schema version {version}")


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


def dump_detail(detail) -> str:
    return json.dumps(detail or {}, sort_keys=True, ensure_ascii=False,
                      default=str)


def stamp() -> str:
    return now_iso()

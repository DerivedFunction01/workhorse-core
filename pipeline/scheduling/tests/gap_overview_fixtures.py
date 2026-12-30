"""Shared builders for the gap-overview pins."""

import importlib.util
import json
import sqlite3
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin" / "gap-overview"
SPEC = importlib.util.spec_from_loader(
    "gap_overview", loader=None
)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    code = fh.read()
exec(compile(code, str(BIN), "exec"), MOD.__dict__)

NOW1 = "2026-11-28T12:00:00+00:00"
NOW2 = "2026-11-28T12:20:00+00:00"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# The minimal SCHEMA_V1 subset gap-overview reads, in the
# production DDL of workrecord/lib/attention/constants.py.
ATTENTION_SCHEMA = """
CREATE TABLE items (
  id TEXT PRIMARY KEY, handle TEXT, kind TEXT, triage TEXT,
  status_code TEXT, due_at TEXT, waiting_since TEXT,
  archived INTEGER NOT NULL DEFAULT 0, archived_at TEXT,
  version INTEGER NOT NULL DEFAULT 1, record TEXT NOT NULL
);
CREATE TABLE handlers (
  handle TEXT PRIMARY KEY, retired INTEGER, record TEXT NOT NULL
);
CREATE TABLE kv (
  key TEXT PRIMARY KEY, record TEXT NOT NULL
);
CREATE TABLE shapes (
  name TEXT PRIMARY KEY, payload BLOB, assembled_at TEXT,
  fingerprint TEXT, stored_at TEXT
);
"""


def build_attention_db(path):
    """A production-shape attention store: items as rows
    with their records, waits and source health in kv,
    the digest assembly as a shape whose payload unwraps
    to the digest (sections carrying past-carried and
    future-carried; past-uncarried stands past due in the
    store but is carried by no digest section)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(ATTENTION_SCHEMA)
        for handle in ("h1", "h2"):
            conn.execute(
                "INSERT INTO handlers VALUES (?, ?, ?)",
                (handle, 0, json.dumps({"handle": handle})),
            )
        items = (
            ("past-carried", "2026-11-28T11:00:00+00:00", 0),
            ("past-uncarried", "2026-11-27T11:00:00+00:00", 0),
            ("future-carried", "2026-11-29T12:00:00+00:00", 0),
            ("archived-one", None, 1),
        )
        for item_id, due_at, archived in items:
            record = {
                "id": item_id,
                "handle": "h1",
                "kind": "defect",
                "title": f"item {item_id}",
                "due_at": due_at,
            }
            conn.execute(
                "INSERT INTO items (id, handle, kind, triage,"
                " due_at, archived, record)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (item_id, "h1", "defect", "open", due_at,
                 archived, json.dumps(record)),
            )
        conn.execute(
            "INSERT INTO kv VALUES (?, ?)",
            ("waits", json.dumps([{"id": "w1", "kind": "stop"}])),
        )
        conn.execute(
            "INSERT INTO kv VALUES (?, ?)",
            ("source_health",
             json.dumps({"feed": {"status": "ok"}})),
        )
        digest = {
            "fingerprint": "fp-1",
            "assembled_at": "2026-11-28T11:59:00+00:00",
            "payload": {
                "sections": [
                    {
                        "kind": "defect",
                        "rows": [
                            {"id": "past-carried"},
                            {"id": "future-carried"},
                        ],
                    }
                ]
            },
        }
        conn.execute(
            "INSERT INTO shapes VALUES (?, ?, ?, ?, ?)",
            ("digest_assembly",
             json.dumps(digest).encode("utf-8"),
             digest["assembled_at"], "fp-1", None),
        )
        conn.commit()
    finally:
        conn.close()


# The register subset gap-overview reads, in the
# production DDL of workrecord/lib/register/store.py.
REGISTER_SCHEMA = """
CREATE TABLE programmes (
  slug TEXT PRIMARY KEY, discovered_at TEXT NOT NULL
);
CREATE TABLE items (
  id TEXT PRIMARY KEY, programme TEXT NOT NULL,
  family TEXT NOT NULL DEFAULT '', title TEXT NOT NULL,
  state TEXT NOT NULL, prereq_ids TEXT NOT NULL DEFAULT '[]',
  claim_lane TEXT, claimed_at TEXT, checkpoint_due TEXT,
  expected_output TEXT NOT NULL DEFAULT '',
  evidence_ref TEXT, source_ref TEXT,
  created_at TEXT NOT NULL, closed_at TEXT,
  version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT NOT NULL,
  ts TEXT NOT NULL, kind TEXT NOT NULL,
  actor TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{}'
);
"""


def build_register_db(path):
    """A production-shape register: one program the
    armed coverage does not know, carrying a stale
    claimable row, a fresh one, a prereq-blocked one, an
    overdue claimed row, and a done row."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(REGISTER_SCHEMA)
        conn.execute(
            "INSERT INTO programmes VALUES (?, ?)",
            ("reg-prog", "2026-11-28T10:00:00+00:00"),
        )
        rows = (
            ("stale-ready", "ready", "[]", None, None,
             "2026-11-28T11:00:00+00:00"),
            ("fresh-ready", "ready", "[]", None, None,
             "2026-11-28T11:58:00+00:00"),
            ("blocked-ready", "ready", '["base-open"]', None, None,
             "2026-11-28T11:00:00+00:00"),
            ("base-open", "claimed", "[]", "lane-a",
             "2026-11-28T13:00:00+00:00",
             "2026-11-28T11:00:00+00:00"),
            ("overdue", "doing", "[]", "lane-b",
             "2026-11-28T11:30:00+00:00",
             "2026-11-28T11:00:00+00:00"),
            ("done-one", "done", "[]", None, None,
             "2026-11-28T11:00:00+00:00"),
        )
        for item_id, state, prereqs, lane, due, created in rows:
            conn.execute(
                "INSERT INTO items (id, programme, family, title,"
                " state, prereq_ids, claim_lane, checkpoint_due,"
                " created_at) VALUES (?, 'reg-prog', 'fam', ?, ?,"
                " ?, ?, ?, ?)",
                (item_id, f"title {item_id}", state, prereqs, lane,
                 due, created),
            )
            conn.execute(
                "INSERT INTO events (item_id, ts, kind, actor)"
                " VALUES (?, ?, 'created', 'seed')",
                (item_id, created),
            )
        conn.commit()
    finally:
        conn.close()


# The runs store's side tables, in the production DDL of
# venue/sync/runner/records_store.py (the runs table
# itself is created per fixture from the records' scalar
# keys, typed as the store's column lists type them).
RUNS_SIDE_SCHEMA = """
CREATE TABLE run_children (
  run_id TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL,
  value TEXT NOT NULL, PRIMARY KEY (run_id, kind, key)
);
CREATE TABLE run_lists (
  run_id TEXT NOT NULL, kind TEXT NOT NULL, idx INTEGER NOT NULL,
  value TEXT NOT NULL, PRIMARY KEY (run_id, kind, idx)
);
CREATE TABLE run_residue (
  run_id TEXT NOT NULL, key TEXT NOT NULL,
  value TEXT NOT NULL, PRIMARY KEY (run_id, key)
);
"""

# The store's nested-shape homes (records_store's
# CHILD_KINDS / LIST_KINDS): a dict under a child kind
# rides the child table, a list under a list kind the
# list table, and every other non-scalar the residue.
RUNS_CHILD_KINDS = (
    "transport", "measured_shape", "output_stats",
    "pull_failures", "bind_probe", "results", "placement",
    "upload_progress",
)
RUNS_LIST_KINDS = (
    "pulled", "uploads", "extra_args", "outputs",
    "missing_outputs", "misplaced_outputs",
    "output_name_warnings", "payload_legs", "constituents",
    "shard_run_ids", "unknown_windows",
    "poll_unresolved_classifications",
)


def build_runs_db(path, records):
    """A production-shape runs store: each record
    flattened as the store flattens it — scalars to typed
    columns (an explicit None rides null_keys), a dict
    under a child kind to child rows, a list under a list
    kind to list rows, anything else to a residue row."""
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = {}

    def column_type(key, value):
        if key not in columns:
            columns[key] = (
                "REAL" if isinstance(value, float)
                else "INTEGER" if isinstance(value, int)
                else "TEXT"
            )
        return columns[key]

    flat = []
    for record in records:
        cols, nulls, children, lists, residue = {}, [], [], [], []
        for key, value in record.items():
            if key == "run_id":
                continue
            if value is None:
                nulls.append(key)
            elif isinstance(value, bool):
                column_type(key, 1)
                cols[key] = 1 if value else 0
            elif isinstance(value, (str, int, float)):
                column_type(key, value)
                cols[key] = value
            elif key in RUNS_CHILD_KINDS \
                    and isinstance(value, dict):
                for sub, item in value.items():
                    children.append(
                        (key, str(sub), json.dumps(item)))
            elif key in RUNS_LIST_KINDS \
                    and isinstance(value, list):
                for idx, item in enumerate(value):
                    lists.append((key, idx, json.dumps(item)))
            else:
                residue.append((key, json.dumps(value)))
        cols["null_keys"] = json.dumps(sorted(nulls))
        flat.append(
            (record["run_id"], cols, children, lists, residue))
    conn = sqlite3.connect(str(path))
    try:
        names = sorted(columns)
        ddl = ", ".join(
            f"{name} {columns[name]}" for name in names)
        conn.execute(
            "CREATE TABLE runs (run_id TEXT PRIMARY KEY"
            + (", " + ddl if ddl else "")
            + ", null_keys TEXT NOT NULL DEFAULT '[]')"
        )
        conn.executescript(RUNS_SIDE_SCHEMA)
        for run_id, cols, children, lists, residue in flat:
            keys = ["run_id"] + sorted(cols)
            conn.execute(
                f"INSERT INTO runs ({', '.join(keys)})"
                f" VALUES ({', '.join('?' for _ in keys)})",
                [run_id] + [cols[key] for key in sorted(cols)],
            )
            conn.executemany(
                "INSERT INTO run_children VALUES (?, ?, ?, ?)",
                [(run_id, kind, key, value)
                 for kind, key, value in children],
            )
            conn.executemany(
                "INSERT INTO run_lists VALUES (?, ?, ?, ?)",
                [(run_id, kind, idx, value)
                 for kind, idx, value in lists],
            )
            conn.executemany(
                "INSERT INTO run_residue VALUES (?, ?, ?)",
                [(run_id, key, value)
                 for key, value in residue],
            )
        conn.commit()
    finally:
        conn.close()


def stage_runs(store_path, records):
    """(Re)build the runs store at store_path from the
    record dicts: the population is staged whole each
    time (delete + recreate), so a test that stages
    again between passes replaces the population
    entire — the store form of rewriting the per-run
    files."""
    store_path = Path(store_path)
    if store_path.exists():
        store_path.unlink()
    build_runs_db(store_path, records)


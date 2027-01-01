#!/usr/bin/env python3
"""SQLite run-record store: the runs table, its child
tables, and the outbox, behind the records layer —
flattened typed columns, child tables for the stable
nested shapes, a residue table for the rest."""

import importlib.util
import json
import os
import sqlite3
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .records_face import _prepare, binding_where, \
    merge_standing_evidence
from .records_history import failure_history
from .records_shards import TERMINAL_STATES

_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
tunables = env.load_sibling("pipeline_venue_tunables", "tunables.py")


def _fd():
    """The package's foundation module, resolved per call."""
    name = f"{__package__}.foundation"
    mod = sys.modules.get(name)
    return mod if mod is not None \
        else importlib.import_module(name)


def __getattr__(name):
    """RUNS_DB and OUTBOX resolve per access (see _fd)."""
    if name == "RUNS_DB":
        fd = _fd()
        return getattr(fd, "RUNS_DB", fd.RUNS.parent / "runs.db")
    if name == "OUTBOX":
        return outbox_path()
    raise AttributeError(name)


def outbox_path() -> Path:
    """The UI outbox file, derived per call."""
    return Path(env.get("VENUE_RUNNER_VAR", _fd().REPO / "var")) / "ui-outbox.jsonl"

SCHEMA_VERSION = 1

# The flattened record shape: scalar keys whose shape is
# stable across the population become typed columns.
TEXT_COLS = (
    "job", "caller", "state", "venue", "session", "started_at",
    "finished_at", "error", "outcome_class", "terminal_event_state",
    "terminal_event_at", "target", "shape", "birth_form",
    "advance_deadline", "collector", "collector_at", "collected_at",
    "closure_note", "last_evidence_at", "observed_at",
    "source_event_at", "evidence_sampled_at", "evidence_source_at",
    "evidence_leg", "progress_at", "launch_confirmed_at", "launch_at",
    "launch_phase", "launch_session", "session_pin", "target_pin",
    "shard_parent", "last_pull_error", "last_poll_error", "resumed_at",
    "unknown_since", "unknown_cleared_at", "unknown_extended_at",
    "unknown_deadline", "poll_unresolved_anchor",
)
INT_COLS = (
    "exit_code", "progress_units", "last_checkpoint_units", "birth_pid",
    "root_pid", "daemon_child_pid", "shard_index", "shard_count",
    "settlement_read_failures",
)
REAL_COLS = ("timeout_s", "advance_deadline_s")
BOOL_COLS = ("resumed", "collection_failed", "sealed")
SHARE_COLS = {"workers": "share_workers", "basis": "share_basis",
              "free_fraction": "share_free_fraction"}

# Stable nested dicts ride one child table, one row per key.
CHILD_KINDS = (
    "transport", "measured_shape", "output_stats", "pull_failures", "seal",
    "bind_probe", "results", "placement", "upload_progress",
    "placement_failover", "binding_replaced", "terminal_correction",
)
# List keys ride the list table, one row per element.
LIST_KINDS = (
    "pulled", "uploads", "extra_args", "outputs", "missing_outputs",
    "misplaced_outputs", "output_name_warnings", "payload_legs",
    "constituents", "shard_run_ids", "unknown_windows",
    "poll_unresolved_classifications",
)

_RUN_COLS = ("run_id",) + TEXT_COLS + INT_COLS + REAL_COLS + BOOL_COLS \
    + tuple(SHARE_COLS.values()) + ("null_keys",)

SCHEMA_V1 = f"""
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    {", ".join(f"{c} TEXT" for c in TEXT_COLS)},
    {", ".join(f"{c} INTEGER" for c in INT_COLS)},
    {", ".join(f"{c} NUMERIC" for c in REAL_COLS)},
    {", ".join(f"{c} INTEGER" for c in BOOL_COLS)},
    share_workers NUMERIC, share_basis TEXT, share_free_fraction NUMERIC,
    null_keys TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_runs_state ON runs (state);
CREATE INDEX IF NOT EXISTS idx_runs_job_started ON runs (job, started_at);
CREATE INDEX IF NOT EXISTS idx_runs_session_state ON runs (session, state);
CREATE INDEX IF NOT EXISTS idx_runs_venue_state ON runs (venue, state);
CREATE INDEX IF NOT EXISTS idx_runs_caller_started ON runs (caller, started_at);
CREATE INDEX IF NOT EXISTS idx_runs_terminal_event ON runs (terminal_event_at);
CREATE INDEX IF NOT EXISTS idx_runs_advance_deadline ON runs (advance_deadline);
CREATE INDEX IF NOT EXISTS idx_runs_unknown_deadline ON runs (unknown_deadline);

CREATE TABLE IF NOT EXISTS run_children (
    run_id TEXT NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL,
    value TEXT NOT NULL, PRIMARY KEY (run_id, kind, key)
);
CREATE TABLE IF NOT EXISTS run_lists (
    run_id TEXT NOT NULL, kind TEXT NOT NULL, idx INTEGER NOT NULL,
    value TEXT NOT NULL, PRIMARY KEY (run_id, kind, idx)
);
CREATE TABLE IF NOT EXISTS run_residue (
    run_id TEXT NOT NULL, key TEXT NOT NULL,
    value TEXT NOT NULL, PRIMARY KEY (run_id, key)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
    ts TEXT NOT NULL, kind TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{{}}'
);
CREATE INDEX IF NOT EXISTS idx_events_run ON events (run_id, id);
CREATE TABLE IF NOT EXISTS outbox (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
    kind TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{{}}'
);
CREATE TABLE IF NOT EXISTS refusals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT, caller TEXT,
    target TEXT, verdict TEXT, at TEXT, evidence TEXT,
    resolved TEXT, refusal TEXT
);
CREATE INDEX IF NOT EXISTS idx_refusals_job ON refusals (job, id);
"""


class TerminalWriteRefused(Exception):
    """A store write that would displace a standing
    terminal record's terminal pair is refused here."""


def _outbox_insert(conn, event):
    """Insert one outbox event in conn's transaction."""
    cur = conn.execute(
        "INSERT INTO outbox (ts, kind, detail) VALUES (?, ?, ?)",
        (event.get("ts") or _fd().now(),
         str(event.get("kind") or ""),
         json.dumps(event.get("detail") or {})))
    return cur.lastrowid


def _filters(pairs):
    """(where, params) for the named column filters:
    a `col = ?` clause per non-None value."""
    clauses, params = [], []
    for col, value in pairs:
        if value is not None:
            clauses.append(f"{col} = ?")
            params.append(value)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, tuple(params)


def connect(db_path, *, busy_timeout_ms: int = 5000):
    """One writer connection on the register store's
    form: WAL, busy_timeout, synchronous NORMAL, and
    the migration autoinit on open."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(db_path), timeout=busy_timeout_ms / 1000,
        isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA journal_mode = WAL")
    _migrate(conn)
    return conn


def connect_readonly(db_path, *, busy_timeout_ms: int = 250):
    """One readonly connection (mode=ro URI) for pure
    readers, on the register store's form: busy_timeout
    only — a read-only handle takes no write lock."""
    conn = sqlite3.connect(
        f"file:{db_path}?mode=ro", uri=True,
        timeout=busy_timeout_ms / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
    return conn


def _migrate(conn):
    """user_version migrations, autoinit on open."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.executescript(SCHEMA_V1)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    elif version != SCHEMA_VERSION:
        raise ValueError(f"unsupported runs schema version {version}")


@contextmanager
def _tx(conn):
    """One short BEGIN IMMEDIATE per mutation."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _flatten(rec):
    """Split a record dict into (column values, child rows, list
    rows, residue rows); any value whose type misses its flattened form falls to the residue."""
    cols = {"run_id": rec["run_id"]}
    nulls = []
    children, lists, residue = [], [], []

    def _residue(key, value):
        residue.append((key, json.dumps(value)))

    for key in TEXT_COLS + INT_COLS + REAL_COLS + BOOL_COLS:
        if key not in rec:
            continue
        value = rec[key]
        if value is None:
            nulls.append(key)
            continue
        if key in TEXT_COLS and isinstance(value, str):
            cols[key] = value
        elif key in INT_COLS and isinstance(value, int) \
                and not isinstance(value, bool):
            cols[key] = value
        elif key in REAL_COLS and isinstance(value, (int, float)) \
                and not isinstance(value, bool):
            cols[key] = value
        elif key in BOOL_COLS and isinstance(value, bool):
            cols[key] = 1 if value else 0
        else:
            _residue(key, value)
    share = rec.get("share")
    if isinstance(share, dict) and set(share) <= set(SHARE_COLS):
        ok = True
        for key, value in share.items():
            col = SHARE_COLS[key]
            if value is None:
                nulls.append(f"share.{key}")
            elif key == "basis" and isinstance(value, str):
                cols[col] = value
            elif key != "basis" and isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                cols[col] = value
            else:
                ok = False
        if not ok:
            for col in SHARE_COLS.values():
                cols.pop(col, None)
            nulls = [n for n in nulls if not n.startswith("share.")]
            _residue("share", share)
    elif "share" in rec:
        _residue("share", share)
    for kind in CHILD_KINDS:
        if kind not in rec:
            continue
        value = rec[kind]
        if isinstance(value, dict):
            for key, item in value.items():
                children.append((kind, str(key), json.dumps(item)))
        else:
            _residue(kind, value)
    for kind in LIST_KINDS:
        if kind not in rec:
            continue
        value = rec[kind]
        if isinstance(value, list):
            for idx, item in enumerate(value):
                lists.append((kind, idx, json.dumps(item)))
        else:
            _residue(kind, value)
    known = set(TEXT_COLS + INT_COLS + REAL_COLS + BOOL_COLS) \
        | set(CHILD_KINDS) | set(LIST_KINDS) | {"run_id", "share"}
    for key, value in rec.items():
        if key not in known:
            _residue(key, value)
    cols["null_keys"] = json.dumps(sorted(nulls))
    return cols, children, lists, residue


def _assemble(row, children, lists, residue):
    """Rebuild the record dict from its flattened rows."""
    rec = {"run_id": row["run_id"]}
    nulls = set(json.loads(row["null_keys"]))
    for key in TEXT_COLS + INT_COLS + REAL_COLS:
        if row[key] is not None:
            rec[key] = row[key]
        elif key in nulls:
            rec[key] = None
    for key in BOOL_COLS:
        if row[key] is not None:
            rec[key] = bool(row[key])
        elif key in nulls:
            rec[key] = None
    share = {}
    for key, col in SHARE_COLS.items():
        if row[col] is not None:
            share[key] = row[col]
        elif f"share.{key}" in nulls:
            share[key] = None
    if share:
        rec["share"] = share
    for kind, key, value in children:
        rec.setdefault(kind, {})[key] = json.loads(value)
    for kind, idx, value in lists:
        rec.setdefault(kind, []).append(json.loads(value))
    for key, value in residue:
        rec[key] = json.loads(value)
    return rec


class Store:
    """The run-record store over one SQLite database."""

    def __init__(self, db_path, *, lock_attempts=5,
                 lock_delay_s=0.3):
        self.db_path = Path(db_path)
        self._lock_attempts = lock_attempts
        self._lock_delay_s = lock_delay_s

    def _retry(self, attempt_fn):
        """Run one store operation, retrying a locked database on a fresh connection
        per attempt, doubling delay: only a lock outlasting the attempts raises."""
        delay = self._lock_delay_s
        for attempt in range(self._lock_attempts):
            try:
                return attempt_fn()
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() \
                        or attempt == self._lock_attempts - 1:
                    raise
                if delay:
                    time.sleep(delay)
                delay *= 2

    def _mutate(self, attempt_fn):
        """One mutation under the retry discipline."""
        return self._retry(attempt_fn)

    def maintain(self, **caps) -> dict:
        """The maintenance verb: enforce the retention
        rule (records_retention's age-and-count cap)."""
        from .records_retention import enforce_retention
        return enforce_retention(self, **caps)

    def _read(self, attempt_fn):
        """One read under the retry discipline, on a fresh readonly connection per attempt."""
        def _attempt():
            conn = self._ro()
            try:
                return attempt_fn(conn)
            finally:
                if conn is not None:
                    conn.close()
        return self._retry(_attempt)

    def ping(self) -> bool:
        """True when the store opens and answers."""
        try:
            conn = connect(self.db_path)
            try:
                conn.execute("SELECT 1 FROM runs LIMIT 1").fetchone()
                return True
            finally:
                conn.close()
        except (sqlite3.Error, OSError):
            return False

    def _ro(self):
        """A readonly connection, or None when no
        database stands yet."""
        if not self.db_path.exists():
            return None
        return connect_readonly(self.db_path, busy_timeout_ms=5000)

    def _fetch(self, conn, run_id):
        """One assembled record by id, or None."""
        row = conn.execute(
            "SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        children = conn.execute(
            "SELECT kind, key, value FROM run_children "
            "WHERE run_id = ?", (run_id,)).fetchall()
        lists = conn.execute(
            "SELECT kind, idx, value FROM run_lists "
            "WHERE run_id = ? ORDER BY kind, idx", (run_id,)).fetchall()
        residue = conn.execute(
            "SELECT key, value FROM run_residue WHERE run_id = ?",
            (run_id,)).fetchall()
        return _assemble(row, children, lists, residue)

    def _guard(self, standing, rec):
        """The terminal guard: a standing terminal pair is
        never rewound except on its named allowances, and a
        write omitting the standing finished_at inherits it."""
        if standing is None \
                or standing.get("state") not in TERMINAL_STATES:
            return
        if standing.get("finished_at") and not rec.get("finished_at"):
            rec["finished_at"] = standing["finished_at"]
        if rec.get("state") == standing.get("state"):
            return
        if rec.get("resumed") is True \
                and "terminal_event_state" not in rec:
            return
        correction = rec.get("terminal_correction")
        if isinstance(correction, dict) and correction.get("evidence") \
                and "terminal_event_state" not in rec:
            return
        raise TerminalWriteRefused(
            f"record {rec.get('run_id')}: standing record is "
            f"terminal ({standing.get('state')}); a write carrying "
            f"state {rec.get('state')!r} would displace its "
            "terminal pair")

    def _write(self, conn, rec, *, guard=True):
        """Flatten and upsert one record inside conn's transaction,
        with its save event: a whole-record replace; an uncarried scalar is cleared."""
        if guard:
            self._guard(self._fetch(conn, rec["run_id"]), rec)
        cols, children, lists, residue = _flatten(rec)
        conn.execute(
            f"INSERT INTO runs ({', '.join(_RUN_COLS)}) "
            f"VALUES ({', '.join('?' for _ in _RUN_COLS)}) "
            "ON CONFLICT(run_id) DO UPDATE SET "
            + ", ".join(f"{c} = excluded.{c}" for c in _RUN_COLS
                        if c != "run_id"),
            [cols.get(c) for c in _RUN_COLS])
        for table in ("run_children", "run_lists", "run_residue"):
            conn.execute(f"DELETE FROM {table} WHERE run_id = ?",
                         (rec["run_id"],))
        conn.executemany(
            "INSERT INTO run_children (run_id, kind, key, value) "
            "VALUES (?, ?, ?, ?)",
            [(rec["run_id"], k, key, v) for k, key, v in children])
        conn.executemany(
            "INSERT INTO run_lists (run_id, kind, idx, value) "
            "VALUES (?, ?, ?, ?)",
            [(rec["run_id"], k, i, v) for k, i, v in lists])
        conn.executemany(
            "INSERT INTO run_residue (run_id, key, value) "
            "VALUES (?, ?, ?)",
            [(rec["run_id"], k, v) for k, v in residue])
        conn.execute(
            "INSERT INTO events (run_id, ts, kind, actor, detail) "
            "VALUES (?, ?, 'record-save', ?, ?)",
            (rec["run_id"], _fd().now(), str(rec.get("caller") or ""),
             json.dumps({"state": rec.get("state"),
                         "evidence_leg": rec.get("evidence_leg")})))

    def append_with_outbox(self, rec, event=None):
        """Upsert one record and, when an event is given,
        append it to the outbox in the same transaction;
        returns the outbox seq, else None."""
        def _attempt():
            conn = connect(self.db_path)
            try:
                with _tx(conn):
                    self._write(conn, rec)
                    seq = _outbox_insert(conn, event) \
                        if event is not None else None
                return seq
            finally:
                conn.close()
        return self._mutate(_attempt)

    def read(self, run_id):
        """The assembled record for run_id, or None."""
        def _attempt(conn):
            if conn is None:
                return None
            return self._fetch(conn, run_id)
        return self._read(_attempt)

    def _query(self, conn, where="", params=(), order=""):
        ids = conn.execute(
            f"SELECT run_id FROM runs {where} {order}", params)
        return [self._fetch(conn, run_id) for (run_id,) in ids]

    def newest_for_job(self, job):
        """The job's newest record: greatest started_at,
        run id breaks a tie — the records layer's rule."""
        def _attempt(conn):
            if conn is None:
                return None
            rows = self._query(
                conn, "WHERE job = ?", (job,),
                "ORDER BY COALESCE(started_at, '') DESC, "
                "run_id DESC LIMIT 1")
            return rows[0] if rows else None
        return self._read(_attempt)

    def for_jobs_newest_first(self, jobs):
        """Every record of the named jobs, newest first."""
        jobs = list(jobs)
        if not jobs:
            return []
        def _attempt(conn):
            if conn is None:
                return []
            return self._query(
                conn,
                f"WHERE job IN ({', '.join('?' for _ in jobs)})",
                tuple(jobs),
                "ORDER BY COALESCE(started_at, '') DESC, run_id DESC")
        return self._read(_attempt)

    def iter_all(self, state=None):
        """Yield every assembled record in (started_at,
        run_id) order, optionally in one state. The scan
        materializes under the read retry: a lock hit mid-scan"""
        if not self.db_path.exists():
            return
        def _attempt(conn):
            where, params = _filters((("state", state),))
            ids = [run_id for (run_id,) in conn.execute(
                f"SELECT run_id FROM runs {where} "
                "ORDER BY COALESCE(started_at, ''), run_id",
                params)]
            return [self._fetch(conn, run_id) for run_id in ids]
        yield from self._read(_attempt)

    def find_claim(self, run_id):
        """The record when it stands as an outstanding
        birth claim (an advance deadline, no launch
        confirmation, not terminal), else None."""
        rec = self.read(run_id)
        if rec is None or rec.get("state") in TERMINAL_STATES:
            return None
        if rec.get("advance_deadline") \
                and not rec.get("launch_confirmed_at"):
            return rec
        return None

    def stamped_run_ids(self, target=None, session=None,
                        exclude_run_id=None):
        """The live binding's run ids carrying a numeric
        share stamp, on live_share_census's rules — the
        binding and stamp tests run in SQL."""
        where = ("WHERE state NOT IN (?, ?, ?) "
                 "AND state != 'held' AND share_workers > 0")
        params = list(TERMINAL_STATES)
        if target is not None and session is not None:
            where += (" AND ((target IS NOT NULL AND target = ?)"
                      " OR (target IS NULL AND session = ?))")
            params += [target, session]
        elif target is not None:
            where += " AND target = ?"
            params.append(target)
        elif session is not None:
            where += " AND session = ?"
            params.append(session)
        if exclude_run_id is not None:
            where += " AND run_id != ?"
            params.append(exclude_run_id)

        def _attempt(conn):
            if conn is None:
                return set()
            return {row[0] for row in conn.execute(
                f"SELECT run_id FROM runs {where}", params)}
        return self._read(_attempt)

    def runs_on(self, venue=None, session=None, target=None,
                state=None):
        """Assembled records on one binding, in
        (started_at, run_id) order."""
        where, params = _filters(
            (("venue", venue), ("session", session),
             ("target", target), ("state", state)))
        def _attempt(conn):
            if conn is None:
                return []
            return self._query(
                conn, where, params,
                "ORDER BY COALESCE(started_at, ''), run_id")
        return self._read(_attempt)

    def count(self, state=None, job=None, venue=None):
        """The record count under the given filters."""
        where, params = _filters(
            (("state", state), ("job", job), ("venue", venue)))
        def _attempt(conn):
            if conn is None:
                return 0
            return conn.execute(
                f"SELECT COUNT(*) FROM runs {where}",
                params).fetchone()[0]
        return self._read(_attempt)

    def claim_insert(self, rec):
        """Insert rec only when no row stands under its
        run_id (the claim's storage form); True when the
        record landed, False when the id is taken."""
        def _attempt():
            conn = connect(self.db_path)
            try:
                with _tx(conn):
                    if self._fetch(conn, rec["run_id"]) is not None:
                        return False
                    self._write(conn, rec, guard=False)
                return True
            finally:
                conn.close()
        return self._mutate(_attempt)

    def append_outbox(self, event):
        """Append one event to the outbox alone; returns
        its seq (the terminal-event emission's form)."""
        def _attempt():
            conn = connect(self.db_path)
            try:
                with _tx(conn):
                    return _outbox_insert(conn, event)
            finally:
                conn.close()
        return self._mutate(_attempt)

    def share_census(self, target=None, session=None,
                     exclude_run_id=None):
        """The co-tenancy census over the database, on
        live_share_census's binding rules: two indexed
        reads of the live set inside one snapshot."""
        where, params = binding_where(target, session,
                                      exclude_run_id)

        def _attempt(conn):
            census = {"workers": 0, "stamped": 0, "unstamped": 0,
                      "unreadable": 0, "tenants": 0, "claiming": 0}
            if conn is None:
                return census
            conn.execute("BEGIN")
            row = conn.execute(
                "SELECT COALESCE(SUM(CASE WHEN share_workers > 0"
                " AND NOT EXISTS (SELECT 1 FROM run_residue s"
                " WHERE s.run_id = runs.run_id AND s.key = 'share')"
                " THEN CAST(share_workers AS INTEGER) END), 0),"
                " COALESCE(SUM(CASE WHEN share_workers > 0"
                " AND NOT EXISTS (SELECT 1 FROM run_residue s"
                " WHERE s.run_id = runs.run_id AND s.key = 'share')"
                " THEN 1 END), 0),"
                " COUNT(*),"
                " COALESCE(SUM(state = 'claiming'), 0)"
                f" FROM runs {where}", params).fetchone()
            (census["workers"], census["stamped"],
             census["tenants"], census["claiming"]) = row
            census["unstamped"] = census["tenants"] \
                - census["stamped"]
            rwhere, rparams = binding_where(
                target, session, exclude_run_id, "r.")
            for _run_id, raw in conn.execute(
                    "SELECT r.run_id, s.value FROM runs r"
                    " JOIN run_residue s ON s.run_id = r.run_id"
                    " AND s.key = 'share' " + rwhere, rparams):
                share = json.loads(raw)
                if not isinstance(share, dict):
                    continue
                workers = share.get("workers")
                if isinstance(workers, (int, float)) \
                        and workers > 0:
                    census["workers"] += int(workers)
                    census["stamped"] += 1
                    census["unstamped"] -= 1
            conn.execute("COMMIT")
            return census
        return self._read(_attempt)

    def outbox_after(self, seq):
        """Outbox events with seq greater than the given
        one, in seq order, as served event dicts."""
        def _attempt(conn):
            if conn is None:
                return []
            rows = conn.execute(
                "SELECT seq, ts, kind, detail FROM outbox "
                "WHERE seq > ? ORDER BY seq", (seq,))
            return [{"seq": s, "ts": ts, "kind": kind,
                     "detail": json.loads(detail)}
                    for s, ts, kind, detail in rows]
        return self._read(_attempt)

def default_store() -> Store:
    """The store over the runner's own runs database."""
    fd = _fd()
    return Store(getattr(fd, "RUNS_DB", fd.RUNS.parent / "runs.db"))


# The wrapper: the records layer's verb surface against
# the database, the store of record.



def iter_records():
    """Every record the database carries, assembled,
    in (started_at, run_id) order."""
    return default_store().iter_all()


def save_record(rec) -> None:
    """The wrapper's save: merge the standing record's
    evidence face, lay the prepare stamps, and upsert
    under the terminal guard — write_record's form."""
    store = default_store()
    merge_standing_evidence(rec, store.read(rec["run_id"]))
    _prepare(rec)
    store.append_with_outbox(rec)


def claim_first_save(rec) -> str:
    """The storage claim for a birth-stamped record:
    the first candidate id with no standing row takes
    it, suffixing -2, -3, ...; RuntimeError if none."""
    store = default_store()
    base = rec["run_id"]
    for n in range(1, tunables.value("records_claim_attempts") + 1):
        candidate = base if n == 1 else f"{base}-{n}"
        rec["run_id"] = candidate
        if store.claim_insert(rec):
            return candidate
    rec["run_id"] = base
    raise RuntimeError(
        f"no free run id for {base} in {tunables.value("records_claim_attempts")} attempts")


def load_run_record(run_id):
    """The assembled record for run_id, or None."""
    return default_store().read(run_id)


def newest_record_for_job(job_name):
    """The job's newest record: greatest started_at,
    run id breaks a tie — the records layer's rule."""
    return default_store().newest_for_job(job_name)


def emit_terminal_event(rec) -> bool:
    """Append the run's one run-terminal event to the
    outbox table, on records.emit_terminal_event's
    guard and stamps; True when it appended."""
    if rec.get("terminal_event_state") == rec.get("state"):
        return False
    event = {
        "ts": _fd().now(),
        "kind": "run-terminal",
        "detail": {"run_id": rec["run_id"], "job": rec.get("job"), "caller": rec.get("caller"), "state": rec["state"], "session": rec.get("session"), "venue": rec.get("venue")},
    }
    try:
        default_store().append_outbox(event)
    except (sqlite3.Error, OSError):
        return False
    rec["terminal_event_state"] = rec["state"]
    rec["terminal_event_at"] = event["ts"]
    return True


def store_failure_history(**scope) -> dict:
    """failure_history over the database's records."""
    return failure_history(default_store().iter_all(), **scope)

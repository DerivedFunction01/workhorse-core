"""The run ledger: one event per record — run, skip, ping
lifecycle, ack, error — stored in SQLite (state/scheduler.db,
WAL mode; stdlib sqlite3 only). The events table carries indexed
columns for the fields queries run on (ts, kind, job_id, status)
plus the full record as JSON, so exports reproduce the historical
JSONL lines byte-for-byte: JSONL is the export format, SQLite is
the store. Pruning by retention is internal to this module,
never a scheduled task."""
import hashlib
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

UTC = timezone.utc

# Cross-process write contention: this store is written by
# the scheduler server and by short-lived caller processes
# (bin/sched, gap-actuate) at once. A caller whose insert
# lands inside another writer's lock window used to fail
# outright once the busy window passed — gap-actuate's
# coalesce bursts hit exactly that, twice inside an hour
# of ordinary keeper traffic (pings aa1bf0254fe1 and
# dddf7aa15739). Writes therefore retry lock errors on a
# bounded backoff: after the bound the error surfaces, so
# a genuinely wedged store still fails loud. The numbers
# are module constants so specimens can shorten them.
BUSY_TIMEOUT_MS = 10000
WRITE_RETRY_ATTEMPTS = 5
WRITE_RETRY_BASE_SECS = 0.05
WRITE_RETRY_MAX_SECS = 1.0
# prune() deletes in bounded batches, one committed
# transaction per batch, so its write-lock hold is one
# batch's duration instead of the whole expired
# population's — the standing long-hold path on this
# store (a retention prune over a large expired set).
PRUNE_BATCH_ROWS = 10000

_sleep = time.sleep


def _is_lock_error(exc):
    """True for SQLITE_BUSY / SQLITE_LOCKED, including
    extended forms (BUSY_SNAPSHOT & kin share the low
    byte) — the only write errors a retry can cure."""
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None:
        return (code & 0xFF) in (5, 6)
    return "locked" in str(exc).lower()

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    ts_epoch REAL,
    kind TEXT NOT NULL,
    job_id TEXT,
    status TEXT,
    record TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_job_ts ON events (job_id, ts_epoch DESC);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events (ts_epoch DESC);
CREATE INDEX IF NOT EXISTS idx_events_kind_ts_status_job ON events (kind, ts_epoch, status, job_id);
CREATE INDEX IF NOT EXISTS idx_events_ts_text ON events (ts);
DROP INDEX IF EXISTS idx_events_kind_ts;
"""


def iso(inst):
    return inst.astimezone(UTC).isoformat()


def parse_iso(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def canonical_line(rec):
    return json.dumps(rec, sort_keys=True)


def convert_to_incremental(path):
    """Maintenance verb: switch a store to incremental
    auto-vacuum (the mode persists in the file), so
    prune() reclaims in bounded chunks. Converting takes
    one full VACUUM under an exclusive lock, so this runs
    only when an operator or a maintenance job calls it —
    never on a construction or serving path."""
    con = sqlite3.connect(path, timeout=10)
    try:
        if con.execute("PRAGMA auto_vacuum").fetchone()[0] == 2:
            return False
        con.execute("PRAGMA auto_vacuum=INCREMENTAL")
        con.execute("VACUUM")
        return True
    finally:
        con.close()


class Ledger:
    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.path = os.path.join(state_dir, "scheduler.db")
        self._lock = threading.Lock()
        self._local = threading.local()
        self._write_con = None
        self._read_lock = threading.Lock()
        self._read_cons = {}
        self._gen = 0
        os.makedirs(state_dir, exist_ok=True)
        self._born_incremental()
        con = self._connect()
        try:
            con.executescript(SCHEMA)
        finally:
            con.close()

    def _born_incremental(self):
        """Set INCREMENTAL auto-vacuum on an empty store,
        where the mode costs nothing: it must be set
        before journal_mode initializes the file, after
        which only a VACUUM could apply it. A populated
        store is never converted here (see the verb)."""
        raw = sqlite3.connect(self.path)
        try:
            tables = raw.execute(
                "SELECT count(*) FROM sqlite_master"
                " WHERE type='table'").fetchone()[0]
            if not tables:
                raw.execute("PRAGMA auto_vacuum=INCREMENTAL")
                raw.commit()
        finally:
            raw.close()

    def _connect(self, shared=False):
        con = sqlite3.connect(self.path,
                              timeout=BUSY_TIMEOUT_MS / 1000,
                              check_same_thread=not shared)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=%d" % BUSY_TIMEOUT_MS)
        return con

    def _read_connect(self):
        """One read connection per thread, kept open (a fresh
        connect + WAL pragmas per call cost ~3x the query).
        Every connection is registered so the store can
        close it: unregistered, ephemeral threads leaked
        theirs (DB + WAL + SHM — 3 FDs per thread)."""
        con = getattr(self._local, "con", None)
        if con is not None and \
                getattr(self._local, "con_gen", -1) == self._gen:
            return con
        con = self._connect(shared=True)
        ident = threading.get_ident()
        with self._read_lock:
            old = self._read_cons.get(ident)
            if old is not None and old is not con:
                try:
                    old.close()
                except sqlite3.Error:
                    pass
            self._read_cons[ident] = con
            self._sweep_dead_readers()
        self._local.con = con
        self._local.con_gen = self._gen
        return con

    def _sweep_dead_readers(self):
        """Close registered read connections whose owning
        thread is gone. Caller holds _read_lock."""
        live = {t.ident for t in threading.enumerate()}
        for ident, con in list(self._read_cons.items()):
            if ident not in live:
                del self._read_cons[ident]
                try:
                    con.close()
                except sqlite3.Error:
                    pass

    def release_read_connection(self):
        """Close the calling thread's read connection, if
        it has one, and drop it from the registry."""
        con = getattr(self._local, "con", None)
        if con is None:
            return
        self._local.con = None
        with self._read_lock:
            self._read_cons.pop(threading.get_ident(), None)
        con.close()

    def _write_connect(self):
        """The one write connection, created once and reused
        under the lock (a fresh connect + pragmas + close
        per insert was the write path's churn). The caller
        holds _lock; sharing across threads is safe because
        the lock serializes every use."""
        if self._write_con is None:
            self._write_con = self._connect(shared=True)
        return self._write_con

    def close(self):
        """Close every connection the store holds: the write
        connection and all registered read connections.
        Threads holding a stale cached connection recreate
        theirs on next use (the generation has moved)."""
        self._gen += 1
        self._local.con = None
        with self._lock:
            if self._write_con is not None:
                self._write_con.close()
                self._write_con = None
        with self._read_lock:
            cons = list(self._read_cons.values())
            self._read_cons.clear()
        for con in cons:
            try:
                con.close()
            except sqlite3.Error:
                pass

    # ---------------------------------------------------------- write

    def record(self, kind, **fields):
        rec = {"ts": iso(datetime.now(UTC)), "kind": kind}
        rec.update(fields)
        self._insert(rec)
        return rec

    def _write_with_retry(self, unit):
        """Run one write unit (a complete transaction on
        the write connection) with bounded retries on lock
        contention. A failed unit is rolled back before
        each retry and before a surfaced failure: a commit
        that lost the lock race leaves its transaction open
        on the shared write connection, and without the
        rollback the next write would inherit the row (a
        duplicate on retry, a late commit on a later
        insert). The caller holds _lock; non-lock errors
        are never retried."""
        delay = WRITE_RETRY_BASE_SECS
        for attempt in range(WRITE_RETRY_ATTEMPTS):
            try:
                return unit()
            except sqlite3.OperationalError as exc:
                try:
                    self._write_connect().rollback()
                except sqlite3.Error:
                    pass
                if not _is_lock_error(exc) \
                        or attempt + 1 >= WRITE_RETRY_ATTEMPTS:
                    raise
                _sleep(delay)
                delay = min(delay * 2, WRITE_RETRY_MAX_SECS)

    def _insert(self, rec):
        try:
            epoch = parse_iso(rec["ts"]).timestamp()
        except Exception:
            epoch = None
        params = (rec["ts"], epoch, rec["kind"], rec.get("job_id"),
                  rec.get("status"), canonical_line(rec))
        with self._lock:
            con = self._write_connect()

            def unit():
                con.execute(
                    "INSERT INTO events (ts, ts_epoch, kind, job_id, status, record)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    params,
                )
                con.commit()

            self._write_with_retry(unit)

    # ---------------------------------------------------------- read

    def _record_texts(self, job_id=None, page=1000):
        """Yield stored record texts oldest-first, one
        bounded page at a time (LIMIT/OFFSET), so no caller
        runs an unbounded scan over the events table."""
        offset = 0
        while True:
            sql = "SELECT record FROM events"
            params = []
            if job_id is not None:
                sql += " WHERE job_id = ?"
                params.append(job_id)
            sql += " ORDER BY id LIMIT ? OFFSET ?"
            params += [page, offset]
            rows = self._read_connect().execute(sql, params).fetchall()
            if not rows:
                return
            for (text,) in rows:
                yield text
            offset += len(rows)

    def _query_texts(self, job_id=None, kinds=None,
                     newest_first=True, page=1000):
        """Yield record texts matching the query filters,
        one bounded page at a time (LIMIT/OFFSET) — the
        no-limit query form's engine, so an unbounded
        result set is never one fetchall."""
        offset = 0
        while True:
            sql = "SELECT record FROM events"
            clauses, params = [], []
            if job_id is not None:
                clauses.append("job_id = ?")
                params.append(job_id)
            if kinds:
                clauses.append("kind IN (%s)" % ",".join("?" * len(kinds)))
                params.extend(kinds)
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY id " + ("DESC" if newest_first else "ASC")
            sql += " LIMIT ? OFFSET ?"
            params += [page, offset]
            rows = self._read_connect().execute(sql, params).fetchall()
            if not rows:
                return
            for (text,) in rows:
                yield text
            offset += len(rows)

    def read_all(self):
        return [json.loads(text) for text in self._record_texts()]

    def query(self, job_id=None, kinds=None, limit=None, newest_first=True):
        if limit is None:
            return [json.loads(text) for text in self._query_texts(
                job_id=job_id, kinds=kinds, newest_first=newest_first)]
        sql = "SELECT record FROM events"
        clauses, params = [], []
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        if kinds:
            clauses.append("kind IN (%s)" % ",".join("?" * len(kinds)))
            params.extend(kinds)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id " + ("DESC" if newest_first else "ASC")
        sql += " LIMIT ?"
        params.append(limit)
        rows = self._read_connect().execute(sql, params).fetchall()
        return [json.loads(row[0]) for row in rows]

    def count_since(self, epoch, job_id=None, kinds=None, statuses=None):
        clauses = ["ts_epoch >= ?"]
        params = [epoch]
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        if kinds:
            clauses.append("kind IN (%s)" % ",".join("?" * len(kinds)))
            params.extend(kinds)
        if statuses:
            clauses.append("status IN (%s)" % ",".join("?" * len(statuses)))
            params.extend(statuses)
        row = self._read_connect().execute(
            "SELECT COUNT(*) FROM events WHERE " + " AND ".join(clauses),
            params).fetchone()
        return row[0]

    def counts_since_grouped(self, epoch, kinds=None):
        """{(job_id, kind, status): count} for events at or
        after epoch — one grouped pass over the window, for
        views that need per-job totals for every job at once
        (the per-job count_since fan-out was the list views'
        dominant cost)."""
        clauses = ["ts_epoch >= ?"]
        params = [epoch]
        if kinds:
            clauses.append("kind IN (%s)" % ",".join("?" * len(kinds)))
            params.extend(kinds)
        rows = self._read_connect().execute(
            "SELECT job_id, kind, status, COUNT(*) FROM events"
            " WHERE " + " AND ".join(clauses)
            + " GROUP BY job_id, kind, status",
            params).fetchall()
        return {(job_id, kind, status): n
                for job_id, kind, status, n in rows}

    def recent_by_job(self, kinds, per_job, job_ids=None):
        """{job_id: [records newest-first, up to per_job]}
        for the given kinds — one bounded query per job
        (indexed LIMIT), never a whole-table pass whose
        cost grows with every other job's history. With
        job_ids=None the job set is every job carrying a
        matching record; results equal the old pass."""
        con = self._read_connect()
        marks = ",".join("?" * len(kinds))
        jobs = [row[0] for row in con.execute(
            "SELECT DISTINCT job_id FROM events"
            " WHERE kind IN (%s) AND job_id IS NOT NULL" % marks,
            list(kinds))]
        if job_ids is not None:
            wanted = set(job_ids)
            jobs = [job for job in jobs if job in wanted]
        if per_job <= 0:
            return {job: [] for job in jobs}
        out = {}
        for job in jobs:
            rows = con.execute(
                "SELECT record FROM events WHERE kind IN (%s)"
                " AND job_id = ? ORDER BY id DESC LIMIT ?" % marks,
                [*kinds, job, per_job]).fetchall()
            if rows:
                out[job] = [json.loads(row[0]) for row in rows]
        return out

    # ---------------------------------------------------------- lifecycle

    def prune(self, retention_days, now=None):
        """Drop records older than the retention window;
        returns the number dropped. A record with an
        unparseable ts is kept — pruning never guesses.
        The delete runs in bounded batches, each its own
        committed transaction with the lock released
        between batches: one transaction over the whole
        expired population was the store's long-hold path,
        holding the write lock past other writers' busy
        windows. Freed space is reclaimed after the lock
        is released (see _reclaim_space), never under it."""
        now = now or datetime.now(UTC)
        cutoff = (now - timedelta(days=retention_days)).timestamp()
        dropped = 0
        while True:
            batch = self._prune_batch(cutoff)
            dropped += batch
            if batch < PRUNE_BATCH_ROWS:
                break
        if dropped:
            self._reclaim_space()
        return dropped

    def _prune_batch(self, cutoff):
        with self._lock:
            con = self._write_connect()

            def unit():
                cur = con.execute(
                    "DELETE FROM events WHERE id IN"
                    " (SELECT id FROM events"
                    " WHERE ts_epoch IS NOT NULL AND ts_epoch < ?"
                    " LIMIT ?)",
                    (cutoff, PRUNE_BATCH_ROWS))
                rowcount = cur.rowcount
                con.commit()
                return rowcount

            return self._write_with_retry(unit)

    def _reclaim_space(self):
        """Reclaim the pages prune() freed, on a dedicated
        connection with the write lock released, in
        bounded incremental-vacuum chunks — writers are
        never blocked behind a vacuum again."""
        con = self._connect()
        try:
            if con.execute("PRAGMA auto_vacuum").fetchone()[0] != 2:
                con.execute("VACUUM")
                return
            while True:
                free = con.execute(
                    "PRAGMA freelist_count").fetchone()[0]
                if not free:
                    return
                self._vacuum_chunk(con, 512)
                after = con.execute(
                    "PRAGMA freelist_count").fetchone()[0]
                if after >= free:
                    return
        finally:
            con.close()

    def _vacuum_chunk(self, con, pages):
        con.execute("PRAGMA incremental_vacuum(%d)" % int(pages))

    def stats(self):
        con = self._read_connect()
        total = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        per_job = dict(con.execute(
            "SELECT job_id, COUNT(*) FROM events"
            " WHERE job_id IS NOT NULL GROUP BY job_id").fetchall())
        per_kind = dict(con.execute(
            "SELECT kind, COUNT(*) FROM events GROUP BY kind").fetchall())
        oldest, newest = con.execute(
            "SELECT MIN(ts), MAX(ts) FROM events").fetchone()
        size = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                size += os.path.getsize(self.path + suffix)
            except OSError:
                pass
        return {"events": total, "per_job": per_job, "per_kind": per_kind,
                "oldest": oldest, "newest": newest, "db_path": self.path,
                "db_bytes": size}

    def export_lines(self, job_id=None):
        """Canonical JSONL lines (the historical ledger format),
        oldest first — one job, or all when job_id is None.
        Rides the paged text iterator like export_to, so a
        job's whole history is never one materialized query."""
        return [canonical_line(json.loads(text))
                for text in self._record_texts(job_id=job_id)]

    def export_to(self, out_path, job_id=None):
        """Stream the export row by row — canonical line,
        hash, and count all advance per record, so the
        whole table never materializes in RAM at once.
        The bytes (and therefore the hash) are the same
        ones the joined-blob form produced."""
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        digest = hashlib.sha256()
        rows = 0
        with open(out_path, "wb") as fh:
            for text in self._record_texts(job_id=job_id):
                line = (canonical_line(json.loads(text)) + "\n"
                        ).encode("utf-8")
                fh.write(line)
                digest.update(line)
                rows += 1
        return {"path": out_path, "rows": rows,
                "sha256": digest.hexdigest()}

    def verify(self):
        con = self._connect()
        try:
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            total = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        finally:
            con.close()
        return {"integrity": integrity, "events": total, "ok": integrity == "ok"}

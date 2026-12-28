"""Specimens for the F-07 ledger cures: read connections
tracked and closed (no FD growth across thread churn),
recent_by_job bounded per job with results equal to the
standing full-pass form, and prune reclaiming space
without holding the write lock. Fixed timestamps,
fictional jobs, scratch stores only."""
import os
import sqlite3
import tempfile
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from dispatch import ledger as ledger_mod  # noqa: E402
from dispatch.ledger import Ledger  # noqa: E402
import testsupport  # noqa: E402

UTC = timezone.utc


def standing_recent(records, kinds, per_job, job_ids=None):
    """The pre-cure recent_by_job algorithm, verbatim in
    miniature over the seeded records (id order is the
    insertion order): one newest-first pass, bucketed."""
    wanted = set(job_ids) if job_ids is not None else None
    out = {}
    for rec in reversed(records):
        if rec["kind"] not in kinds:
            continue
        job_id = rec.get("job_id")
        if job_id is None or (wanted is not None
                              and job_id not in wanted):
            continue
        bucket = out.setdefault(job_id, [])
        if len(bucket) < per_job:
            bucket.append(rec)
        if wanted is not None and all(
                len(out.get(j, ())) >= per_job for j in wanted):
            break
    return out


def seed_mix():
    """Interleaved fixed-ts records: job-a has 6 runs
    (past any small per-job bound), job-b 3, job-c 2 runs
    and 2 pings, one null-job run, one job-a ack."""
    recs = []

    def add(kind, job, seq):
        recs.append({"ts": "2026-11-16T%02d:00:00+00:00" % seq,
                     "kind": kind, "job_id": job, "seq": seq})

    add("run", "job-a", 0)
    add("run", "job-b", 1)
    add("run", "job-a", 2)
    add("ping", "job-c", 3)
    add("run", None, 4)
    add("run", "job-a", 5)
    add("run", "job-c", 6)
    add("run", "job-b", 7)
    add("ack", "job-a", 8)
    add("run", "job-a", 9)
    add("run", "job-a", 10)
    add("run", "job-b", 11)
    add("run", "job-c", 12)
    add("ping", "job-c", 13)
    add("run", "job-a", 14)
    return recs


class LedgerCureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = testsupport.scratch_dir('f07-cures-')
        self.addCleanup(testsupport.release, self.tmp)

    def test_read_connections_flat_across_thread_churn(self):
        ledger = Ledger(self.tmp)
        self.addCleanup(ledger.close)
        ledger.query()
        self.assertEqual(len(ledger._read_cons), 1)

        def worker():
            ledger.query()
            ledger.count_since(0)

        for _ in range(6):
            t = threading.Thread(target=worker)
            t.start()
            t.join()
        # The next registration sweeps the dead threads'
        # connections; the registry stays at the live set.
        t = threading.Thread(target=worker)
        t.start()
        t.join()
        self.assertLessEqual(len(ledger._read_cons), 2)

        ledger.release_read_connection()
        self.assertNotIn(threading.get_ident(), ledger._read_cons)
        ledger.close()
        self.assertEqual(len(ledger._read_cons), 0)
        self.assertEqual(ledger.query(), [])  # recreates cleanly

    def test_recent_by_job_matches_standing_form(self):
        ledger = Ledger(self.tmp)
        self.addCleanup(ledger.close)
        records = seed_mix()
        for rec in records:
            ledger._insert(rec)
        cases = [
            (["run"], 3, None),
            (["run"], 3, ["job-a", "job-c"]),
            (["run"], 1, None),
            (["run", "ping"], 2, None),
            (["run"], 50, ["job-b"]),
            (["run"], 3, []),
            (["run"], 0, None),
            (["ack"], 5, None),
        ]
        for kinds, per_job, job_ids in cases:
            self.assertEqual(
                ledger.recent_by_job(kinds, per_job, job_ids=job_ids),
                standing_recent(records, kinds, per_job, job_ids),
                msg=f"kinds={kinds} per_job={per_job} job_ids={job_ids}")

    def test_prune_reclaims_without_holding_the_write_lock(self):
        ledger = Ledger(self.tmp)
        self.addCleanup(ledger.close)
        old = (datetime.now(UTC) - timedelta(days=200)).isoformat()
        fresh = datetime.now(UTC).isoformat()
        payload = "x" * 400
        for _ in range(120):
            ledger._insert({"ts": old, "kind": "run",
                            "job_id": "job-a", "status": "ok",
                            "payload": payload})
        ledger._insert({"ts": fresh, "kind": "run",
                        "job_id": "job-a", "status": "ok"})
        ledger._insert({"ts": "not-a-date", "kind": "run",
                        "job_id": "job-a", "status": "ok"})

        lock_free = []
        real_chunk = Ledger._vacuum_chunk

        def spy(con, pages):
            acquired = ledger._lock.acquire(blocking=False)
            lock_free.append(acquired)
            if acquired:
                ledger._lock.release()
            return real_chunk(ledger, con, pages)

        ledger._vacuum_chunk = spy
        dropped = ledger.prune(90)
        self.assertEqual(dropped, 120)
        self.assertTrue(lock_free)        # vacuum chunks ran
        self.assertTrue(all(lock_free))   # lock free at each one
        self.assertEqual(len(ledger.read_all()), 2)

        con = sqlite3.connect(ledger.path)
        try:
            mode = con.execute("PRAGMA auto_vacuum").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(mode, 2)  # INCREMENTAL is standing now


class ConstructorConversionTests(unittest.TestCase):
    """Construction never converts: a serving path must
    not pay a full VACUUM under an exclusive lock."""

    def test_construction_leaves_auto_vacuum_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "scheduler.db")
            con = sqlite3.connect(path)
            con.execute("CREATE TABLE standing (x INTEGER)")
            con.execute("INSERT INTO standing VALUES (1)")
            con.commit()
            self.assertEqual(
                con.execute("PRAGMA auto_vacuum").fetchone()[0], 0)
            con.close()
            store = Ledger(tmp)
            store.record("run", status="ok")
            self.assertEqual(len(store.read_all()), 1)
            store.close()
            con = sqlite3.connect(path)
            self.assertEqual(
                con.execute("PRAGMA auto_vacuum").fetchone()[0], 0)
            con.close()

    def test_convert_verb_flips_the_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "scheduler.db")
            con = sqlite3.connect(path)
            con.execute("CREATE TABLE standing (x INTEGER)")
            con.execute("INSERT INTO standing VALUES (1)")
            con.commit()
            con.close()
            self.assertTrue(ledger_mod.convert_to_incremental(path))
            self.assertFalse(ledger_mod.convert_to_incremental(path))
            con = sqlite3.connect(path)
            self.assertEqual(
                con.execute("PRAGMA auto_vacuum").fetchone()[0], 2)
            self.assertEqual(
                con.execute("SELECT x FROM standing").fetchall(),
                [(1,)])
            con.close()


class NoLimitQueryTests(unittest.TestCase):
    """F-18: no-limit query and export_lines results
    equal the standing whole-history forms."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.ledger = Ledger(cls.tmp)
        base = datetime(2026, 11, 16, tzinfo=UTC)
        cls.seeded = []
        for seq in range(2500):
            rec = {"ts": (base + timedelta(seconds=seq)).isoformat(),
                   "kind": "run", "job_id": "job-a", "seq": seq}
            cls.seeded.append(rec)
            cls.ledger._insert(rec)
            if seq % 500 == 0:
                cls.ledger._insert(
                    {"ts": (base + timedelta(seconds=seq)).isoformat(),
                     "kind": "ping", "job_id": "job-b", "seq": seq})

    @classmethod
    def tearDownClass(cls):
        import shutil
        cls.ledger.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_no_limit_query_pages_past_one_page(self):
        newest = self.ledger.query(job_id="job-a")
        self.assertEqual(newest, list(reversed(self.seeded)))
        oldest = self.ledger.query(job_id="job-a", newest_first=False)
        self.assertEqual(oldest, self.seeded)

    def test_no_limit_query_with_kinds(self):
        pings = self.ledger.query(kinds=["ping"], newest_first=False)
        self.assertEqual([rec["seq"] for rec in pings],
                         [0, 500, 1000, 1500, 2000])

    def test_limited_query_unchanged(self):
        self.assertEqual(self.ledger.query(job_id="job-a", limit=3),
                         list(reversed(self.seeded))[:3])

    def test_export_lines_equal_the_streamed_export(self):
        lines = self.ledger.export_lines(job_id="job-a")
        self.assertEqual(lines, [ledger_mod.canonical_line(rec)
                                 for rec in self.seeded])
        out = os.path.join(self.tmp, "export.jsonl")
        result = self.ledger.export_to(out, job_id="job-a")
        with open(out, encoding="utf-8") as fh:
            self.assertEqual(fh.read(),
                             "".join(line + "\n" for line in lines))
        self.assertEqual(result["rows"], len(self.seeded))


class LockContentionTests(unittest.TestCase):
    """Cross-process write contention: a holder keeping
    the write lock past the busy window must not fail a
    caller's insert — the write retries on a bounded
    backoff and lands exactly once; a holder that never
    releases still surfaces the error at the bound. The
    choreography is deterministic: the patched retry
    sleep is the release trigger, never a timed race.
    Specimens for the gap-actuate lock failures (pings
    aa1bf0254fe1, dddf7aa15739)."""

    def setUp(self):
        self.tmp = testsupport.scratch_dir('lock-contention-')
        self.addCleanup(testsupport.release, self.tmp)
        self.saved = {}
        for name in ("BUSY_TIMEOUT_MS", "WRITE_RETRY_ATTEMPTS",
                     "WRITE_RETRY_BASE_SECS", "WRITE_RETRY_MAX_SECS",
                     "_sleep"):
            self.saved[name] = getattr(ledger_mod, name, None)
            self.addCleanup(self._restore, name)
        ledger_mod.WRITE_RETRY_ATTEMPTS = 4
        ledger_mod.WRITE_RETRY_BASE_SECS = 0.01
        ledger_mod.WRITE_RETRY_MAX_SECS = 0.02

    def _restore(self, name):
        if self.saved[name] is None:
            ledger_mod.__dict__.pop(name, None)
        else:
            setattr(ledger_mod, name, self.saved[name])

    def _holder(self, ledger):
        """A second connection holding the WAL write lock
        with one uncommitted row — the cross-process form,
        in-process."""
        holder = sqlite3.connect(ledger.path, timeout=10)
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("BEGIN IMMEDIATE")
        holder.execute(
            "INSERT INTO events (ts, ts_epoch, kind, job_id, status, record)"
            " VALUES ('2026-01-01T00:00:00+00:00', 0, 'hold', 'h',"
            " NULL, '{\"kind\": \"hold\"}')")
        self.addCleanup(holder.close)
        return holder

    def _victim(self):
        ledger = Ledger(self.tmp)
        self.addCleanup(ledger.close)
        ledger.record("run", job_id="seed", status="ok")
        # Shorten the standing busy window on the one write
        # connection, so the holder outlasts it at once.
        with ledger._lock:
            ledger._write_connect().execute(
                "PRAGMA busy_timeout=150")
        return ledger

    def test_insert_retries_past_a_lock_window_and_lands_once(self):
        ledger = self._victim()
        holder = self._holder(ledger)
        sleeps = []

        def release_on_first_sleep(secs):
            sleeps.append(secs)
            if len(sleeps) == 1:
                holder.commit()

        ledger_mod._sleep = release_on_first_sleep
        rec = ledger.record("ping_created", job_id="job-x")
        self.assertEqual(rec["kind"], "ping_created")
        # Exactly one retry: the first attempt met the held
        # lock, the sleep released it, the second landed.
        self.assertEqual(sleeps, [ledger_mod.WRITE_RETRY_BASE_SECS])
        rows = [r for r in ledger.read_all()
                if r.get("kind") == "ping_created"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["job_id"], "job-x")

    def test_insert_surfaces_the_error_at_the_retry_bound(self):
        ledger = self._victim()
        self._holder(ledger)  # never releases
        sleeps = []
        ledger_mod._sleep = sleeps.append
        with self.assertRaises(sqlite3.OperationalError):
            ledger.record("ping_created", job_id="job-x")
        # Bounded: attempts - 1 backoffs, then the raise —
        # never an unbounded swallow.
        self.assertEqual(
            len(sleeps), ledger_mod.WRITE_RETRY_ATTEMPTS - 1)
        self.assertEqual(
            [r for r in ledger.read_all()
             if r.get("kind") == "ping_created"], [])

    def test_prune_deletes_in_batches(self):
        ledger = Ledger(self.tmp)
        self.addCleanup(ledger.close)
        old = (datetime.now(UTC) - timedelta(days=200)).isoformat()
        for i in range(5):
            ledger._insert({"ts": old, "kind": "run",
                            "job_id": "job-a", "status": "ok",
                            "seq": i})
        ledger._insert({"ts": datetime.now(UTC).isoformat(),
                        "kind": "run", "job_id": "job-a",
                        "status": "ok"})
        standing_batch = ledger_mod.PRUNE_BATCH_ROWS
        ledger_mod.PRUNE_BATCH_ROWS = 2
        self.addCleanup(setattr, ledger_mod, "PRUNE_BATCH_ROWS",
                        standing_batch)
        dropped = ledger.prune(90)
        self.assertEqual(dropped, 5)
        remaining = ledger.read_all()
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["kind"], "run")


if __name__ == "__main__":
    unittest.main()

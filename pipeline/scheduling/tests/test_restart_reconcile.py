import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import importlib.util  # noqa: E402

_SPEC = importlib.util.spec_from_file_location(
    "restart_reconcile",
    os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))),
        "ops", "server-care", "restart_reconcile.py"))
restart_reconcile = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(restart_reconcile)

UTC = timezone.utc
NOW = datetime(2026, 11, 12, 17, 0, 0, tzinfo=UTC)
BOOT_TIME = datetime(2026, 11, 12, 15, 36, 0, tzinfo=UTC)
BOOT_A = "aaaaaaaa-0000-0000-0000-000000000000"
BOOT_B = "bbbbbbbb-0000-0000-0000-000000000000"
CHAT = "chat-00000000-aaaa"


class FakeOutbox:
    def __init__(self):
        self.planted = []

    def add_or_coalesce(self, job_id, due, kind, body_ref=None,
                        detail=None, now=None):
        self.planted.append({
            "job_id": job_id, "kind": kind,
            "body_ref": body_ref, "detail": detail})
        return {"id": "ping-x"}, True


def record(run_id, caller="prog-main", state="polling",
           evidence=None, started=None):
    return {
        "run_id": run_id, "job": "job-" + run_id, "caller": caller,
        "session": "sess-1", "state": state,
        "started_at": (started or NOW - timedelta(hours=3)).isoformat(),
        "last_evidence_at": (evidence or NOW).isoformat(),
    }


class Env:
    """A seeded fake workspace: runs dir, state path, owners."""

    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        self.runs = os.path.join(root, "runs")
        os.makedirs(self.runs)
        self.state = os.path.join(root, "reconcile.json")
        self.owners = os.path.join(root, "owners.yaml")
        with open(self.owners, "w", encoding="utf-8") as fh:
            fh.write(
                "owners:\n  prog-main:\n    chat: \"%s\"\n"
                "namespaces:\n  prog:\n    chat: \"chat-prefix\"\n"
                "prefixes:\n  prog-:\n    chat: \"chat-dash\"\n"
                % CHAT)
        self.outbox = FakeOutbox()

    def put(self, rec):
        with open(os.path.join(self.runs, rec["run_id"] + ".json"),
                  "w", encoding="utf-8") as fh:
            json.dump(rec, fh)

    def seed_boot(self, boot_id):
        with open(self.state, "w", encoding="utf-8") as fh:
            json.dump({"boot_id": boot_id, "reported": {}}, fh)

    def run(self, boot_id=BOOT_A, boot_time=BOOT_TIME, now=NOW):
        return restart_reconcile.run(
            runs_dir=self.runs, state_path=self.state,
            owners_path=self.owners, state_dir=self.tmp.name,
            boot_id=boot_id, boot_time=boot_time, now=now,
            outbox=self.outbox,
            ledger_db=os.path.join(self.tmp.name, "no-ledger.db"))


class RestartLegTests(unittest.TestCase):
    def test_first_run_adopts_boot_and_stays_silent_on_fresh(self):
        env = Env(self)
        env.put(record("r1", evidence=NOW - timedelta(minutes=5)))
        lines = env.run()
        self.assertEqual(lines, [])
        self.assertEqual(env.outbox.planted, [])

    def test_restart_reports_pre_boot_evidence_once(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        env.put(record("r1", evidence=BOOT_TIME - timedelta(minutes=2)))
        # fresh, post-boot evidence: a live collector — neither leg
        env.put(record("r2", evidence=NOW - timedelta(minutes=5)))
        # post-boot but long-frozen evidence: the stuck leg's catch
        env.put(record("r3", evidence=BOOT_TIME + timedelta(minutes=10)))
        lines = env.run(boot_id=BOOT_B)
        self.assertTrue(any(l.startswith("RECONCILE") for l in lines))
        self.assertEqual(len(env.outbox.planted), 1)
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(detail["target_chat"], CHAT)
        legs = {i["run_id"]: i["leg"] for i in detail["items"]}
        self.assertEqual(legs, {"r1": "restart", "r3": "stuck"})
        # second pass on the same boot: deduped by episode
        env.outbox.planted.clear()
        self.assertEqual(env.run(boot_id=BOOT_B), [])
        self.assertEqual(env.outbox.planted, [])

    def test_terminal_record_closes_its_episode(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        env.put(record("r1", evidence=BOOT_TIME - timedelta(minutes=2)))
        env.run(boot_id=BOOT_B)
        env.put(record("r1", state="complete",
                       evidence=BOOT_TIME - timedelta(minutes=2)))
        self.assertEqual(env.run(boot_id=BOOT_B), [])
        state = restart_reconcile.load_state(env.state)
        self.assertNotIn("r1", state["reported"])


class StuckLegTests(unittest.TestCase):
    def test_stale_evidence_reports_without_a_restart(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        env.put(record("r1", evidence=NOW - timedelta(minutes=45)))
        lines = env.run()
        self.assertTrue(any("ORPHANS" in l for l in lines))
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(detail["items"][0]["leg"], "stuck")
        # and not again on the next pass
        env.outbox.planted.clear()
        self.assertEqual(env.run(), [])

    def test_stuck_record_rereports_under_a_new_boot(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        env.put(record("r1", evidence=NOW - timedelta(hours=2)))
        env.run()
        env.outbox.planted.clear()
        later = NOW + timedelta(hours=2)
        lines = env.run(boot_id=BOOT_B,
                        boot_time=NOW + timedelta(hours=1), now=later)
        self.assertTrue(any(l.startswith("RECONCILE") for l in lines))
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(detail["items"][0]["leg"], "restart")


class OwnerResolutionTests(unittest.TestCase):
    def test_prefix_match_and_unresolved_reporting(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        env.put(record("r1", caller="prog:lane-7",
                       evidence=NOW - timedelta(hours=2)))
        env.put(record("r2", caller="stranger",
                       evidence=NOW - timedelta(hours=2)))
        lines = env.run()
        planted_chats = {
            p["detail"]["target_chat"] for p in env.outbox.planted}
        self.assertEqual(planted_chats, {"chat-prefix"})
        self.assertTrue(any(
            l.startswith("UNRESOLVED") and "r2" in l for l in lines))

    def test_exact_lane_caller_splits_from_its_namespace(self):
        # The owners file's exact form for a lane under a
        # shared namespace: the lane caller stands as a
        # quoted key (its colon is its own), routes to the
        # lane's chat, and a sibling lane falls to the
        # namespace entry.
        env = Env(self)
        with open(env.owners, "w", encoding="utf-8") as fh:
            fh.write(
                'owners:\n  "prog:lane-7":\n    chat: "chat-lane"\n'
                "namespaces:\n  prog:\n    chat: \"chat-prefix\"\n")
        env.seed_boot(BOOT_A)
        env.put(record("r1", caller="prog:lane-7",
                       evidence=NOW - timedelta(hours=2)))
        env.put(record("r2", caller="prog:lane-8",
                       evidence=NOW - timedelta(hours=2)))
        lines = env.run()
        planted_chats = {
            p["detail"]["target_chat"] for p in env.outbox.planted}
        self.assertEqual(planted_chats, {"chat-lane", "chat-prefix"})
        self.assertFalse(any(
            l.startswith("UNRESOLVED") for l in lines))

    def test_bare_caller_resolves_by_its_namespace_name(self):
        # A colon-less caller named for its namespace (the
        # specimen-caller shape: orphan records carry the bare
        # caller, the owners file keys it under namespaces)
        # resolves by its full name, not UNRESOLVED.
        env = Env(self)
        env.seed_boot(BOOT_A)
        env.put(record("r1", caller="prog",
                       evidence=NOW - timedelta(hours=2)))
        lines = env.run()
        planted_chats = {
            p["detail"]["target_chat"] for p in env.outbox.planted}
        self.assertEqual(planted_chats, {"chat-prefix"})
        self.assertFalse(any(
            l.startswith("UNRESOLVED") for l in lines))

    def test_dash_prefix_and_collector_at_keying(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        # dash-family caller resolves through the prefixes map
        env.put(record("r1", caller="prog-lane-9",
                       evidence=NOW - timedelta(hours=2)))
        # collector_at is the heartbeat when present: stale
        # evidence with a fresh collector stamp is attended
        fresh = record("r2", evidence=NOW - timedelta(hours=2))
        fresh["collector_at"] = (NOW - timedelta(minutes=4)).isoformat()
        env.put(fresh)
        # and the converse: fresh evidence, stale collector
        stale = record("r3", evidence=NOW - timedelta(minutes=4))
        stale["collector_at"] = (NOW - timedelta(hours=2)).isoformat()
        env.put(stale)
        lines = env.run()
        self.assertTrue(any("ORPHANS" in l for l in lines))
        by_chat = {}
        for plant in env.outbox.planted:
            by_chat[plant["detail"]["target_chat"]] = [
                i["run_id"] for i in plant["detail"]["items"]]
        self.assertEqual(by_chat.get("chat-dash"), ["r1"])
        self.assertEqual(by_chat.get(CHAT), ["r3"])

    def test_absent_evidence_keys_on_started_at(self):
        # Pre-cure records can carry no last_evidence_at at
        # all (a detached launch whose confirmation read
        # never succeeded); the fallback is started_at, the
        # cure's own initialization semantics.
        env = Env(self)
        env.seed_boot(BOOT_A)
        rec = record("r1", evidence=NOW - timedelta(hours=2))
        del rec["last_evidence_at"]
        rec["started_at"] = (NOW - timedelta(hours=2)).isoformat()
        env.put(rec)
        lines = env.run()
        self.assertTrue(any("ORPHANS" in l for l in lines))
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(detail["items"][0]["run_id"], "r1")

    def test_unreadable_records_are_counted_not_fatal(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        with open(os.path.join(env.runs, "broken.json"),
                  "w", encoding="utf-8") as fh:
            fh.write("{not json")
        env.put(record("r1", evidence=NOW - timedelta(hours=2)))
        lines = env.run()
        self.assertIn("unreadable=1", lines[0])


def fired(ledger, job_id, due, started, timeout_secs=3600,
          kind="run_started"):
    """One ledger event for a fire, ts-stamped at `started`
    (the _insert seam the ledger suite itself uses)."""
    rec = {"ts": started.isoformat(), "kind": kind,
           "job_id": job_id, "due": due.isoformat()}
    if kind == "run_started":
        rec["timeout_secs"] = timeout_secs
    if kind == "run":
        rec["status"] = "ok"
    ledger._insert(rec)


class FiredEnv:
    """A seeded fake workspace for the fired population: an
    empty runs dir, a real ledger, owners keyed by job id."""

    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        self.runs = os.path.join(root, "runs")
        os.makedirs(self.runs)
        self.state = os.path.join(root, "reconcile.json")
        self.owners = os.path.join(root, "owners.yaml")
        with open(self.owners, "w", encoding="utf-8") as fh:
            fh.write('owners:\n  daily-job:\n'
                     '    chat: "chat-fired"\n')
        self.ledger_dir = os.path.join(root, "ledger")
        self.ledger = restart_reconcile.Ledger(self.ledger_dir)
        self.outbox = FakeOutbox()

    def seed_boot(self, boot_id):
        with open(self.state, "w", encoding="utf-8") as fh:
            json.dump({"boot_id": boot_id, "reported": {}}, fh)

    def run(self, boot_id=BOOT_A, boot_time=BOOT_TIME, now=NOW):
        return restart_reconcile.run(
            runs_dir=self.runs, state_path=self.state,
            owners_path=self.owners, state_dir=self.tmp.name,
            boot_id=boot_id, boot_time=boot_time, now=now,
            outbox=self.outbox,
            ledger_db=os.path.join(self.ledger_dir, "scheduler.db"),
            ledger=self.ledger)

    def interrupted(self):
        return [r for r in self.ledger.read_all()
                if r["kind"] == "interrupted"]


DUE = datetime(2026, 11, 12, 15, 20, 0, tzinfo=UTC)


class FiredLegTests(unittest.TestCase):
    def test_boot_change_marks_frozen_fire_interrupted(self):
        # (a) a fire started before the boot, never completed:
        # the restart leg marks it interrupted, the boot cause
        # on the record, and one ping surfaces it the same pass.
        env = FiredEnv(self)
        env.seed_boot(BOOT_A)
        fired(env.ledger, "daily-job", DUE,
              BOOT_TIME - timedelta(minutes=10))
        lines = env.run(boot_id=BOOT_B)
        self.assertTrue(any("fired=1" in l for l in lines))
        marks = env.interrupted()
        self.assertEqual(len(marks), 1)
        self.assertEqual(marks[0]["job_id"], "daily-job")
        self.assertEqual(marks[0]["due"], DUE.isoformat())
        self.assertEqual(marks[0]["leg"], "restart")
        self.assertIn(BOOT_B, marks[0]["cause"])
        self.assertEqual(len(env.outbox.planted), 1)
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(detail["target_chat"], "chat-fired")
        item = detail["items"][0]
        self.assertEqual(item["state"], "interrupted")
        self.assertEqual(item["due"], DUE.isoformat())
        self.assertIn(BOOT_B, item["cause"])
        # the mark closes the pair for every later pass
        open_records, closed = restart_reconcile.scan_fired(
            os.path.join(env.ledger_dir, "scheduler.db"))
        self.assertEqual(open_records, [])
        self.assertIn(("daily-job", DUE.isoformat()), closed)

    def test_within_budget_fire_is_untouched(self):
        # (b) a fire inside its timeout budget, same boot:
        # no mark, no ping, no output.
        env = FiredEnv(self)
        env.seed_boot(BOOT_A)
        fired(env.ledger, "daily-job", DUE,
              NOW - timedelta(minutes=5))
        self.assertEqual(env.run(), [])
        self.assertEqual(env.interrupted(), [])
        self.assertEqual(env.outbox.planted, [])

    def test_completed_fire_never_moves(self):
        # (c) a fire whose completion landed is terminal: a
        # boot change does not mark or report it.
        env = FiredEnv(self)
        env.seed_boot(BOOT_A)
        started = BOOT_TIME - timedelta(minutes=10)
        fired(env.ledger, "daily-job", DUE, started)
        fired(env.ledger, "daily-job", DUE,
              started + timedelta(minutes=2), kind="run")
        self.assertEqual(env.run(boot_id=BOOT_B), [])
        self.assertEqual(env.interrupted(), [])
        self.assertEqual(env.outbox.planted, [])

    def test_second_sweep_posts_no_second_ping(self):
        # (d) the same episode re-swept: no second ping, and
        # the mark itself is never written twice.
        env = FiredEnv(self)
        env.seed_boot(BOOT_A)
        fired(env.ledger, "daily-job", DUE,
              BOOT_TIME - timedelta(minutes=10))
        env.run(boot_id=BOOT_B)
        self.assertEqual(env.run(boot_id=BOOT_B), [])
        self.assertEqual(len(env.outbox.planted), 1)
        self.assertEqual(len(env.interrupted()), 1)

    def test_budget_leg_marks_without_a_restart(self):
        # No boot change: a fire past its timeout budget plus
        # the staleness bound, with no completion, is marked
        # under the budget leg.
        env = FiredEnv(self)
        env.seed_boot(BOOT_A)
        fired(env.ledger, "daily-job", DUE,
              NOW - timedelta(hours=3), timeout_secs=120)
        lines = env.run()
        self.assertTrue(any("fired=1" in l for l in lines))
        marks = env.interrupted()
        self.assertEqual(len(marks), 1)
        self.assertEqual(marks[0]["leg"], "budget")
        self.assertIn("past budget", marks[0]["cause"])


if __name__ == "__main__":
    unittest.main()


class DetailCapTests(unittest.TestCase):
    """The detail caps its inline items at MAX_DETAIL_ITEMS;
    past the cap the complete set the ping counts must be
    enumerable from the manifest the detail points at
    (items_ref) — a counted remainder that exists nowhere
    leaves the ping unable to satisfy its own ack condition
    (specimen: a 25-named + 94-more ping whose 94 appeared
    in no store)."""

    def _seed_crowd(self, env, count, start=0):
        ids = []
        for n in range(start, start + count):
            run_id = "crowd-%03d" % n
            env.put(record(run_id,
                           evidence=BOOT_TIME - timedelta(minutes=2)))
            ids.append(run_id)
        return ids

    def test_over_cap_detail_points_at_complete_manifest(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        ids = self._seed_crowd(env, 30)
        env.run(boot_id=BOOT_B)
        self.assertEqual(len(env.outbox.planted), 1)
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(len(detail["items"]), 25)
        self.assertEqual(detail["more"], 5)
        ref = detail["items_ref"]
        self.assertTrue(os.path.exists(ref))
        with open(ref, encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(
            sorted(e["run_id"] for e in manifest), sorted(ids))

    def test_manifest_unions_across_passes(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        ids = self._seed_crowd(env, 30)
        env.run(boot_id=BOOT_B)
        ref = env.outbox.planted[0]["detail"]["items_ref"]
        ids += self._seed_crowd(env, 3, start=30)
        env.outbox.planted.clear()
        env.run(boot_id=BOOT_B)
        self.assertEqual(len(env.outbox.planted), 1)
        self.assertEqual(
            env.outbox.planted[0]["detail"]["items_ref"], ref)
        with open(ref, encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(
            sorted(e["run_id"] for e in manifest), sorted(ids))

    def test_under_cap_detail_is_complete_and_manifested(self):
        env = Env(self)
        env.seed_boot(BOOT_A)
        ids = self._seed_crowd(env, 3)
        env.run(boot_id=BOOT_B)
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(len(detail["items"]), 3)
        self.assertEqual(detail["more"], 0)
        with open(detail["items_ref"], encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(
            sorted(e["run_id"] for e in manifest), sorted(ids))


class ScanCacheTests(unittest.TestCase):
    """The incremental scans: a cached pass returns exactly
    what a full scan returns, reuses unchanged files, and
    folds only the ledger's appended delta."""

    def test_record_cache_matches_full_scan_and_sees_changes(self):
        env = Env(self)
        env.put(record("r1", evidence=NOW - timedelta(hours=2)))
        env.put(record("r2", state="done"))
        with open(os.path.join(env.runs, "broken.json"),
                  "w", encoding="utf-8") as fh:
            fh.write("{not json")
        cache = {}
        first = restart_reconcile.scan_records(env.runs, cache)
        full = restart_reconcile.scan_records(env.runs)
        self.assertEqual(first, full)
        self.assertEqual(first[1], 1)
        # An unchanged population reuses the cache verbatim.
        second = restart_reconcile.scan_records(env.runs, cache)
        self.assertEqual(second, first)
        # A changed file is re-read at its new fingerprint.
        env.put(record("r1", state="done",
                       evidence=NOW - timedelta(hours=2)))
        third_records, _ = restart_reconcile.scan_records(
            env.runs, cache)
        states = {r["run_id"]: r["state"] for r in third_records}
        self.assertEqual(states["r1"], "done")
        # A vanished file leaves the cache and the records.
        os.remove(os.path.join(env.runs, "r2.json"))
        fourth_records, _ = restart_reconcile.scan_records(
            env.runs, cache)
        self.assertNotIn("r2.json", cache)
        self.assertEqual(
            [r["run_id"] for r in fourth_records], ["r1"])

    def test_fired_cache_matches_full_scan_across_appends(self):
        env = FiredEnv(self)
        db = os.path.join(env.ledger_dir, "scheduler.db")
        fired(env.ledger, "daily-job", DUE,
              NOW - timedelta(hours=3))
        cache = {}
        first = restart_reconcile.scan_fired(db, cache)
        full = restart_reconcile.scan_fired(db)
        self.assertEqual(
            [r["job_id"] for r in first[0]],
            [r["job_id"] for r in full[0]])
        self.assertEqual(first[1], full[1])
        self.assertGreater(cache["last_id"], 0)
        # The completion lands as a delta and closes the pair.
        fired(env.ledger, "daily-job", DUE,
              NOW - timedelta(hours=2), kind="run")
        second_open, second_closed = restart_reconcile.scan_fired(
            db, cache)
        self.assertEqual(second_open, [])
        self.assertIn(("daily-job", DUE.isoformat()), second_closed)
        # A cache-less scan of the same ledger agrees.
        full_open, full_closed = restart_reconcile.scan_fired(db)
        self.assertEqual(full_open, [])
        self.assertEqual(full_closed, second_closed)


def make_runs_db(path, rows):
    """A fixture runs.db with the columns the reconcile
    reads; rows are (run_id, job, caller, session, state,
    started_at, collector_at, last_evidence_at)."""
    con = sqlite3.connect(path)
    try:
        con.execute(
            "CREATE TABLE runs (run_id TEXT, job TEXT,"
            " caller TEXT, session TEXT, state TEXT,"
            " started_at TEXT, collector_at TEXT,"
            " last_evidence_at TEXT)")
        con.executemany(
            "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)", rows)
        con.commit()
    finally:
        con.close()


def db_row(run_id, caller="prog-main", state="polling",
           started=None, collector=None, evidence=None):
    return (run_id, "job-" + run_id, caller, "sess-1", state,
            (started or NOW - timedelta(hours=3)).isoformat(),
            collector.isoformat() if collector else None,
            evidence.isoformat() if evidence else None)


MTIME_OLD = 1_600_000_000_000_000_000
MTIME_NEW = 1_600_000_100_000_000_000


class StoreSourceTests(unittest.TestCase):
    """The store-aware run-record source: the SQLite runs
    store beside the runs directory is the population while
    it is the fresher source; a fresher directory (the
    file-backend form) puts the pass back on the files."""

    def _env_with_db(self, rows):
        env = Env(self)
        env.db = os.path.join(env.tmp.name, "runs.db")
        make_runs_db(env.db, rows)
        return env

    def _freshness(self, env, dir_ns, db_ns):
        os.utime(env.runs, ns=(dir_ns, dir_ns))
        os.utime(env.db, ns=(db_ns, db_ns))

    def test_db_source_reports_record_the_files_lack(self):
        env = self._env_with_db([
            db_row("r-db", evidence=NOW - timedelta(hours=2))])
        env.seed_boot(BOOT_A)
        # an equally stale file record the store does not
        # hold: the db path must not see it
        env.put(record("r-file",
                       evidence=NOW - timedelta(hours=2)))
        self._freshness(env, MTIME_OLD, MTIME_NEW)
        lines = env.run()
        self.assertTrue(any("ORPHANS" in l for l in lines))
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(
            [i["run_id"] for i in detail["items"]], ["r-db"])
        # the db path keeps no scan cache
        self.assertFalse(os.path.exists(os.path.join(
            env.tmp.name, restart_reconcile.SCAN_CACHE_NAME)))

    def test_fresher_directory_restores_the_file_source(self):
        env = self._env_with_db([
            db_row("r-db", evidence=NOW - timedelta(hours=2))])
        env.seed_boot(BOOT_A)
        env.put(record("r-file",
                       evidence=NOW - timedelta(hours=2)))
        self._freshness(env, MTIME_NEW, MTIME_OLD)
        lines = env.run()
        self.assertTrue(any("ORPHANS" in l for l in lines))
        detail = env.outbox.planted[0]["detail"]
        self.assertEqual(
            [i["run_id"] for i in detail["items"]], ["r-file"])

    def test_db_evidence_prefers_collector_then_evidence_then_start(self):
        env = self._env_with_db([
            # a fresh collector stamp over stale evidence keys
            db_row("r-coll",
                   collector=NOW - timedelta(minutes=4),
                   evidence=NOW - timedelta(hours=2)),
            # no collector stamp: last_evidence_at keys it
            db_row("r-evid",
                   evidence=NOW - timedelta(minutes=4)),
            # neither stamp: started_at keys it
            db_row("r-start",
                   started=NOW - timedelta(minutes=4)),
        ])
        self._freshness(env, MTIME_OLD, MTIME_NEW)
        records, unreadable = restart_reconcile.scan_records_store(
            env.runs)
        self.assertEqual(unreadable, 0)
        evidence = {r["run_id"]: r["evidence"] for r in records}
        self.assertEqual(
            evidence["r-coll"], NOW - timedelta(minutes=4))
        self.assertEqual(
            evidence["r-evid"], NOW - timedelta(minutes=4))
        self.assertEqual(
            evidence["r-start"], NOW - timedelta(minutes=4))


class FiredStoreReplacementTests(unittest.TestCase):
    """The fired cache's high-water mark presumes one ledger
    forever. A replaced store restarts its ids below the
    mark: the cache is discarded and rebuilt from a full
    read, and the old store's open pairs never judge or
    mark in the new store's passes."""

    def _poisoned_cache(self, env):
        cache = {
            "last_id": 10 ** 9,
            "open": {"ghost-job\x00" + DUE.isoformat(): {
                "started": (NOW - timedelta(hours=3)).isoformat(),
                "timeout_secs": 120}},
            "closed": [],
        }
        with open(os.path.join(
                env.tmp.name,
                restart_reconcile.FIRED_CACHE_NAME),
                "w", encoding="utf-8") as fh:
            json.dump(cache, fh)

    def test_id_regression_rebuilds_and_sees_the_live_open_pair(self):
        env = FiredEnv(self)
        fired(env.ledger, "daily-job", DUE,
              NOW - timedelta(minutes=5))
        self._poisoned_cache(env)
        db = os.path.join(env.ledger_dir, "scheduler.db")
        cache = restart_reconcile._load_cache(
            env.tmp.name, restart_reconcile.FIRED_CACHE_NAME)
        open_records, _closed = restart_reconcile.scan_fired(
            db, cache)
        self.assertEqual(
            [r["job_id"] for r in open_records], ["daily-job"])
        con = sqlite3.connect(db)
        try:
            max_id = con.execute(
                "SELECT MAX(id) FROM events").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(cache["last_id"], max_id)
        self.assertNotIn("ghost-job", json.dumps(cache["open"]))

    def test_replaced_store_ghost_is_never_marked(self):
        env = FiredEnv(self)
        env.seed_boot(BOOT_A)
        fired(env.ledger, "daily-job", DUE,
              NOW - timedelta(minutes=5))
        self._poisoned_cache(env)
        # the ghost stands past its budget in the old store's
        # cache; the live pair is within its budget — a cured
        # pass judges nothing and marks nothing
        self.assertEqual(env.run(), [])
        self.assertEqual(env.interrupted(), [])
        self.assertEqual(env.outbox.planted, [])

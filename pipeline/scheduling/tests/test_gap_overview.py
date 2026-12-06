"""Pins for bin/gap-overview, the scripted no-progress
overview: fixture stores in a scratch tree, fixed clock —
the flagged set, the declared-stop intake, the terminal
candidates, and the expectation check across two passes.
"""

import importlib.util
import json
import os
import sqlite3
import unittest
from pathlib import Path
import testsupport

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


class GapOverviewCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        root = self.tmp / "proj"
        write(
            root / ".plans" / "bundle-a" / "todos" / "fresh.md",
            "status: doing\n"
            "progress-checkpoint: 2026-11-28T11:58:00Z — moving\n",
        )
        write(
            root / ".plans" / "bundle-a" / "todos" / "stale.md",
            "status: doing\n"
            "progress-checkpoint: 2026-11-28T11:00:00Z — last word\n",
        )
        write(
            root / ".plans" / "bundle-a" / "todos" / "stopped.md",
            "status: doing\n"
            "progress-checkpoint: 2026-11-28T11:59:00Z — halting\n"
            'stop: {"reason": "venue-down", "since": '
            '"2026-11-28T11:59:00Z", "ref": null, '
            '"citation": null}\n',
        )
        armed = self.tmp / "armed"
        for name, todo, status in (
            ("fresh", "fresh", "doing"),
            ("stale", "stale", "doing"),
            ("stopped", "stopped", "doing"),
            ("done", "fresh", "done"),
        ):
            write(
                armed / f"wb-armed-proj-{name}.json",
                json.dumps(
                    {
                        "armed_at": "2026-11-28T10:00:00+00:00",
                        "bundle": "bundle-a",
                        "cadence_minutes": 15,
                        "programme": "proj",
                        "project": "proj",
                        "status": status,
                        "todo": todo,
                        "title": f"todo {name}",
                    }
                ),
            )
        write(
            self.tmp / "repos.json",
            json.dumps(
                {"repos": {"proj": {"root": str(root), "project": "proj"}}}
            ),
        )
        runs = self.tmp / "runs"
        write(
            runs / "never-ev.json",
            json.dumps(
                {
                    "run_id": "never-ev",
                    "caller": "lane-a",
                    "state": "running",
                    "started_at": "2026-11-28T05:00:00+00:00",
                    "last_evidence_at": "2026-11-28T05:00:00+00:00",
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            runs / "fresh-run.json",
            json.dumps(
                {
                    "run_id": "fresh-run",
                    "caller": "lane-a",
                    "state": "running",
                    "started_at": "2026-11-28T11:55:00+00:00",
                    "last_evidence_at": "2026-11-28T11:59:00+00:00",
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            runs / "term.json",
            json.dumps(
                {
                    "run_id": "term",
                    "caller": "lane-a",
                    "state": "failed",
                    "started_at": "2026-11-28T11:00:00+00:00",
                    "last_evidence_at": "2026-11-28T11:30:00+00:00",
                    "terminal_event_at": "2026-11-28T11:30:00+00:00",
                    "terminal_event_state": "failed",
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            runs / "old-term.json",
            json.dumps(
                {
                    "run_id": "old-term",
                    "caller": "lane-b",
                    "state": "complete",
                    "started_at": "2026-11-26T12:00:00+00:00",
                    "last_evidence_at": "2026-11-26T12:30:00+00:00",
                    "terminal_event_at": "2026-11-26T12:30:00+00:00",
                    "terminal_event_state": "complete",
                    "collected_at": "2026-11-26T12:35:00+00:00",
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            runs / "settled-term.json",
            json.dumps(
                {
                    "run_id": "settled-term",
                    "caller": "lane-a",
                    "state": "failed",
                    "started_at": "2026-11-28T10:50:00+00:00",
                    "last_evidence_at": "2026-11-28T11:20:00+00:00",
                    "terminal_event_at": "2026-11-28T11:20:00+00:00",
                    "terminal_event_state": "failed",
                    "finished_at": "2026-11-28T11:20:05+00:00",
                    "exit_code": 3,
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            self.tmp / "callers.json",
            json.dumps({"programmes": {"lane-a": "proj"}}),
        )
        build_attention_db(self.tmp / "attention.db")
        build_register_db(self.tmp / "register.db")
        finding = {"argv": ["python3", "x.py"], "kind": "script"}
        write(
            self.tmp / "local-test-dispositions.json",
            json.dumps(
                {
                    "dispositions": {
                        "sig-recent": {
                            "disposition": None,
                            "finding": finding,
                            "opened_at": "2026-11-28T11:30:00+00:00",
                            "last_raised_at": "2026-11-28T11:30:00+00:00",
                            "programme": "proj",
                            "status": "open",
                        },
                        "sig-old": {
                            "disposition": None,
                            "finding": finding,
                            "opened_at": "2026-11-26T11:00:00+00:00",
                            "last_raised_at": "2026-11-26T11:00:00+00:00",
                            "programme": "proj",
                            "status": "open",
                        },
                        "sig-disp": {
                            "disposition": {
                                "reason": "known",
                                "actor": "h1",
                                "stamp": "2026-11-28T11:00:00+00:00",
                            },
                            "finding": finding,
                            "opened_at": "2026-11-26T11:00:00+00:00",
                            "programme": "proj",
                            "status": "open",
                        },
                        "sig-closed": {
                            "disposition": None,
                            "finding": finding,
                            "opened_at": "2026-11-26T11:00:00+00:00",
                            "programme": "proj",
                            "status": "closed",
                        },
                    }
                }
            ),
        )
        write(
            self.tmp / "derivative" / "state.json",
            json.dumps(
                {
                    "commissioned": {"slug-d": {"at": "2026-11-28"}},
                    "replaced": {"slug-b": "lanes/slug-b.md"},
                    "returned": {},
                }
            ),
        )
        lanes = [
            {"slug": "slug-a", "state": "past-interval",
             "last_record_at": "2026-11-28T11:00:00+00:00"},
            {"slug": "slug-b", "state": "returned-incomplete",
             "last_record_at": "2026-11-28T11:00:00+00:00"},
            {"slug": "slug-c", "state": "live",
             "last_record_at": "2026-11-28T11:55:00+00:00"},
            {"slug": "slug-d", "state": "past-interval",
             "last_record_at": "2026-11-28T11:00:00+00:00"},
        ]
        write(
            self.tmp / "derivative" / "heartbeat.jsonl",
            json.dumps({"ts": "2026-11-28T11:45:00+00:00",
                        "lanes": []})
            + "\n"
            + json.dumps({"ts": NOW1, "lanes": lanes})
            + "\n",
        )
        write(
            self.tmp / "venue-var" / "venue-state-msi.json",
            json.dumps({"classification": "live"}),
        )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(self.tmp / "repos.json"),
                "GAP_OVERVIEW_RUNS_DIR": str(runs),
                "GAP_OVERVIEW_CALLERS": str(self.tmp / "callers.json"),
                "GAP_OVERVIEW_ATTENTION_DB": str(
                    self.tmp / "attention.db"
                ),
                "GAP_OVERVIEW_REGISTER_DB": str(
                    self.tmp / "register.db"
                ),
                "GAP_OVERVIEW_LOCAL_TEST_DISPOSITIONS": str(
                    self.tmp / "local-test-dispositions.json"
                ),
                "GAP_OVERVIEW_DERIVATIVE_STATE": str(
                    self.tmp / "derivative" / "state.json"
                ),
                "GAP_OVERVIEW_DERIVATIVE_HEARTBEAT": str(
                    self.tmp / "derivative" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_VENUE_VAR": str(self.tmp / "venue-var"),
                "GAP_OVERVIEW_STATE_DIR": str(self.tmp / "state"),
                "GAP_OVERVIEW_NOW": NOW1,
            }
        )
        self.root = root

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def overview(self):
        return json.loads(
            (self.tmp / "state" / "overview.json").read_text()
        )

    def test_lane_records_feed_declared_stops_and_coverage(self):
        lane_root = self.tmp / "laneprog"
        write(
            lane_root / "lanes" / "03-lane.md",
            "# Lane 03\n"
            'stop: {"reason": "execution_risk_flag", "since": '
            '"2026-11-28T11:59:00Z", "ref": null, '
            '"citation": null}\n',
        )
        write(lane_root / "lanes" / "04-lane.md", "# Lane 04\n")
        write(
            self.tmp / "repos.json",
            json.dumps(
                {
                    "repos": {
                        "proj": {
                            "root": str(self.root),
                            "project": "proj",
                        },
                        "laneprog": {"root": str(lane_root)},
                    }
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        lane_stops = [
            s
            for s in ov["declared_stops"]
            if s["id"] == "lane:laneprog:03-lane"
        ]
        self.assertEqual(len(lane_stops), 1)
        self.assertEqual(
            lane_stops[0]["stop"]["reason"], "execution_risk_flag"
        )
        self.assertEqual(lane_stops[0]["programme"], "laneprog")
        self.assertEqual(
            ov["coverage"]["laneprog"],
            {
                "armed": 0,
                "doing": 0,
                "flagged": 0,
                "lanes": 2,
                "lanes_stopped": 1,
            },
        )
        # The armed program's own intake is undisturbed.
        self.assertEqual(
            ov["coverage"]["proj"],
            {"armed": 4, "doing": 3, "flagged": 1, "active_runs": 2},
        )

    def test_flags_stale_todo_and_never_evidenced_run(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        ids = {item["id"] for item in ov["flagged"]}
        self.assertIn("todo:proj:stale", ids)
        self.assertIn("run:never-ev", ids)
        self.assertIn("wait:w1", ids)
        self.assertNotIn("todo:proj:fresh", ids)
        stale = next(
            i for i in ov["flagged"] if i["id"] == "todo:proj:stale"
        )
        self.assertEqual(stale["age_s"], 3600)
        self.assertEqual(stale["bound_s"], 900)
        self.assertEqual(
            ov["coverage"]["proj"],
            {"armed": 4, "doing": 3, "flagged": 1, "active_runs": 2},
        )
        self.assertEqual(len(ov["declared_stops"]), 1)
        self.assertEqual(
            ov["declared_stops"][0]["stop"]["reason"], "venue-down"
        )
        self.assertEqual(
            [c["id"] for c in ov["terminal_unconsumed_candidates"]],
            ["run:term"],
        )
        self.assertEqual(ov["venues"], {"msi": "live"})
        self.assertEqual(ov["attention"]["handlers"], 2)
        self.assertEqual(ov["attention"]["items_total"], 4)
        self.assertEqual(ov["attention"]["items_open"], 3)
        # 5 standing flags + the register fixture's 2
        # (stale-ready unclaimed, overdue checkpoint).
        self.assertEqual(len(ov["expectations"]["new"]), 7)
        self.assertEqual(ov["expectations"]["persisting"], [])

    def test_lane_rollup_keeps_completed_phase_callers(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        lanes = {entry["caller"]: entry for entry in ov["lanes"]}
        # lane-a: two live runs (one stalled), one unconsumed
        # terminal — measured as a lane in its own right.
        self.assertEqual(
            lanes["lane-a"],
            {
                "caller": "lane-a",
                "programme": "proj",
                "live": 2,
                "stalled": 1,
                "terminal_unconsumed": 1,
                "newest_run_at": "2026-11-28T11:55:00+00:00",
                "newest_terminal_at": "2026-11-28T11:30:00+00:00",
            },
        )
        # lane-b: only a collected terminal older than the
        # lookback — out of the measured set.
        self.assertNotIn("lane-b", lanes)

    def test_expectation_check_across_passes(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        write(
            self.root / ".plans" / "bundle-a" / "todos" / "stale.md",
            "status: doing\n"
            "progress-checkpoint: 2026-11-28T12:19:00Z — resumed\n",
        )
        os.environ["GAP_OVERVIEW_NOW"] = NOW2
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertIn("todo:proj:stale", ov["expectations"]["resolved"])
        self.assertIn("run:never-ev", ov["expectations"]["persisting"])
        run = next(
            i for i in ov["flagged"] if i["id"] == "run:never-ev"
        )
        self.assertEqual(run["first_flagged_at"], NOW1)

    def test_unreadable_attention_store_is_flagged(self):
        os.environ["GAP_OVERVIEW_ATTENTION_DB"] = str(
            self.tmp / "no-such.db"
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(
            ov["attention"],
            {"present": False, "past_due_digest_items": 0},
        )
        store_flags = [
            i for i in ov["flagged"] if i["kind"] == "attention-store"
        ]
        self.assertEqual(
            [i["id"] for i in store_flags],
            ["attention:store-unreadable"],
        )
        self.assertEqual(ov["past_due_digest_items"], [])

    def test_register_ready_unclaimed_flags_and_counts(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        ready_flags = [
            i for i in ov["flagged"]
            if i["kind"] == "register-ready-unclaimed"
        ]
        self.assertEqual([i["id"] for i in ready_flags],
                         ["register:stale-ready"])
        self.assertEqual(ready_flags[0]["detail"]["age_s"], 3600)
        overdue = [
            i for i in ov["flagged"]
            if i["kind"] == "register-checkpoint-overdue"
        ]
        self.assertEqual([i["id"] for i in overdue],
                         ["register:overdue"])
        counts = ov["register"]["programmes"]["reg-prog"]
        self.assertEqual(
            counts, {"open": 5, "ready": 3, "doing": 2,
                     "claimable": 2})
        cov = ov["coverage"]["reg-prog"]
        self.assertEqual(cov["register_open"], 5)
        self.assertEqual(cov["register_ready"], 3)
        self.assertEqual(cov["register_doing"], 2)

    def test_register_missing_db_is_boot_state(self):
        os.environ["GAP_OVERVIEW_REGISTER_DB"] = str(
            self.tmp / "no-register.db"
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(ov["register"],
                         {"present": False, "programmes": {}})
        self.assertEqual(
            [i for i in ov["flagged"]
             if i["kind"].startswith("register")], [])

    def test_past_due_digest_items_carry_digest_lines_only(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        lines = ov["past_due_digest_items"]
        self.assertEqual([line["item"] for line in lines],
                         ["past-carried"])
        self.assertEqual(lines[0]["id"], "item:past-carried")
        self.assertEqual(lines[0]["due_at"],
                         "2026-11-28T11:00:00+00:00")
        self.assertEqual(lines[0]["age_s"], 3600)
        self.assertEqual(
            ov["attention"]["past_due_digest_items"], 1
        )

    def test_watcher_episodes_lines_and_over_bound_flags(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        episodes = {e["id"]: e for e in ov["watcher_episodes"]}
        self.assertEqual(
            set(episodes),
            {"local-test:sig-recent", "local-test:sig-old",
             "derivative:slug-a"},
        )
        self.assertEqual(episodes["local-test:sig-recent"]["age_s"],
                         1800)
        self.assertEqual(episodes["local-test:sig-old"]["age_s"],
                         49 * 3600)
        flagged = {i["id"] for i in ov["flagged"]}
        self.assertIn("watcher:local-test:sig-old", flagged)
        self.assertIn("watcher:derivative:slug-a", flagged)
        self.assertNotIn("watcher:local-test:sig-recent", flagged)
        old = next(
            i for i in ov["flagged"]
            if i["id"] == "watcher:local-test:sig-old"
        )
        self.assertEqual(old["kind"], "watcher-episode")
        self.assertEqual(old["detail"]["bound_s"], 86400)
        self.assertEqual(old["detail"]["bound_s"],
                         MOD.LOCAL_TEST_EPISODE_BOUND_S)
        self.assertEqual(
            ov["watchers"],
            {
                "local_test_open": 2,
                "local_test_over_bound": 1,
                "derivative_standing": 1,
                "episodes": 3,
            },
        )

    def test_usage_refusal(self):
        self.assertEqual(MOD.main(["--bogus"]), 2)


if __name__ == "__main__":
    unittest.main()

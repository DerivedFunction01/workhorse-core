"""Pins for the overview's store-aware runs source
(bin/gap_runs.py): the SQLite runs store is the
population while it is the fresher source — store-born
runs measured, the frozen per-run files beside them
unread — and the file population is the source again
when its directory stands fresher (the file-backend
form) or the store cannot be read. Production shapes:
the store as the runner's records layer flattens it
(build_runs_db), the file form as the pre-cutover
writer left it. Fictional callers and runs throughout.
"""

import json
import os
import unittest
from pathlib import Path

import testsupport
from tests.gap_overview_fixtures import (MOD, NOW1, build_runs_db,
                                         write)

OLD_NS = 1_600_000_000_000_000_000
NEW_NS = 1_700_000_000_000_000_000


def _run(run_id, caller, state, **fields):
    record = {
        "run_id": run_id,
        "job": "gate-job",
        "caller": caller,
        "state": state,
        "session": "teal",
        "started_at": "2026-11-28T11:00:00+00:00",
        "last_evidence_at": "2026-11-28T11:59:00+00:00",
        "timeout_s": 3600,
    }
    record.update(fields)
    return record


class GapOverviewRunsStoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        self.runs = self.tmp / "results" / "runs"
        self.runs.mkdir(parents=True)
        self.db = self.tmp / "results" / "runs.db"
        var = self.tmp / "venue-var"
        var.mkdir(parents=True)
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(
                    self.tmp / "repos.json"
                ),
                "GAP_OVERVIEW_RUNS_DIR": str(self.runs),
                "GAP_OVERVIEW_CALLERS": str(
                    self.tmp / "callers.json"
                ),
                "GAP_OVERVIEW_ATTENTION_DB": str(
                    self.tmp / "attention.db"
                ),
                "GAP_OVERVIEW_REGISTER_DB": str(
                    self.tmp / "register.db"
                ),
                "GAP_OVERVIEW_LOCAL_TEST_DISPOSITIONS": str(
                    self.tmp / "local-test-dispositions.json"
                ),
                "GAP_OVERVIEW_SPECIMEN_STATE": str(
                    self.tmp / "specimen" / "state.json"
                ),
                "GAP_OVERVIEW_SPECIMEN_HEARTBEAT": str(
                    self.tmp / "specimen" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_OUTBOX": str(self.tmp / "outbox.json"),
                "GAP_OVERVIEW_VENUE_VAR": str(var),
                "GAP_OVERVIEW_STATE_DIR": str(self.tmp / "state"),
                "GAP_OVERVIEW_BOOTS": str(self.tmp / "boots.json"),
                "GAP_OVERVIEW_NOW": NOW1,
            }
        )

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def overview(self):
        return json.loads(
            (self.tmp / "state" / "overview.json").read_text()
        )

    def _file_population(self):
        # One fresh live record the store never carried:
        # measured exactly when the files are the source.
        write(
            self.runs / "file-only.json",
            json.dumps(_run(
                "file-only", "lane-a", "running",
                started_at="2026-11-28T11:55:00+00:00",
                last_evidence_at="2026-11-28T11:59:00+00:00",
            )),
        )

    def _store_population(self):
        build_runs_db(
            self.db,
            [
                # Never evidenced past its own bound: the
                # orphan-never-evidenced flag, on the
                # store's source.
                _run(
                    "store-stale", "lane-a", "running",
                    started_at="2026-11-28T05:00:00+00:00",
                    last_evidence_at="2026-11-28T05:00:00+00:00",
                ),
                # Live and attended: the attendant face
                # joins from its collector stamps, and its
                # child-kind upload progress reassembles.
                _run(
                    "store-fresh", "lane-a", "running",
                    started_at="2026-11-28T11:55:00+00:00",
                    last_evidence_at="2026-11-28T11:59:30+00:00",
                    collector="driver-a",
                    collector_at="2026-11-28T11:59:30+00:00",
                    upload_progress={
                        "at": "2026-11-28T11:59:00+00:00",
                        "files": 2,
                    },
                ),
                # Held: the hold block rides the residue
                # table and reassembles whole.
                _run(
                    "store-held", "lane-b", "held",
                    hold={
                        "state_key": "teal-cap",
                        "held_at": "2026-11-28T11:40:00+00:00",
                        "attempts": 2,
                    },
                ),
            ],
        )

    def _age(self, dir_ns, db_ns):
        os.utime(self.runs, ns=(dir_ns, dir_ns))
        os.utime(self.db, ns=(db_ns, db_ns))

    def test_store_source_measures_the_store_population(self):
        self._file_population()
        self._store_population()
        self._age(OLD_NS, NEW_NS)
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        entries = {r["run_id"]: r for r in ov["runs"]}
        self.assertEqual(
            sorted(entries),
            ["store-fresh", "store-held", "store-stale"],
        )
        run_flags = [
            f for f in ov["flagged"] if f.get("kind") == "run"
        ]
        self.assertEqual(len(run_flags), 1)
        self.assertEqual(
            run_flags[0]["id"], "run:store-stale")
        self.assertEqual(
            run_flags[0]["class"], "orphan-never-evidenced")
        self.assertEqual(run_flags[0]["source"], str(self.db))
        lanes = {lane["caller"]: lane for lane in ov["lanes"]}
        self.assertEqual(lanes["lane-a"]["live"], 2)
        self.assertEqual(lanes["lane-a"]["stalled"], 1)
        self.assertEqual(lanes["lane-b"]["held"], 1)
        self.assertEqual(
            entries["store-held"]["hold"]["state_key"],
            "teal-cap",
        )
        faces = {
            (f["caller"], f["collector"])
            for f in ov["attendants"]
        }
        self.assertIn(("lane-a", "driver-a"), faces)
        self.assertEqual(
            entries["store-fresh"]["attendant"]["collector"],
            "driver-a",
        )

    def test_fresher_directory_restores_the_file_source(self):
        self._file_population()
        self._store_population()
        self._age(NEW_NS, OLD_NS)
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        entries = {r["run_id"]: r for r in ov["runs"]}
        self.assertEqual(sorted(entries), ["file-only"])
        run_flags = [
            f for f in ov["flagged"] if f.get("kind") == "run"
        ]
        self.assertEqual(run_flags, [])

    def test_unreadable_store_falls_back_to_the_files(self):
        self._file_population()
        write(self.db, "not a database at all")
        self._age(OLD_NS, NEW_NS)
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        entries = {r["run_id"]: r for r in ov["runs"]}
        self.assertEqual(sorted(entries), ["file-only"])

    def test_terminal_unconsumed_from_store_stamps(self):
        build_runs_db(
            self.db,
            [
                # Terminal inside the window, no stamp
                # brought it home: a candidate.
                _run(
                    "term-unconsumed", "lane-b", "failed",
                    terminal_event_at="2026-11-28T11:30:00+00:00",
                    terminal_event_state="failed",
                ),
                # The same shape with a collection stamp:
                # home, never a candidate.
                _run(
                    "term-consumed", "lane-b", "failed",
                    terminal_event_at="2026-11-28T11:30:00+00:00",
                    terminal_event_state="failed",
                    collected_at="2026-11-28T11:35:00+00:00",
                ),
            ],
        )
        self._age(OLD_NS, NEW_NS)
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        candidates = {
            c["run_id"]
            for c in ov["terminal_unconsumed_candidates"]
        }
        self.assertEqual(candidates, {"term-unconsumed"})
        lanes = {lane["caller"]: lane for lane in ov["lanes"]}
        self.assertEqual(
            lanes["lane-b"]["terminal_unconsumed"], 1)


if __name__ == "__main__":
    unittest.main()

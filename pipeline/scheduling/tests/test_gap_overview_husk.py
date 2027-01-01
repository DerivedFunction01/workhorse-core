"""Pins for bin/gap-overview: the husk face."""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import MOD, NOW1, stage_runs, write
import testsupport




class GapOverviewHuskCase(unittest.TestCase):
    """The husk face: the sampler's per-job verdicts joined to the runs by run id (bin/gap_husk.py), with ripeness keyed on the verdict's own ages: a wedged verdict past its grace anchor or its record's timeout, a pre-launch verdict past the legitimate hold on the launcher clock. Production shapes: the classify form of the venue-state file (its per-job verdicts), the run record's own stamps.
    The populations the frozen-evidence predicate never reaches: a wedged job whose record evidence stays fresh, a pre-launch husk in claiming with no evidence stamp, and a gone session's carried job read from its frozen state file."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        records = []

        def run(run_id, state, session, **fields):
            record = {
                "run_id": run_id,
                "job": "gate-job",
                "caller": "lane-a",
                "state": state,
                "session": session,
            }
            record.update(fields)
            records.append(record)

        fresh = "2026-11-28T11:59:30+00:00"
        run("wedged-fresh", "running", "teal",
            started_at="2026-11-28T11:00:00+00:00",
            last_evidence_at=fresh, timeout_s=18000)
        run("wedged-young", "running", "teal",
            started_at="2026-11-28T11:55:00+00:00",
            last_evidence_at=fresh, timeout_s=18000)
        run("wedged-timeout", "running", "teal",
            started_at="2026-11-28T11:50:00+00:00",
            last_evidence_at=fresh, timeout_s=300)
        run("prelaunch-old", "claiming", "teal",
            started_at="2026-11-28T08:00:00+00:00")
        run("prelaunch-window", "claiming", "teal",
            started_at="2026-11-28T08:00:00+00:00",
            launch_window_at=fresh)
        run("gone-wedged", "polling", "coral",
            started_at="2026-11-28T10:00:00+00:00",
            last_evidence_at=fresh, timeout_s=18000)
        run("plain-run", "running", "teal",
            started_at="2026-11-28T11:55:00+00:00",
            last_evidence_at=fresh, timeout_s=18000)
        stage_runs(self.tmp / "runs.db", records)

        def job(run_id, verdict):
            return {
                "run_id": run_id,
                "caller": "lane-a",
                "root_pid": 4242,
                "tree_alive": True,
                "cpu_s": 12.0,
                "cpu_delta_s": 0.0,
                "rss_bytes": None,
                "verdict": verdict,
            }

        var = self.tmp / "venue-var"
        write(
            var / "venue-state-teal.json",
            json.dumps(
                {
                    "venue": "teal",
                    "state": "advancing",
                    "sampled_at": "2026-11-28T11:59:00+00:00",
                    "pids_current": 3,
                    "pids_capacity": 100,
                    "jobs": [
                        job("wedged-fresh", "wedged"),
                        job("wedged-young", "wedged"),
                        job("wedged-timeout", "wedged"),
                        job("prelaunch-old", "pre-launch"),
                        job("prelaunch-window", "pre-launch"),
                    ],
                }
            ),
        )
        write(
            var / "venue-state-coral.json",
            json.dumps(
                {
                    "venue": "coral",
                    "state": "gone",
                    "sampled_at": "2026-11-20T12:00:00+00:00",
                    "pids_current": 0,
                    "pids_capacity": 100,
                    "jobs": [job("gone-wedged", "wedged")],
                }
            ),
        )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(self.tmp / "repos.json"),
                "GAP_OVERVIEW_RUNS_DB": str(self.tmp / "runs.db"),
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
                "GAP_OVERVIEW_SPECIMEN_STATE": str(
                    self.tmp / "specimen" / "state.json"
                ),
                "GAP_OVERVIEW_SPECIMEN_HEARTBEAT": str(
                    self.tmp / "specimen" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_OUTBOX": str(self.tmp / "outbox.json"),
                "GAP_OVERVIEW_VENUE_VAR": str(var),
                "GAP_OVERVIEW_STATE_DIR": str(self.tmp / "state"),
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

    def test_wedged_verdict_ripens_on_its_grace_anchor(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        # The specimen class entire: the record evidence stays fresh, the frozen predicate never trips,
        # and the wedged verdict ripens on its own age.
        fresh = runs["wedged-fresh"]
        self.assertFalse(fresh["frozen_evidence"])
        self.assertEqual(fresh["evidence_age_s"], 30)
        self.assertEqual(fresh["verdict"], "wedged")
        self.assertEqual(fresh["verdict_session"], "teal")
        self.assertEqual(fresh["verdict_age_s"], 3600)
        self.assertTrue(fresh["husk_ripened"])
        self.assertEqual(fresh["husk_basis"], "wedged")
        # The face's kind rides beside the ripening: a
        # classify-form job stands on the process read.
        self.assertEqual(fresh["husk_face"], "process")
        # The timeout leg of the same verdict: inside the
        # grace, past the record's own timeout.
        timed = runs["wedged-timeout"]
        self.assertEqual(timed["verdict_age_s"], 600)
        self.assertTrue(timed["husk_ripened"])
        self.assertEqual(timed["husk_basis"], "wedged")

    def test_wedged_verdict_inside_its_grace_does_not_ripen(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        young = runs["wedged-young"]
        self.assertEqual(young["verdict"], "wedged")
        self.assertEqual(young["verdict_age_s"], 300)
        self.assertFalse(young["husk_ripened"])
        self.assertIsNone(young["husk_basis"])

    def test_prelaunch_claiming_husk_enters_and_ripens(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        runs = {r["run_id"]: r for r in ov["runs"]}
        # A claiming record enters the runs section on its verdict alone: outside the state trio, and carrying no evidence stamp for the
        # frozen predicate to read.
        old = runs["prelaunch-old"]
        self.assertEqual(old["state"], "claiming")
        self.assertIsNone(old["evidence_age_s"])
        self.assertFalse(old["frozen_evidence"])
        self.assertEqual(old["verdict"], "pre-launch")
        self.assertEqual(old["verdict_age_s"], 14400)
        self.assertTrue(old["husk_ripened"])
        self.assertEqual(old["husk_basis"], "pre-launch")
        # A pre-launch window still landing files keeps its launcher stamps fresh: inside the hold,
        # however old its birth.
        window = runs["prelaunch-window"]
        self.assertEqual(window["verdict"], "pre-launch")
        self.assertEqual(window["verdict_age_s"], 30)
        self.assertFalse(window["husk_ripened"])
        # None of the husk population flags on the
        # record-bound predicates.
        flagged_ids = {i["id"] for i in ov["flagged"]}
        for run_id in runs:
            self.assertNotIn(f"run:{run_id}", flagged_ids)

    def test_gone_sessions_wedged_job_ripens_from_its_frozen_file(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        gone = runs["gone-wedged"]
        self.assertEqual(gone["verdict"], "wedged")
        self.assertEqual(gone["verdict_session"], "coral")
        self.assertEqual(gone["verdict_age_s"], 7200)
        self.assertTrue(gone["husk_ripened"])
        self.assertEqual(gone["husk_basis"], "wedged")
        # A run with no verdict anywhere carries the
        # face as an honest absence.
        plain = runs["plain-run"]
        self.assertIsNone(plain["verdict"])
        self.assertIsNone(plain["verdict_session"])
        self.assertIsNone(plain["verdict_age_s"])
        self.assertFalse(plain["husk_ripened"])
        self.assertIsNone(plain["husk_basis"])
        self.assertIsNone(plain["husk_face"])

    def test_husk_bounds_are_the_venue_homes_values(self):
        # The leaf loads its bounds from their homes, venue_classify's grace and starting_settle's
        # stale-starting bound, and these pins convict any drift between the leaf and the homes.
        self.assertEqual(MOD._husk.GRACE_S, 600)
        self.assertEqual(MOD._husk.PRELAUNCH_HOLD_S, 7200)
if __name__ == "__main__":
    unittest.main()

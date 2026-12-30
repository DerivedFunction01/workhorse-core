"""Pins for the overview's attendant face
(bin/gap_attendant.py): a run family's standing
attendant read from the run records' own collector
stamps — the registration surface the machinery
already carries (records.stamp_collector: collector_at
and the collector's caller-claim name) — composed per
family (caller, collector) at the family's freshest
stamp, fresh inside the records layer's own bound
(records.COLLECTOR_STALE_S), and joined to each run
entry whose record names that collector. A record
naming no collector carries no attendant key, and a
terminal record feeds no family. Production shapes:
the run record's collector stamps as the runner's
verbs and poll loops write them. Fictional callers
and drivers throughout."""

import json
import os
import unittest
from pathlib import Path
import testsupport
from tests.gap_overview_fixtures import MOD, NOW1, stage_runs, write


class GapOverviewAttendantCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        fresh = "2026-11-28T11:59:30+00:00"
        records = []

        def run(run_id, state, **fields):
            record = {
                "run_id": run_id,
                "job": "gate-job",
                "caller": "lane-a",
                "state": state,
                "session": "teal",
                "started_at": "2026-11-28T11:00:00+00:00",
                "last_evidence_at": fresh,
                "timeout_s": 18000,
            }
            record.update(fields)
            records.append(record)

        # One family, two carriers: the older carrier's
        # own stamp is an hour old, its sibling's is
        # seconds old — the family face is the freshest.
        run("att-old", "polling", collector="driver-a",
            collector_at="2026-11-28T11:00:00+00:00")
        run("att-young", "polling", collector="driver-a",
            collector_at=fresh)
        # A second family under the same caller, stale.
        run("att-stale", "polling", collector="driver-b",
            collector_at="2026-11-28T11:30:00+00:00")
        # The bound's edge: exactly COLLECTOR_STALE_S old
        # reads fresh (the home's reading is strict >).
        run("att-edge", "polling", collector="driver-c",
            collector_at="2026-11-28T11:50:00+00:00")
        # No collector named: no face joins.
        run("att-none", "polling")
        # A terminal record's fresh stamp feeds no family.
        run("att-term", "failed", collector="driver-a",
            collector_at="2026-11-28T11:59:50+00:00")
        stage_runs(self.tmp / "runs.db", records)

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
                    "jobs": [],
                }
            ),
        )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(
                    self.tmp / "repos.json"
                ),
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

    def test_family_face_is_the_freshest_stamp(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        faces = {
            (f["caller"], f["collector"]): f
            for f in ov["attendants"]
        }
        face = faces[("lane-a", "driver-a")]
        self.assertEqual(
            face["attended_at"], "2026-11-28T11:59:30+00:00"
        )
        self.assertEqual(face["age_s"], 30)
        self.assertTrue(face["fresh"])
        # Two non-terminal carriers; the terminal
        # record's fresher stamp is not counted.
        self.assertEqual(face["runs"], 2)
        stale = faces[("lane-a", "driver-b")]
        self.assertEqual(stale["age_s"], 1800)
        self.assertFalse(stale["fresh"])
        self.assertEqual(stale["runs"], 1)

    def test_reading_joins_each_family_member(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        # The sibling's fresh stamp carries the family:
        # the older carrier reads attended-fresh too.
        for run_id in ("att-old", "att-young"):
            reading = runs[run_id]["attendant"]
            self.assertEqual(reading["collector"], "driver-a")
            self.assertEqual(
                reading["attended_at"],
                "2026-11-28T11:59:30+00:00",
            )
            self.assertEqual(reading["age_s"], 30)
            self.assertTrue(reading["fresh"], run_id)
        self.assertFalse(runs["att-stale"]["attendant"]["fresh"])
        self.assertTrue(runs["att-edge"]["attendant"]["fresh"])
        self.assertEqual(
            runs["att-edge"]["attendant"]["age_s"], 600
        )

    def test_no_collector_no_face(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        runs = {r["run_id"]: r for r in ov["runs"]}
        self.assertNotIn("attendant", runs["att-none"])
        collectors = {f["collector"] for f in ov["attendants"]}
        self.assertEqual(
            collectors, {"driver-a", "driver-b", "driver-c"}
        )

    def test_bound_is_the_records_home_value(self):
        # The leaf loads its bound from its home —
        # records.COLLECTOR_STALE_S in the venue runner —
        # and this pin convicts any drift.
        self.assertEqual(MOD._attendant.STALE_S, 600)


if __name__ == "__main__":
    unittest.main()

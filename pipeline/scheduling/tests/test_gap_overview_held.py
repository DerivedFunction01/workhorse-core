"""Pins for bin/gap-overview: the held face."""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import MOD, NOW1, write
import testsupport


class GapOverviewHeldCase(unittest.TestCase):
    """The held face: a held record in the runs section
    carrying its hold block and admission_open, composed
    from the sampler's venue-state face at the hold's
    state key in step 1's saturation terms (bin/gap_held.py)
    — counted held in its lane, never live, frozen_evidence
    never set at any age, and no husk verdict joined.
    Production shapes: the run record's hold block as
    held.compose_hold stamps it, the venue-state file's
    standing fields. Fictional sessions throughout."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        runs = self.tmp / "runs"

        def hold(target, key, sampled):
            return {
                "target": target,
                "face": "session",
                "state_key": key,
                "verdict": "saturated",
                "pids_current": 90,
                "pids_capacity": 100,
                "sampled_at": sampled,
                "held_at": "2026-11-28T11:58:30+00:00",
                "held_count": 1,
                "attempts": 0,
                "last_read_at": "2026-11-28T11:58:30+00:00",
                "last_reading": {
                    "verdict": "saturated",
                    "venue": target,
                    "pids_current": 90,
                    "pids_capacity": 100,
                    "sampled_at": sampled,
                    "memory_current_bytes": None,
                    "memory_max_bytes": None,
                },
                "exit": None,
            }

        def held_run(run_id, target, key, sampled):
            write(
                runs / f"{run_id}.json",
                json.dumps(
                    {
                        "run_id": run_id,
                        "job": "gate-job",
                        "caller": "lane-a",
                        "state": "held",
                        "session": None,
                        "started_at": "2026-11-28T11:30:00+00:00",
                        "last_evidence_at": "2026-11-28T11:30:00+00:00",
                        "timeout_s": 18000,
                        "hold": hold(target, key, sampled),
                    }
                ),
            )

        held_run("held-open", "violet", "violet",
                 "2026-11-28T11:58:00+00:00")
        held_run("held-closed", "indigo", "indigo",
                 "2026-11-28T11:58:00+00:00")
        held_run("held-stale", "ochre", "ochre",
                 "2026-11-28T11:00:00+00:00")
        write(
            runs / "plain-run.json",
            json.dumps(
                {
                    "run_id": "plain-run",
                    "job": "gate-job",
                    "caller": "lane-a",
                    "state": "running",
                    "session": "violet",
                    "started_at": "2026-11-28T11:55:00+00:00",
                    "last_evidence_at": "2026-11-28T11:59:30+00:00",
                    "timeout_s": 18000,
                }
            ),
        )
        var = self.tmp / "venue-var"
        for name, state, sampled in (
            ("violet", "advancing", "2026-11-28T11:59:00+00:00"),
            ("indigo", "saturated", "2026-11-28T11:59:00+00:00"),
            ("ochre", "saturated", "2026-11-28T11:00:00+00:00"),
        ):
            write(
                var / f"venue-state-{name}.json",
                json.dumps(
                    {
                        "venue": name,
                        "state": state,
                        "sampled_at": sampled,
                        "pids_current": 90 if state == "saturated" else 3,
                        "pids_capacity": 100,
                        "jobs": [],
                    }
                ),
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

    def test_held_entry_carries_its_hold_face_and_admission(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        open_ = runs["held-open"]
        self.assertEqual(open_["state"], "held")
        self.assertIsNone(open_["session"])
        face = open_["hold"]
        self.assertEqual(face["target"], "violet")
        self.assertEqual(face["face"], "session")
        self.assertEqual(face["state_key"], "violet")
        self.assertEqual(face["verdict"], "saturated")
        self.assertEqual(face["pids_current"], 90)
        self.assertEqual(face["pids_capacity"], 100)
        self.assertEqual(face["held_at"], "2026-11-28T11:58:30+00:00")
        self.assertEqual(face["held_count"], 1)
        self.assertEqual(face["attempts"], 0)
        self.assertIsNone(face["exit"])
        self.assertEqual(
            face["last_reading"]["sampled_at"],
            "2026-11-28T11:58:00+00:00",
        )
        # The record's own timeout_s rides the entry —
        # the terminal bound the driver prices against
        # the hold's age (step 4).
        self.assertEqual(open_["timeout_s"], 18000)
        # The target's face has drained on a fresh file:
        # admission stands open.
        self.assertTrue(open_["admission_open"])
        # A fresh saturated face at the state key closes it.
        self.assertFalse(runs["held-closed"]["admission_open"])
        # A stale saturated face admits — a measure's
        # silence is not a verdict.
        self.assertTrue(runs["held-stale"]["admission_open"])

    def test_held_never_live_never_frozen_no_husk_no_flag(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        runs = {r["run_id"]: r for r in ov["runs"]}
        for run_id in ("held-open", "held-closed", "held-stale"):
            entry = runs[run_id]
            # Evidence aged 1800 s — past every bound —
            # and the flag still never sets on a held run.
            self.assertEqual(entry["evidence_age_s"], 1800, run_id)
            self.assertFalse(entry["frozen_evidence"], run_id)
            self.assertIsNone(entry["verdict"], run_id)
            self.assertIsNone(entry["verdict_session"], run_id)
            self.assertIsNone(entry["verdict_age_s"], run_id)
            self.assertFalse(entry["husk_ripened"], run_id)
            self.assertIsNone(entry["husk_basis"], run_id)
        lanes = {lane["caller"]: lane for lane in ov["lanes"]}
        lane = lanes["lane-a"]
        self.assertEqual(lane["live"], 1)
        self.assertEqual(lane["held"], 3)
        flagged_ids = {i["id"] for i in ov["flagged"]}
        for run_id in runs:
            self.assertNotIn(f"run:{run_id}", flagged_ids)

    def test_non_held_entry_shape_is_unmoved(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        plain = runs["plain-run"]
        self.assertEqual(
            set(plain),
            {
                "run_id", "job", "caller", "programme", "state",
                "session", "started_at", "last_evidence_at",
                "evidence_age_s", "frozen_evidence", "verdict",
                "verdict_session", "verdict_age_s", "husk_ripened",
                "husk_basis", "husk_face",
            },
        )
        self.assertNotIn("hold", plain)
        self.assertNotIn("admission_open", plain)


if __name__ == "__main__":
    unittest.main()

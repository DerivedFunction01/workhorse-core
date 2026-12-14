"""Pins for bin/gap-overview: the waiting-work face
(bin/gap_waiting.py).

The specimen is the idle-venue defect, fictionalized:
idle live venues standing while programme work stood
pending-unfired in the programmes' own records, and
the measure reporting no waiting work because it read
only the runner's queue face. The face prices three
components per programme — held run records (the
queue face, kept), claimable register rows, and armed
work standing with no live run of its own — and names
the idle live sessions beside the total.
"""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import MOD, NOW1, build_register_db, write
import testsupport


def _hold(target, key, sampled):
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


class GapOverviewWaitingCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def _build(self, with_live_run):
        tmp = self.tmp
        armed = tmp / "armed"
        armed.mkdir(parents=True)
        write(
            armed / "wb-armed-prog-a-fire-owed.json",
            json.dumps(
                {
                    "programme": "prog-a",
                    "project": "prog-a",
                    "bundle": "bundle-1",
                    "todo": "fire-owed",
                    "title": "re-fire owed",
                    "status": "doing",
                    "cadence_minutes": 15,
                    "armed_at": "2026-11-28T11:59:00+00:00",
                }
            ),
        )
        write(tmp / "repos.json", json.dumps({"repos": {}}))
        write(
            tmp / "callers.json",
            json.dumps(
                {"programmes": {"lane-a": "prog-a",
                                 "lane-b": "prog-b"}}
            ),
        )
        build_register_db(tmp / "register.db")
        runs = tmp / "runs"
        write(
            runs / "held-one.json",
            json.dumps(
                {
                    "run_id": "held-one",
                    "job": "gate-job",
                    "caller": "lane-b",
                    "state": "held",
                    "session": None,
                    "started_at": "2026-11-28T11:30:00+00:00",
                    "last_evidence_at":
                        "2026-11-28T11:30:00+00:00",
                    "timeout_s": 18000,
                    "hold": _hold(
                        "violet", "violet",
                        "2026-11-28T11:58:00+00:00"),
                }
            ),
        )
        if with_live_run:
            write(
                runs / "live-one.json",
                json.dumps(
                    {
                        "run_id": "live-one",
                        "job": "gate-job",
                        "caller": "lane-a",
                        "state": "running",
                        "session": "busy-one",
                        "started_at":
                            "2026-11-28T11:55:00+00:00",
                        "last_evidence_at":
                            "2026-11-28T11:59:30+00:00",
                        "timeout_s": 18000,
                    }
                ),
            )
        var = tmp / "venue-var"
        write(
            var / "lease-handover.json",
            json.dumps({"session": "handover", "jobs": []}),
        )
        write(
            var / "venue-state-idle-one.json",
            json.dumps(
                {
                    "venue": "idle-one",
                    "classification": "idle",
                    "state": "idle",
                    "sampled_at": NOW1,
                    "jobs": [],
                }
            ),
        )
        write(
            var / "venue-state-violet.json",
            json.dumps(
                {
                    "venue": "violet",
                    "state": "advancing",
                    "sampled_at": NOW1,
                    "pids_current": 3,
                    "pids_capacity": 100,
                    "jobs": [
                        {"verdict": "running",
                         "tree_alive": True}
                    ],
                }
            ),
        )
        if with_live_run:
            write(
                var / "venue-state-busy-one.json",
                json.dumps(
                    {
                        "venue": "busy-one",
                        "classification": "advancing",
                        "state": "advancing",
                        "sampled_at": NOW1,
                        "jobs": [
                            {"verdict": "running",
                             "tree_alive": True}
                        ],
                    }
                ),
            )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(
                    tmp / "repos.json"
                ),
                "GAP_OVERVIEW_RUNS_DIR": str(runs),
                "GAP_OVERVIEW_CALLERS": str(
                    tmp / "callers.json"
                ),
                "GAP_OVERVIEW_ATTENTION_DB": str(
                    tmp / "attention.db"
                ),
                "GAP_OVERVIEW_REGISTER_DB": str(
                    tmp / "register.db"
                ),
                "GAP_OVERVIEW_LOCAL_TEST_DISPOSITIONS": str(
                    tmp / "local-test-dispositions.json"
                ),
                "GAP_OVERVIEW_DERIVATIVE_STATE": str(
                    tmp / "derivative" / "state.json"
                ),
                "GAP_OVERVIEW_DERIVATIVE_HEARTBEAT": str(
                    tmp / "derivative" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_OUTBOX": str(tmp / "outbox.json"),
                "GAP_OVERVIEW_VENUE_VAR": str(var),
                "GAP_OVERVIEW_STATE_DIR": str(tmp / "state"),
                "GAP_OVERVIEW_NOW": NOW1,
            }
        )

    def overview(self):
        return json.loads(
            (self.tmp / "state" / "overview.json").read_text()
        )

    def test_pending_unfired_work_prices_as_waiting(self):
        """No live run anywhere: the armed programme's
        work is pending-unfired, the register's claimable
        rows wait, the held run waits — and the idle live
        session stands named beside the total."""
        self._build(with_live_run=False)
        self.assertEqual(MOD.main(["--once"]), 0)
        face = self.overview()["waiting_work"]
        prog_a = face["programmes"]["prog-a"]
        self.assertEqual(prog_a["armed_open"], 1)
        self.assertEqual(prog_a["active_runs"], 0)
        self.assertEqual(prog_a["armed_unfired"], 1)
        self.assertEqual(prog_a["waiting"], 1)
        reg = face["programmes"]["reg-prog"]
        self.assertEqual(reg["register_claimable"], 2)
        self.assertEqual(reg["waiting"], 2)
        prog_b = face["programmes"]["prog-b"]
        self.assertEqual(prog_b["held_runs"], ["held-one"])
        self.assertEqual(prog_b["waiting"], 1)
        self.assertEqual(face["total"], 4)
        self.assertEqual(face["idle_sessions"], ["idle-one"])
        self.assertTrue(face["idle_venue_waiting"])
        # The handover ledger is not a session: it stands
        # in no census entry and prices as no idle venue.
        sessions = {
            s["session"] for s in self.overview()["sessions"]
        }
        self.assertNotIn("handover", sessions)

    def test_live_run_clears_the_unfired_leg_only(self):
        """A programme with a run in flight has its
        placement in hand: its armed work no longer
        prices as pending-unfired, while the register
        and held legs stand untouched."""
        self._build(with_live_run=True)
        self.assertEqual(MOD.main(["--once"]), 0)
        face = self.overview()["waiting_work"]
        prog_a = face["programmes"]["prog-a"]
        self.assertEqual(prog_a["active_runs"], 1)
        self.assertEqual(prog_a["armed_unfired"], 0)
        self.assertEqual(prog_a["waiting"], 0)
        self.assertEqual(
            face["programmes"]["reg-prog"]["waiting"], 2
        )
        self.assertEqual(
            face["programmes"]["prog-b"]["waiting"], 1
        )
        self.assertEqual(face["total"], 3)
        self.assertEqual(face["idle_sessions"], ["idle-one"])
        self.assertTrue(face["idle_venue_waiting"])


if __name__ == "__main__":
    unittest.main()

"""Pins for bin/gap-overview's decisions section,
split from test_gap_overview.py at the line cap: the
decisions case carries its own minimal stores and
measures the outbox classes per class."""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import MOD, NOW1, stage_runs, write
import testsupport


class GapOverviewDecisionsCase(unittest.TestCase):
    """The decisions section: fabricated decision
    instances in the outbox and a fabricated journal,
    measured per class — pending, defaulted, vetoed,
    and the overdue-unactuated defect face. Minimal
    stores; every other source points at an absent
    scratch path so the pass reads this fixture only."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        (self.tmp / "armed").mkdir(parents=True)
        stage_runs(self.tmp / "runs.db", [])

        def instance(pid, slug, subject, deadline, state,
                     **extra):
            ping = {
                "id": pid,
                "kind": "agent-due",
                "body_ref": "bodies/decision-actuate.md",
                "created": "2026-11-28T11:00:00+00:00",
                "state": state,
                "job_id": f"decision-{slug}-{subject}",
                "detail": {
                    "decision_class": slug,
                    "deadline": deadline,
                    "subject": subject,
                    "default_payload": {"verb": "specimen"},
                },
            }
            ping.update(extra)
            return ping

        write(
            self.tmp / "outbox.json",
            json.dumps(
                {
                    "pings": [
                        # Inside its deadline: pending.
                        instance(
                            "d-pending", "unknown-writeoff",
                            "specimen-run-pending",
                            "2026-11-28T13:00:00+00:00", "pending",
                        ),
                        # Past its deadline, no journal
                        # entry: overdue-unactuated.
                        instance(
                            "d-overdue", "unknown-writeoff",
                            "specimen-run-overdue",
                            "2026-11-28T11:00:00+00:00", "pending",
                        ),
                        # Retired before its deadline with
                        # no journal entry: vetoed.
                        instance(
                            "d-vetoed", "unknown-writeoff",
                            "specimen-run-vetoed",
                            "2026-11-28T13:00:00+00:00", "acked",
                            acked_at="2026-11-28T11:30:00+00:00",
                        ),
                        # Past its deadline but journaled
                        # actuated: defaulted, not overdue.
                        instance(
                            "d-journaled", "lane-reassign",
                            "specimen-lane-journaled",
                            "2026-11-28T11:00:00+00:00", "pending",
                        ),
                        # Not a decision instance at all.
                        {
                            "id": "plain",
                            "kind": "agent-due",
                            "body_ref": "bodies/restart-reconcile.md",
                            "created": "2026-11-28T11:00:00+00:00",
                            "state": "pending",
                            "job_id": "restart-reconcile-x",
                            "detail": {},
                        },
                    ]
                }
            ),
        )

        def journal_entry(slug, subject, deadline, outcome):
            return {
                "class": slug,
                "subject": subject,
                "deadline": deadline,
                "outcome": outcome,
                "verb": "specimen",
                "result": "specimen result",
                "at": "2026-11-28T11:05:00+00:00",
            }

        write(
            self.tmp / "decision-actuate" / "journal.json",
            json.dumps(
                [
                    # Journal-only defaulted (its instance
                    # no longer stands in the outbox).
                    journal_entry(
                        "unknown-writeoff", "specimen-run-done",
                        "2026-11-28T11:00:00+00:00", "defaulted",
                    ),
                    journal_entry(
                        "lane-reassign", "specimen-lane-journaled",
                        "2026-11-28T11:00:00+00:00", "actuated",
                    ),
                    journal_entry(
                        "lane-reassign", "specimen-lane-vetoed",
                        "2026-11-28T11:00:00+00:00", "vetoed",
                    ),
                ]
            ),
        )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(self.tmp / "armed"),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(
                    self.tmp / "repos.json"
                ),
                "GAP_OVERVIEW_RUNS_DB": str(self.tmp / "runs.db"),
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
                "GAP_OVERVIEW_DECISION_JOURNAL": str(
                    self.tmp / "decision-actuate" / "journal.json"
                ),
                "GAP_OVERVIEW_VENUE_VAR": str(self.tmp / "venue-var"),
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

    def test_decisions_section_counts_each_class(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(
            ov["decisions"],
            {
                "present": True,
                "classes": {
                    "lane-reassign": {
                        "pending": 0,
                        "defaulted": 1,
                        "vetoed": 1,
                        "overdue_unactuated": 0,
                    },
                    "unknown-writeoff": {
                        "pending": 1,
                        "defaulted": 1,
                        "vetoed": 1,
                        "overdue_unactuated": 1,
                    },
                },
                "overdue": [
                    {
                        "class": "unknown-writeoff",
                        "subject": "specimen-run-overdue",
                        "deadline": "2026-11-28T11:00:00+00:00",
                        "ping_id": "d-overdue",
                    }
                ],
                "pending": 1,
                "defaulted": 2,
                "vetoed": 2,
                "overdue_unactuated": 1,
            },
        )

    def test_absent_journal_reads_as_empty(self):
        os.environ["GAP_OVERVIEW_DECISION_JOURNAL"] = str(
            self.tmp / "no-journal.json"
        )
        write(self.tmp / "outbox.json", json.dumps({"pings": []}))
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(
            ov["decisions"],
            {
                "present": False,
                "classes": {},
                "overdue": [],
                "pending": 0,
                "defaulted": 0,
                "vetoed": 0,
                "overdue_unactuated": 0,
            },
        )


if __name__ == "__main__":
    unittest.main()

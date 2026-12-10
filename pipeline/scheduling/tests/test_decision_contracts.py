"""Pins for the decision-class record contracts
(stall-cure Step 11, Step 2): the two shapes the
decision-actuate leg is built over, proven against
the real substrates in scratch state — a decision
instance planted through the dispatch Outbox reads
back whole with its class, deadline, subject, and
default payload intact, and a journal entry written
through the platform's unified writer round-trips
in shape. Fabricated instances only — fictional
subjects, no live store reads or writes.
"""

import importlib.util
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

import testsupport

from dispatch.ledger import Ledger  # noqa: E402
from dispatch.outbox import Outbox  # noqa: E402

PIPELINE_ROOT = Path(__file__).resolve().parents[2]

RAISED_AT = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
DEADLINE = "2026-11-28T13:00:00+00:00"

INSTANCE_DETAIL = {
    "decision_class": "unknown-writeoff",
    "deadline": DEADLINE,
    "subject": "specimen-run-1",
    "default_payload": {"verb": "write-off", "record_evidence": True},
}

JOURNAL_ENTRY = {
    "class": "unknown-writeoff",
    "subject": "specimen-run-1",
    "deadline": DEADLINE,
    "outcome": "defaulted",
    "verb": "write-off",
    "result": "written off at deadline",
    "at": "2026-11-28T13:00:05+00:00",
}


def _load_writer():
    """The pipeline platform's unified writer, loaded
    by path — the seam bin/gap-actuate binds."""
    path = PIPELINE_ROOT / "platform" / "writer.py"
    spec = importlib.util.spec_from_file_location(
        "pipeline_platform_writer", str(path)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DecisionInstanceContract(unittest.TestCase):
    def setUp(self):
        self.tmp = testsupport.scratch_dir()
        self.addCleanup(testsupport.release, self.tmp)
        self.state_dir = self.tmp / "sched-state"
        self.state_dir.mkdir(parents=True)

    def test_instance_reads_back_whole_through_the_substrate(self):
        outbox = Outbox(str(self.state_dir), Ledger(str(self.state_dir)))
        ping, created = outbox.add_or_coalesce(
            "decision-unknown-writeoff-specimen-run-1",
            RAISED_AT,
            "agent-due",
            body_ref="bodies/decision-actuate.md",
            detail=INSTANCE_DETAIL,
            now=RAISED_AT,
        )
        self.assertTrue(created)
        self.assertEqual(ping["state"], "pending")
        # A fresh Outbox over the same state dir — the
        # read the leg performs — sees the instance
        # with its detail intact.
        fresh = Outbox(str(self.state_dir), Ledger(str(self.state_dir)))
        standing = fresh.get(ping["id"])
        self.assertIsNotNone(standing)
        self.assertEqual(
            standing["job_id"], "decision-unknown-writeoff-specimen-run-1"
        )
        self.assertEqual(standing["kind"], "agent-due")
        self.assertEqual(standing["detail"], INSTANCE_DETAIL)
        self.assertEqual(
            standing["detail"]["decision_class"], "unknown-writeoff"
        )
        self.assertEqual(standing["detail"]["deadline"], DEADLINE)
        self.assertEqual(standing["detail"]["subject"], "specimen-run-1")
        self.assertEqual(
            standing["detail"]["default_payload"],
            {"verb": "write-off", "record_evidence": True},
        )
        self.assertIn(standing, fresh.pending())

    def test_instance_stands_on_disk_in_the_outbox_file(self):
        outbox = Outbox(str(self.state_dir), Ledger(str(self.state_dir)))
        ping, _created = outbox.add_or_coalesce(
            "decision-lane-reassign-specimen-lane-1",
            RAISED_AT,
            "agent-due",
            body_ref="bodies/decision-actuate.md",
            detail={
                "decision_class": "lane-reassign",
                "deadline": DEADLINE,
                "subject": "specimen-lane-1",
                "default_payload": {"verb": "spawn-successor"},
            },
            now=RAISED_AT,
        )
        on_disk = json.loads(
            (self.state_dir / "outbox.json").read_text(encoding="utf-8")
        )
        standing = [p for p in on_disk["pings"] if p["id"] == ping["id"]]
        self.assertEqual(len(standing), 1)
        self.assertEqual(
            standing[0]["detail"]["decision_class"], "lane-reassign"
        )


class DecisionJournalContract(unittest.TestCase):
    def setUp(self):
        self.tmp = testsupport.scratch_dir()
        self.addCleanup(testsupport.release, self.tmp)

    def test_journal_entry_round_trips_in_shape(self):
        writer = _load_writer()
        journal_path = (
            self.tmp / "decision-actuate" / "journal.json"
        )
        writer.staged_write(
            str(journal_path),
            json.dumps([JOURNAL_ENTRY], indent=1).encode("utf-8"),
        )
        read_back = json.loads(journal_path.read_text(encoding="utf-8"))
        self.assertEqual(read_back, [JOURNAL_ENTRY])
        entry = read_back[0]
        self.assertEqual(
            list(entry),
            ["class", "subject", "deadline", "outcome", "verb", "result", "at"],
        )


if __name__ == "__main__":
    unittest.main()

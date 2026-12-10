"""Pins for bin/decision-actuate, the scripted
decision-class actuation leg: fabricated registry
rows and fabricated instances only — each of the six
classes defaulting at its deadline in live mode (the
two mechanical verbs in-process, the four agent-act
verbs routed to the owning thread), a vetoed instance
left undecided with no journal entry, an unexpired
instance untouched, and shadow mode issuing nothing
while recording each would-actuate.
"""

import importlib.util
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path

import testsupport

BIN = Path(__file__).resolve().parents[1] / "bin" / "decision-actuate"
SPEC = importlib.util.spec_from_loader(
    "decision_actuate", loader=None
)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    code = fh.read()
exec(compile(code, str(BIN), "exec"), MOD.__dict__)

from dispatch.ledger import Ledger  # noqa: E402
from dispatch.outbox import Outbox  # noqa: E402

NOW = "2026-11-28T12:00:00+00:00"
RAISED_AT = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
DUE_DEADLINE = "2026-11-28T11:00:00+00:00"
OPEN_DEADLINE = "2026-11-28T13:00:00+00:00"

DECISION_CLASSES = [
    {
        "class": "refire-changed",
        "deadline_s": 3600,
        "default": "execute-refire",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "lane-reassign",
        "deadline_s": 900,
        "default": "spawn-successor",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "proof-expand",
        "deadline_s": 3600,
        "default": "expand-on-sample",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "landing-order",
        "deadline_s": 900,
        "default": "gate-complete-first",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "unknown-writeoff",
        "deadline_s": 3600,
        "default": "write-off",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "override-use",
        "deadline_s": 3600,
        "default": "execute-override-once",
        "review": "new evidence",
        "enabled": True,
    },
]

AGENT_ACT = {
    "lane-reassign": "specimen-lane-1",
    "proof-expand": "specimen-proof-1",
    "landing-order": "specimen-landing-1",
    "override-use": "specimen-override-1",
}


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class DecisionActuateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        self.calls = self.tmp / "venue-run-calls.txt"
        fake = self.tmp / "fake-venue-run"
        write(
            fake,
            "#!/bin/sh\n"
            f'echo "$@" >> "{self.calls}"\n'
            'if [ "$FAKE_VENUE_RUN_MODE" = "refuse" ]; then\n'
            '  echo "pin-unavailable: no session validates"\n'
            "  exit 3\n"
            "fi\n"
            'echo \'{"run_id": "succ-1", "state": "daemonized"}\'\n'
            "exit 0\n",
        )
        fake.chmod(0o755)
        write(
            self.tmp / "owners.yaml",
            "\n".join(
                [
                    "owners:",
                    "  venue-runner:",
                    '    chat: "chat-runner"',
                    "  lane-a:",
                    '    chat: "chat-a"',
                    "",
                ]
            ),
        )
        registry_path = self.tmp / "supervision-registry.json"
        write(
            registry_path,
            json.dumps({"decision_classes": DECISION_CLASSES}),
        )
        self.state_dir = self.tmp / "decision-state"
        self.outbox_dir = self.tmp / "sched-state"
        self.outbox_dir.mkdir(parents=True)
        os.environ.update(
            {
                "DECISION_ACTUATE_STATE_DIR": str(self.state_dir),
                "DECISION_ACTUATE_OUTBOX_DIR": str(self.outbox_dir),
                "DECISION_ACTUATE_VENUE_RUN": str(fake),
                "DECISION_ACTUATE_OWNERS": str(self.tmp / "owners.yaml"),
                "DECISION_ACTUATE_NOW": NOW,
                "ATTENTION_SUPERVISION_REGISTRY": str(registry_path),
            }
        )
        os.environ.pop("DECISION_ACTUATE_MODE", None)
        os.environ.pop("FAKE_VENUE_RUN_MODE", None)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def outbox(self):
        return Outbox(str(self.outbox_dir), Ledger(str(self.outbox_dir)))

    def plant(self, slug, subject, payload, deadline=DUE_DEADLINE,
              extra_detail=None):
        detail = {
            "decision_class": slug,
            "deadline": deadline,
            "subject": subject,
            "default_payload": payload,
        }
        if extra_detail:
            detail.update(extra_detail)
        ping, _created = self.outbox().add_or_coalesce(
            f"decision-{slug}-{subject}",
            RAISED_AT,
            "agent-due",
            body_ref="bodies/decision-actuate.md",
            detail=detail,
            now=RAISED_AT,
        )
        return ping

    def plant_all_six(self):
        pings = {}
        pings["refire-changed"] = self.plant(
            "refire-changed",
            "specimen-run-refire",
            {"job": "gate-job", "caller": "lane-a"},
        )
        for slug, subject in AGENT_ACT.items():
            pings[slug] = self.plant(
                slug, subject, {"caller": "lane-a"}
            )
        pings["unknown-writeoff"] = self.plant(
            "unknown-writeoff",
            "specimen-run-1",
            {"verb": "write-off", "record_evidence": True},
        )
        return pings

    def record(self):
        return json.loads(
            (self.state_dir / "pass-record.json").read_text()
        )

    def journal(self):
        path = self.state_dir / "journal.json"
        if not path.is_file():
            return []
        return json.loads(path.read_text())

    def by_class(self, entries, key="class"):
        return {e[key]: e for e in entries}

    def test_live_all_six_default_at_deadline(self):
        standing, _created = self.outbox().add_or_coalesce(
            "restart-reconcile-specimen",
            RAISED_AT,
            "agent-due",
            body_ref="bodies/restart-reconcile.md",
            detail={"run_id": "specimen-run-1"},
            now=RAISED_AT,
        )
        pings = self.plant_all_six()
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        acts = self.by_class(record["actuations"])
        self.assertEqual(len(acts), 6)
        for slug in acts:
            self.assertEqual(acts[slug]["status"], "defaulted", slug)
        # The journal carries one entry per class, in
        # the Step 2 form, verbs from the registry rows.
        journal = self.journal()
        self.assertEqual(len(journal), 6)
        entries = self.by_class(journal)
        expected_verbs = {
            row["class"]: row["default"] for row in DECISION_CLASSES
        }
        for slug, verb in expected_verbs.items():
            self.assertEqual(entries[slug]["verb"], verb, slug)
            self.assertEqual(entries[slug]["outcome"], "defaulted")
            self.assertEqual(
                list(entries[slug]),
                ["class", "subject", "deadline", "outcome",
                 "verb", "result", "at"],
            )
        # The re-fire fired once through the fake, naming
        # the job and caller, unpinned and daemonized.
        calls = self.calls.read_text().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertIn("gate-job", calls[0])
        self.assertIn("--caller lane-a", calls[0])
        self.assertIn("--daemonize", calls[0])
        self.assertNotIn("--session", calls[0])
        self.assertIn("succ-1", entries["refire-changed"]["result"])
        # The write-off acked the subject's standing ping.
        fresh = self.outbox()
        self.assertEqual(fresh.get(standing["id"])["state"], "acked")
        self.assertIn(
            standing["id"], entries["unknown-writeoff"]["result"]
        )
        # The agent-act verbs routed one ping each to
        # the owning thread, naming the decision.
        pending = {p["job_id"]: p for p in fresh.pending()}
        for slug, subject in AGENT_ACT.items():
            job_id = f"decision-act-{slug}-{subject}"
            self.assertIn(job_id, pending)
            detail = pending[job_id]["detail"]
            self.assertEqual(detail["target_chat"], "chat-a")
            self.assertEqual(detail["decision_class"], slug)
            self.assertEqual(detail["verb"], expected_verbs[slug])
            self.assertIn("defaulted at its deadline",
                          detail["decision"])
        # Every instance ping stands decided (acked), so
        # no later pass re-actuates it.
        for slug, ping in pings.items():
            self.assertEqual(
                fresh.get(ping["id"])["state"], "acked", slug
            )

    def test_refusal_records_and_journals_nothing(self):
        os.environ["FAKE_VENUE_RUN_MODE"] = "refuse"
        ping = self.plant(
            "refire-changed",
            "specimen-run-refire",
            {"job": "gate-job", "caller": "lane-a"},
        )
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        act = record["actuations"][0]
        self.assertEqual(act["status"], "refused")
        self.assertIn("no session validates", act["detail"])
        # The instance stands for the next pass.
        self.assertEqual(self.journal(), [])
        self.assertEqual(
            self.outbox().get(ping["id"])["state"], "pending"
        )

    def test_vetoed_instance_left_undecided(self):
        acked = self.plant(
            "lane-reassign",
            "specimen-lane-1",
            {"caller": "lane-a"},
        )
        self.outbox().ack(acked["id"])
        marked = self.plant(
            "proof-expand",
            "specimen-proof-1",
            {"caller": "lane-a"},
            extra_detail={"veto": True},
        )
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        # No journal actuation entry for either veto
        # form, and no routed ping was planted.
        self.assertEqual(self.journal(), [])
        fresh = self.outbox()
        job_ids = {p["job_id"] for p in fresh.pending()}
        self.assertNotIn("decision-act-lane-reassign-specimen-lane-1",
                         job_ids)
        self.assertNotIn("decision-act-proof-expand-specimen-proof-1",
                         job_ids)
        # The marked instance stands as it stood; the
        # pass record names its veto.
        self.assertEqual(fresh.get(marked["id"])["state"], "pending")
        acts = self.by_class(self.record()["actuations"])
        self.assertEqual(acts["proof-expand"]["status"], "vetoed")

    def test_unexpired_instance_untouched(self):
        ping = self.plant(
            "landing-order",
            "specimen-landing-1",
            {"caller": "lane-a"},
            deadline=OPEN_DEADLINE,
        )
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        self.assertEqual(self.journal(), [])
        fresh = self.outbox()
        self.assertEqual(fresh.get(ping["id"])["state"], "pending")
        job_ids = {p["job_id"] for p in fresh.pending()}
        self.assertNotIn(
            "decision-act-landing-order-specimen-landing-1", job_ids
        )
        act = self.record()["actuations"][0]
        self.assertEqual(act["status"], "pending")

    def test_shadow_issues_nothing_and_records_would_actuate(self):
        pings = self.plant_all_six()
        before = (self.outbox_dir / "outbox.json").read_bytes()
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        self.assertEqual(record["mode"], "shadow")
        acts = self.by_class(record["actuations"])
        self.assertEqual(len(acts), 6)
        for slug in acts:
            self.assertEqual(acts[slug]["status"], "would-actuate", slug)
        # Nothing issued: no fire, no outbox write, no
        # journal write (a shadow pass consumes nothing).
        self.assertFalse(self.calls.exists())
        self.assertEqual(
            (self.outbox_dir / "outbox.json").read_bytes(), before
        )
        self.assertFalse((self.state_dir / "journal.json").exists())
        fresh = self.outbox()
        for slug, ping in pings.items():
            self.assertEqual(
                fresh.get(ping["id"])["state"], "pending", slug
            )

    def test_missing_registry_config_is_inert_not_a_defect(self):
        # No decision-class rows declared: every
        # instance stands with no class row and nothing
        # actuates — the machinery is inert, exit 0.
        write(
            self.tmp / "supervision-registry.json",
            json.dumps({"declarations": []}),
        )
        self.plant(
            "lane-reassign",
            "specimen-lane-1",
            {"caller": "lane-a"},
        )
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        act = self.record()["actuations"][0]
        self.assertEqual(act["status"], "no-class-row")
        self.assertEqual(self.journal(), [])

    def test_usage_refusals(self):
        self.assertEqual(MOD.main(["--bogus"]), 2)
        self.assertEqual(MOD.main(["--mode", "bogus"]), 2)


if __name__ == "__main__":
    unittest.main()

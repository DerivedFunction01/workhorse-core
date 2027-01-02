"""Pins for the gap actuation leg's candidacy cure (bin/gap_replace.py, planned into bin/gap-actuate): the basis split.
A candidate whose only basis is the record's evidence clock records evidence-only and fires nothing, in live mode as in shadow; a process-face-corroborated candidate fires as before; an evidence-face husk ripening records evidence-only; a run under a fresh attendant is never a candidate, even with a corroborated basis standing beside the attendant face; a stale attendant face corroborates (attendant-absence).
The closing specimen is the s01 form in record form, end to end through bin/gap-overview: a polling carrier whose evidence clock froze at launch while its venue-side tree stands live reads evidence-only, its recorded successor none. Fictional fixtures only."""

import importlib.util
import json
import os
import unittest
from pathlib import Path
import testsupport
from tests.gap_overview_fixtures import MOD as OVERVIEW_MOD
from tests.gap_overview_fixtures import build_runs_db
from tests.gap_overview_fixtures import write

BIN = Path(__file__).resolve().parents[1] / "bin" / "gap-actuate"
SPEC = importlib.util.spec_from_loader(
    "gap_actuate", loader=None
)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    code = fh.read()
exec(compile(code, str(BIN), "exec"), MOD.__dict__)

from dispatch.ledger import Ledger  # noqa: E402
from dispatch.outbox import Outbox  # noqa: E402

NOW = "2026-11-28T12:00:00+00:00"


def run_entry(run_id, **fields):
    entry = {
        "run_id": run_id,
        "job": "gate-job",
        "caller": "lane-a",
        "programme": "proj",
        "state": "polling",
        "session": "teal",
        "started_at": "2026-11-28T08:00:00+00:00",
        "last_evidence_at": "2026-11-28T08:00:00+00:00",
        "evidence_age_s": 14400,
        "frozen_evidence": True,
        "verdict": None,
        "verdict_session": None,
        "verdict_age_s": None,
        "husk_ripened": False,
        "husk_basis": None,
        "husk_face": None,
    }
    entry.update(fields)
    return entry


class GapActuateCandidacyCase(unittest.TestCase):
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
            'echo \'{"run_id": "succ-1", "state": "daemonized"}\'\n'
            "exit 0\n",
        )
        fake.chmod(0o755)
        write(
            self.tmp / "owners.yaml",
            "\n".join(
                [
                    "owners:",
                    "  lane-a:",
                    '    chat: "chat-a"',
                    "",
                ]
            ),
        )
        self.overview_path = self.tmp / "overview.json"
        self.state_dir = self.tmp / "actuate-state"
        self.outbox_dir = self.tmp / "sched-state"
        self.outbox_dir.mkdir(parents=True)
        os.environ.update(
            {
                "GAP_ACTUATE_OVERVIEW": str(self.overview_path),
                "GAP_ACTUATE_STATE_DIR": str(self.state_dir),
                "GAP_ACTUATE_OUTBOX_DIR": str(self.outbox_dir),
                "GAP_ACTUATE_VENUE_RUN": str(fake),
                "GAP_ACTUATE_OWNERS": str(self.tmp / "owners.yaml"),
                "GAP_ACTUATE_NOW": NOW,
            }
        )
        os.environ.pop("GAP_ACTUATE_MODE", None)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def drive(self, runs, mode=None):
        write(
            self.overview_path,
            json.dumps(
                {
                    "as_of": NOW,
                    "runs": runs,
                    "sessions": [],
                    "terminal_unconsumed_candidates": [],
                }
            ),
        )
        argv = ["--once"] + (["--mode", mode] if mode else [])
        self.assertEqual(MOD.main(argv), 0)
        return json.loads(
            (self.state_dir / "pass-record.json").read_text()
        )

    def replacements(self, record):
        return [
            a for a in record["actuations"]
            if a["kind"] == "replacement"
        ]

    def pending(self):
        outbox = Outbox(str(self.outbox_dir), Ledger(str(self.outbox_dir)))
        return outbox.pending()

    def ack(self, ping_id):
        outbox = Outbox(str(self.outbox_dir), Ledger(str(self.outbox_dir)))
        outbox.ack(ping_id)

    def test_frozen_only_records_evidence_only_in_live(self):
        record = self.drive([run_entry("frozen-only")], mode="live")
        repl = self.replacements(record)
        self.assertEqual(len(repl), 1)
        entry = repl[0]
        self.assertEqual(entry["status"], "evidence-only")
        self.assertEqual(entry["basis"], "frozen-evidence")
        self.assertIsNone(entry["corroboration"])
        self.assertIsNone(entry["successor_run_id"])
        self.assertEqual(entry["target_chat"], "chat-a")
        # No fire issued, no successor recorded.
        self.assertFalse(self.calls.exists())
        state = json.loads(
            (self.state_dir / "state.json").read_text()
        )
        self.assertEqual(state["replacements"], {})
        # The measure is delivered in the sampler-staleness form: one agent-due ping,
        # coalesced per run.
        pings = [
            p for p in self.pending()
            if p["job_id"] == "gap-actuate-evidence-only-frozen-only"
        ]
        self.assertEqual(len(pings), 1)
        self.assertEqual(pings[0]["kind"], "agent-due")
        self.assertEqual(
            pings[0]["body_ref"], "bodies/gap-actuate.md"
        )
        self.assertEqual(pings[0]["id"], entry["ping_id"])
        detail = pings[0]["detail"]
        self.assertEqual(detail["kind"], "evidence-only")
        self.assertEqual(detail["target_chat"], "chat-a")
        self.assertEqual(detail["run_id"], "frozen-only")
        self.assertEqual(detail["basis"], "frozen-evidence")

    def test_dispositioned_face_suppresses_the_replant(self):
        first = self.drive([run_entry("frozen-only")], mode="live")
        ping_id = self.replacements(first)[0]["ping_id"]
        self.assertIsNotNone(ping_id)
        self.ack(ping_id)
        record = self.drive([run_entry("frozen-only")], mode="live")
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "evidence-only")
        self.assertIsNone(entry["ping_id"])
        self.assertEqual(entry["suppressed_by"], ping_id)
        self.assertEqual(self.pending(), [])

    def test_changed_face_plants_fresh_after_a_disposition(self):
        first = self.drive([run_entry("frozen-only")], mode="live")
        ping_id = self.replacements(first)[0]["ping_id"]
        self.ack(ping_id)
        advanced = run_entry(
            "frozen-only",
            evidence_sampled_at="2026-11-28T11:59:00+00:00",
            evidence_leg="poll",
        )
        record = self.drive([advanced], mode="live")
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "evidence-only")
        self.assertIsNotNone(entry["ping_id"])
        self.assertNotEqual(entry["ping_id"], ping_id)
        self.assertNotIn("suppressed_by", entry)
        pings = [
            p for p in self.pending()
            if p["job_id"] == "gap-actuate-evidence-only-frozen-only"
        ]
        self.assertEqual(len(pings), 1)
        self.assertEqual(
            pings[0]["detail"]["face"]["sample_time"],
            "2026-11-28T11:59:00+00:00",
        )

    def test_standing_ping_coalesces_without_a_disposition(self):
        first = self.drive([run_entry("frozen-only")], mode="live")
        ping_id = self.replacements(first)[0]["ping_id"]
        record = self.drive([run_entry("frozen-only")], mode="live")
        entry = self.replacements(record)[0]
        self.assertEqual(entry["ping_id"], ping_id)
        self.assertNotIn("suppressed_by", entry)
        self.assertEqual(len(self.pending()), 1)

    def test_frozen_only_shadow_records_evidence_only(self):
        record = self.drive([run_entry("frozen-only")])
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "evidence-only")
        self.assertIsNone(entry["ping_id"])
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.outbox_dir / "outbox.json").exists())
        self.assertFalse((self.state_dir / "state.json").exists())

    def test_process_face_corroboration_fires(self):
        record = self.drive(
            [
                run_entry(
                    "corrob-1",
                    verdict="wedged",
                    verdict_session="teal",
                    verdict_age_s=3600,
                    husk_ripened=True,
                    husk_basis="wedged",
                    husk_face="process",
                )
            ],
            mode="live",
        )
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(entry["corroboration"], "process-face")
        self.assertEqual(entry["successor_run_id"], "succ-1")
        self.assertEqual(
            len(self.calls.read_text().splitlines()), 1
        )

    def test_evidence_face_husk_ripening_is_evidence_only(self):
        record = self.drive(
            [
                run_entry(
                    "husk-ev",
                    frozen_evidence=False,
                    evidence_age_s=60,
                    verdict="wedged",
                    verdict_session="teal",
                    verdict_age_s=3600,
                    husk_ripened=True,
                    husk_basis="wedged",
                    husk_face="evidence",
                )
            ],
            mode="live",
        )
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "evidence-only")
        self.assertIsNone(entry["corroboration"])
        self.assertIsNone(entry["successor_run_id"])
        self.assertFalse(self.calls.exists())

    def test_fresh_attendant_is_never_a_candidate(self):
        record = self.drive(
            [
                run_entry(
                    "attended-1",
                    verdict="wedged",
                    verdict_session="teal",
                    verdict_age_s=3600,
                    husk_ripened=True,
                    husk_basis="wedged",
                    husk_face="process",
                    attendant={
                        "collector": "driver-a",
                        "attended_at": "2026-11-28T11:59:30+00:00",
                        "age_s": 30,
                        "fresh": True,
                    },
                )
            ],
            mode="live",
        )
        # No actuation entry at all: the run enters no
        # plan, on any basis.
        self.assertEqual(self.replacements(record), [])
        self.assertFalse(self.calls.exists())

    def declare_exclusions(self, families):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        write(
            self.state_dir / "exclusions.json",
            json.dumps({"families": families}),
        )

    def corroborated(self, run_id, **fields):
        fields.setdefault("verdict", "wedged")
        fields.setdefault("verdict_session", "teal")
        fields.setdefault("verdict_age_s", 3600)
        fields.setdefault("husk_ripened", True)
        fields.setdefault("husk_basis", "wedged")
        fields.setdefault("husk_face", "process")
        return run_entry(run_id, **fields)

    def test_excluded_family_is_never_a_candidate(self):
        self.declare_exclusions(
            [{"job": r"^retired-job-s\d+$", "reason": "retired"}]
        )
        record = self.drive(
            [self.corroborated("retired-1", job="retired-job-s01")],
            mode="live",
        )
        # The basis is corroborated and would fire without the declaration; the family is retired, so the run enters no plan at all:
        # even a true stall fires nothing.
        self.assertEqual(self.replacements(record), [])
        self.assertFalse(self.calls.exists())

    def test_exclusion_leaves_other_families_fireable(self):
        self.declare_exclusions(
            [{"job": r"^retired-job-s\d+$", "reason": "retired"}]
        )
        record = self.drive(
            [self.corroborated("standing-1")], mode="live"
        )
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(entry["successor_run_id"], "succ-1")

    def test_exclusion_match_is_the_declared_pattern(self):
        self.declare_exclusions(
            [{"job": r"^retired-job-s\d+$", "reason": "retired"}]
        )
        record = self.drive(
            [self.corroborated("sibling-1", job="retired-job-x01")],
            mode="live",
        )
        # The sibling family shares the prefix but not the declared pattern: it is not retired, and
        # its corroborated stall still fires.
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(entry["successor_run_id"], "succ-1")

    def test_stale_attendant_corroborates_a_frozen_run(self):
        record = self.drive(
            [
                run_entry(
                    "orphan-1",
                    attendant={
                        "collector": "driver-a",
                        "attended_at": "2026-11-28T08:05:00+00:00",
                        "age_s": 14100,
                        "fresh": False,
                    },
                )
            ],
            mode="live",
        )
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(
            entry["corroboration"], "attendant-absence"
        )
        self.assertEqual(entry["successor_run_id"], "succ-1")

    def test_s01_specimen_in_record_form(self):
        # The record: a polling carrier whose evidence stamp is its launch stamp (frozen at launch, four hours on). The venue face: its tree
        # stands live and advancing on the sampler's process read. Through the overview, then the actuation leg in live mode.
        db = self.tmp / "s01-results" / "runs.db"
        build_runs_db(
            db,
            [
                {
                    "run_id": "carrier-s01",
                    "job": "carrier-job",
                    "caller": "lane-a",
                    "state": "polling",
                    "session": "teal",
                    "started_at": "2026-11-28T08:00:00+00:00",
                    "last_evidence_at": "2026-11-28T08:00:00+00:00",
                    "timeout_s": 18000,
                }
            ],
        )
        var = self.tmp / "s01-var"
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
                        {
                            "run_id": "carrier-s01",
                            "caller": "lane-a",
                            "root_pid": 4242,
                            "tree_alive": True,
                            "cpu_s": 4000.0,
                            "cpu_delta_s": 12.0,
                            "rss_bytes": None,
                            "verdict": "advancing",
                        }
                    ],
                }
            ),
        )
        armed = self.tmp / "s01-armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(
                    self.tmp / "repos.json"
                ),
                "GAP_OVERVIEW_RUNS_DB": str(db),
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
                "GAP_OVERVIEW_OUTBOX": str(self.tmp / "outbox.json"),
                "GAP_OVERVIEW_VENUE_VAR": str(var),
                "GAP_OVERVIEW_STATE_DIR": str(self.tmp / "ov-state"),
                "GAP_OVERVIEW_NOW": NOW,
            }
        )
        self.assertEqual(OVERVIEW_MOD.main(["--once"]), 0)
        overview = json.loads(
            (self.tmp / "ov-state" / "overview.json").read_text()
        )
        entry = {r["run_id"]: r for r in overview["runs"]}[
            "carrier-s01"
        ]
        # The overview's own reading: frozen on the
        # record clock, unripened on the live tree.
        self.assertTrue(entry["frozen_evidence"])
        self.assertFalse(entry["husk_ripened"])
        self.assertEqual(entry["husk_face"], "process")
        os.environ["GAP_ACTUATE_OVERVIEW"] = str(
            self.tmp / "ov-state" / "overview.json"
        )
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = json.loads(
            (self.state_dir / "pass-record.json").read_text()
        )
        repl = self.replacements(record)
        self.assertEqual(len(repl), 1)
        self.assertEqual(repl[0]["status"], "evidence-only")
        self.assertIsNone(repl[0]["successor_run_id"])
        self.assertFalse(self.calls.exists())
        state = json.loads(
            (self.state_dir / "state.json").read_text()
        )
        self.assertEqual(state["replacements"], {})


def corrob_entry(run_id, **fields):
    """A corroborated candidate: a process-face husk ripening, the fireable basis of the candidacy
    split, on the shared fixture form."""
    base = {
        "verdict": "wedged",
        "verdict_session": "teal",
        "verdict_age_s": 3600,
        "husk_ripened": True,
        "husk_basis": "wedged",
        "husk_face": "process",
    }
    base.update(fields)
    return run_entry(run_id, **base)


class ReplacementBoundsCase(unittest.TestCase):
    """Pins for the re-placement bound (bin/gap_replace.py priced into bin/gap-actuate): attempts price against a frozen run at a bound with a doubling backoff, so the union-gate pile-up form, four re-placements of one frozen run in sixteen minutes, cannot form; a legacy single-successor state entry prices as one attempt, and a fire records its attempt in the leg's state.
    The harness is the candidacy case's form, self-contained. Fictional fixtures only."""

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
            'echo \'{"run_id": "succ-1", "state": "daemonized"}\'\n'
            "exit 0\n",
        )
        fake.chmod(0o755)
        write(
            self.tmp / "owners.yaml",
            "\n".join(
                [
                    "owners:",
                    "  lane-a:",
                    '    chat: "chat-a"',
                    "",
                ]
            ),
        )
        self.overview_path = self.tmp / "overview.json"
        self.state_dir = self.tmp / "actuate-state"
        self.outbox_dir = self.tmp / "sched-state"
        self.outbox_dir.mkdir(parents=True)
        os.environ.update(
            {
                "GAP_ACTUATE_OVERVIEW": str(self.overview_path),
                "GAP_ACTUATE_STATE_DIR": str(self.state_dir),
                "GAP_ACTUATE_OUTBOX_DIR": str(self.outbox_dir),
                "GAP_ACTUATE_VENUE_RUN": str(fake),
                "GAP_ACTUATE_OWNERS": str(self.tmp / "owners.yaml"),
                "GAP_ACTUATE_NOW": NOW,
            }
        )
        os.environ.pop("GAP_ACTUATE_MODE", None)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def drive(self, runs, mode=None):
        write(
            self.overview_path,
            json.dumps(
                {
                    "as_of": NOW,
                    "runs": runs,
                    "sessions": [],
                    "terminal_unconsumed_candidates": [],
                }
            ),
        )
        argv = ["--once"] + (["--mode", mode] if mode else [])
        self.assertEqual(MOD.main(argv), 0)
        return json.loads(
            (self.state_dir / "pass-record.json").read_text()
        )

    def replacements(self, record):
        return [
            a for a in record["actuations"]
            if a["kind"] == "replacement"
        ]

    def pending(self):
        outbox = Outbox(str(self.outbox_dir), Ledger(str(self.outbox_dir)))
        return outbox.pending()

    def seed_replacements(self, replacements):
        write(
            self.state_dir / "state.json",
            json.dumps(
                {
                    "replacements": replacements,
                    "collected": {},
                    "admissions": {},
                }
            ),
        )

    def test_attempt_bound_exhausts_and_delivers(self):
        attempts = [
            {
                "successor_run_id": f"s{n}",
                "at": f"2026-11-28T0{7 + n}:00:00+00:00",
            }
            for n in (1, 2, 3)
        ]
        self.seed_replacements(
            {
                "frozen-1": {
                    "successor_run_id": "s3",
                    "job": "gate-job",
                    "caller": "lane-a",
                    "at": "2026-11-28T10:00:00+00:00",
                    "attempts": attempts,
                }
            }
        )
        record = self.drive([corrob_entry("frozen-1")], mode="live")
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "attempts-exhausted")
        self.assertEqual(entry["attempts"], 3)
        self.assertIsNone(entry["successor_run_id"])
        self.assertFalse(self.calls.exists())
        # The exhaustion is delivered to the owning lane
        # as one coalesced standing item.
        pings = [
            p for p in self.pending()
            if p["job_id"] == "gap-actuate-evidence-only-frozen-1"
        ]
        self.assertEqual(len(pings), 1)
        self.assertEqual(entry["ping_id"], pings[0]["id"])

    def test_backoff_bars_a_fresh_attempt(self):
        self.seed_replacements(
            {
                "frozen-1": {
                    "successor_run_id": "s1",
                    "job": "gate-job",
                    "caller": "lane-a",
                    "at": "2026-11-28T11:59:00+00:00",
                    "attempts": [
                        {
                            "successor_run_id": "s1",
                            "at": "2026-11-28T11:59:00+00:00",
                        }
                    ],
                }
            }
        )
        record = self.drive([corrob_entry("frozen-1")], mode="live")
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "backoff")
        self.assertEqual(entry["attempts"], 1)
        self.assertEqual(
            entry["backoff_until"], "2026-11-28T12:14:00+00:00"
        )
        self.assertFalse(self.calls.exists())

    def test_backoff_lapsed_attempt_fires_and_records(self):
        self.seed_replacements(
            {
                "frozen-1": {
                    "successor_run_id": "s1",
                    "job": "gate-job",
                    "caller": "lane-a",
                    "at": "2026-11-28T11:00:00+00:00",
                    "attempts": [
                        {
                            "successor_run_id": "s1",
                            "at": "2026-11-28T11:00:00+00:00",
                        }
                    ],
                }
            }
        )
        record = self.drive([corrob_entry("frozen-1")], mode="live")
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(entry["successor_run_id"], "succ-1")
        state = json.loads(
            (self.state_dir / "state.json").read_text()
        )
        attempts = state["replacements"]["frozen-1"]["attempts"]
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0]["successor_run_id"], "s1")
        self.assertEqual(attempts[1]["successor_run_id"], "succ-1")
        self.assertEqual(attempts[1]["at"], NOW)

    def test_legacy_entry_prices_as_one_attempt(self):
        self.seed_replacements(
            {
                "frozen-1": {
                    "successor_run_id": "s1",
                    "job": "gate-job",
                    "caller": "lane-a",
                    "at": "2026-11-28T11:59:30+00:00",
                }
            }
        )
        record = self.drive([corrob_entry("frozen-1")], mode="live")
        entry = self.replacements(record)[0]
        self.assertEqual(entry["status"], "backoff")
        self.assertEqual(entry["attempts"], 1)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()

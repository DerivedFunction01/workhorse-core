"""Pins for the consolidation Lane E cures
(bin/gap-actuate + bin/gap_replace.py, register C9;
bin/gap-overview, register C10): a disposition of
record bars a replacement outright (the T210955Z
specimen: a replacement fired while a program hold
stood that the leg had no intake to read), candidacy
prices only a fresh stamped evidence face (Lane A's
sample_time / source_leg contract, against the venue
type's clock), a do-not-collect disposition bars a
collect delivery, and a stall is determined only on
a healthy channel plus a work-evidence read — never
on a stamp absence the measuring channel itself
manufactured (the wb-absent wave, a boot inside the
miss window, the fin-history done-entire line).
Fictional fixtures only: fixture state dirs, fixture
dispositions, fixture boot windows; no leg runs
against a live state dir."""

import importlib.util
import json
import os
import unittest
from pathlib import Path

import testsupport
from tests.gap_overview_fixtures import MOD as OVERVIEW_MOD
from tests.gap_overview_fixtures import write

BIN = Path(__file__).resolve().parents[1] / "bin" / "gap-actuate"
SPEC = importlib.util.spec_from_loader("gap_actuate_e", loader=None)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    _code = fh.read()
exec(compile(_code, str(BIN), "exec"), MOD.__dict__)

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
        "verdict": "wedged",
        "verdict_session": "teal",
        "verdict_age_s": 3600,
        "husk_ripened": True,
        "husk_basis": "wedged",
        "husk_face": "process",
    }
    entry.update(fields)
    return entry


class ActuateCase(unittest.TestCase):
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
                ["owners:", "  lane-a:", '    chat: "chat-a"', ""]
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
        os.environ.pop("GAP_ACTUATE_DISPOSITIONS", None)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def declare_dispositions(self, entries):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        write(
            self.state_dir / "dispositions.json",
            json.dumps({"dispositions": entries}),
        )

    def drive(self, runs, candidates=(), mode="live"):
        write(
            self.overview_path,
            json.dumps(
                {
                    "as_of": NOW,
                    "runs": runs,
                    "sessions": [],
                    "terminal_unconsumed_candidates": list(candidates),
                }
            ),
        )
        self.assertEqual(MOD.main(["--once", "--mode", mode]), 0)
        return json.loads(
            (self.state_dir / "pass-record.json").read_text()
        )

    def by_kind(self, record, kind):
        return [a for a in record["actuations"] if a["kind"] == kind]

    def pending(self):
        # The outbox substrate's own file, read raw:
        # a delivered ping stands there as a pending
        # entry, a barred one never lands.
        path = self.outbox_dir / "outbox.json"
        if not path.is_file():
            return []
        data = json.loads(path.read_text())
        return [
            p for p in data.get("pings") or []
            if p.get("state") == "pending"
        ]

    def test_hold_disposition_bars_a_corroborated_candidate(self):
        # The T210955Z form: the basis is corroborated
        # and would fire, but a program hold of record
        # names the run — candidacy is barred outright.
        self.declare_dispositions(
            [{"run_id": "held-1", "kind": "hold",
              "reason": "program hold of record"}]
        )
        record = self.drive([run_entry("held-1")])
        entry = self.by_kind(record, "replacement")[0]
        self.assertEqual(entry["status"], "disposition-held")
        self.assertEqual(entry["disposition"]["kind"], "hold")
        self.assertIsNone(entry["successor_run_id"])
        self.assertFalse(self.calls.exists())
        self.assertEqual(self.pending(), [])
        state = json.loads((self.state_dir / "state.json").read_text())
        self.assertEqual(state["replacements"], {})

    def test_adopted_carrier_bars_by_job_pattern(self):
        self.declare_dispositions(
            [{"job": r"^gate-job$", "kind": "adopted-carrier"}]
        )
        record = self.drive([run_entry("adopted-1")])
        entry = self.by_kind(record, "replacement")[0]
        self.assertEqual(entry["status"], "disposition-held")
        self.assertEqual(
            entry["disposition"]["kind"], "adopted-carrier"
        )
        self.assertFalse(self.calls.exists())

    def test_do_not_collect_bars_the_collect_delivery(self):
        self.declare_dispositions(
            [{"run_id": "term-1", "kind": "do-not-collect"}]
        )
        cand = {
            "run_id": "term-1",
            "job": "gate-job",
            "caller": "lane-a",
            "programme": "proj",
            "session": "teal",
            "terminal_state": "complete",
            "terminal_at": "2026-11-28T11:00:00+00:00",
        }
        record = self.drive([], candidates=[cand])
        entry = self.by_kind(record, "collect")[0]
        self.assertEqual(entry["status"], "disposition-held")
        self.assertIsNone(entry["ping_id"])
        self.assertEqual(self.pending(), [])
        state = json.loads((self.state_dir / "state.json").read_text())
        self.assertEqual(state["collected"], {})

    def test_stale_stamped_face_prices_no_replacement(self):
        # Lane A's contract stamped, past the
        # ephemeral clock (900 s): the corroborated
        # basis stands beside a frozen projection and
        # fires nothing.
        record = self.drive(
            [
                run_entry(
                    "stale-face-1",
                    venue_kind="colab",
                    sample_time="2026-11-28T11:00:00+00:00",
                    source_leg="collector",
                )
            ]
        )
        entry = self.by_kind(record, "replacement")[0]
        self.assertEqual(entry["status"], "evidence-only")
        self.assertIsNone(entry["corroboration"])
        self.assertEqual(entry["face"]["face_age_s"], 3600)
        self.assertEqual(entry["face"]["face_clock_s"], 900)
        self.assertFalse(entry["face"]["face_fresh"])
        self.assertFalse(self.calls.exists())

    def test_fresh_stamped_face_fires(self):
        record = self.drive(
            [
                run_entry(
                    "fresh-face-1",
                    venue_kind="colab",
                    sample_time="2026-11-28T11:59:00+00:00",
                    source_leg="collector",
                )
            ]
        )
        entry = self.by_kind(record, "replacement")[0]
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(entry["successor_run_id"], "succ-1")
        self.assertTrue(entry["face"]["face_fresh"])

    def test_lane_a_field_names_price_the_face(self):
        # The contract as Lane A landed it in the
        # worktree: evidence_sampled_at / evidence_leg
        # on the record, the venue naming its type.
        record = self.drive(
            [
                run_entry(
                    "lane-a-face-1",
                    venue="colab",
                    evidence_sampled_at="2026-11-28T11:00:00+00:00",
                    evidence_leg="collector",
                )
            ]
        )
        entry = self.by_kind(record, "replacement")[0]
        self.assertEqual(entry["status"], "evidence-only")
        self.assertEqual(
            entry["face"]["sample_time"], "2026-11-28T11:00:00+00:00"
        )
        self.assertEqual(entry["face"]["source_leg"], "collector")
        self.assertFalse(entry["face"]["face_fresh"])
        self.assertFalse(self.calls.exists())

    def test_persistent_clock_is_two_cadences(self):
        # 1,000 s is past the ephemeral clock but
        # inside the persistent (local) clock of
        # 1,800 s: the face still prices.
        record = self.drive(
            [
                run_entry(
                    "local-face-1",
                    venue_kind="local",
                    sample_time="2026-11-28T11:43:20+00:00",
                    source_leg="sampler",
                )
            ]
        )
        entry = self.by_kind(record, "replacement")[0]
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(entry["face"]["face_clock_s"], 1800)
        self.assertTrue(entry["face"]["face_fresh"])


class OverviewStallCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        self.root = self.tmp / "proj"
        self.armed = self.tmp / "armed"
        self.runs = self.tmp / "runs"
        self.armed.mkdir(parents=True, exist_ok=True)
        self.runs.mkdir(parents=True, exist_ok=True)
        self.boots = self.tmp / "boots.json"
        write(self.boots, json.dumps([]))
        write(self.tmp / "repos.json", json.dumps(
            {"repos": {"proj": {"root": str(self.root),
                                "project": "proj"}}}
        ))
        write(self.tmp / "callers.json",
              json.dumps({"programmes": {"lane-a": "proj"}}))
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(self.armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(
                    self.tmp / "repos.json"
                ),
                "GAP_OVERVIEW_RUNS_DIR": str(self.runs),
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
                "GAP_OVERVIEW_VENUE_VAR": str(self.tmp / "venue-var"),
                "GAP_OVERVIEW_STATE_DIR": str(self.tmp / "state"),
                "GAP_OVERVIEW_BOOTS": str(self.boots),
                "GAP_OVERVIEW_NOW": NOW,
            }
        )

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def arm_stale(self, todo_status="doing", checkpoint=True):
        stamp = (
            "progress-checkpoint: 2026-11-28T11:00:00Z — last word\n"
            if checkpoint else ""
        )
        write(
            self.root / ".plans" / "bundle-a" / "todos" / "stale.md",
            f"status: {todo_status}\n" + stamp,
        )
        write(
            self.armed / "wb-armed-proj-stale.json",
            json.dumps(
                {
                    "armed_at": "2026-11-28T10:00:00+00:00",
                    "bundle": "bundle-a",
                    "cadence_minutes": 15,
                    "programme": "proj",
                    "project": "proj",
                    "status": "doing",
                    "todo": "stale",
                    "title": "todo stale",
                }
            ),
        )

    def wb_answering(self):
        bin_dir = self.tmp / "bin"
        tool = bin_dir / "wb"
        write(tool, "#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
        os.environ["PATH"] = (
            str(bin_dir) + os.pathsep + self._old_env.get("PATH", "")
        )

    def wb_absent(self):
        empty = self.tmp / "empty-bin"
        empty.mkdir(parents=True, exist_ok=True)
        os.environ["PATH"] = str(empty)
        # Total absence: the named tool stands neither
        # on PATH nor at its repo-tree home (the
        # overview resolves the shipped tool against
        # the tree as well — a PATH-only absence is
        # the serve environment's standing face, not
        # a missing tool).
        os.environ["GAP_OVERVIEW_STAMP_TOOL"] = "wb-absent-tool"

    def drive(self):
        self.assertEqual(OVERVIEW_MOD.main(["--once"]), 0)
        ov = json.loads(
            (self.tmp / "state" / "overview.json").read_text()
        )
        flagged = [
            i for i in ov["flagged"] if i["id"] == "todo:proj:stale"
        ]
        self.assertEqual(len(flagged), 1)
        return flagged[0], ov

    def test_healthy_channel_determines_the_stall(self):
        self.arm_stale()
        self.wb_answering()
        item, ov = self.drive()
        self.assertTrue(item["stall"]["determined"])
        self.assertEqual(item["stall"]["reasons"], [])
        self.assertTrue(
            item["stall"]["channel_health"]["stamp_answering"]
        )
        self.assertEqual(ov["stall"], {"determined": 1,
                                       "undetermined": 0})

    def test_wb_off_path_resolves_at_its_tree_home(self):
        # The serve environment's standing face: PATH
        # carries no wb, and the shipped tool answers
        # from its repo-tree home, so the stall
        # determines on its own evidence.
        self.arm_stale()
        empty = self.tmp / "empty-bin"
        empty.mkdir(parents=True, exist_ok=True)
        os.environ["PATH"] = str(empty)
        item, _ov = self.drive()
        self.assertTrue(
            item["stall"]["channel_health"]["stamp_answering"]
        )
        self.assertTrue(item["stall"]["determined"])

    def test_wb_absent_manufactured_miss_does_not_roll(self):
        self.arm_stale()
        self.wb_absent()
        item, _ov = self.drive()
        self.assertFalse(item["stall"]["determined"])
        self.assertIn(
            "stamp-tool-not-answering", item["stall"]["reasons"]
        )

    def test_boot_inside_the_miss_window_does_not_roll(self):
        self.arm_stale()
        self.wb_answering()
        write(self.boots, json.dumps(
            [{"booted_at": "2026-11-28T11:30:00+00:00"}]
        ))
        item, _ov = self.drive()
        self.assertFalse(item["stall"]["determined"])
        self.assertIn(
            "boot-inside-miss-window", item["stall"]["reasons"]
        )
        self.assertEqual(
            item["stall"]["channel_health"]["boots_in_window"],
            ["2026-11-28T11:30:00+00:00"],
        )

    def test_done_entire_line_does_not_roll(self):
        # The fin-history form: the work is done, the
        # armed row still stands, its stamps are old.
        self.arm_stale(todo_status="done")
        self.wb_answering()
        item, _ov = self.drive()
        self.assertFalse(item["stall"]["determined"])
        self.assertIn("line-done", item["stall"]["reasons"])

    def test_overview_carries_the_stamped_face(self):
        self.arm_stale()
        self.wb_answering()
        write(
            self.runs / "faced-run.json",
            json.dumps(
                {
                    "run_id": "faced-run",
                    "caller": "lane-a",
                    "state": "running",
                    "started_at": "2026-11-28T08:00:00+00:00",
                    "last_evidence_at": "2026-11-28T08:00:00+00:00",
                    "timeout_s": 3600,
                    "venue": "colab",
                    "evidence_sampled_at": "2026-11-28T11:59:00+00:00",
                    "evidence_leg": "collector",
                }
            ),
        )
        self.assertEqual(OVERVIEW_MOD.main(["--once"]), 0)
        ov = json.loads(
            (self.tmp / "state" / "overview.json").read_text()
        )
        entry = {r["run_id"]: r for r in ov["runs"]}["faced-run"]
        self.assertEqual(
            entry["evidence_sampled_at"], "2026-11-28T11:59:00+00:00"
        )
        self.assertEqual(entry["evidence_leg"], "collector")
        self.assertEqual(entry["venue"], "colab")

    def test_advancing_programme_does_not_roll(self):
        self.arm_stale()
        self.wb_answering()
        write(
            self.runs / "fresh-run.json",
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
        item, _ov = self.drive()
        self.assertFalse(item["stall"]["determined"])
        self.assertIn(
            "programme-run-evidence-fresh", item["stall"]["reasons"]
        )
        self.assertTrue(
            item["stall"]["work_evidence"]["run_evidence_fresh"]
        )


if __name__ == "__main__":
    unittest.main()

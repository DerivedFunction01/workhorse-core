"""Pins for bin/gap-actuate, the scripted actuation leg:
faked stores and a fake venue-run — shadow mode issuing
nothing while recording the would-be actuations, the live
re-placement firing once and naming both ids, the
successor-standing dedup, the refusal recording, the
sampler-staleness item's shape, and the self-collect
delivery with its consume marking. The held case pins
the driver's plan (held-state plan, step 4; the live
flip): the directive each held face plans, in the bound's
order, would-issue in shadow and issued in live, and the
dedup against the admissions state.
"""

import importlib.util
import json
import os
import unittest
from pathlib import Path
import testsupport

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


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def overview(runs_extra=()):
    runs = [
        {
            "run_id": "frozen-1",
            "job": "gate-job",
            "caller": "lane-a",
            "programme": "proj",
            "state": "polling",
            "session": "teal",
            "started_at": "2026-11-28T11:30:00+00:00",
            "last_evidence_at": "2026-11-28T11:43:20+00:00",
            "evidence_age_s": 1000,
            "frozen_evidence": True,
            # The candidacy cure's corroboration: the
            # frozen clock alone no longer fires — this
            # candidate also stands husk-ripened on a
            # process-face wedged verdict, so the fire
            # pins below keep pinning the fire form.
            # The frozen-only candidate's evidence-only
            # pins live in test_gap_actuate_candidacy.py.
            "verdict": "wedged",
            "verdict_session": "teal",
            "verdict_age_s": 3600,
            "husk_ripened": True,
            "husk_basis": "wedged",
            "husk_face": "process",
        },
        {
            "run_id": "warm-1",
            "job": "gate-job",
            "caller": "lane-a",
            "programme": "proj",
            "state": "running",
            "session": "teal",
            "started_at": "2026-11-28T11:55:00+00:00",
            "last_evidence_at": "2026-11-28T11:59:00+00:00",
            "evidence_age_s": 60,
            "frozen_evidence": False,
        },
    ]
    runs.extend(runs_extra)
    return {
        "as_of": NOW,
        "runs": runs,
        "sessions": [
            {
                "session": "teal",
                "state": "advancing",
                "sampled_at": "2026-11-28T11:40:00+00:00",
                "sample_age_s": 1200,
                "sampler_stale": True,
                "lease_present": True,
                "tenants": 3,
                "live": True,
            },
            {
                "session": "hazel",
                "state": "live",
                "sampled_at": "2026-11-28T11:59:00+00:00",
                "sample_age_s": 60,
                "sampler_stale": False,
                "lease_present": True,
                "tenants": 0,
                "live": True,
            },
        ],
        "terminal_unconsumed_candidates": [
            {
                "id": "run:term-1",
                "run_id": "term-1",
                "job": "gate-job",
                "session": "teal",
                "programme": "proj",
                "caller": "lane-a",
                "terminal_state": "failed",
                "terminal_at": "2026-11-28T11:30:00+00:00",
            }
        ],
    }


class GapActuateCase(unittest.TestCase):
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
        self.overview_path = self.tmp / "overview.json"
        write(self.overview_path, json.dumps(overview()))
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
        os.environ.pop("FAKE_VENUE_RUN_MODE", None)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def record(self):
        return json.loads(
            (self.state_dir / "pass-record.json").read_text()
        )

    def state(self):
        return json.loads((self.state_dir / "state.json").read_text())

    def by_kind(self, record, kind):
        return [a for a in record["actuations"] if a["kind"] == kind]

    def pending(self):
        outbox = Outbox(str(self.outbox_dir), Ledger(str(self.outbox_dir)))
        return outbox.pending()

    def test_shadow_issues_nothing_and_records_would_be(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        self.assertEqual(record["mode"], "shadow")
        self.assertEqual(record["overview_as_of"], NOW)
        repl = self.by_kind(record, "replacement")
        self.assertEqual(len(repl), 1)
        self.assertEqual(repl[0]["status"], "would-issue")
        self.assertEqual(repl[0]["frozen_run_id"], "frozen-1")
        self.assertIsNone(repl[0]["successor_run_id"])
        stale = self.by_kind(record, "sampler-staleness")
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["status"], "would-post")
        self.assertEqual(stale[0]["target_chat"], "chat-runner")
        coll = self.by_kind(record, "collect")
        self.assertEqual(len(coll), 1)
        self.assertEqual(coll[0]["status"], "would-deliver")
        # Nothing issued: no fire, no outbox write, no
        # state mutation (a shadow pass consumes nothing).
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.outbox_dir / "outbox.json").exists())
        self.assertFalse((self.state_dir / "state.json").exists())

    def test_live_replacement_fires_once_and_names_both_ids(self):
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        repl = self.by_kind(record, "replacement")[0]
        self.assertEqual(repl["status"], "issued")
        self.assertEqual(repl["frozen_run_id"], "frozen-1")
        self.assertEqual(repl["successor_run_id"], "succ-1")
        calls = self.calls.read_text().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertIn("gate-job", calls[0])
        self.assertIn("--caller lane-a", calls[0])
        self.assertIn("--daemonize", calls[0])
        # Unpinned: no session is ever named.
        self.assertNotIn("--session", calls[0])
        state = self.state()
        self.assertEqual(
            state["replacements"]["frozen-1"]["successor_run_id"],
            "succ-1",
        )

    def test_replacement_dedup_when_successor_stands(self):
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        successor = {
            "run_id": "succ-1",
            "job": "gate-job",
            "caller": "lane-a",
            "programme": "proj",
            "state": "running",
            "session": "teal",
            "started_at": "2026-11-28T12:00:00+00:00",
            "last_evidence_at": "2026-11-28T12:00:00+00:00",
            "evidence_age_s": 0,
            "frozen_evidence": False,
        }
        write(
            self.overview_path,
            json.dumps(overview(runs_extra=[successor])),
        )
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        repl = self.by_kind(record, "replacement")[0]
        self.assertEqual(repl["status"], "already-replaced")
        self.assertEqual(repl["successor_run_id"], "succ-1")
        # No second fire.
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)

    def test_refusal_records_and_mints_nothing(self):
        os.environ["FAKE_VENUE_RUN_MODE"] = "refuse"
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        repl = self.by_kind(record, "replacement")[0]
        self.assertEqual(repl["status"], "refused")
        self.assertIsNone(repl["successor_run_id"])
        self.assertIn("no session validates", repl["detail"])
        self.assertEqual(self.state()["replacements"], {})

    def test_fire_budget_defers_and_still_writes_the_record(self):
        # A spent fire budget defers the candidate to the
        # next pass: no fire is issued, and the pass record
        # still lands (the pre-cure pass died at the job's
        # timeout bound before its record write).
        os.environ["GAP_ACTUATE_FIRE_BUDGET_S"] = "-1"
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        repl = self.by_kind(record, "replacement")[0]
        self.assertEqual(repl["status"], "deferred")
        self.assertIsNone(repl["successor_run_id"])
        self.assertFalse(self.calls.exists())
        self.assertEqual(self.state()["replacements"], {})

    def test_sampler_staleness_item_shape(self):
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        stale = self.by_kind(record, "sampler-staleness")[0]
        self.assertEqual(stale["status"], "posted")
        self.assertEqual(stale["target_chat"], "chat-runner")
        pings = [
            p for p in self.pending()
            if p["job_id"] == "gap-actuate-sampler-stale-teal"
        ]
        self.assertEqual(len(pings), 1)
        ping = pings[0]
        self.assertEqual(ping["kind"], "agent-due")
        self.assertEqual(ping["body_ref"], "bodies/gap-actuate.md")
        self.assertEqual(ping["id"], stale["ping_id"])
        detail = ping["detail"]
        self.assertEqual(detail["kind"], "sampler-staleness")
        self.assertEqual(detail["seat"], "venue-runner")
        self.assertEqual(detail["target_chat"], "chat-runner")
        self.assertEqual(detail["session"], "teal")
        self.assertEqual(detail["sample_age_s"], 1200)
        self.assertEqual(
            detail["sampled_at"], "2026-11-28T11:40:00+00:00"
        )

    def test_gone_session_in_overview_posts_no_staleness_item(self):
        # The cured overview's shape for a terminal
        # session: state "gone", an ancient sample age
        # riding the entry, and sampler_stale False —
        # the flag is scoped to carried sessions at the
        # predicate, so the leg posts nothing for it,
        # while the live session's stale item posts
        # exactly as it always has.
        data = overview()
        data["sessions"].append(
            {
                "session": "coral",
                "state": "gone",
                "sampled_at": "2026-11-20T12:00:00+00:00",
                "sample_age_s": 8 * 86400,
                "sampler_stale": False,
                "lease_present": False,
                "tenants": 0,
                "live": False,
            }
        )
        write(self.overview_path, json.dumps(data))
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        stale = self.by_kind(record, "sampler-staleness")
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["session"], "teal")
        self.assertEqual(stale[0]["status"], "posted")
        pings = [
            p for p in self.pending()
            if p["job_id"].startswith("gap-actuate-sampler-stale-")
        ]
        self.assertEqual(len(pings), 1)
        self.assertEqual(
            pings[0]["job_id"], "gap-actuate-sampler-stale-teal"
        )

    def test_self_collect_delivery_and_consume_marking(self):
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        coll = self.by_kind(record, "collect")[0]
        self.assertEqual(coll["status"], "delivered")
        self.assertEqual(coll["target_chat"], "chat-a")
        pings = [
            p for p in self.pending()
            if p["job_id"] == "gap-actuate-collect-term-1"
        ]
        self.assertEqual(len(pings), 1)
        detail = pings[0]["detail"]
        self.assertEqual(detail["kind"], "terminal-collect")
        self.assertEqual(detail["run_id"], "term-1")
        self.assertEqual(detail["terminal_state"], "failed")
        self.assertEqual(
            detail["terminal_at"], "2026-11-28T11:30:00+00:00"
        )
        self.assertEqual(detail["target_chat"], "chat-a")
        self.assertEqual(
            self.state()["collected"]["term-1"]["ping_id"],
            coll["ping_id"],
        )
        # A second pass over the same overview delivers
        # nothing again: the consume marking stands.
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        coll = self.by_kind(record, "collect")[0]
        self.assertEqual(coll["status"], "already-collected")
        pings = [
            p for p in self.pending()
            if p["job_id"] == "gap-actuate-collect-term-1"
        ]
        self.assertEqual(len(pings), 1)

    def husk_entry(self):
        return {
            "run_id": "husk-1",
            "job": "gate-job",
            "caller": "lane-a",
            "programme": "proj",
            "state": "claiming",
            "session": "teal",
            "started_at": "2026-11-28T08:00:00+00:00",
            "last_evidence_at": None,
            "evidence_age_s": None,
            "frozen_evidence": False,
            "verdict": "pre-launch",
            "verdict_session": "teal",
            "verdict_age_s": 14400,
            "husk_ripened": True,
            "husk_basis": "pre-launch",
        }

    def test_husk_candidate_shadow_records_its_basis(self):
        write(
            self.overview_path,
            json.dumps(overview(runs_extra=[self.husk_entry()])),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        repl = self.by_kind(record, "replacement")
        self.assertEqual(len(repl), 2)
        by_id = {r["frozen_run_id"]: r for r in repl}
        self.assertEqual(
            by_id["frozen-1"]["basis"],
            "frozen-evidence+husk-verdict",
        )
        self.assertEqual(
            by_id["frozen-1"]["corroboration"], "process-face"
        )
        husk = by_id["husk-1"]
        self.assertEqual(husk["status"], "would-issue")
        self.assertEqual(husk["basis"], "husk-verdict")
        self.assertEqual(husk["verdict"], "pre-launch")
        self.assertEqual(husk["verdict_age_s"], 14400)
        self.assertIsNone(husk["successor_run_id"])
        self.assertFalse(self.calls.exists())

    def test_husk_candidate_live_fires_once(self):
        write(
            self.overview_path,
            json.dumps(overview(runs_extra=[self.husk_entry()])),
        )
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        record = self.record()
        repl = self.by_kind(record, "replacement")
        self.assertEqual(len(repl), 2)
        husk = next(
            r for r in repl if r["frozen_run_id"] == "husk-1"
        )
        self.assertEqual(husk["status"], "issued")
        self.assertEqual(husk["basis"], "husk-verdict")
        self.assertEqual(husk["successor_run_id"], "succ-1")
        self.assertEqual(
            self.state()["replacements"]["husk-1"][
                "successor_run_id"
            ],
            "succ-1",
        )
        self.assertEqual(len(self.calls.read_text().splitlines()), 2)

    def test_missing_overview_is_the_tools_own_defect(self):
        os.environ["GAP_ACTUATE_OVERVIEW"] = str(
            self.tmp / "no-overview.json"
        )
        self.assertEqual(MOD.main(["--once"]), 1)

    def test_usage_refusals(self):
        self.assertEqual(MOD.main(["--bogus"]), 2)
        self.assertEqual(MOD.main(["--mode", "bogus"]), 2)


def held_overview(runs):
    return {
        "as_of": NOW,
        "runs": runs,
        "sessions": [],
        "terminal_unconsumed_candidates": [],
    }


def held_entry(run_id, *, target, held_at, admission_open,
               timeout_s=18000, held_count=1):
    """One overview runs-section entry in bin/gap_held.py's
    shape: the standing entry fields, the hold block in
    held.compose_hold's form, the admission reading, and
    the record's own timeout_s."""
    return {
        "run_id": run_id,
        "job": "gate-job",
        "caller": "lane-a",
        "programme": "proj",
        "state": "held",
        "session": None,
        "started_at": "2026-11-28T11:30:00+00:00",
        "last_evidence_at": "2026-11-28T11:30:00+00:00",
        "timeout_s": timeout_s,
        "evidence_age_s": 1800,
        "frozen_evidence": False,
        "verdict": None,
        "verdict_session": None,
        "verdict_age_s": None,
        "husk_ripened": False,
        "husk_basis": None,
        "hold": {
            "target": target,
            "face": "session" if target else "fleet",
            "state_key": target or "colab",
            "verdict": "saturated",
            "pids_current": 90,
            "pids_capacity": 100,
            "sampled_at": "2026-11-28T11:58:00+00:00",
            "held_at": held_at,
            "held_count": held_count,
            "attempts": 0,
            "last_read_at": held_at,
            "last_reading": {
                "verdict": "saturated",
                "venue": target,
                "pids_current": 90,
                "pids_capacity": 100,
                "sampled_at": "2026-11-28T11:58:00+00:00",
                "memory_current_bytes": None,
                "memory_max_bytes": None,
            },
            "exit": None,
        },
        "admission_open": admission_open,
    }


class GapActuateHeldCase(unittest.TestCase):
    """The driver's plan (held-state plan, step 4;
    Decision 3; the live flip): plan_admissions beside
    plan_replacements — an open reading plans admit, a
    refusal-grade target verdict plans replace, a
    bound-crossed hold plans terminal, an aged hold on
    a still-saturated target with an admitting
    alternative plans replace, and a held run never enters
    the replacement plan. Shadow journals would-issue; live
    issues the planned fires and writes the dedup state."""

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
            'echo "{\\"run_id\\": \\"$5\\", \\"state\\": \\"held\\"}"\n'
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
        self.overview_path = self.tmp / "overview.json"
        write(self.overview_path, json.dumps(held_overview([])))
        self.state_dir = self.tmp / "actuate-state"
        self.outbox_dir = self.tmp / "sched-state"
        self.outbox_dir.mkdir(parents=True)
        self.venue_var = self.tmp / "venue-var"
        self.venue_runs = self.tmp / "venue-runs"
        self.venue_var.mkdir(parents=True)
        self.venue_runs.mkdir(parents=True)
        os.environ.update(
            {
                "GAP_ACTUATE_OVERVIEW": str(self.overview_path),
                "GAP_ACTUATE_STATE_DIR": str(self.state_dir),
                "GAP_ACTUATE_OUTBOX_DIR": str(self.outbox_dir),
                "GAP_ACTUATE_VENUE_RUN": str(fake),
                "GAP_ACTUATE_OWNERS": str(self.tmp / "owners.yaml"),
                "GAP_ACTUATE_VENUE_VAR": str(self.venue_var),
                "GAP_ACTUATE_VENUE_RUNS": str(self.venue_runs),
                "GAP_ACTUATE_NOW": NOW,
            }
        )
        os.environ.pop("GAP_ACTUATE_MODE", None)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def record(self):
        return json.loads(
            (self.state_dir / "pass-record.json").read_text()
        )

    def state(self):
        return json.loads((self.state_dir / "state.json").read_text())

    def by_kind(self, record, kind):
        return [a for a in record["actuations"] if a["kind"] == kind]

    def liveness(self, name, body):
        write(self.venue_var / f"liveness-{name}.json",
              json.dumps(body))

    def ok_liveness(self, name):
        # A plain face: no open findings — verdict OK.
        self.liveness(name, {})

    def stale_liveness(self, name):
        # An open blocking episode verdicts STALE.
        self.liveness(name, {"open": {"wedged": {
            "since": "2026-11-28T11:00:00+00:00",
            "detail": "tree wedged",
        }}})

    def test_open_reading_plans_admit_and_never_a_replacement(self):
        self.ok_liveness("indigo")
        runs = [
            held_entry(
                "held-1", target="indigo",
                held_at="2026-11-28T11:58:30+00:00",
                admission_open=True,
            ),
            held_entry(
                "held-2", target=None,
                held_at="2026-11-28T11:58:30+00:00",
                admission_open=True,
            ),
        ]
        write(self.overview_path, json.dumps(held_overview(runs)))
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        adm = self.by_kind(record, "admission")
        self.assertEqual(len(adm), 2)
        by_id = {a["run_id"]: a for a in adm}
        one = by_id["held-1"]
        self.assertEqual(one["directive"], "admit")
        self.assertEqual(one["basis"], "admission-open")
        self.assertEqual(one["status"], "would-issue")
        self.assertEqual(one["target"], "indigo")
        self.assertEqual(one["verdict"], "OK")
        self.assertEqual(one["held_age_s"], 90)
        self.assertEqual(one["timeout_s"], 18000)
        fleet = by_id["held-2"]
        self.assertEqual(fleet["directive"], "admit")
        self.assertIsNone(fleet["target"])
        self.assertIsNone(fleet["verdict"])
        self.assertEqual(self.by_kind(record, "replacement"), [])
        self.assertFalse(self.calls.exists())

    def test_admissions_issue_in_live_mode(self):
        self.ok_liveness("indigo")
        runs = [
            held_entry(
                "held-1", target="indigo",
                held_at="2026-11-28T11:58:30+00:00",
                admission_open=True,
            )
        ]
        write(self.overview_path, json.dumps(held_overview(runs)))
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        adm = self.by_kind(self.record(), "admission")
        self.assertEqual(len(adm), 1)
        self.assertEqual(adm[0]["status"], "issued")
        # The fire rode the combination on the run's own id;
        # the issuing pass wrote the dedup state.
        calls = self.calls.read_text().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertIn("--resume held-1", calls[0])
        self.assertIn("--daemonize", calls[0])
        fired = self.state()["admissions"]["held-1"]
        self.assertEqual(fired["directive"], "admit")
        self.assertEqual(fired["held_count"], 1)
        self.assertEqual(fired["attempts"], 1)
        self.assertEqual(fired["last_fire"], NOW)

    def test_refusal_grade_target_plans_replace_over_admit(self):
        self.stale_liveness("violet")
        runs = [
            held_entry(
                "held-1", target="violet",
                held_at="2026-11-28T11:58:30+00:00",
                admission_open=True,
            )
        ]
        write(self.overview_path, json.dumps(held_overview(runs)))
        self.assertEqual(MOD.main(["--once"]), 0)
        adm = self.by_kind(self.record(), "admission")
        self.assertEqual(len(adm), 1)
        self.assertEqual(adm[0]["directive"], "replace")
        self.assertEqual(adm[0]["basis"], "target-verdict")
        self.assertEqual(adm[0]["verdict"], "STALE")
        self.assertEqual(adm[0]["status"], "would-issue")

    def test_bound_crossed_hold_plans_terminal(self):
        self.ok_liveness("indigo")
        runs = [
            held_entry(
                "held-1", target="indigo",
                held_at="2026-11-28T06:00:00+00:00",
                admission_open=True, timeout_s=18000,
            )
        ]
        write(self.overview_path, json.dumps(held_overview(runs)))
        self.assertEqual(MOD.main(["--once"]), 0)
        adm = self.by_kind(self.record(), "admission")
        self.assertEqual(len(adm), 1)
        self.assertEqual(adm[0]["directive"], "terminal")
        self.assertEqual(adm[0]["basis"], "bound-crossed")
        self.assertEqual(adm[0]["held_age_s"], 21600)
        # The bound is priced first: no route verdict read.
        self.assertIsNone(adm[0]["verdict"])

    def test_closed_young_reading_plans_nothing(self):
        self.ok_liveness("indigo")
        runs = [
            held_entry(
                "held-1", target="indigo",
                held_at="2026-11-28T11:58:30+00:00",
                admission_open=False,
            )
        ]
        write(self.overview_path, json.dumps(held_overview(runs)))
        self.assertEqual(MOD.main(["--once"]), 0)
        self.assertEqual(self.by_kind(self.record(), "admission"), [])

    def test_aged_saturated_with_alternative_plans_replace(self):
        self.ok_liveness("indigo")
        self.ok_liveness("amber")
        runs = [
            held_entry(
                "held-1", target="indigo",
                held_at="2026-11-28T11:40:00+00:00",
                admission_open=False,
            )
        ]
        write(self.overview_path, json.dumps(held_overview(runs)))
        self.assertEqual(MOD.main(["--once"]), 0)
        adm = self.by_kind(self.record(), "admission")
        self.assertEqual(len(adm), 1)
        self.assertEqual(adm[0]["directive"], "replace")
        self.assertEqual(adm[0]["basis"], "aged-saturated")
        self.assertEqual(adm[0]["alternative"], "amber")
        self.assertEqual(adm[0]["held_age_s"], 1200)

    def test_aged_saturated_without_alternative_plans_nothing(self):
        self.ok_liveness("indigo")
        runs = [
            held_entry(
                "held-1", target="indigo",
                held_at="2026-11-28T11:40:00+00:00",
                admission_open=False,
            )
        ]
        write(self.overview_path, json.dumps(held_overview(runs)))
        self.assertEqual(MOD.main(["--once"]), 0)
        self.assertEqual(self.by_kind(self.record(), "admission"), [])

    def test_dedup_against_the_admissions_state(self):
        self.ok_liveness("indigo")
        entry = held_entry(
            "held-1", target="indigo",
            held_at="2026-11-28T11:58:30+00:00",
            admission_open=True,
        )
        write(self.overview_path, json.dumps(held_overview([entry])))
        write(
            self.state_dir / "state.json",
            json.dumps(
                {
                    "replacements": {},
                    "collected": {},
                    "admissions": {
                        "held-1": {
                            "directive": "admit",
                            "held_at": "2026-11-28T11:58:30+00:00",
                            "held_count": 1,
                            "attempts": 1,
                            "last_fire": "2026-11-28T11:59:00+00:00",
                            "last_directive": "admit",
                        }
                    },
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        adm = self.by_kind(self.record(), "admission")
        self.assertEqual(len(adm), 1)
        self.assertEqual(adm[0]["status"], "already-fired")
        # The hold moves (a new instance) and re-plans.
        moved = held_entry(
            "held-1", target="indigo",
            held_at="2026-11-28T11:59:30+00:00",
            admission_open=True, held_count=2,
        )
        write(self.overview_path, json.dumps(held_overview([moved])))
        self.assertEqual(MOD.main(["--once"]), 0)
        adm = self.by_kind(self.record(), "admission")
        self.assertEqual(len(adm), 1)
        self.assertEqual(adm[0]["status"], "would-issue")


if __name__ == "__main__":
    unittest.main()

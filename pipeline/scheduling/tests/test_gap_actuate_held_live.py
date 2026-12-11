"""Pins for bin/gap-actuate's held admissions in live
mode (held-state plan, step 4; the live flip): each
priced directive issues through the runner's
daemonize-resume combination with its directive on
VENUE_RUN_HELD_EXIT — terminal at the bound, replace
on a refusal-grade target verdict and on age over a
saturated target, admit carrying no directive — the
issuing pass writes the admissions state, a second
pass over the same hold instance does not re-issue,
and a refused fire records its detail and writes no
state, so the next pass plans it again. The plan's
own pricing is pinned in test_gap_actuate.py; this
sibling carries the issued faces only.
"""

import importlib.util
import json
import os
import unittest
from pathlib import Path
import testsupport

BIN = Path(__file__).resolve().parents[1] / "bin" / "gap-actuate"
SPEC = importlib.util.spec_from_loader(
    "gap_actuate_held_live", loader=None
)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    code = fh.read()
exec(compile(code, str(BIN), "exec"), MOD.__dict__)

NOW = "2026-11-28T12:00:00+00:00"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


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
    shape (the base suite's fixture form)."""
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


class GapActuateHeldLiveCase(unittest.TestCase):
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
            f'echo "directive=${{VENUE_RUN_HELD_EXIT-unset}}" >> "{self.calls}"\n'
            'if [ "$FAKE_VENUE_RUN_MODE" = "refuse" ]; then\n'
            '  echo "venue-run: the record stands running, not held" >&2\n'
            "  exit 2\n"
            "fi\n"
            'resume_id=""\n'
            'prev=""\n'
            'for a in "$@"; do\n'
            '  if [ "$prev" = "--resume" ]; then resume_id="$a"; fi\n'
            '  prev="$a"\n'
            "done\n"
            'echo "{\\"run_id\\": \\"$resume_id\\", \\"state\\": \\"held\\"}"\n'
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

    def admissions(self, record):
        return [a for a in record["actuations"]
                if a["kind"] == "admission"]

    def call_lines(self):
        if not self.calls.exists():
            return []
        return self.calls.read_text().splitlines()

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

    def fire_one(self, entry):
        write(self.overview_path,
              json.dumps(held_overview([entry])))
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        adm = self.admissions(self.record())
        self.assertEqual(len(adm), 1)
        return adm[0]

    def test_terminal_directive_issues_with_its_env(self):
        self.ok_liveness("indigo")
        entry = self.fire_one(held_entry(
            "held-1", target="indigo",
            held_at="2026-11-28T06:00:00+00:00",
            admission_open=True, timeout_s=18000,
        ))
        self.assertEqual(entry["directive"], "terminal")
        self.assertEqual(entry["basis"], "bound-crossed")
        self.assertEqual(entry["status"], "issued")
        lines = self.call_lines()
        self.assertEqual(len(lines), 2)
        self.assertIn("--resume held-1", lines[0])
        self.assertIn("--daemonize", lines[0])
        self.assertEqual(lines[1], "directive=terminal")
        fired = self.state()["admissions"]["held-1"]
        self.assertEqual(fired["directive"], "terminal")
        self.assertEqual(fired["attempts"], 1)

    def test_replace_on_target_verdict_issues_with_its_env(self):
        self.stale_liveness("violet")
        entry = self.fire_one(held_entry(
            "held-1", target="violet",
            held_at="2026-11-28T11:58:30+00:00",
            admission_open=True,
        ))
        self.assertEqual(entry["directive"], "replace")
        self.assertEqual(entry["basis"], "target-verdict")
        self.assertEqual(entry["verdict"], "STALE")
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(self.call_lines()[1], "directive=replace")

    def test_replace_on_age_issues_with_its_env(self):
        self.ok_liveness("indigo")
        self.ok_liveness("amber")
        entry = self.fire_one(held_entry(
            "held-1", target="indigo",
            held_at="2026-11-28T11:40:00+00:00",
            admission_open=False,
        ))
        self.assertEqual(entry["directive"], "replace")
        self.assertEqual(entry["basis"], "aged-saturated")
        self.assertEqual(entry["alternative"], "amber")
        self.assertEqual(entry["status"], "issued")
        self.assertEqual(self.call_lines()[1], "directive=replace")

    def test_second_pass_over_the_same_hold_does_not_reissue(self):
        self.ok_liveness("indigo")
        entry = held_entry(
            "held-1", target="indigo",
            held_at="2026-11-28T11:58:30+00:00",
            admission_open=True,
        )
        first = self.fire_one(entry)
        self.assertEqual(first["status"], "issued")
        write(self.overview_path,
              json.dumps(held_overview([entry])))
        self.assertEqual(MOD.main(["--once", "--mode", "live"]), 0)
        adm = self.admissions(self.record())
        self.assertEqual(len(adm), 1)
        self.assertEqual(adm[0]["status"], "already-fired")
        # Still the one fire: two lines (argv + directive).
        self.assertEqual(len(self.call_lines()), 2)

    def test_refusal_records_and_writes_no_state(self):
        self.ok_liveness("indigo")
        os.environ["FAKE_VENUE_RUN_MODE"] = "refuse"
        entry = held_entry(
            "held-1", target="indigo",
            held_at="2026-11-28T11:58:30+00:00",
            admission_open=True,
        )
        first = self.fire_one(entry)
        self.assertEqual(first["status"], "refused")
        self.assertIn("not held", first["detail"])
        # A refusal stands no dedup: the state records
        # no fire, and the next pass plans it again.
        self.assertEqual(self.state()["admissions"], {})
        second = self.fire_one(entry)
        self.assertEqual(second["status"], "refused")
        self.assertEqual(len(self.call_lines()), 4)


if __name__ == "__main__":
    unittest.main()

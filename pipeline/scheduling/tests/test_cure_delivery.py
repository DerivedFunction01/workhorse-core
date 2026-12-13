"""Pins for bin/cure-delivery, the delivery-verification
leg (register C5): fixture cure declarations and fixture
surface faces only — a fixture serve repo built in a
scratch dir, a fixture guard pass record, a fixture trim
state face. No specimen reads live scheduler state.

The pins: a cure standing on its surface is no row; a
landed cure with no running copy inside one cadence is
pending, not a defect; past one cadence it is a defect
row in the pass record; and the guard's per-boot plant
face is stamped from the guard pass record's own fields
(present / wiped / restored).
"""

import importlib.util
import json
import os
import subprocess
import unittest
from pathlib import Path
import testsupport

BIN = Path(__file__).resolve().parents[1] / "bin" / "cure-delivery"
SPEC = importlib.util.spec_from_loader("cure_delivery", loader=None)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    code = fh.read()
exec(compile(code, str(BIN), "exec"), MOD.__dict__)

NOW = "2026-12-13T22:00:00+00:00"
GIT_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "Specimen Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Specimen Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
}


def _git(repo, *args):
    proc = subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, env=GIT_ENV)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


class CureDeliveryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self._old_env = dict(os.environ)
        self.addCleanup(self._restore_env)

        # The fixture serve repo: two commits, HEAD is the
        # second; the first is its ancestor.
        self.serve = self.tmp / "serve"
        self.serve.mkdir()
        _git(self.serve, "init", "-q")
        (self.serve / "a.txt").write_text("one\n")
        _git(self.serve, "add", "-A")
        _git(self.serve, "commit", "-qm", "landed cure")
        self.landed_sha = _git(self.serve, "rev-parse", "HEAD")
        (self.serve / "a.txt").write_text("two\n")
        _git(self.serve, "add", "-A")
        _git(self.serve, "commit", "-qm", "later landing")
        self.head_sha = _git(self.serve, "rev-parse", "HEAD")

        self.state = self.tmp / "state"
        self.guard_record = self.tmp / "guard-pass-record.json"
        self.trim_state = self.tmp / "host-trim.state"
        self.cures = self.tmp / "cures.json"
        self.guard_record.write_text(json.dumps(
            {"as_of": NOW, "outcome": "ok",
             "probe": {"colab": "/fixture/colab", "answers": True}}))
        self.trim_state.write_text("state=up\nscript_sha=trimfixture1\n")
        os.environ.update({
            "CURE_DELIVERY_NOW": NOW,
            "CURE_DELIVERY_STATE_DIR": str(self.state),
            "CURE_DELIVERY_CURES": str(self.cures),
            "CURE_DELIVERY_SERVE_REPO": str(self.serve),
            "CURE_DELIVERY_GUARD_RECORD": str(self.guard_record),
            "CURE_DELIVERY_TRIM_STATE": str(self.trim_state),
        })

    def _restore_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def _declare(self, cures):
        self.cures.write_text(json.dumps({"cures": cures}))

    def _pass_record(self):
        return json.loads(
            (self.state / "pass-record.json").read_text())

    def test_running_cure_is_no_row(self):
        self._declare([{
            "cure": "guard-probe", "landed_at": "2026-12-13T20:00:00Z",
            "cadence_s": 900,
            "surfaces": [
                {"kind": "serve-tree", "marker": self.landed_sha},
                {"kind": "trim-loop", "marker": "trimfixture1"},
            ],
        }])
        self.assertEqual(MOD.main([]), 0)
        record = self._pass_record()
        self.assertEqual(record["outcome"], "ok")
        self.assertEqual(record["defects"], [])
        self.assertEqual(record["surfaces"]["guard"]["plant_face"],
                         "present")

    def test_unrun_cure_past_one_cadence_is_a_defect_row(self):
        # Landed two hours before NOW at a 900 s cadence,
        # and the serve tree never carried it: a defect row
        # naming the cure, the surface, and the reading.
        self._declare([{
            "cure": "never-delivered", "landed_at": "2026-12-13T20:00:00Z",
            "cadence_s": 900,
            "surfaces": [{"kind": "serve-tree",
                          "marker": "0" * 40}],
        }])
        self.assertEqual(MOD.main([]), 1)
        record = self._pass_record()
        self.assertEqual(record["outcome"], "defects")
        (row,) = record["defects"]
        self.assertEqual(row["cure"], "never-delivered")
        self.assertEqual(row["surface"], "serve-tree")
        self.assertIn(self.head_sha, row["reason"])

    def test_unrun_cure_inside_one_cadence_is_pending_only(self):
        self._declare([{
            "cure": "just-landed", "landed_at": "2026-12-13T21:55:00Z",
            "cadence_s": 900,
            "surfaces": [{"kind": "guard", "marker": "restored-face"}],
        }])
        self.assertEqual(MOD.main([]), 0)
        record = self._pass_record()
        self.assertEqual(record["defects"], [])
        self.assertEqual(len(record["pending"]), 1)

    def test_guard_marker_reads_the_pass_record(self):
        self.guard_record.write_text(json.dumps(
            {"as_of": NOW, "outcome": "restored",
             "probe": {"colab": "/fixture/colab", "answers": True}}))
        self._declare([{
            "cure": "guard-restore", "landed_at": "2026-12-13T20:00:00Z",
            "cadence_s": 900,
            "surfaces": [{"kind": "guard", "marker": "restored"}],
        }])
        self.assertEqual(MOD.main([]), 0)
        self.assertEqual(
            self._pass_record()["surfaces"]["guard"]["plant_face"],
            "restored")

    def test_plant_face_wiped_from_the_records_own_fields(self):
        self.guard_record.write_text(json.dumps(
            {"as_of": NOW, "outcome": "restore-failed",
             "failed_step": "verify",
             "probe": {"colab": None, "uv": None, "answers": False}}))
        self._declare([])
        self.assertEqual(MOD.main([]), 0)
        self.assertEqual(
            self._pass_record()["surfaces"]["guard"]["plant_face"],
            "wiped")


if __name__ == "__main__":
    unittest.main()

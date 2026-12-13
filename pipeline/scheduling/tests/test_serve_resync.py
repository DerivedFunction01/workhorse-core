"""Specimens for ops/serve_resync.py — the re-sync form that
cannot silently restore writer-path state.

The convicted class: a landing's `git reset --hard origin/main`
of the serve checkout restored a tracked jobs entry to its
committed bytes, silently reverting a gated writer-path flip.
The specimens build fictional fixture repos in the tree's own
layout and drive the script against them.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent
          / "ops" / "serve_resync.py")
PREFIX = Path("pipeline/scheduling")
ENTRY = PREFIX / "jobs" / "fixture-leg.yaml"
BODY = PREFIX / "bodies" / "fixture-leg.md"
TOOL = PREFIX / "bin" / "fixture_tool.py"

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


class ServeResyncCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name) / "repo"
        (self.repo / ENTRY).parent.mkdir(parents=True)
        (self.repo / BODY).parent.mkdir(parents=True)
        (self.repo / TOOL).parent.mkdir(parents=True)
        (self.repo / ENTRY).write_text("mode: shadow\n")
        (self.repo / BODY).write_text("shadow body\n")
        (self.repo / TOOL).write_text("VERSION = 1\n")
        _git(self.repo, "init", "-q")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "base")
        # The landed target: the machinery file advances; the
        # committed entry and body stay in their shadow form.
        (self.repo / TOOL).write_text("VERSION = 2\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "landed machinery")
        self.target = _git(self.repo, "rev-parse", "HEAD")
        _git(self.repo, "reset", "-q", "--hard", "HEAD~1")

    def tearDown(self):
        self._tmp.cleanup()

    def _resync(self):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo),
             "--target", self.target],
            capture_output=True, text=True)

    def test_jobs_entry_survives_resync_and_is_named(self):
        # The specimen case: the writer path flipped the entry in
        # the serve working tree only. The re-sync must land the
        # machinery change and keep the flip, naming it.
        (self.repo / ENTRY).write_text("mode: live\n")
        proc = self._resync()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.repo / ENTRY).read_text(), "mode: live\n")
        self.assertEqual((self.repo / TOOL).read_text(), "VERSION = 2\n")
        self.assertIn(f"PRESERVED {ENTRY.as_posix()}", proc.stdout)
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"),
                         self.target)

    def test_body_file_survives_resync(self):
        (self.repo / BODY).write_text("live body\n")
        proc = self._resync()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.repo / BODY).read_text(), "live body\n")
        self.assertIn(f"PRESERVED {BODY.as_posix()}", proc.stdout)

    def test_unrelated_modification_holds_the_resync(self):
        # The control in the other direction: a tracked change
        # outside the writer-path surface is never discarded
        # silently — the re-sync holds and names it, performing
        # nothing.
        (self.repo / TOOL).write_text("VERSION = 99\n")
        head_before = _git(self.repo, "rev-parse", "HEAD")
        proc = self._resync()
        self.assertEqual(proc.returncode, 2)
        self.assertIn(f"HELD {TOOL.as_posix()}", proc.stdout)
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"),
                         head_before)
        self.assertEqual((self.repo / TOOL).read_text(),
                         "VERSION = 99\n")

    def test_hold_names_files_with_the_disposition_form(self):
        # The consolidation form (register C5): a hold is a
        # named list of files, each carrying the disposition
        # form it waits on — never an opaque count a caller
        # must take on faith.
        (self.repo / TOOL).write_text("VERSION = 99\n")
        proc = self._resync()
        self.assertEqual(proc.returncode, 2)
        self.assertIn(
            f"HELD {TOOL.as_posix()} disposition: unrecorded "
            "(form: land|discard|writer-path)", proc.stdout)
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
        (entry,) = summary["held"]
        self.assertEqual(entry["path"], TOOL.as_posix())
        self.assertEqual(entry["disposition_form"],
                         ["land", "discard", "writer-path"])
        self.assertIsNone(entry["disposition"])

    def test_recorded_disposition_rides_the_hold_unacted(self):
        # A recorded disposition is named on the hold and
        # changes nothing else: the re-sync still holds and
        # the file still stands.
        (self.repo / TOOL).write_text("VERSION = 99\n")
        disp = Path(self._tmp.name) / "dispositions.json"
        disp.write_text(json.dumps({TOOL.as_posix(): "discard"}))
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo),
             "--target", self.target, "--dispositions", str(disp)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("disposition: discard", proc.stdout)
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(summary["held"][0]["disposition"], "discard")
        self.assertEqual((self.repo / TOOL).read_text(),
                         "VERSION = 99\n")

    def test_unknown_disposition_is_a_usage_refusal(self):
        disp = Path(self._tmp.name) / "dispositions.json"
        disp.write_text(json.dumps({TOOL.as_posix(): "shred"}))
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo),
             "--target", self.target, "--dispositions", str(disp)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("shred", proc.stderr)

    def test_clean_tree_resyncs_plain(self):
        proc = self._resync()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("PRESERVED", proc.stdout)
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"),
                         self.target)
        self.assertEqual((self.repo / TOOL).read_text(),
                         "VERSION = 2\n")


if __name__ == "__main__":
    unittest.main()

"""The unified fixture home: creation under the home
root, the owner stamp, release and its refusal outside
the root, the stale reaper (the killed-run closure), and
the synthetic repo forms."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import testsupport  # noqa: E402


class HomeCase(unittest.TestCase):
    """Each test runs against an isolated home root: a
    scratch dir in the shared root becomes the override
    home for the test's duration."""

    def setUp(self):
        self.outer = testsupport.scratch_dir("testsupport-case-")
        self.home = self.outer / "home"
        self.home.mkdir()
        self._old = os.environ.get("FIXTURE_HOME_DIR")
        os.environ["FIXTURE_HOME_DIR"] = str(self.home)
        self.addCleanup(self._restore)

    def _restore(self):
        if self._old is None:
            os.environ.pop("FIXTURE_HOME_DIR", None)
        else:
            os.environ["FIXTURE_HOME_DIR"] = self._old
        testsupport.release(self.outer)

    def test_scratch_dir_lands_under_the_root_stamped(self):
        path = testsupport.scratch_dir("wb-diff-")
        self.assertEqual(path.parent, self.home)
        stamp = json.loads(
            (path / ".fixture-owner").read_text(encoding="utf-8"))
        self.assertEqual(stamp["pid"], os.getpid())

    def test_release_removes_and_refuses_outside(self):
        path = testsupport.scratch_dir("gone-")
        testsupport.release(path)
        self.assertFalse(path.exists())
        with self.assertRaises(ValueError):
            testsupport.release(Path("/tmp"))

    def test_reaper_collects_a_dead_owners_dir(self):
        path = testsupport.scratch_dir("orphan-")
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        stamp = {"pid": proc.pid, "created": 0}
        (path / ".fixture-owner").write_text(
            json.dumps(stamp), encoding="utf-8")
        removed = testsupport.reap_stale()
        self.assertIn(path, removed)
        self.assertFalse(path.exists())

    def test_reaper_leaves_a_live_owners_dir(self):
        path = testsupport.scratch_dir("live-")
        removed = testsupport.reap_stale()
        self.assertNotIn(path, removed)
        self.assertTrue(path.exists())

    def test_synthetic_repo_initializes_and_commits(self):
        repo = testsupport.synthetic_repo(
            "spec-", files={"pkg/code.py": "x = 1\n"},
            commit=True)
        self.assertTrue((repo / ".git").is_dir())
        log = subprocess.run(
            ["git", "log", "--oneline"], cwd=repo,
            capture_output=True, text=True, check=True)
        self.assertIn("fixture", log.stdout)
        branch = subprocess.run(
            ["git", "branch", "--show-current"], cwd=repo,
            capture_output=True, text=True, check=True)
        self.assertEqual(branch.stdout.strip(), "main")

    def test_synthetic_repo_at_initializes_in_place(self):
        repo = testsupport.synthetic_repo_at(
            self.home / "given", files={"a.txt": "a\n"})
        self.assertTrue((repo / ".git").is_dir())
        self.assertEqual((repo / "a.txt").read_text(
            encoding="utf-8"), "a\n")


if __name__ == "__main__":
    unittest.main()

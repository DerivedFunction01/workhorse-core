"""The venue-parity diff scanner: a change touching a
registered venue surface file without the parity
register in the same change fails, naming the surface
files; every other change shape is clean."""

import json
import subprocess
import unittest
from pathlib import Path

from gate import venueparity

REGISTER = venueparity.REGISTER_REL
SURFACE = ["sync/runner/local_adapter.py", "sync/runner/execute.py"]
LOCAL = "pipeline/venue/sync/runner/local_adapter.py"


class EvaluateTests(unittest.TestCase):
    def test_surface_change_without_the_register_fails(self):
        rows, failures = venueparity.evaluate({LOCAL, "README.md"}, SURFACE)
        self.assertEqual(len(failures), 1)
        self.assertIn(LOCAL, failures[0][2])
        self.assertIn("parity register", failures[0][2])

    def test_surface_change_with_the_register_is_clean(self):
        rows, failures = venueparity.evaluate({LOCAL, REGISTER}, SURFACE)
        self.assertEqual(failures, [])

    def test_non_surface_change_is_clean(self):
        rows, failures = venueparity.evaluate(
            {"pipeline/gate/venueparity.py", "README.md"}, SURFACE)
        self.assertEqual(failures, [])

    def test_register_only_change_is_clean(self):
        rows, failures = venueparity.evaluate({REGISTER}, SURFACE)
        self.assertEqual(failures, [])

    def test_every_touched_surface_file_is_named(self):
        rows, failures = venueparity.evaluate(
            {LOCAL, "pipeline/venue/sync/runner/execute.py"}, SURFACE)
        self.assertEqual(len(failures), 1)
        self.assertIn("local_adapter.py", failures[0][2])
        self.assertIn("execute.py", failures[0][2])


class ChangeSetTests(unittest.TestCase):
    def _repo(self, root):
        def git(*args):
            subprocess.run(["git", "-C", str(root), *args],
                           check=True, capture_output=True, text=True)
        git("init", "-q")
        git("config", "user.email", "specimen@example.invalid")
        git("config", "user.name", "Specimen")
        (root / "tracked.txt").write_text("one\n")
        git("add", "tracked.txt")
        git("commit", "-qm", "first")
        return git

    def test_clean_tree_reads_the_commit_under_judgment(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            git = self._repo(root)
            (root / "tracked.txt").write_text("two\n")
            git("add", "tracked.txt")
            git("commit", "-qm", "second")
            self.assertEqual(venueparity.change_set(root), {"tracked.txt"})

    def test_dirty_tree_reads_the_working_change(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._repo(root)
            (root / "tracked.txt").write_text("changed\n")
            (root / "fresh.txt").write_text("new\n")
            self.assertEqual(
                venueparity.change_set(root), {"tracked.txt", "fresh.txt"})


class ScanTests(unittest.TestCase):
    def test_tree_without_a_register_is_out_of_population(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            rows, failures, scanned = venueparity.scan(Path(td), Path(td), [])
            self.assertEqual((rows, failures, scanned), ([], [], 0))


if __name__ == "__main__":
    unittest.main()

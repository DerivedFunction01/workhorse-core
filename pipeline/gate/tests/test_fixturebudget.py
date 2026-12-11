"""Fixture-budget leg: growth past the recorded face
errors; the recorded face, shrinkage, and same-size
content changes pass; a manifest without a stated
reason errors."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from gate import fixturebudget  # noqa: E402

MANIFEST = {
    "reason": "recorded face for the test population",
    "roots": ["fixtures"],
    "files": {"fixtures/a.json": {"bytes": 10, "lines": 2}},
}


class FixtureBudgetTests(unittest.TestCase):
    def test_recorded_face_passes(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "fixtures").mkdir()
            (root / "fixtures" / "a.json").write_bytes(b"{}\n\nxxxxxx")
            rows, failures, scanned = fixturebudget.evaluate(
                root, MANIFEST, ["fixtures/a.json"])
            self.assertEqual(failures, [])
            self.assertEqual(scanned, 1)

    def test_new_file_is_growth(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "fixtures").mkdir()
            (root / "fixtures" / "a.json").write_bytes(b"{}\n\nxxxxxx")
            (root / "fixtures" / "b.json").write_bytes(b"{}\n")
            _rows, failures, _scanned = fixturebudget.evaluate(
                root, MANIFEST,
                ["fixtures/a.json", "fixtures/b.json"])
            self.assertEqual(len(failures), 1)
            self.assertEqual(failures[0][2],
                             "unrecorded-fixture-file")

    def test_grown_file_is_growth(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "fixtures").mkdir()
            (root / "fixtures" / "a.json").write_bytes(
                b"{}\n\nxxxxxx\nextra line\n")
            _rows, failures, _scanned = fixturebudget.evaluate(
                root, MANIFEST, ["fixtures/a.json"])
            self.assertEqual(len(failures), 1)
            self.assertEqual(failures[0][2], "fixture-file-grown")

    def test_reasonless_manifest_errors(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "fixtures").mkdir()
            (root / "fixtures" / "a.json").write_bytes(b"{}\n\nxxxxxx")
            bad = dict(MANIFEST, reason="  ")
            _rows, failures, _scanned = fixturebudget.evaluate(
                root, bad, ["fixtures/a.json"])
            self.assertTrue(any(
                f[2] == "manifest-reason-missing"
                for f in failures))


if __name__ == "__main__":
    unittest.main()

"""Landing stamps on todos (land-commit / land-target):
the landing seat stamps the fields in the landing act
through the set-fields writer, validated at write time
against the bundle's repo, and the sweep's unlanded
leg reads them back mechanically.

Here: a stamp naming a real commit lands on the file
in full-sha form; a short sha resolves to the full
form; a re-stamp replaces in place (one line, never
two); an unknown sha and an unresolvable target are
refused at write with the file untouched; and an
unrelated front-matter line rides a land stamp
verbatim, the preservation property the convention
stands on."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO.parent))

import testsupport  # noqa: E402
from lib.writes import bundles as bundle_mod  # noqa: E402


class LandFieldFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        testsupport.synthetic_repo_at(
            self.root, files={"seed.txt": "seed\n"},
            commit=True)
        self.head = subprocess.run(
            ["git", "-C", str(self.root), "rev-parse",
             "HEAD"], capture_output=True, text=True,
            check=True).stdout.strip()
        self.plans = self.root / ".plans"
        self.plans.mkdir(parents=True)
        bundle_mod.create_bundle(self.plans, "work",
                                 today="2026-11-16")
        self.todo = bundle_mod.create_todo(
            self.plans, "work", "Landed work",
            status="doing",
            created="2026-11-16", updated="2026-11-16")
        self.todo_id = self.todo["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def _todo_text(self):
        return (self.plans / self.todo["path"]).read_text(
            encoding="utf-8")

    def _stamp(self, **kw):
        return bundle_mod.set_todo_fields(
            self.plans, self.todo_id, **kw)


class TestLandStamps(LandFieldFixture):
    def test_commit_stamp_lands_in_full_sha_form(self):
        result = self._stamp(land_commit=self.head)
        self.assertEqual(result["land_commit"], self.head)
        self.assertIn(f"land-commit: {self.head}",
                      self._todo_text())

    def test_short_sha_resolves_to_the_full_form(self):
        result = self._stamp(land_commit=self.head[:9])
        self.assertEqual(result["land_commit"], self.head)

    def test_target_stamp_lands_beside_the_commit(self):
        result = self._stamp(land_commit=self.head,
                             land_target="main")
        self.assertEqual(result["land_target"], "main")
        text = self._todo_text()
        self.assertIn(f"land-commit: {self.head}", text)
        self.assertIn("land-target: main", text)

    def test_restamp_replaces_in_place(self):
        self._stamp(land_commit=self.head)
        self._stamp(land_commit=self.head,
                    land_target="main")
        text = self._todo_text()
        self.assertEqual(text.count("land-commit:"), 1)
        self.assertEqual(text.count("land-target:"), 1)

    def test_unknown_commit_is_refused_at_write(self):
        before = self._todo_text()
        with self.assertRaises(bundle_mod.BundleError):
            self._stamp(land_commit="0" * 40)
        self.assertEqual(self._todo_text(), before)

    def test_unresolvable_target_is_refused_at_write(self):
        before = self._todo_text()
        with self.assertRaises(bundle_mod.BundleError):
            self._stamp(land_commit=self.head,
                        land_target="no/such-ref")
        self.assertEqual(self._todo_text(), before)

    def test_unrelated_front_matter_rides_verbatim(self):
        path = self.plans / self.todo["path"]
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace(
            "---\n", "---\nx-custom-note: keep me\n", 1),
            encoding="utf-8")
        self._stamp(land_commit=self.head)
        self.assertIn("x-custom-note: keep me",
                      self._todo_text())


if __name__ == "__main__":
    unittest.main()

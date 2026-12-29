"""Safe-read specimens: a walked population's unreadable
member never crashes a gate leg. The shared helpers yield
None — a directory is the deterministic unreadable, its
open raising IsADirectoryError for every user, root
included. Each converted scanner completes its scan with
the member named by an unreadable-skipped note; the scan
specimens stage unreadability by fault injection on
builtins.open (permission bits cannot stage it — a root
reader bypasses them), the isolation specimen by a
broken symlink, whose open raises for every user. The
enumeration specimen proves the walk fallback tolerates
a directory it cannot list."""
import builtins
import os
import unittest
from pathlib import Path
from unittest import mock

from gate import (argvidioms, dateuniqueness, fixturebudget,
                  fixturehome, importisolation, isolation,
                  linecap, pathdiscipline, perfshapes,
                  writeruniqueness)
import testsupport


def _unreadable(*paths):
    """A patch on builtins.open raising PermissionError
    for exactly the named paths; every other open rides
    the real builtin."""
    targets = {os.path.abspath(str(p)) for p in paths}
    real_open = builtins.open

    def guarded(file, *args, **kwargs):
        if os.path.abspath(str(file)) in targets:
            raise PermissionError(f"staged unreadable: {file}")
        return real_open(file, *args, **kwargs)

    return mock.patch.object(builtins, "open", guarded)


class _TreeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir(
            "gate-safereads-"))
        self.addCleanup(testsupport.release, self.tmp)

    def write(self, rel, text="x = 1\n"):
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class SafeReadHelperTests(_TreeCase):
    def test_directory_yields_none(self):
        blocked = self.tmp / "blocked.py"
        blocked.mkdir()
        self.assertIsNone(linecap.read_text_safe(str(blocked)))
        self.assertIsNone(linecap.read_bytes_safe(str(blocked)))

    def test_missing_yields_none(self):
        missing = str(self.tmp / "absent.py")
        self.assertIsNone(linecap.read_text_safe(missing))
        self.assertIsNone(linecap.read_bytes_safe(missing))

    def test_readable_round_trips(self):
        path = self.write("good.py", "x = 1\n")
        self.assertEqual(
            linecap.read_text_safe(str(path)), "x = 1\n")
        self.assertEqual(
            linecap.read_bytes_safe(str(path)), b"x = 1\n")


class LinecapSkipTests(_TreeCase):
    def test_scan_skips_unreadable(self):
        self.write("good.py", "x = 1\n")
        blocked = self.write("blocked.py", "y = 2\n")
        with _unreadable(blocked):
            result = linecap.scan(str(self.tmp), cap=800)
        self.assertEqual(result.findings, [])
        self.assertEqual(result.skipped, ["blocked.py"])
        lines = linecap.render(result)
        self.assertTrue(any(
            "unreadable, skipped: blocked.py" in line
            for line in lines), lines)


class ImportIsolationSkipTests(_TreeCase):
    SIBLINGS = ["venue", "scheduling"]

    def test_scan_skips_unreadable(self):
        self.write("uses_sibling.py", "import venue\n")
        blocked = self.write("blocked.py", "import scheduling\n")
        with _unreadable(blocked):
            findings, scanned = importisolation.scan(
                str(self.tmp), str(self.tmp), self.SIBLINGS)
        self.assertEqual(
            findings, [("uses_sibling.py", 1, "venue")])
        self.assertEqual(scanned, 1)
        self.assertEqual(findings.skipped, ["blocked.py"])
        lines = importisolation.render(findings, scanned)
        self.assertTrue(any(
            "import-isolation: note - blocked.py: "
            "unreadable, skipped" in line
            for line in lines), lines)


class FamilySkipTests(_TreeCase):
    def assert_family_skips(self, module, good_rel, blocked_rel):
        self.write(good_rel)
        blocked = self.write(blocked_rel)
        with _unreadable(blocked):
            rows, failures, scanned = module.scan(
                str(self.tmp), str(self.tmp))
        self.assertEqual(failures, [])
        self.assertEqual(scanned, 1)
        lines = module.render(rows, failures, scanned)
        self.assertTrue(any(
            "unreadable, skipped" in line
            and blocked_rel in line
            for line in lines), lines)

    def test_argvidioms_skips_unreadable(self):
        self.assert_family_skips(argvidioms, "good.py",
                                 "blocked.py")

    def test_dateuniqueness_skips_unreadable(self):
        self.assert_family_skips(dateuniqueness, "good.py",
                                 "blocked.py")

    def test_fixturehome_skips_unreadable(self):
        self.assert_family_skips(
            fixturehome, "tests/test_good.py",
            "tests/test_blocked.py")

    def test_perfshapes_skips_unreadable(self):
        self.assert_family_skips(perfshapes, "good.py",
                                 "blocked.py")

    def test_writeruniqueness_skips_unreadable(self):
        self.assert_family_skips(writeruniqueness, "good.py",
                                 "blocked.py")


class PathDisciplineSkipTests(_TreeCase):
    def test_scan_skips_unreadable(self):
        self.write("good.py")
        blocked = self.write("blocked.py")
        with _unreadable(blocked):
            rows, failures = pathdiscipline.scan(
                str(self.tmp), str(self.tmp))
        self.assertEqual(failures, [])
        lines = pathdiscipline.render(rows, failures)
        self.assertTrue(any(
            "unreadable, skipped" in line
            and "blocked.py" in line
            for line in lines), lines)


class FixtureBudgetSkipTests(_TreeCase):
    def test_evaluate_skips_unreadable(self):
        self.write("fixtures/good.txt", "x\n")
        blocked = self.write("fixtures/blocked.txt", "y\n")
        manifest = {
            "reason": "specimen",
            "roots": ["fixtures"],
            "files": {"fixtures/good.txt":
                      {"lines": 1, "bytes": 2}},
        }
        with _unreadable(blocked):
            rows, failures, scanned = fixturebudget.evaluate(
                str(self.tmp), manifest,
                ["fixtures/blocked.txt", "fixtures/good.txt"])
        self.assertEqual(failures, [])
        self.assertEqual(scanned, 1)
        lines = fixturebudget.render(rows, failures, scanned)
        self.assertTrue(any(
            "unreadable, skipped" in line
            and "fixtures/blocked.txt" in line
            for line in lines), lines)


class IsolationSkipTests(_TreeCase):
    def test_snapshot_names_unreadable(self):
        state = self.tmp / "var" / "data"
        state.mkdir(parents=True)
        (state / "a.txt").write_text("one\n", encoding="utf-8")
        os.symlink("no-such-target", state / "link.txt")
        skipped = []
        snap = isolation.state_snapshot(
            str(self.tmp), ["var"], skipped=skipped)
        self.assertIn("var/data/a.txt", snap)
        self.assertEqual(skipped, ["var/data/link.txt"])


class WalkToleranceTests(_TreeCase):
    def test_walk_tolerates_unlistable_directory(self):
        self.write("open.py")
        denied = self.tmp / "denied"
        denied.mkdir()
        (denied / "inner.py").write_text(
            "x = 1\n", encoding="utf-8")
        real_scandir = os.scandir

        def guarded(path, *args, **kwargs):
            if str(path).endswith("denied"):
                raise PermissionError("staged unlistable")
            return real_scandir(path, *args, **kwargs)

        with mock.patch.object(os, "scandir", guarded):
            names = linecap._walk(str(self.tmp))
        self.assertIn("open.py", names)
        self.assertNotIn("denied/inner.py", names)


if __name__ == "__main__":
    unittest.main()

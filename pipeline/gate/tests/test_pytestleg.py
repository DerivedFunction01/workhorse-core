"""The pytest leg's scratch pin: a caller TMPDIR that
leaves pytest's basetemp on the default tmpfs (unset,
or rooted at /tmp) is re-rooted to the package's var
scratch for the child; any other caller TMPDIR is
respected as-is."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import testsupport  # noqa: E402
from gate import pytestleg  # noqa: E402


class _Pkg:
    def __init__(self, root):
        self.root = root


class ScratchEnvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir("gate-pytestleg-"))
        self.addCleanup(testsupport.release, self.tmp)
        self.pkg = _Pkg(self.tmp / "pkg")
        self.pkg.root.mkdir(parents=True)

    def test_unset_tmpdir_pins_to_package_var(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            env = pytestleg._scratch_env(self.pkg)
        self.assertIsNotNone(env)
        self.assertEqual(env["TMPDIR"],
                         str(self.pkg.root / "var" / "tmp"))
        self.assertTrue((self.pkg.root / "var" / "tmp").is_dir())

    def test_tmp_rooted_tmpdir_pins_to_package_var(self):
        with mock.patch.dict(
                os.environ, {"TMPDIR": "/tmp"}, clear=True):
            env = pytestleg._scratch_env(self.pkg)
        self.assertEqual(env["TMPDIR"],
                         str(self.pkg.root / "var" / "tmp"))

    def test_real_tmpdir_is_respected(self):
        with mock.patch.dict(
                os.environ, {"TMPDIR": "/somewhere/else"},
                clear=True):
            self.assertIsNone(pytestleg._scratch_env(self.pkg))


if __name__ == "__main__":
    unittest.main()

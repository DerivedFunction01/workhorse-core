"""Regression tests for ops/bootstrap-staging.sh (SPEC section 2.1).

The staging project is a separate swept project with its own git
repo; this repo carries only its seed files under
templates/staging/. The bootstrap script materializes the seed as
a sibling project when it does not exist, and must never touch an
existing project or an unrelated directory.
"""

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
import testsupport

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "ops" / "bootstrap-staging.sh"
SEED_DIR = REPO_ROOT / "templates" / "staging"
SEED_FILES = ("workbench.yaml", "README.md", "GRADUATIONS.md",
              ".gitignore")

# The identity seam: the script reads its git identity from
# the untracked config the env names — the suite supplies a
# fixture identity and the founding commit must carry it.
FIXTURE_IDENTITY = {"name": "Fixture Author",
                    "email": "fixture@example.invalid"}


def _run_script(target: Path) -> subprocess.CompletedProcess:
    identity = target.parent / "identity.json"
    identity.write_text(json.dumps(FIXTURE_IDENTITY))
    env = dict(os.environ, WORKRECORD_IDENTITY_CONFIG=str(identity))
    return subprocess.run(
        ["bash", str(SCRIPT), str(target)],
        capture_output=True, text=True, timeout=120, env=env)


def _git(target: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(target), *args],
        capture_output=True, text=True, timeout=60).stdout


class TestBootstrapStaging(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir('wb-bootstrap-'))
        self.addCleanup(testsupport.release, self.tmp)
        self.target = self.tmp / "staging"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_creates_project_with_own_repo_and_registry(self):
        result = _run_script(self.target)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in SEED_FILES:
            copied = self.target / name
            self.assertTrue(copied.is_file(), name)
            self.assertEqual(copied.read_bytes(),
                             (SEED_DIR / name).read_bytes(), name)
        self.assertTrue((self.target / ".git").is_dir())
        self.assertEqual(len(_git(self.target, "log", "--oneline")
                             .strip().splitlines()), 1)
        self.assertEqual(_git(self.target, "log", "-1", "--format=%an")
                         .strip(), FIXTURE_IDENTITY["name"])
        self.assertEqual(_git(self.target, "log", "-1", "--format=%ae")
                         .strip(), FIXTURE_IDENTITY["email"])
        self.assertEqual(_git(self.target, "status", "--porcelain"),
                         "")
        # The registry step is conditional by the script's own
        # contract: it runs only when this repo's venv stands
        # beside the checkout. A fresh clone (a session run
        # before init_venv.py) has no venv; there the contract
        # is the deferred-registry note on stderr and no
        # workbench directory. Pin the branch the environment
        # selects, so the verdict does not depend on ambient
        # state the test does not control.
        venv_python = REPO_ROOT / ".venv" / "bin" / "python"
        if venv_python.is_file():
            self.assertTrue(
                (self.target / "workbench" / "registry.db").is_file())
        else:
            self.assertIn("harness venv not built", result.stderr)
            self.assertFalse((self.target / "workbench").exists())

    def test_second_run_is_a_noop(self):
        self.assertEqual(_run_script(self.target).returncode, 0)
        readme = self.target / "README.md"
        readme.write_text(readme.read_text() + "\nlocal marker\n")
        result = _run_script(self.target)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("local marker", readme.read_text())
        self.assertEqual(len(_git(self.target, "log", "--oneline")
                             .strip().splitlines()), 1)

    def test_refuses_an_existing_non_staging_directory(self):
        self.target.mkdir(parents=True)
        stray = self.target / "stray.txt"
        stray.write_text("not a staging project\n")
        result = _run_script(self.target)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(stray.read_text(), "not a staging project\n")
        self.assertFalse((self.target / ".git").exists())
        self.assertFalse((self.target / "workbench.yaml").exists())


if __name__ == "__main__":
    unittest.main()

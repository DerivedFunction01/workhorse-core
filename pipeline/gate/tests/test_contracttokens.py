"""Contract-token leg: a registered programme contract
token standing in tracked code errors; clean code passes.
Every token here is fictional (the quux programme does
not exist); real tokens live only in the untracked
plant, never in the tree or its tests."""
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from gate import contracttokens  # noqa: E402
import testsupport  # noqa: E402

ENV_PREFIX = "QUUX_WATCHER_"
INPUT_NAME = "quux_state"
STATE_PATH = "state/quux-watcher"
TOKENS = [ENV_PREFIX, INPUT_NAME, STATE_PATH]


def _git(root, *args):
    subprocess.run(
        ["git", "-c", "core.fsync=none", *args],
        cwd=root, check=True, capture_output=True, text=True,
        env={**os.environ,
             "GIT_AUTHOR_NAME": "gate-test",
             "GIT_AUTHOR_EMAIL": "gate-test@example.invalid",
             "GIT_COMMITTER_NAME": "gate-test",
             "GIT_COMMITTER_EMAIL": "gate-test@example.invalid"})


class TokenMatchTests(unittest.TestCase):
    def test_env_prefix_convicts_in_its_continuation(self):
        self.assertTrue(contracttokens.token_matches(
            "QUUX_WATCHER_STATE=/srv/state.json", TOKENS))
        self.assertTrue(contracttokens.token_matches(
            "export quux_watcher_heartbeat=on", TOKENS))

    def test_input_name_convicts_when_delimited(self):
        self.assertTrue(contracttokens.token_matches(
            "cfg['quux_state'] = load()", TOKENS))
        self.assertTrue(contracttokens.token_matches(
            "home = quux_state.json", TOKENS))

    def test_state_path_convicts_as_a_path(self):
        self.assertTrue(contracttokens.token_matches(
            "home = 'state/quux-watcher/state.json'",
            TOKENS))

    def test_strict_prefix_of_a_longer_identifier_passes(self):
        # The token rule: a token ending in an alphanumeric
        # convicts only where the next character is not a
        # letter or digit, so a token that is a strict
        # prefix of a generic identifier never convicts.
        self.assertFalse(contracttokens.token_matches(
            "QUUX_WATCHDOG=1", ["QUUX_WATCH"]))
        self.assertFalse(contracttokens.token_matches(
            "the quux_statement field", TOKENS))

    def test_token_embedded_in_a_longer_identifier_passes(self):
        self.assertFalse(contracttokens.token_matches(
            "XQUUX_WATCHER_STATE=1", TOKENS))
        self.assertFalse(contracttokens.token_matches(
            "estate/quux-watcher", TOKENS))

    def test_clean_lines_pass(self):
        self.assertFalse(contracttokens.token_matches(
            "a watcher reads its state home", TOKENS))
        self.assertFalse(contracttokens.token_matches(
            "", TOKENS))


class EvaluateTests(unittest.TestCase):
    def test_fixture_with_token_errors(self):
        entries = [("notes.md",
                    ["clean line",
                     "reads QUUX_WATCHER_STATE here"]),
                   ("clean.py", ["VALUE = 1"])]
        _rows, failures, scanned = \
            contracttokens.evaluate(TOKENS, entries)
        self.assertEqual(scanned, 2)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][0], "notes.md")
        self.assertEqual(failures[0][1], 2)
        self.assertEqual(failures[0][2],
                         "contract-token/tracked-token")

    def test_fixture_without_token_passes(self):
        entries = [("notes.md", ["clean line"]),
                   ("clean.py", ["VALUE = 1"])]
        _rows, failures, _s = \
            contracttokens.evaluate(TOKENS, entries)
        self.assertEqual(failures, [])

    def test_unreadable_entry_is_skipped(self):
        entries = [("blob.bin", None)]
        _rows, failures, scanned = \
            contracttokens.evaluate(TOKENS, entries)
        self.assertEqual(failures, [])
        self.assertEqual(scanned, 1)


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(testsupport.scratch_dir(
            'contracttokens-'))
        self.addCleanup(testsupport.release, self.root)
        self.addCleanup(
            shutil.rmtree, self.root, ignore_errors=True)
        _git(self.root, "init", "-q")
        self.plant_dir = Path(testsupport.scratch_dir(
            'contracttokens-plant-'))
        self.addCleanup(testsupport.release, self.plant_dir)
        self.addCleanup(
            shutil.rmtree, self.plant_dir,
            ignore_errors=True)
        self.plant = self.plant_dir / "contract-tokens.txt"
        self.plant.write_text(
            "# fictional plant\n"
            "QUUX_WATCHER_\nquux_state\n",
            encoding="utf-8")
        (self.plant_dir / "contract-tokens.repo.txt"
         ).write_text("state/quux-watcher\n",
                      encoding="utf-8")
        self.env = mock.patch.dict(
            os.environ,
            {"STARTER_CONTRACT_TOKENS_FILE":
             str(self.plant)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def _track(self, name, text):
        (self.root / name).write_text(
            text, encoding="utf-8")
        _git(self.root, "add", "-A")

    def test_scan_convicts_tracked_token(self):
        self._track("notes.md",
                    "the watcher reads state/quux-watcher\n")
        self._track("clean.py", "VALUE = 1\n")
        _rows, failures, scanned = contracttokens.scan(
            self.root, self.root)
        self.assertEqual(scanned, 2)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][0], "notes.md")

    def test_scan_clean_tree_passes(self):
        self._track("clean.py", "VALUE = 1\n")
        _rows, failures, _s = contracttokens.scan(
            self.root, self.root)
        self.assertEqual(failures, [])

    def test_missing_plant_is_an_error(self):
        with mock.patch.dict(
                os.environ,
                {"STARTER_CONTRACT_TOKENS_FILE":
                 str(self.plant_dir / "absent.txt")}):
            rows, failures, _s = contracttokens.scan(
                self.root, self.root)
        self.assertEqual(len(failures), 1)
        self.assertEqual(
            failures[0][2], "contract-tokens-unprovisioned")
        self.assertIn(
            contracttokens.TOKENS_REQUIRED_LINE,
            contracttokens.render(rows, failures))


if __name__ == "__main__":
    unittest.main()

"""Foreign-census leg: a denylist literal standing in a commit message
or in untracked state errors; clean surfaces pass.
State homes are out of the untracked census's scope."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from gate import foreigncensus  # noqa: E402

LITERALS = ["foreign-programme", "other-repo"]


class MessageCensusTests(unittest.TestCase):
    def test_clean_messages_pass(self):
        messages = [("a" * 40, "gate: a tidy change\n"),
                    ("b" * 40, "venue: standing work\n")]
        _rows, failures, scanned = \
            foreigncensus.evaluate_messages(
                LITERALS, messages)
        self.assertEqual(failures, [])
        self.assertEqual(scanned, 2)

    def test_literal_in_message_errors(self):
        messages = [("c" * 40,
                     "venue jobs: foreign-programme "
                     "probe\n\nbody line\n")]
        _rows, failures, _scanned = \
            foreigncensus.evaluate_messages(
                LITERALS, messages)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][0],
                         "commit " + "c" * 12)
        self.assertEqual(failures[0][2],
                         "denylist/message-literal")


class UntrackedCensusTests(unittest.TestCase):
    def test_clean_entries_pass(self):
        entries = [("notes/todo.txt", ["buy milk"]),
                   ("scratch/blob.bin", None)]
        _rows, failures, scanned = \
            foreigncensus.evaluate_untracked(
                LITERALS, entries)
        self.assertEqual(failures, [])
        self.assertEqual(scanned, 2)

    def test_literal_in_path_errors(self):
        entries = [("jobs/other-repo-probe/run.sh",
                    ["echo hi"])]
        _rows, failures, _s = \
            foreigncensus.evaluate_untracked(
                LITERALS, entries)
        self.assertTrue(any(
            f[2] == "denylist/untracked-path"
            for f in failures))

    def test_literal_in_text_errors(self):
        entries = [("notes/handoff.md",
                    ["see the foreign-programme run"])]
        _rows, failures, _s = \
            foreigncensus.evaluate_untracked(
                LITERALS, entries)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][2],
                         "denylist/untracked-literal")

    def test_jobs_root_text_out_of_scope(self):
        self.assertFalse(foreigncensus._text_in_scope(
            "pipeline/venue/adapters/colab/jobs/"
            "smoke/run/state.json"))
        self.assertFalse(foreigncensus._text_in_scope(
            "pipeline/venue/var/lease.json"))
        self.assertTrue(foreigncensus._text_in_scope(
            "notes/handoff.md"))

    def test_state_homes_named(self):
        for home in ("pipeline/venue/var/",
                     "pipeline/platform/state/"):
            self.assertIn(home,
                          foreigncensus.STATE_HOMES)


TERMS = ["fable programme", "fable"]


class TrackedSpecimenTests(unittest.TestCase):
    def test_term_and_shape_together_flag(self):
        entries = [("src/probe.py",
                    ["# the fable run, wedged",
                     "RUN = 'fb4820'"])]
        rows, scanned = foreigncensus.evaluate_tracked(
            TERMS, entries)
        self.assertEqual(scanned, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "src/probe.py")
        self.assertEqual(rows[0][2],
                         "class/tracked-specimen")

    def test_term_alone_passes(self):
        entries = [("src/notes.py",
                    ["# the fable programme is a story"])]
        rows, _s = foreigncensus.evaluate_tracked(
            TERMS, entries)
        self.assertEqual(rows, [])

    def test_shape_alone_passes(self):
        entries = [("src/probe.py",
                    ["STAMP = 'fb4820'",
                     "SHA = '" + "a" * 40 + "'"])]
        rows, _s = foreigncensus.evaluate_tracked(
            TERMS, entries)
        self.assertEqual(rows, [])

    def test_term_inside_longer_word_passes(self):
        entries = [("src/probe.py",
                    ["# fableton notes, run fb4820"])]
        rows, _s = foreigncensus.evaluate_tracked(
            TERMS, entries)
        self.assertEqual(rows, [])

    def test_sha_shape_flags(self):
        entries = [("src/probe.py",
                    ["# fable incident",
                     "at " + "b" * 40])]
        rows, _s = foreigncensus.evaluate_tracked(
            TERMS, entries)
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()

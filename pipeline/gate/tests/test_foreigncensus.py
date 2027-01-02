"""Foreign-census leg: the population is the tracked tree.
A tracked file stays in scope where a gitignore pattern
matches its path; untracked state never enters."""
import os
import subprocess
import sys
import tempfile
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


class TrackedPopulationTests(unittest.TestCase):
    """The census population is git ls-files: tracked
    stays in scope under gitignore; untracked never enters."""

    def _repo(self, td):
        def git(*args):
            subprocess.run(
                ["git", "-C", td, "-c", "user.name=T",
                 "-c", "user.email=t@t"] + list(args),
                check=True, capture_output=True)
        state = os.path.join(
            td, "pipeline", "platform", "state")
        os.makedirs(state)
        for name, body in (
                ("denylist.txt",
                 "foreign-programme\nother-repo\n"),
                ("programme-terms.txt",
                 "fable programme\nfable\n"),
                ("fictional-forms.txt",
                 "harbor-fable-[0-9]{2}\n")):
            with open(os.path.join(state, name),
                      "w", encoding="utf-8") as fh:
                fh.write(body)
        src = os.path.join(td, "src")
        os.makedirs(src)
        with open(os.path.join(src, "ignored.py"),
                  "w", encoding="utf-8") as fh:
            fh.write("# the fable run, wedged\n"
                     "RUN = 'fb4820'\n")
        git("init", "-q")
        git("add", "-f", "src/ignored.py")
        with open(os.path.join(td, ".gitignore"),
                  "w", encoding="utf-8") as fh:
            fh.write("src/ignored.py\n")
        git("add", "-A")
        git("commit", "-q", "-m", "gate: a tidy change")
        with open(os.path.join(td, "loose.py"),
                  "w", encoding="utf-8") as fh:
            fh.write("# foreign-programme notes, "
                     "the fable run fb4820\n")
        return td

    def test_population_is_tracked_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._repo(td)
            rows, failures, _scanned, scope = \
                foreigncensus.scan(
                    root, root, tracked=True)
            self.assertEqual(failures, [])
            self.assertEqual(scope["messages"], 1)
            self.assertGreaterEqual(
                scope["tracked_files"], 3)
            wheres = [row[0] for row in rows]
            self.assertIn("src/ignored.py", wheres)
            self.assertNotIn("loose.py", wheres)
            self.assertTrue(all(
                "untracked" not in row[2] for row in rows))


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


FORMS = [r"harbor-fable-[0-9]{2}(-r[0-9]+)?",
         r"r10000000[0-9]",
         r"earlier live"]


class ShapeSpecimenTests(unittest.TestCase):
    def _forms(self):
        import re
        return [re.compile(f) for f in FORMS]

    def test_unlisted_session_name_flags(self):
        entries = [("src/probe.py",
                    ["TARGET = 'granite-heron-84'"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2],
                         "class/shape-specimen")

    def test_realistic_stamp_flags(self):
        entries = [("src/probe.py",
                    ["S = 'granite-heron-84"
                     "-r1794547171'"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(len(rows), 1)

    def test_registered_session_name_passes(self):
        entries = [("src/probe.py",
                    ["S = 'harbor-fable-12"
                     "-r1794547171'",
                     "T = 'harbor-fable-12'"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(rows, [])

    def test_round_stamp_passes(self):
        entries = [("src/probe.py",
                    ["S = 'other-name-99-r100000001'"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(len(rows), 1)
        entries = [("src/probe.py",
                    ["S = 'harbor-fable-12-r100000001'"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(rows, [])

    def test_dated_run_id_alone_passes(self):
        # Dated names are the universal fixture-job
        # form; no term-free dated shape stands.
        entries = [("src/probe.py",
                    ["JOB = 'specimen-runs"
                     "-20261209T123948Z'"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(rows, [])

    def test_narration_dated_id_flags(self):
        entries = [("src/probe.py",
                    ["# (the gate-specimens"
                     "-20261209T123948Z specimen: "
                     "the machinery's own run)"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(len(rows), 1)

    def test_narration_bare_stamp_passes(self):
        import re
        forms = [re.compile(f) for f in
                 FORMS + [r"T[0-9]{6}Z"]]
        entries = [("src/probe.py",
                    ["# (the T210955Z specimen: "
                     "the register's stamp form)"])]
        rows, _s = foreigncensus.evaluate_shapes(
            forms, entries)
        self.assertEqual(rows, [])

    def test_narration_unlisted_flags(self):
        entries = [("src/probe.py",
                    ["# (the granite-heron-84 "
                     "specimen: it wedged)"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(len(rows), 1)

    def test_narration_registered_passes(self):
        entries = [("src/probe.py",
                    ["# (the earlier live specimen: "
                     "kept as the fixture form)"])]
        rows, _s = foreigncensus.evaluate_shapes(
            self._forms(), entries)
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()

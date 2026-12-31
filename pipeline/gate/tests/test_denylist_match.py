"""Boundary-class specimens for the denylist matcher, on a
fictional token: standalone and identifier-segment forms
convict, letters-around forms pass, plain entries unchanged."""
import unittest

from gate import denylist_match

TOKEN = "zqx"


def _entries(*lines):
    return denylist_match.parse_literals(lines)


class ParseTests(unittest.TestCase):
    def test_boundary_prefix_marks_and_is_not_part_of_the_literal(self):
        (entry,) = _entries("boundary:" + TOKEN)
        self.assertEqual(entry, TOKEN)
        self.assertTrue(entry.boundary)

    def test_plain_entry_carries_no_boundary_class(self):
        (entry,) = _entries(TOKEN)
        self.assertEqual(entry, TOKEN)
        self.assertFalse(entry.boundary)

    def test_comments_and_blanks_still_skipped(self):
        self.assertEqual(_entries("# note", "", "  "), [])


class BoundaryMatchTests(unittest.TestCase):
    def setUp(self):
        self.entries = _entries("boundary:" + TOKEN)

    def test_standalone_and_edges_convict(self):
        for line in (TOKEN, "the " + TOKEN + " file",
                     "(" + TOKEN + ")", '"' + TOKEN + '"',
                     TOKEN.upper() + " noted"):
            self.assertTrue(
                denylist_match.line_matches(line, self.entries), line)

    def test_identifier_segments_convict(self):
        for line in ("_" + TOKEN + "_", TOKEN + "-2", "9" + TOKEN,
                     TOKEN + "9", "." + TOKEN + "."):
            self.assertTrue(
                denylist_match.line_matches(line, self.entries), line)

    def test_letters_around_do_not_convict(self):
        for line in ("a" + TOKEN + "b", TOKEN + "side",
                     "deli" + TOKEN + "zing", "x" + TOKEN):
            self.assertFalse(
                denylist_match.line_matches(line, self.entries), line)

    def test_collateral_beside_standalone_still_convicts(self):
        line = "deli" + TOKEN + "zing and the " + TOKEN + " file"
        self.assertTrue(denylist_match.line_matches(line, self.entries))


class PlainMatchTests(unittest.TestCase):
    def test_plain_entry_keeps_substring_semantics(self):
        entries = _entries(TOKEN)
        self.assertTrue(denylist_match.line_matches(
            "deli" + TOKEN + "zing", entries))
        self.assertTrue(denylist_match.line_matches(TOKEN, entries))
        self.assertFalse(denylist_match.line_matches(
            "nothing here", entries))

    def test_plain_strings_carry_no_boundary_class(self):
        self.assertTrue(denylist_match.line_matches(
            "deli" + TOKEN + "zing", [TOKEN]))


if __name__ == "__main__":
    unittest.main()

"""Pins for the register-required component: the
tracked set and the register must agree exactly, in
both directions, and a write surface the ignore rules
do not cover is a finding."""

import unittest

from gate import registerrequired


class CompareTests(unittest.TestCase):
    def test_exact_match_is_clean(self):
        rows, failures = registerrequired.compare(
            ["a.yaml", "b.yaml"], ["b.yaml", "a.yaml"])
        self.assertEqual(failures, [])
        self.assertEqual(rows, ["registered and tracked: 2"])

    def test_tracked_without_register_entry_fails(self):
        _, failures = registerrequired.compare(
            ["a.yaml", "instance.yaml"], ["a.yaml"])
        self.assertEqual(
            failures,
            ["tracked file with no register entry: instance.yaml"])

    def test_register_entry_without_tracked_file_fails(self):
        _, failures = registerrequired.compare(
            ["a.yaml"], ["a.yaml", "ghost.yaml"])
        self.assertEqual(
            failures,
            ["register entry with no tracked file: ghost.yaml"])


class OwnerBoundTests(unittest.TestCase):
    def test_system_owners_are_clean(self):
        owners = {"a.yaml": "none",
                  "b.yaml": "goal:workhorse-superapp-build",
                  "c.yaml": "goal:multi-venue-multi-account-venue-runner",
                  "d.yaml": "goal:workbench-viewer-server",
                  "e.yaml": "goal:15-minute-gap-closure-sweep"}
        rows, failures = registerrequired.owner_bound(owners)
        self.assertEqual(failures, [])
        self.assertEqual(len(rows), 5)

    def test_instance_owner_fails_even_when_registered(self):
        # The ratification path is closed: the declaration
        # is judged on its own owner, so standing in the
        # register (compare() is clean for this pair) does
        # not admit an instance job.
        _, compare_failures = registerrequired.compare(
            ["instance.yaml"], ["instance.yaml"])
        self.assertEqual(compare_failures, [])
        _, failures = registerrequired.owner_bound(
            {"instance.yaml": "goal:some-programme"})
        self.assertEqual(
            failures,
            ["tracked job owned outside the system set: "
             "instance.yaml (owner: goal:some-programme) — "
             "instance jobs are declared in the untracked "
             "overlay"])

    def test_undeclared_owner_fails(self):
        _, failures = registerrequired.owner_bound(
            {"a.yaml": None})
        self.assertEqual(
            failures,
            ["tracked job with no declared owner: a.yaml"])

    def test_declared_owner_reads_the_top_level_line(self):
        text = "id: x\nowner: goal:workhorse-superapp-build\nrun:\n  owner: nested\n"
        self.assertEqual(
            registerrequired._declared_owner(text),
            "goal:workhorse-superapp-build")
        self.assertIsNone(registerrequired._declared_owner("id: x\n"))


class ProbeCoverageTests(unittest.TestCase):
    def test_covered_surfaces_are_clean(self):
        rows, failures = registerrequired.probe_coverage(
            lambda relpath: True)
        self.assertEqual(failures, [])
        self.assertEqual(len(rows), len(registerrequired.WRITE_SURFACES))

    def test_uncovered_surface_is_a_finding(self):
        def check(relpath):
            return "staging" not in relpath
        _, failures = registerrequired.probe_coverage(check)
        self.assertEqual(
            failures,
            ["write surface with no ignore coverage: "
             "pipeline/scheduling/staging"])


if __name__ == "__main__":
    unittest.main()

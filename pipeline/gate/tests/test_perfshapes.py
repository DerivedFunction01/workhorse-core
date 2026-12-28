"""Perf-shapes component tests: convicted specimens
flag their shapes, clean ones stay silent, and the
declaration fold (exceptions, scoping, staleness) holds."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(
    os.path.dirname(__file__), "..", ".."))
from gate import perfshapes  # noqa: E402

FIXTURES = os.path.join(
    os.path.dirname(__file__), "fixtures", "perfshapes")
TRIM_REL = "pipeline/scheduling/ops/trim/specimen.sh"


def _read(name):
    with open(os.path.join(FIXTURES, name),
              encoding="utf-8") as fh:
        return fh.read()


def _shapes(hits):
    return sorted({shape for _, shape in hits})


class PythonShapeTests(unittest.TestCase):
    def test_convicted_python_specimens(self):
        hits = perfshapes.scan_python_source(_read("convicted.py"))
        self.assertEqual(
            _shapes(hits),
            ["db-full-materialize", "json-glob-parse",
             "jsonl-full-read", "unbounded-order-by"])

    def test_clean_python_specimens(self):
        self.assertEqual(
            perfshapes.scan_python_source(_read("clean.py")), [])


class ShellShapeTests(unittest.TestCase):
    def test_convicted_shell_specimens(self):
        hits = perfshapes.scan_shell_source(
            _read("convicted.sh"), TRIM_REL)
        self.assertEqual(
            _shapes(hits),
            ["find-printf-sort-max", "ledger-awk-scan",
             "ls-remote-per-branch", "no-timeout-git-find"])

    def test_clean_shell_specimens(self):
        self.assertEqual(
            perfshapes.scan_shell_source(
                _read("clean.sh"), TRIM_REL), [])

    def test_timeout_shape_scoped_to_trim_ops(self):
        hits = perfshapes.scan_shell_source(
            _read("convicted.sh"), "pipeline/venue/ops/specimen.sh")
        self.assertNotIn("no-timeout-git-find", _shapes(hits))


class EvaluateTests(unittest.TestCase):
    FILES = {"pipeline/venue/sync/runner/x.py":
             _read("convicted.py")}

    def test_undeclared_hits_fail(self):
        rows, failures = perfshapes.evaluate(dict(self.FILES), [])
        self.assertEqual(len(failures), 6)

    def test_finding_exception_covers_its_shape_only(self):
        ex = [{"kind": "F-01 — specimen", "path":
               "pipeline/venue/sync/runner/x.py",
               "shape": "json-glob-parse"}]
        rows, failures = perfshapes.evaluate(dict(self.FILES), ex)
        self.assertEqual(
            sorted({s for _, _, s in failures}),
            ["db-full-materialize", "jsonl-full-read",
             "unbounded-order-by"])

    def test_priced_exception_covers_after_finding(self):
        priced = [{"kind": "bounded specimen", "path":
                   "pipeline/venue/sync/runner/x.py"}]
        rows, failures = perfshapes.evaluate(
            dict(self.FILES), [], priced)
        self.assertEqual(failures, [])

    def test_stale_exception_fails(self):
        ex = [{"kind": "F-99 — gone", "path":
               "pipeline/venue/sync/runner/absent.py"}]
        rows, failures = perfshapes.evaluate(dict(self.FILES), ex)
        self.assertIn(
            ("pipeline/venue/sync/runner/absent.py", 0,
             "stale-exception"), failures)

    def test_burn_down_groups_by_finding(self):
        ex = [{"kind": "F-01 — a", "path": "a"},
              {"kind": "F-01/F-15 — b", "path": "b"},
              {"kind": "F-03 — c", "path": "c"}]
        self.assertEqual(
            perfshapes.burn_down(ex),
            {"F-01": 1, "F-01/F-15": 1, "F-03": 1})


if __name__ == "__main__":
    unittest.main()

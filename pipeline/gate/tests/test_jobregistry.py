"""Job-registry leg: a job folder absent from the
recorded registry errors; the recorded set and
removals pass; a registry without a stated reason
errors."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from gate import jobregistry  # noqa: E402

MANIFEST = {
    "reason": "recorded set for the test population",
    "roots": ["jobs"],
    "jobs": {"jobs": ["alpha", "beta"]},
}

TRACKED = ["jobs/alpha/job.json", "jobs/beta/run.sh",
           "docs/readme.md"]


class JobRegistryTests(unittest.TestCase):
    def test_recorded_set_passes(self):
        rows, failures, scanned = jobregistry.evaluate(
            ".", MANIFEST, TRACKED)
        self.assertEqual(failures, [])
        self.assertEqual(scanned, 2)

    def test_unregistered_job_errors(self):
        _rows, failures, _scanned = jobregistry.evaluate(
            ".", MANIFEST,
            TRACKED + ["jobs/gamma-20261214/job.json"])
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][0],
                         "jobs/gamma-20261214")
        self.assertEqual(failures[0][2],
                         "unregistered-job")

    def test_removal_passes(self):
        _rows, failures, scanned = jobregistry.evaluate(
            ".", MANIFEST, ["jobs/alpha/job.json"])
        self.assertEqual(failures, [])
        self.assertEqual(scanned, 1)

    def test_reasonless_registry_errors(self):
        manifest = dict(MANIFEST, reason="  ")
        _rows, failures, _scanned = jobregistry.evaluate(
            ".", manifest, TRACKED)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][2],
                         "manifest-reason-missing")

    def test_files_outside_roots_ignored(self):
        _rows, failures, scanned = jobregistry.evaluate(
            ".", MANIFEST,
            TRACKED + ["other/gamma/job.json"])
        self.assertEqual(failures, [])
        self.assertEqual(scanned, 2)


if __name__ == "__main__":
    unittest.main()

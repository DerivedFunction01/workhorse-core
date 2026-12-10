"""Outbox cross-process write race: two processes that
load the same base and then save must not interleave
last-rename-wins and drop one write. The file lock held
across each operation's reload->mutate->save window
serializes the two adds, so both pings stand in the
file afterward.
"""

import json
import multiprocessing
import os
import unittest
from datetime import datetime, timedelta, timezone

from dispatch.outbox import Outbox
import testsupport

UTC = timezone.utc


def _plant(state_dir, job_id, barrier):
    outbox = Outbox(state_dir)
    # Both children hold the same loaded base before
    # either one saves — the interleave that lost a
    # write before the cross-process lock.
    outbox._reload()
    barrier.wait(timeout=30)
    outbox.add_or_coalesce(
        job_id, datetime.now(UTC) + timedelta(minutes=5), "agent-due")


class CrossProcessRaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = testsupport.scratch_dir('dispatch-outbox-race-')
        self.addCleanup(testsupport.release, self.tmp)

    def test_concurrent_adds_from_two_processes_both_stand(self):
        Outbox(self.tmp)  # the shared base both children load
        barrier = multiprocessing.Barrier(2)
        procs = [
            multiprocessing.Process(
                target=_plant, args=(self.tmp, f"job-{c}", barrier))
            for c in "ab"
        ]
        for proc in procs:
            proc.start()
        for proc in procs:
            proc.join(timeout=60)
        for proc in procs:
            self.assertEqual(proc.exitcode, 0)
        with open(os.path.join(self.tmp, "outbox.json"),
                  encoding="utf-8") as fh:
            data = json.load(fh)
        jobs = sorted(p["job_id"] for p in data["pings"])
        self.assertEqual(jobs, ["job-a", "job-b"])


if __name__ == "__main__":
    unittest.main()

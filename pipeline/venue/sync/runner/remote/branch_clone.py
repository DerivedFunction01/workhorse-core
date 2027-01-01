"""Parameterized remote runner, branch-clone shape
(venue-refresh Step 12 remainder).
Checked in once; every branch transport drive rides
this file instead of a per-run generated script under"""

import os
import subprocess

run_dir = os.environ["VENUE_RUN_DIR"]
r = subprocess.run(
    [
        "bash",
        f"{run_dir}/base_clone.sh",
        os.environ["VENUE_CLONE_URL"],
        f"/content/{run_dir}/{os.environ['VENUE_DEST']}",
        os.environ["VENUE_BRANCH"],
        os.environ["VENUE_SHA"],
    ],
    capture_output=True,
    text=True,
)
print(r.stdout)
print(r.stderr[-500:])

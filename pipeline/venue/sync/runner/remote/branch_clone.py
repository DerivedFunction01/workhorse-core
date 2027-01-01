"""Parameterized remote runner, branch-clone shape
(venue-refresh Step 12 remainder).

Checked in once; every branch transport drive rides
this file instead of a per-run generated script under
var/. Parameters arrive as exec --env values:
VENUE_RUN_DIR (the run's upload directory, relative to
the session root — the base clone substrate lands
inside it), VENUE_CLONE_URL, VENUE_DEST (the clone's
dest name inside the run's directory), VENUE_BRANCH
and VENUE_SHA. Prints the substrate's stdout and the
tail of its stderr.
"""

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

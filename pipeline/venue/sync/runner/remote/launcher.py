"""Parameterized remote runner, detached-launch shape
(venue-refresh Step 12 remainder).

Checked in once; every detached launch rides this file
instead of a per-run generated script under var/.
Parameters arrive as exec --env values: VENUE_STAMP (the
launch stamp wrapper's source — per-run job payload,
built by build_launch_stamp), VENUE_REMOTE_OUT (the
run's out dir, whose .log takes the spawn's output) and
the optional VENUE_GATE_WORKERS (the share's sized
worker count, stamped into the spawn's environment).
Prints the spawn's root pid and the launched marker.
"""

import os
import subprocess

_env = None
_gate_workers = os.environ.get("VENUE_GATE_WORKERS")
if _gate_workers:
    _env = dict(os.environ)
    _env["GATE_WORKERS"] = _gate_workers
_root = subprocess.Popen(
    ["nohup", "python3", "-c", os.environ["VENUE_STAMP"]],
    stdout=open(os.environ["VENUE_REMOTE_OUT"] + ".log", "w"),
    stderr=subprocess.STDOUT,
    start_new_session=True,
    env=_env,
)
print("root_pid=" + str(getattr(_root, "pid", "") or ""))
print("launched")

#!/usr/bin/env python3
"""The local entry's launch primitives: the SSH call and
the launch-step warmup discipline. Leafed out of
bin/venue-run along the launch seam; the entry keeps its
own _ssh / _launch_step bindings over these, resolved
from its module globals at call time, so the seams every
caller shares stay the entry's bindings.
"""

import subprocess
import time

# Launch warmup discipline (launch-path plan, Step 3): the
# five recorded specimens timed out on an SSH launch step
# with the path healthy minutes later, and the record folded
# FAILED "venue unreachable" over runs that had in fact
# landed or would have on a retry — a launch timeout is the
# warmup signature of a managed transport still coming up
# (ensure_transport starts it, but its tunnel can take
# longer than one step's bound to carry SSH), not a verdict
# on the venue. Each step retries on a timeout with bounded
# backoff inside the same fire; only a step that times out
# on every attempt refuses, and its refusal names the
# warmup. An OSError — the ssh client itself could not
# run — is a different face and keeps the unreachable name.
LAUNCH_ATTEMPTS = 3
LAUNCH_BACKOFF_S = (10, 30)


def ssh(repo, venue, target: dict, remote: str, input_bytes: bytes | None = None,
        timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run(
        venue.ssh_args(repo, target) + [remote],
        input=input_bytes, capture_output=True, timeout=timeout)


def launch_step(step, setup_failure, attempts: int = LAUNCH_ATTEMPTS,
                backoff_s=LAUNCH_BACKOFF_S) -> "tuple[str | None, bool]":
    """Run one launch step under the warmup discipline.
    Returns (error, timed_out): error is the step's own
    refusal for an answered failure; timed_out marks a
    step that never got through on any attempt — a pass
    that timed out, or a connection that failed at
    setup (the adapter's SETUP_FAILURE_FORMS: the remote
    command never ran, so the step retries in place and
    its last error rides along for the refusal to name).
    OSError propagates — it is not the warmup signature."""
    last_setup: str | None = None
    for attempt in range(attempts):
        try:
            error = step()
        except subprocess.TimeoutExpired:
            error = None
        else:
            if error is None or not setup_failure(error):
                return error, False
            last_setup = error
        if attempt + 1 < attempts:
            time.sleep(backoff_s[min(attempt, len(backoff_s) - 1)])
    return last_setup, True

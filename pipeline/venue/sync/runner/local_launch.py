#!/usr/bin/env python3
"""The local entry's launch primitives: the SSH call and
the launch-step warmup discipline. Leafed out of
bin/venue-run along the launch seam; the entry keeps its
own _ssh / _launch_step bindings over these, resolved
"""

import subprocess
import time

# Launch warmup discipline (launch-path plan, Step 3): the
# five recorded specimens timed out on an SSH launch step
# with the path healthy minutes later, and the record folded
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
    """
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

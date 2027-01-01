#!/usr/bin/env python3
"""The plain upload's disciplines (stall packet item 2),
decomposed out of launch.py along the upload_one seam —
the run_dir.py precedent: launch keeps the window's
front end and calls these for the plain path's two
"""

import json
import os
import sys
import subprocess
import time

from .foundation import colab, json_object_from_output
from .upload_window import (
    channel_stall_error,
    probe_attempt_timeout_s,
    probe_phase_budget_s,
    upload_attempt_timeout_s,
)
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
# The plain upload's timeout, size-scaled (improvement
# commissioned from a fleet datum: in a dead
# channel window, three launches each burned the flat 600 s
UPLOAD_ASSUMED_MIN_BPS = 8192


def _upload_timeout_s(size_bytes: int) -> int:
    # The floor is env-tunable for the reason the probe's
    # timeout is (VENUE_RUN_PROBE_TIMEOUT_S precedent): tests
    # shrink it to watch a dead channel confess quickly.
    floor = tunables.value("upload_timeout_floor_s")
    scaled = size_bytes // UPLOAD_ASSUMED_MIN_BPS
    return max(floor, min(tunables.value("upload_timeout_cap_s"), scaled))


SLOT_PROBE_RUNNER = None  # resolved lazily from REPO below


def _slot_probe_runner():
    global SLOT_PROBE_RUNNER
    if SLOT_PROBE_RUNNER is None:
        from .foundation import REPO
        SLOT_PROBE_RUNNER = REPO / "sync" / "runner" / "remote" / "slot_probe.py"
    return SLOT_PROBE_RUNNER


def probe_slot(session, probe, dest_name, expected_size, expected_sha, window_started, budget_s, heartbeat, slot=None):
    """One verify-probe phase against the slot, returning
    (outcome, error, detail) and journaling nothing — the
    caller journals the phase's outcome once, in its own
    """
    # The timeout is env-tunable for the reason the poll
    # loop's is: tests shrink it (VENUE_RUN_POLL_TIMEOUT_S
    # precedent).
    probe_timeout = int(env.get("VENUE_RUN_PROBE_TIMEOUT_S", "300"))
    probe_attempts = int(env.get("VENUE_RUN_PROBE_ATTEMPTS", "3"))
    probe_backoff = float(env.get("VENUE_RUN_PROBE_BACKOFF_S", "10"))
    phase_budget_s = probe_phase_budget_s()
    probe_started = time.monotonic()
    stall_error = f"upload verify timed out for {dest_name}"
    stall_detail = f"{dest_name}: verify probe timed out"
    for attempt in range(1, max(1, probe_attempts) + 1):
        if attempt > 1:
            # The budgets are consulted between attempts:
            # past either, the remaining attempts are refused
            # and the stall named against the budget that
            elapsed = time.monotonic() - window_started
            phase_elapsed = time.monotonic() - probe_started
            if elapsed > budget_s or phase_elapsed > phase_budget_s:
                binding = budget_s if elapsed > budget_s else phase_budget_s
                return "stall", channel_stall_error(dest_name, "verify probe", elapsed, binding), f"{dest_name}: verify probe channel stall"
            if probe_backoff:
                time.sleep(min(probe_backoff * (attempt - 1), max(0.0, phase_budget_s - phase_elapsed)))
        if heartbeat is not None:
            heartbeat()
        attempt_timeout = probe_attempt_timeout_s(time.monotonic() - probe_started, probe_timeout)
        try:
            if slot is not None:
                # The parameterized form (venue-refresh Step 12):
                # the checked-in probe runner, the slot rides --env.
                pr = colab("exec", "-s", session, "--timeout", str(int(attempt_timeout)),
                            "--env", f"VENUE_SLOTS={json.dumps([slot])}",
                            "-f", str(_slot_probe_runner()), timeout=attempt_timeout + 15)
            else:
                pr = colab("exec", "-s", session, "--timeout", str(int(attempt_timeout)), "-f", str(probe), timeout=attempt_timeout + 15)
        except subprocess.TimeoutExpired:
            stall_error = f"upload verify timed out for {dest_name}"
            stall_detail = f"{dest_name}: verify probe timed out"
            continue
        try:
            landed = json_object_from_output(pr.stdout)
            if slot is not None:
                landed = landed[slot]
            size = landed["size"]
            landed_sha = landed["sha256"]
        except (ValueError, KeyError):
            stall_error = f"upload verify unreadable for {dest_name}: {pr.stdout.strip()[-200:]}"
            stall_detail = dest_name
            continue
        if size != expected_size:
            return "mismatch", f"upload verify: {dest_name} landed at {size} bytes, expected {expected_size}", dest_name
        if landed_sha != expected_sha:
            return "mismatch", f"upload verify: {dest_name} landed with sha256 {landed_sha}, expected {expected_sha} — the slot holds foreign bytes", dest_name
        return "match", None, dest_name
    return "stall", stall_error, stall_detail


def upload_with_retries(session, src, slot, dest_name, size_bytes, window_started, budget_s, heartbeat):
    """The plain byte upload under the chunked transfer's
    attempt discipline (sync/transfer.py's _attempt,
    mirrored): bounded attempts with linear backoff
    """
    upload_attempts = int(env.get("VENUE_RUN_UPLOAD_ATTEMPTS", "3"))
    upload_backoff = float(env.get("VENUE_RUN_UPLOAD_BACKOFF_S", "5"))
    error: str | None = None
    detail = dest_name
    for attempt in range(1, max(1, upload_attempts) + 1):
        if attempt > 1:
            elapsed = time.monotonic() - window_started
            if elapsed > budget_s:
                return channel_stall_error(dest_name, "upload", elapsed, budget_s), f"{dest_name}: upload channel stall"
            if upload_backoff:
                time.sleep(min(upload_backoff * (attempt - 1), max(0.0, budget_s - elapsed)))
        if heartbeat is not None:
            heartbeat()
        attempt_timeout = upload_attempt_timeout_s(time.monotonic() - window_started, _upload_timeout_s(size_bytes))
        try:
            r = colab("upload", "-s", session, str(src), f"/content/{slot}", timeout=attempt_timeout)
        except subprocess.TimeoutExpired:
            error = f"upload timed out for {dest_name}"
            detail = f"{dest_name}: upload timed out"
            continue
        if r.returncode != 0:
            error = f"upload failed (rc {r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}"
            detail = dest_name
            continue
        return None, ""
    return error, detail

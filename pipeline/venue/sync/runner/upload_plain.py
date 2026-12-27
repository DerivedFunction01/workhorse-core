#!/usr/bin/env python3
"""The plain upload's disciplines (stall packet item 2),
decomposed out of launch.py along the upload_one seam —
the run_dir.py precedent: launch keeps the window's
front end and calls these for the plain path's two
legs, the verify-probe phase and the byte upload.

Both legs mirror the chunked transfer's standing
disciplines (sync/transfer.py): bounded attempts with
linear backoff inside a wall budget, the budget
consulted between attempts and never before the first,
each attempt's bound capped at the budget's remainder;
and a far-side copy already matching the expected
SHA-256 is not moved again (the transfer's per-part
resume, at whole-file grain).
"""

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
# The plain upload's timeout, size-scaled (improvement
# commissioned from a fleet datum: in a dead
# channel window, three launches each burned the flat 600 s
# before failing — a dead channel should confess at the pace
# the file's size prices, not at the largest payload's
# budget). The scale assumes a live channel moves at least
# ~8 KB/s (below the worst degraded-but-working rate measured
# that night, ~12 KB/s), floored so a small file still gets a
# real attempt, capped so the largest plain files keep the
# budget they have always had. Only the confession speed
# changes: the attempt stays single, the verify probe still
# gates execution, and the failure still names its stage.
UPLOAD_TIMEOUT_FLOOR_S = 120
UPLOAD_TIMEOUT_CAP_S = 600
UPLOAD_ASSUMED_MIN_BPS = 8192


def _upload_timeout_s(size_bytes: int) -> int:
    # The floor is env-tunable for the reason the probe's
    # timeout is (VENUE_RUN_PROBE_TIMEOUT_S precedent): tests
    # shrink it to watch a dead channel confess quickly.
    floor = int(env.get("VENUE_RUN_UPLOAD_FLOOR_S", str(UPLOAD_TIMEOUT_FLOOR_S)))
    scaled = size_bytes // UPLOAD_ASSUMED_MIN_BPS
    return max(floor, min(UPLOAD_TIMEOUT_CAP_S, scaled))


def probe_slot(session, probe, dest_name, expected_size, expected_sha, window_started, budget_s, heartbeat):
    """One verify-probe phase against the slot, returning
    (outcome, error, detail) and journaling nothing — the
    caller journals the phase's outcome once, in its own
    terms. outcome is "match" (the slot holds the expected
    size and SHA-256), "mismatch" (a definitive reading
    that differs — a size, a hash, or absence: information
    about the slot's current bytes), or "stall" (the
    attempts exhausted on stall signatures, or a budget
    refused the remaining attempts). error and detail
    carry the standing faces for the two failure
    outcomes: the error string upload_one returns and
    the journal detail it records.

    The probe rides a bounded attempt discipline, like
    the chunked transfer's parts: the exec channel stalls
    in episodes of minutes (probe-fail rates of 9/60 and
    10/79 on two sessions in one evening, successes
    interleaved seconds apart), and a one-shot probe
    converted each episode into a dead launch — including
    a solo launch on a quiet session, where nothing was
    contending. A stall signature (timeout, unreadable
    output) retries with backoff; a mismatch is
    information, not weather, and returns at once. Both
    bounds are env-tunable so tests can shrink them.
    The phase sub-budget (upload_window) caps each
    attempt's bound at the phase remainder, and the
    phase budget is consulted between attempts beside
    the file's: one attempt's bound (300 s) is half the
    file budget, so two full bounds would otherwise burn
    before the file budget's own check could fire — the
    ~620 s convicted face."""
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
            # bound, instead of each burning its full bound.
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
            pr = colab("exec", "-s", session, "--timeout", "120", "-f", str(probe), timeout=attempt_timeout)
        except subprocess.TimeoutExpired:
            stall_error = f"upload verify timed out for {dest_name}"
            stall_detail = f"{dest_name}: verify probe timed out"
            continue
        try:
            landed = json_object_from_output(pr.stdout)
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
    inside the file's wall budget, the budget consulted
    between attempts and never before the first (a
    single attempt always runs), and each attempt's
    subprocess bound capped at the budget's remainder
    (upload_window's upload_attempt_timeout_s, the
    transfer's _attempt_timeout form). A timeout or a
    nonzero return counts as a failed attempt, as in
    the transfer. The attempt and backoff bounds are
    env-tunable on the probe's precedent; their
    defaults are the transfer's own terms
    (PART_ATTEMPTS 3, PART_BACKOFF_S 5). Returns
    (error, detail): on exhaustion, the last attempt's
    error in its standing form and its journal detail;
    on a budget refusal, the named channel stall
    (phase: upload); (None, "") when an attempt lands.
    Journals nothing — the caller records the outcome
    once."""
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

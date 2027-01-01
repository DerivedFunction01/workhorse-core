#!/usr/bin/env python3
"""The launch upload window's stall policy: one wall
budget per file, and the session-level stall gate.
The window's failure shape (measured): the
session's exec channel stalls in episodes — the CLI
"""

import os
import sys
import time

from .foundation import transfer
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
# The per-file wall budget's default: a healthy file
# crosses in well under a minute even with slow execs
# (the payload call is 3–8 s; the verify probe is one
UPLOAD_BUDGET_S = 600


def upload_budget_s() -> float:
    return float(env.get("VENUE_RUN_UPLOAD_BUDGET_S", str(UPLOAD_BUDGET_S)))


# The verify probe's phase sub-budget, inside the file's
# wall budget: a healthy probe is one exec of seconds
# (plus the far-side hash of a sub-50 MB file), so 120 s
PROBE_PHASE_BUDGET_S = 120


def probe_phase_budget_s() -> float:
    return float(env.get("VENUE_RUN_PROBE_BUDGET_S", str(PROBE_PHASE_BUDGET_S)))


def upload_attempt_timeout_s(window_elapsed_s: float, base_timeout_s: float) -> float:
    """One byte-upload attempt's subprocess bound: the
    size-scaled base timeout capped at the file budget's
    remainder, floored at 1 s — probe_attempt_timeout_s's
    """
    remaining = upload_budget_s() - window_elapsed_s
    return max(1.0, min(float(base_timeout_s), remaining))


# One probe attempt's share of the phase budget, the
# run-dir attempt budget's sibling: the phase prices
# several attempts against channel weather, so no
# single attempt may hold the whole phase.
PROBE_ATTEMPT_BUDGET_S = 40


def probe_attempt_budget_s() -> float:
    return float(env.get(
        "VENUE_RUN_PROBE_ATTEMPT_BUDGET_S", str(PROBE_ATTEMPT_BUDGET_S)))


def probe_attempt_timeout_s(phase_elapsed_s: float, base_timeout_s: float) -> float:
    """One probe attempt's subprocess bound: the base
    probe timeout capped at the per-attempt budget and
    at the phase budget's remainder, floored at 1 s.
    A single attempt always runs — the
    """
    remaining = probe_phase_budget_s() - phase_elapsed_s
    return max(1.0, min(float(base_timeout_s), probe_attempt_budget_s(), remaining))


# The run-dir create's phase wall budget: a healthy
# create is one exec of seconds, so 120 s prices generous
# channel weather for the whole phase — every attempt,
RUN_DIR_PHASE_BUDGET_S = 120


def run_dir_phase_budget_s() -> float:
    return float(env.get("VENUE_RUN_DIR_BUDGET_S", str(RUN_DIR_PHASE_BUDGET_S)))


# One run-dir attempt's share of the phase budget: the
# phase prices several attempts against channel weather,
# so no single attempt may hold the whole phase - a hung
# exec dies at this bound and the loop retries or verifies
# inside the remainder.
RUN_DIR_ATTEMPT_BUDGET_S = 40


def run_dir_attempt_budget_s() -> float:
    return float(env.get(
        "VENUE_RUN_DIR_ATTEMPT_BUDGET_S", str(RUN_DIR_ATTEMPT_BUDGET_S)))


def run_dir_attempt_timeout_s(phase_elapsed_s: float, base_timeout_s: float) -> float:
    """One run-dir attempt's subprocess bound: the base
    bound capped at the per-attempt budget and at the
    run-dir phase budget's remainder, floored at 1 s —
    probe_attempt_timeout_s's rule priced
    """
    remaining = run_dir_phase_budget_s() - phase_elapsed_s
    return max(1.0, min(float(base_timeout_s), run_dir_attempt_budget_s(), remaining))


def channel_stall_error(dest_name: str, phase: str, elapsed_s: float, budget_s: float) -> str:
    """The named channel-stall error: the file, the phase
    it died in, and the wall it burned against its budget
    — the one string every stall refusal in the window
    """
    return (f"channel stall: upload of {dest_name} exceeded its {budget_s:.0f}s wall budget "
            f"after {elapsed_s:.0f}s (phase: {phase}) — the session's exec channel is "
            f"stalling; the launch failed fast instead of stacking retries")


def degraded_gate(session: str, dest_name: str) -> "str | None":
    """The session-level stall gate: consult the
    launch-health journal's degradation signal for this
    session before an upload stacks retries against it.
    """
    detail_fn = getattr(transfer, "_session_stall_detail", None)
    if detail_fn is None:
        return None
    try:
        detail = detail_fn(session)
    except Exception:  # noqa: BLE001 — an unreadable journal is no signal
        return None
    if not detail.get("degraded"):
        return None
    wait = float(env.get("VENUE_RUN_DEGRADED_WAIT_S", "30"))
    if wait > 0:
        time.sleep(wait)
    try:
        detail = detail_fn(session)
    except Exception:  # noqa: BLE001 — an unreadable journal is no signal
        return None
    fails = int(detail.get("fails_since_ok") or 0)
    cluster = int(env.get(
        "VENUE_RUN_HEALTH_FAILURE_CLUSTER",
        str(getattr(transfer, "HEALTH_FAILURE_CLUSTER", 2))))
    if fails >= cluster:
        return (f"channel stall: session {session} reads degraded in the launch-health journal "
                f"({fails} consecutive launch failures, no success since) — refusing to stack "
                f"upload retries for {dest_name} against a stalling channel")
    return None

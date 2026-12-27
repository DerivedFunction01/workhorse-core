#!/usr/bin/env python3
"""The launch upload window's stall policy: one wall
budget per file, and the session-level stall gate.

The window's failure shape (measured): the
session's exec channel stalls in episodes — the CLI
transport's ~10 s internal read timeout fires under
proxy load while the session is healthy (launch.py's
VENUE DEFECT 2 note) — and per-call retry disciplines
multiplied each stall into hours of silent burn inside
one window whose record showed nothing. The cure's two
halves live here so every upload the window drives
(launch.upload_one, launch.upload_seed_files) consults
the same policy:

- a WALL BUDGET per file (upload_budget_s): the retry
  loops consult it between attempts and fail fast on
  exhaustion with the named channel-stall error — the
  per-call subprocess bounds stay as single-call
  backstops, never as a budget multiplied by attempts.
- a PHASE SUB-BUDGET for the verify probe
  (probe_phase_budget_s): the file budget alone cannot
  bind a probe loop whose single attempt bound is half
  the budget — the between-attempts check fires only
  after two full attempt bounds have burned (~620 s
  against a 600 s budget, the convicted face). The
  probe phase therefore carries its own smaller budget:
  each attempt's bound is capped at the phase remainder
  and the phase budget is consulted between attempts,
  so a stall the first probe round-trip shows is named
  at the phase budget, not at two attempt bounds.
- a PHASE WALL BUDGET for the run-dir create
  (run_dir_phase_budget_s): the create leg multiplied a
  dead channel by its full 300 s attempt bound three
  times — 930 s of silent burn a fire — because nothing
  consulted a wall between its attempts, the item-9
  defect standing in the one launch leg the probe cure
  did not reach. The create phase carries the probe's
  discipline: the budget consulted between attempts (and
  before the leg's verify-before-retry read-back), each
  attempt's bound capped at the budget's remainder.
- a BYTE-UPLOAD attempt discipline (launch.upload_one's
  plain path): the byte upload itself rides the chunked
  transfer's attempt form — bounded attempts with linear
  backoff inside the file budget, each attempt's bound
  capped at the budget's remainder
  (upload_attempt_timeout_s), the budget consulted
  between attempts — instead of the one-shot call whose
  single transient timeout killed the whole launch and
  whose re-fire replayed every leg. The same path opens
  with a probe-before-upload skip: the verify probe
  reads the slot first, and a slot already holding the
  expected size and SHA-256 skips the byte upload
  entirely — a re-entered window's verified legs are
  not moved again. A pre-probe that reads a stalling
  channel fails the file on the probe's own stall
  faces rather than stacking the upload on it; a
  pre-probe mismatch is information (the slot holds
  other bytes), and the upload proceeds under the
  post-upload verify exactly as before.
- a SESSION GATE (degraded_gate): before a window
  stacks retries against a session, it reads the
  launch-health journal's degradation signal
  (transfer._session_stall_detail, the transfer layer's
  mirror of the lease health rule) — a session whose
  failures are clustering refuses fast with the same
  named error instead of each launch discovering the
  episode independently at an hour per attempt.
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
# bounded exec), so 600 s prices ten healthy files'
# worth of channel weather for one file before the
# window calls it a stall. Env-tunable like the probe's
# bounds (VENUE_RUN_PROBE_TIMEOUT_S precedent) so tests
# can shrink it to watch the budget bind.
UPLOAD_BUDGET_S = 600


def upload_budget_s() -> float:
    return float(env.get("VENUE_RUN_UPLOAD_BUDGET_S", str(UPLOAD_BUDGET_S)))


# The verify probe's phase sub-budget, inside the file's
# wall budget: a healthy probe is one exec of seconds
# (plus the far-side hash of a sub-50 MB file), so 120 s
# prices generous channel weather for the whole phase —
# every attempt and backoff together — while a stalling
# channel confesses at 120 s instead of at two 300 s
# attempt bounds (~620 s, the convicted face). Env-tunable
# on the same precedent as the file budget.
PROBE_PHASE_BUDGET_S = 120


def probe_phase_budget_s() -> float:
    return float(env.get("VENUE_RUN_PROBE_BUDGET_S", str(PROBE_PHASE_BUDGET_S)))


def upload_attempt_timeout_s(window_elapsed_s: float, base_timeout_s: float) -> float:
    """One byte-upload attempt's subprocess bound: the
    size-scaled base timeout capped at the file budget's
    remainder, floored at 1 s — probe_attempt_timeout_s's
    rule priced on the file budget itself (the transfer's
    _attempt_timeout form: an attempt that cannot finish
    inside the budget is a stall by the caller's own
    pricing). A single attempt always runs — the budget
    refuses retries, never attempts — but no attempt
    carries a bound that lets the file outlive its wall
    budget by a whole attempt."""
    remaining = upload_budget_s() - window_elapsed_s
    return max(1.0, min(float(base_timeout_s), remaining))


def probe_attempt_timeout_s(phase_elapsed_s: float, base_timeout_s: float) -> float:
    """One probe attempt's subprocess bound: the base
    probe timeout capped at the phase budget's remainder,
    floored at 1 s. A single attempt always runs — the
    budget refuses retries, never attempts (the chunked
    transfer's standing rule) — but no attempt carries a
    bound that lets the phase outlive its sub-budget by
    a whole attempt."""
    remaining = probe_phase_budget_s() - phase_elapsed_s
    return max(1.0, min(float(base_timeout_s), remaining))


# The run-dir create's phase wall budget: a healthy
# create is one exec of seconds, so 120 s prices generous
# channel weather for the whole phase — every attempt,
# backoff, and read-back together — while a stalling
# channel confesses at 120 s instead of at three 300 s
# attempt bounds (930 s, the convicted face). Env-tunable
# on the same precedent as the probe's budget.
RUN_DIR_PHASE_BUDGET_S = 120


def run_dir_phase_budget_s() -> float:
    return float(env.get("VENUE_RUN_DIR_BUDGET_S", str(RUN_DIR_PHASE_BUDGET_S)))


def run_dir_attempt_timeout_s(phase_elapsed_s: float, base_timeout_s: float) -> float:
    """One run-dir attempt's subprocess bound: the base
    bound capped at the run-dir phase budget's remainder,
    floored at 1 s — probe_attempt_timeout_s's rule priced
    on the create phase's budget. A single attempt always
    runs; no attempt carries a bound that lets the phase
    outlive its budget by a whole attempt."""
    remaining = run_dir_phase_budget_s() - phase_elapsed_s
    return max(1.0, min(float(base_timeout_s), remaining))


def channel_stall_error(dest_name: str, phase: str, elapsed_s: float, budget_s: float) -> str:
    """The named channel-stall error: the file, the phase
    it died in, and the wall it burned against its budget
    — the one string every stall refusal in the window
    returns, so a record's error names the stall class
    wherever in the window it fired."""
    return (f"channel stall: upload of {dest_name} exceeded its {budget_s:.0f}s wall budget "
            f"after {elapsed_s:.0f}s (phase: {phase}) — the session's exec channel is "
            f"stalling; the launch failed fast instead of stacking retries")


def degraded_gate(session: str, dest_name: str) -> "str | None":
    """The session-level stall gate: consult the
    launch-health journal's degradation signal for this
    session before an upload stacks retries against it.

    Not degraded → None (the common path: one journal
    read). Degraded → wait briefly (VENUE_RUN_DEGRADED_
    WAIT_S, default 30 s: a co-tenant's success may clear
    the episode) and read the signal again; a failure
    CLUSTER still standing (HEALTH_FAILURE_CLUSTER or
    more failures since the last success) refuses with
    the named channel-stall error, while a lone recent
    failure — the signal's weaker leg — proceeds after
    the wait: one transient failure must not refuse the
    next launch outright. A refusal journals nothing:
    the journal is channel evidence from real funnel
    calls, and a refusal that journaled a failure would
    keep its own cluster alive. A transfer seam without
    the detail read (a stub foundation) or an unreadable
    journal reads as no signal — the gate never invents
    one."""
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
    cluster = int(getattr(transfer, "HEALTH_FAILURE_CLUSTER", 2))
    if fails >= cluster:
        return (f"channel stall: session {session} reads degraded in the launch-health journal "
                f"({fails} consecutive launch failures, no success since) — refusing to stack "
                f"upload retries for {dest_name} against a stalling channel")
    return None

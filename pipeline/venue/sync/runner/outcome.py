"""Launch-outcome classification: one pure verdict over a
terminal run record's own evidence, homed in a leaf module
so every record writer classes through the one home.
The measurement that prices this (wall-clock plan, step 1):
"""

import json

TERMINAL_STATES = ("complete", "failed", "orphaned")

# Stage needles, by class, in the mapping's check order.
# Each needle is a text the record writers actually stamp
# (the launch front end, the launch window, the finalize,
_MANIFEST_NEEDLES = (
    "manifest upload missing locally",  # a declared upload absent on disk
    "requires the lease path",  # an invocation form the runner refuses
)
_TRANSPORT_NEEDLES = (
    "branch transport:",  # the branch pin / drive refusals
    "bundle seed:",  # the bundle transport's build, upload, verify
    "manifest transport",  # the transport declaration's own defects
    "venue unreachable",  # the local transport never answered
    "venue warmup",  # the local transport was still coming up
)
_RAN_RED_NEEDLES = (
    "job payload exited",  # finalize: the payload's non-zero code
    "job exited before completing",  # the launched process died early
    "payload exited 0 but collected none",  # it ran; collection is the red
    "confirmed absent after",  # the session died under a launched run
)
_LAUNCH_NEEDLES = (
    "runner script upload:",
    "manifest upload failed:",
    "script upload failed:",
    "venue mkdir failed:",
    "launch failed:",
    "launch never landed",
    "no job footprint",
    "launch exec",
)


def _has_launch_evidence(rec: dict) -> bool:
    return bool(rec.get("launch_at") or rec.get("launch_confirmed_at"))


def _is_lease_refusal(error: str) -> bool:
    """The lease stage's refusal, as dispatch stamps it: the
    acquire verdict dumped as JSON (budget refusals ride
    this shape — {"action": "refused-budget", ...})."""
    if not error.startswith("{"):
        return False
    try:
        verdict = json.loads(error)
    except ValueError:
        return False
    return isinstance(verdict, dict) and "action" in verdict


def classify_outcome(rec: dict) -> "str | None":
    """The record's outcome class, or None when the record
    is not terminal. Pure: a function of the record's own
    state, exit code, error text, and launch stamps only."""
    state = rec.get("state")
    if state not in TERMINAL_STATES:
        return None
    if state == "complete":
        return "ran-green"
    if state == "orphaned":
        return "launch" if _has_launch_evidence(rec) else "dispatch-blocked"
    # state == "failed"
    exit_code = rec.get("exit_code")
    if isinstance(exit_code, int) and exit_code != 0:
        return "ran-red"
    error = str(rec.get("error") or "")
    if "daemon" in error:
        return "dispatch-blocked"
    if any(needle in error for needle in _MANIFEST_NEEDLES):
        return "manifest"
    if any(needle in error for needle in _TRANSPORT_NEEDLES):
        return "transport"
    if any(needle in error for needle in _RAN_RED_NEEDLES):
        return "ran-red"
    if (
        any(needle in error for needle in _LAUNCH_NEEDLES)
        or (error.startswith("upload ") and " failed:" in error)
        or _is_lease_refusal(error)
    ):
        return "launch"
    if rec.get("launch_lost"):
        return "launch"
    if _has_launch_evidence(rec):
        return "ran-red"
    return "launch"

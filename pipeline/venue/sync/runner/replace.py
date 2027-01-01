#!/usr/bin/env python3
"""Re-placement of a run whose recorded session binding is
proven gone (VENUE DEFECT 2, leg a).
A resume derives its pin from the run record — the recorded
lineage is the run's binding. When the bound session was
"""

from datetime import datetime, timezone

from .foundation import REPO, now


def record_pin(rec) -> "str | None":
    """The pin a resume (or any later verb re-entering the
    launch path) derives from the run record when the caller
    names none: the session the launch actually bound —
    """
    if not rec:
        return None
    return rec.get("launch_session") or rec.get("session_pin") or rec.get("session")


def _absence_proven(pin: str) -> tuple[bool, str]:
    """(proven, evidence) for a bound name, in the lease
    core's absence forms. colab / lease bind at call time:
    the unit tests' stub foundations carry a limited surface
    """
    from .foundation import colab, lease

    resolved = lease.resolve_session_record(REPO, pin)
    if resolved is None:
        return True, "no lease record for the named session or its lineage"
    target = resolved["session"]
    if lease.session_state(colab, target) != "absent":
        return False, ""
    since = lease.foundation.absent_since(REPO, target)
    if since is not None and (datetime.now(timezone.utc) - since).total_seconds() >= lease.foundation.absent_confirm_s():
        return True, f"session {target} read absent with the absence first stamped at {since.isoformat()}, past the {lease.foundation.absent_confirm_s()}s confirmation window"
    return False, ""


def _retry_unpinned(rec, shape_id, caller, pin_session, min_window_s, evidence):
    """Journal the binding's replacement on the run record
    and retry once as a plain unpinned acquire at the shape:
    the pool's own sort and bind-probe discipline decides
    """
    from .foundation import colab, lease

    rec["binding_replaced"] = {"from": pin_session, "to": None, "evidence": evidence, "at": now()}
    retry = lease.acquire(colab, REPO, shape_id, via="runner", caller=caller, prefer_session=None, min_window_s=min_window_s, bind_idle=True)
    if retry.get("record"):
        rec["binding_replaced"]["to"] = retry["record"]["session"]
        rec["session_pin"] = retry["record"]["session"]
    return retry


def acquire_session(rec, shape_id, caller, pin_session, min_window_s, resume):
    """The launch path's acquire, with re-placement of a
    record-bound pin whose session is proven absent, and
    failover at the creation seam for a pin whose death is
    """
    from .foundation import colab, lease

    got = lease.acquire(colab, REPO, shape_id, via="runner", caller=caller, prefer_session=pin_session, min_window_s=min_window_s, bind_idle=not resume)
    if rec is None or not pin_session:
        return got
    if got["action"] == "pin-unavailable" and resume:
        if pin_session not in (rec.get("session_pin"), rec.get("session"), rec.get("launch_session")):
            # The pin is this invocation's instruction, not
            # the record's binding — its refusal is the
            # caller's to act on, never silently re-placed.
            return got
        proven, evidence = _absence_proven(pin_session)
        if not proven:
            return got
        return _retry_unpinned(rec, shape_id, caller, pin_session, min_window_s, evidence)
    if got["action"] == "caller-start-refused":
        # The creation seam: the pinned target died inside
        # the lease loop and was cleared there, so the call
        # fell through to creation and the gate refused the
        proven, evidence = _absence_proven(pin_session)
        if not proven:
            return got
        return _retry_unpinned(rec, shape_id, caller, pin_session, min_window_s, evidence)
    return got

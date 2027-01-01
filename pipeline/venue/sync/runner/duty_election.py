"""Fleet-singleton duty election: which node holds the
fleet-wide duties (the Colab rotation, reaping, actuation)
is computed, never judged at the time. Candidates stand in
the config's priority order; a candidate is eligible while
its own heartbeat - stamped by its daemon every cycle and
mirrored with its liveness face - is fresh. The holder is
the first eligible candidate; with none eligible the duty
falls to the VM, the arbiter that owns the records the
duties act on, so the duty has a holder in every fleet
combination. Exactly-once is by construction: the election
is a pure function of the mirrored heartbeats, every
reader computes the same holder, and the duties themselves
arbitrate on the records they advance.
"""

from datetime import datetime, timezone

HEARTBEAT_FRESH_S = 300
VM_HOLDER = "vm"


def _age_s(now: datetime, stamp) -> float | None:
    if not isinstance(stamp, str):
        return None
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return (now - at).total_seconds()


def elect(candidates, heartbeats: dict, now: datetime,
          fresh_s: int = HEARTBEAT_FRESH_S, stop: str | None = None) -> dict:
    """The duty holder for this moment: the first candidate
    in priority order whose heartbeat age is within the
    freshness bound, else the VM. The per-candidate ages
    ride the result, so a reader sees the whole board.
    Under a standing lease stop the duty never sits on a
    node: the VM holds it, and its mint sites are gated
    by the same stop - a stop binds every minter, and it
    survives any node's death because it is read from the
    record, not carried by a node."""
    ages = {}
    holder = VM_HOLDER
    for name in candidates:
        age = _age_s(now, (heartbeats or {}).get(name))
        ages[name] = age
        if stop is None and holder == VM_HOLDER and age is not None and age <= fresh_s:
            holder = name
    return {"holder": holder, "ages_s": ages, "fresh_s": fresh_s, "stop": stop}

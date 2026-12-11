"""The send record's read form (spec §1.12).

Attention fold A2 retired the dispatch lifecycle: no
consumer claims a send, no ack records a delivery, and
nothing mints a send any more — the store carries no
sends, and the historical ledger is archived. What
remains is the read form over a send record — its
dispatch state and the view the digest's sends section
serves — for the records history still names.
"""

from __future__ import annotations

from datetime import datetime

LABELS = {
    "undispatched": "Undispatched",
    "claimed": "Claimed",
    "delivered": "Delivered",
    "not_dispatchable": "Not dispatchable",
}


def _blank() -> dict:
    return {
        "consumer": None,
        "claimed_at": None,
        "claim_expires_at": None,
        "delivered_at": None,
        "delivery_ref": None,
        "attempts": 0,
        "bridge_request_id": None,
        "envelope_id": None,
        "suppressed_at": None,
        "suppressed_reason": None,
    }


def state_of(send: dict, now: datetime | None = None) -> str:
    """The send's current dispatch state, with expiry
    applied at read time rather than by a sweeper."""
    if send.get("mode") == "shadow" or send.get("outcome") == "shadow":
        return "not_dispatchable"
    dispatch = send.get("dispatch") or {}
    if dispatch.get("delivered_at") is not None:
        return "delivered"
    if dispatch.get("suppressed_at") is not None:
        return "not_dispatchable"
    expires = dispatch.get("claim_expires_at")
    if dispatch.get("claimed_at") is not None and (
        now is None or expires is None or expires > now
    ):
        return "claimed"
    return "undispatched"


def view(send: dict, now: datetime | None = None) -> dict:
    """The dispatch object the send view serves."""
    dispatch = {**_blank(), **(send.get("dispatch") or {})}
    state = state_of(send, now)
    return {
        "state": state,
        "state_label": LABELS[state],
        "consumer": dispatch["consumer"],
        "claimed_at": dispatch["claimed_at"],
        "claim_expires_at": dispatch["claim_expires_at"],
        "delivered_at": dispatch["delivered_at"],
        "delivery_ref": dispatch["delivery_ref"],
        "attempts": dispatch["attempts"],
        "bridge_request_id": dispatch["bridge_request_id"],
        "envelope_id": dispatch["envelope_id"],
        "suppressed_at": dispatch["suppressed_at"],
        "suppressed_reason": dispatch["suppressed_reason"],
    }

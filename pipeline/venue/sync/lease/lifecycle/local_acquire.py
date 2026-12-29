"""Local lease acquisition: register (or adopt) a lease on
one local target, with unpinned failover across the fleet.

Split from local_venue along the acquisition seam;
local_venue re-exports acquire_local. The transport and
identity probes stay in local_venue and are reached lazily
at call time, so neither module's import order carries
the other."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..core import callers, catalog, foundation, records
from . import local_identity
from .local_targets import (
    VENUE,
    default_session,
    local_targets,
    resolve_target,
    venue_target,
)


def _local_venue():
    """The sibling local_venue module (its transport and
    identity probes), imported at call time."""
    from . import local_venue

    return local_venue


def _acquire_on_target(repo: Path, shape: dict, shape_id: str, target_id: str | None, target: dict | None, caller: str | None, hours: float | None, now: datetime) -> dict:
    """Adopt the standing registration on one target's
    session, or register a fresh lease there. An adoption
    is verified against its target's transport first and
    refused (refused-transport) when the transport does
    not answer."""
    session = (target or {}).get("session") or shape.get("session") or default_session(repo)
    existing = records.load_record(repo, session)
    if existing and (existing.get("venue") or foundation.VENUE) == VENUE:
        try:
            if foundation.parse_dt(existing["deadline"]) > now:
                # The bind-probe analog (census 5.3): an
                # adoption is verified against its target's
                # transport before it is taken — the local
                # channel's liveness proof is
                # ensure_transport, and an adoption over a
                # transport that does not answer is refused
                # with the failure named, never taken blind.
                # No target resolves → nothing to verify
                # against: the venue registers unverified
                # (this module's standing rule), and the
                # adoption proceeds as it always has.
                adopt_target = target
                if isinstance(existing.get("target"), str) and existing["target"]:
                    adopt_target = venue_target(repo, existing["target"]) or target
                if adopt_target is not None and not _local_venue().ensure_transport_adopt(adopt_target):
                    return {"action": "refused-transport",
                            "reason": f"adopting the standing registration for {session!r}: its target's transport does not answer (ensure_transport failed) — the adoption is refused, not taken blind"}
                # The identity check (census 5.7): the
                # adopted record's baseline is re-read
                # against its target over the transport just
                # verified; a baseline birth or a confirmed
                # replacement re-stamps the record (a
                # replacement also stamps identity_drift),
                # an unchanged or unreadable reading leaves
                # it exactly as it stands.
                identity_verdict = "unreadable"
                if adopt_target is not None:
                    current = _local_venue().probe_identity(repo, adopt_target, now_dt=now)
                    identity_verdict = local_identity.check(existing, current, foundation.stamp(now))
                    if identity_verdict in ("baselined", "replaced"):
                        records.save_record(repo, existing)
                callers.append_caller_claim(repo, session, caller, "adopt")
                return {"action": "adopted", "record": existing, "identity": identity_verdict}
        except (KeyError, ValueError):
            pass
    cfg = foundation.load_config(repo)
    window = float(hours) if hours is not None else float(cfg.get("max_hours", 8))
    rec = {
        "session": session,
        "venue": VENUE,
        **({"target": target_id} if target_id else {}),
        "shape": shape_id,
        "shape_spec": {"gpu": None, "tpu": None, "high_mem": False},
        "rate_cu_per_hour": None,
        "caller": caller,
        "account": "primary",
        "acquired_at": now.isoformat(),
        "deadline": (now + timedelta(hours=window)).isoformat(),
        "last_used_at": now.isoformat(),
        "jobs": [],
    }
    # The identity capture (census 5.7): the target's boot
    # identity baselines into the record at its first
    # acquire (local_identity.capture); an unreadable probe
    # stamps nothing and the next acquire retries. With no
    # target there is nothing to read — the venue registers
    # unverified, this module's standing rule.
    identity_verdict = "unreadable"
    if target is not None:
        current = _local_venue().probe_identity(repo, target, now_dt=now)
        identity_verdict = local_identity.capture(rec, current, foundation.stamp(now))
    records.save_record(repo, rec)
    callers.append_caller_claim(repo, session, caller, "acquire")
    return {"action": "created", "record": rec, "identity": identity_verdict}


def _failover_attempt(repo: Path, shape: dict, shape_id: str, cand_id: str, cand: dict, caller: str | None, hours: float | None, now: datetime) -> dict | None:
    """One failover candidate: adopt its standing
    registration under the same transport verification, or
    — with no live registration standing — register there
    only over a transport that answers. None when the
    candidate does not validate; a refused-transport dict
    when its standing adoption was refused (the caller
    moves on either way)."""
    session = (cand or {}).get("session") or shape.get("session") or default_session(repo)
    existing = records.load_record(repo, session)
    live = False
    if existing and (existing.get("venue") or foundation.VENUE) == VENUE:
        try:
            live = foundation.parse_dt(existing["deadline"]) > now
        except (KeyError, ValueError):
            live = False
    if live:
        return _acquire_on_target(repo, shape, shape_id, cand_id, cand, caller, hours, now)
    if not _local_venue().ensure_transport_adopt(cand):
        return None
    return _acquire_on_target(repo, shape, shape_id, cand_id, cand, caller, hours, now)


def acquire_local(repo: Path, shape_id: str, caller: str | None = None, hours: float | None = None, now_dt: datetime | None = None, target_id: str | None = None, pin_binding: bool = False) -> dict:
    """Register (or adopt) a lease on the local venue for one
    caller and shape. Mirrors the home acquire's result shape:
    {"action": "created"|"adopted", "record"} on success, a
    refusal dict otherwise.

    A target pin (target_id — the dispatch's --target) is a
    preference, not a lock: an unknown pin refuses
    pin-unavailable here, as at the dispatch's own pre-birth
    check, never silently substituted; a known pin whose
    target refuses on transport fails over exactly as an
    unpinned acquire does, the result carrying the pin's
    face (pin_outcome). Only a binding pin holds.

    An acquire whose bound target's standing registration
    is refused on transport fails over in the same call:
    the remaining configured targets are priced in config
    order and the first that validates — its standing
    registration adopts, or it registers over an answering
    transport — takes the lease. The refusal stands only
    when no configured target validates.

    Both outcomes journal the caller's claim
    (core.callers.append_caller_claim, the Colab
    journal's own line: seam "acquire" on a registration,
    "adopt" on an adoption), so a local acquire leaves the
    same attribution evidence a Colab one does (census
    5.9).

    Both outcomes also carry the target's identity verdict
    (census 5.7, local_identity): a registration captures
    the baseline into the record, an adoption re-checks it
    — the result's "identity" key is identity.py's
    vocabulary ("captured" on a registration; "baselined" /
    "ok" / "replaced" / "unknown" / "unreadable" on an
    adoption)."""
    try:
        shapes = catalog.catalog_shapes(repo, venue=VENUE)
    except ValueError:
        return {"action": "refused-venue", "reason": f"venue {VENUE!r} serves no catalog"}
    shape = shapes.get(shape_id)
    if shape is None:
        return {"action": "refused-shape", "reason": f"shape {shape_id!r} is not in the {VENUE} catalog"}
    pinned = target_id is not None
    if pinned:
        target = local_targets(repo).get(target_id)
        if target is None:
            return {"action": "pin-unavailable", "session": target_id,
                    "reason": f"pin-unavailable: target {target_id!r} names no local target (config/lease.json venue_targets.local)"}
    else:
        target_id, target = resolve_target(repo, shape)
        if target_id is None and len(local_targets(repo)) > 1:
            # Several machines are configured and this shape binds
            # none of them: registering it would guess a machine.
            return {"action": "refused-target", "reason": f"shape {shape_id!r} binds no local target"}
    now = now_dt or datetime.now(timezone.utc)
    first = _acquire_on_target(repo, shape, shape_id, target_id, target, caller, hours, now)
    if first["action"] != "refused-transport" or (pinned and pin_binding):
        if pinned and first["action"] == "refused-transport":
            first["pin_outcome"] = {"target": target_id, "outcome": "refused-transport", "binding": True}
        return first
    for cand_id, cand in local_targets(repo).items():
        if cand_id == target_id:
            continue
        out = _failover_attempt(repo, shape, shape_id, cand_id, cand, caller, hours, now)
        if out is not None and out["action"] != "refused-transport":
            if pinned:
                out["pin_outcome"] = {"target": target_id, "outcome": "refused-transport",
                                      "failed_over_to": cand_id}
            return out
    if pinned:
        first["pin_outcome"] = {"target": target_id, "outcome": "refused-transport",
                                "failed_over_to": None}
    return first

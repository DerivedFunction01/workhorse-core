#!/usr/bin/env python3
"""The placement face: the route-check verdict stamped on
the run record at birth, and the refused fire's store.
Placement validation (routecheck) prices a named target
at dispatch and, before this leaf, only the refusal half
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from . import routecheck
from .foundation import RUNS, now, staged_write

REFUSALS_DIRNAME = "refusals"

UNNAMED_EVIDENCE = (
    "no placement leg ran: an unnamed placement is the "
    "machinery's own dispatch-time choice, under the "
    "standing governance routecheck's doctrine names"
)


def _pin_expiry_epoch(pin):
    """A pin's expiry as an epoch: a number stands as an
    epoch, a string parses as ISO; anything else is None
    (the pin carries no usable expiry)."""
    exp = pin.get("expires_at")
    if isinstance(exp, (int, float)):
        return float(exp)
    if isinstance(exp, str):
        try:
            when = datetime.fromisoformat(exp.replace("Z", "+00:00"))
        except ValueError:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when.timestamp()
    return None


def choose_face(*, var_dir, runs_dir, now_epoch=None, tree=None,
                spread_cap=routecheck.SPREAD_CAP_DEFAULT, counts=None, rng=None,
                listing=None, require_shape=None):
    """The placement block for a machinery-chosen fire:
    power-of-two-choices over the sampler's load face
    (routecheck.choose_session). The block's form is
    """
    now = time.time() if now_epoch is None else now_epoch
    choice = routecheck.choose_session(
        var_dir=str(var_dir), runs_dir=str(runs_dir), now=now, tree=tree,
        spread_cap=spread_cap, counts=counts, rng=rng, listing=listing,
        require_shape=require_shape)
    if choice is None:
        return {"form": "p2c", "target": None, "verdict": None,
                "evidence": "no eligible session on the load face: "
                            "every candidate verdicts STALE or UNKNOWN",
                "resolved": None, "session": None, "choice": None}
    evidence = (f"{choice['basis']}: sampled "
                f"{', '.join(choice['sampled'])} with loads "
                f"{choice['loads']}; chose {choice['session']}")
    return {"form": "p2c", "target": None, "verdict": None,
            "evidence": evidence, "resolved": choice["session"],
            "session": None, "choice": choice}


def fire_face(pin_session, *, var_dir, runs_dir, now_epoch=None, pin=None,
              tree=None, spread_cap=routecheck.SPREAD_CAP_DEFAULT,
              counts=None, rng=None, listing=None):
    """The placement face of one fresh fire: (block, refusal).
    A pinned fire's block carries the verdict face entire
    (routecheck.verdict_face, over the fleet's ground
    """
    if pin is not None:
        now = time.time() if now_epoch is None else now_epoch
        target = pin.get("target") or pin_session
        expiry = _pin_expiry_epoch(pin)
        pin_face = {"target": target, "reason": pin.get("reason"),
                    "expires_at": pin.get("expires_at")}
        missing = [k for k in ("reason", "expires_at")
                   if not pin.get(k)] + ([] if expiry is not None else ["expires_at"])
        if missing:
            pin_face["status"] = "invalid-ignored"
            block = choose_face(var_dir=var_dir, runs_dir=runs_dir,
                                now_epoch=now, tree=tree, spread_cap=spread_cap,
                                counts=counts, rng=rng, listing=listing)
            block["pin"] = pin_face
            block["evidence"] += (f"; pin on {target} ignored: "
                                  f"missing {', '.join(sorted(set(missing)))}")
            return (block, None)
        if expiry <= now:
            pin_face["status"] = "expired-ignored"
            block = choose_face(var_dir=var_dir, runs_dir=runs_dir,
                                now_epoch=now, tree=tree, spread_cap=spread_cap,
                                counts=counts, rng=rng, listing=listing)
            block["pin"] = pin_face
            block["evidence"] += (f"; pin on {target} expired at "
                                  f"{pin.get('expires_at')} and was ignored")
            return (block, None)
        pin_face["status"] = "honored"
        block, refusal = fire_face(target, var_dir=var_dir, runs_dir=runs_dir,
                                   now_epoch=now_epoch, listing=listing)
        block["pin"] = pin_face
        return (block, refusal)
    if not pin_session:
        block = {"form": "unnamed", "target": None, "verdict": None,
                 "evidence": UNNAMED_EVIDENCE, "resolved": None, "session": None}
        return (block, None)
    face = routecheck.verdict_face(
        pin_session, var_dir=str(var_dir), runs_dir=str(runs_dir), now=now_epoch,
        listing=listing)
    block = {"form": "pinned", "target": face["target"], "verdict": face["verdict"],
             "evidence": face["evidence"], "resolved": face["resolved"], "session": None}
    return (block, face["refusal"])


def failover_face(block, *, var_dir, runs_dir, now_epoch=None, required_shape=None,
                  shapes=None, listing=None, rng=None):
    """The placement block after a pinned fire's one
    failover (routecheck.failover_for, consolidation C6):
    (block, refusal). When the pinned target refuses and
    """
    target = block.get("target")
    if not target:
        return (block, None)
    fo = routecheck.failover_for(
        target, var_dir=str(var_dir), runs_dir=str(runs_dir), now=now_epoch,
        required_shape=required_shape, shapes=shapes, listing=listing, rng=rng)
    if fo is None:
        return (block, None)
    if fo["to"] is None:
        return (block, fo["refusal"])
    new_block, refusal = fire_face(
        fo["to"], var_dir=var_dir, runs_dir=runs_dir, now_epoch=now_epoch,
        listing=listing)
    if refusal is not None:
        return (block, refusal)
    new_block["failover"] = {"from": fo["from"], "verdict": fo["verdict"],
                             "evidence": fo["evidence"]}
    return (new_block, None)


def pinned_dispatch_face(pin_session, *, var_dir, runs_dir, now_epoch=None,
                         required_shape=None, shapes=None, listing=None):
    """The pinned fire's whole dispatch placement read, in
    one composition (consolidation C6 + C7): (block,
    refusal, pin). The pin's verdict face is composed;
    """
    block, refusal = fire_face(
        pin_session, var_dir=var_dir, runs_dir=runs_dir, now_epoch=now_epoch,
        listing=listing)
    pin = pin_session
    if refusal is not None:
        block, refusal = failover_face(
            block, var_dir=var_dir, runs_dir=runs_dir, now_epoch=now_epoch,
            required_shape=required_shape, shapes=shapes, listing=listing)
        if refusal is not None:
            return (block, refusal, pin_session)
        pin = block.get("resolved") or block.get("target")
    chan = routecheck.channel_verdict(
        block.get("resolved") or pin, var_dir=str(var_dir),
        runs_dir=str(runs_dir), now=now_epoch, listing=listing)
    if chan["verdict"] == "CONVICTED":
        chan_block = {"form": "channel", "target": chan["target"],
                      "verdict": "CONVICTED", "evidence": chan["evidence"],
                      "resolved": chan["resolved"], "session": None}
        return (chan_block, chan["refusal"], pin_session)
    return (block, None, pin)


def failover_acquire(got, *, acquire, rec, shape_id, caller, pin_session,
                     min_window_s, resume, var_dir, runs_dir):
    """The pin refusal's one failover at the acquire seam
    (consolidation C6): (got, pin). When a fresh fire's
    acquire reads the named session pin-unavailable or
    """
    if (got["action"] not in ("pin-unavailable", "shape-mismatch")
            or resume or not pin_session):
        return (got, pin_session)
    alt = routecheck.best_alternative(
        var_dir=str(var_dir), runs_dir=str(runs_dir), skip=pin_session,
        required_shape=shape_id,
        shapes=routecheck.session_shapes(var_dir=str(var_dir)) or None)
    if not alt:
        return (got, pin_session)
    failover = {"from": pin_session, "to": alt,
                "verdict": got["action"]}
    if got.get("reason"):
        failover["first_reason"] = got["reason"]
    rec["placement_failover"] = failover
    rec["session_pin"] = alt
    return (acquire(rec, shape_id, caller, alt, min_window_s, resume), alt)


def footprint_cores(footprint) -> "float | None":
    """A manifest footprint's per-job core claim: an explicit
    cores claim, else workers x threads_per_connection (the
    pool form manifest_form defaults). None when the
    footprint declares neither."""
    if not isinstance(footprint, dict):
        return None
    cores = footprint.get("cores")
    if isinstance(cores, (int, float)) and cores > 0:
        return float(cores)
    workers = footprint.get("workers")
    if isinstance(workers, (int, float)) and workers > 0:
        threads = footprint.get("threads_per_connection") or 1
        connections = footprint.get("connections") or 1
        return float(workers) * float(connections) * float(threads)
    return None


def footprint_mem_bytes(footprint) -> "int | None":
    """A manifest footprint's per-job memory claim in bytes:
    mem_bytes, else mem_mb; None when undeclared."""
    if not isinstance(footprint, dict):
        return None
    mem = footprint.get("mem_bytes")
    if isinstance(mem, (int, float)) and mem > 0:
        return int(mem)
    mem_mb = footprint.get("mem_mb")
    if isinstance(mem_mb, (int, float)) and mem_mb > 0:
        return int(mem_mb * 1024 * 1024)
    return None


def measured_slots(*, host_cores, host_mem_bytes, footprint) -> "int | None":
    """Step 14's measured slot count for one local host:
    min(mem x 0.8 / per-job mem, cores x 0.8 / per-job cores)
    over the legs the footprint declares, probed from the
    host's own cores and memory at placement time — never a
    constant. None when the footprint declares no leg (the
    placement is unmeasured, and stamps so)."""
    legs = []
    per_job_mem = footprint_mem_bytes(footprint)
    if per_job_mem and host_mem_bytes:
        legs.append(host_mem_bytes * 0.8 / per_job_mem)
    per_job_cores = footprint_cores(footprint)
    if per_job_cores and host_cores:
        legs.append(host_cores * 0.8 / per_job_cores)
    if not legs:
        return None
    return max(1, int(min(legs)))


def resource_caps(footprint) -> dict:
    """The cgroup caps one local launch carries, derived
    from its declared footprint (Step 14): MemoryMax and
    CPUQuota from the declared legs, MemorySwapMax=0
    always. Undeclared legs are absent, never invented."""
    caps = {"MemorySwapMax": "0"}
    mem = footprint_mem_bytes(footprint)
    if mem:
        caps["MemoryMax"] = str(mem)
    cores = footprint_cores(footprint)
    if cores:
        caps["CPUQuota"] = f"{int(cores * 100)}%"
    return caps


def bind_session(rec, session):
    """Bind the session a fire acquired onto its record:
    the record's session field and, when a placement
    block stands, the block's bound-session face — one
    """
    rec["session"] = session
    block = rec.get("placement")
    if isinstance(block, dict):
        block["session"] = session
    return session


def record_refusal(block, refusal, *, job, caller, runs_dir=None):
    """Write a refused fire's verdict face to the refusal
    store beside the run records: one JSON file per
    refusal, in the record idiom (the unified writer,
    """
    runs = Path(runs_dir) if runs_dir is not None else RUNS
    store = runs / REFUSALS_DIRNAME
    store.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = store / f"{job}-{stamp}-{os.getpid()}.json"
    entry = {
        "kind": "placement-refusal",
        "job": job,
        "caller": caller,
        "target": block.get("target"),
        "verdict": block.get("verdict"),
        "evidence": block.get("evidence"),
        "resolved": block.get("resolved"),
        "refusal": refusal,
        "at": now(),
    }
    staged_write(path, json.dumps(entry, indent=2).encode())
    return path

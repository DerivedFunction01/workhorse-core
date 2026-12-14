#!/usr/bin/env python3
"""The placement face: the route-check verdict stamped on
the run record at birth, and the refused fire's store.

Placement validation (routecheck) prices a named target
at dispatch and, before this leaf, only the refusal half
was consumed: a STALE or UNKNOWN verdict printed to the
fire's stderr and dispatch returned 2 before any claim —
no run record minted, so the refusal lived only in the
invoking shell's output — and every verdict a proceeding
fire computed was dropped entire. A later reader could
not verify a fire's session choice against the fleet as
it stood at fire time.

This leaf is the readability face, and nothing else:
refusal semantics, verdict computation, and placement
behaviour are routecheck's and dispatch's, unchanged.

- fire_face composes the placement block a fresh fire
  stamps on its record at birth (dispatch's stamp site):
  the placement's form — pinned, with the named target,
  the verdict entire (its value and the evidence it
  read, in the verdict's own terms) and the session the
  name resolved to; or unnamed, the machinery's own
  dispatch-time choice, whose verdict face states that
  no leg ran — never a fabricated verdict. The refusal
  line rides beside the block, None when the fire
  proceeds.
- choose_face composes the block for a machinery-chosen
  fire: power-of-two-choices over the sampler's load
  face, the choice face riding entire. A pin carried as
  a header is an expiring exception: fire_face honors it
  only unexpired and complete (reason and expiry), and
  an expired or incomplete pin is ignored onto the
  choose_face block, with that fact recorded on it.
- bind_session binds the session a fire acquired onto
  its record: the record's session field and the block's
  bound-session face in one act, so the block never
  names a session the record does not.
- record_refusal writes a refused fire's face to the
  refusal store beside the run records
  (results/runs/refusals/, one JSON file per refusal in
  the record idiom): the fire's identity (job, caller,
  target), the verdict entire with its evidence, the
  refusal line as printed, and the time. The store is a
  subdirectory by design: the record store's readers
  glob results/runs/*.json, and a refusal is not a run
  record.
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
    "p2c"; resolved names the chosen session, and the
    choice face (sampled pair, their loads, the basis,
    the spread cap) rides entire, so the choice can be
    verified against the fleet as it stood. No eligible
    session: resolved stands None and the evidence says
    so — a choice is never fabricated. A server-side
    listing, when supplied, reconciles the choice: a
    listing-absent generation is never chosen.
    require_shape constrains the candidate set to the
    job's shape before the choice
    (routecheck.choose_session)."""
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
    truth at fire time); the refusal line rides beside
    it, None when the fire proceeds. An unnamed fire
    never passes the leg: its block records the unnamed
    form, and its verdict face states that no leg ran.
    The block's session face stands None at birth;
    bind_session fills it with the session the fire
    bound.

    A pin carried as a header (pin={target, reason,
    expires_at}) is an expiring exception, not a default:
    honored only while unexpired and carrying both its
    reason and its expiry, with the pin face stamped on
    the block. An expired pin, or one missing its reason
    or expiry, is ignored — the fire falls back to the
    power-of-two-choices block (choose_face) and the
    block records the pin's status and the fact it was
    ignored. A bare pin_session with no header keeps the
    standing pinned form, its pin face unrecorded."""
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
    another live venue validates at fire time (shape
    included, where a required shape and declared shapes
    are supplied), the returned block is the failover
    target's own pinned face, carrying the failover face
    (from, the refused verdict, its evidence) so the
    record shows the pin refused and the fire moved —
    never a silent substitution. When no venue validates,
    the original block stands and the refusal is the
    fleet-wide line. A block that did not refuse returns
    unchanged with refusal None."""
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
    a refusal earns its one failover (failover_face) to
    the next live venue validating at fire time, and the
    returned pin is the failover target's; the target the
    fire will bind — pinned or failed-over — is then
    channel-read (routecheck.channel_verdict), and a
    convicted channel returns a channel block and its
    refusal, naming the channel, instead of the fire
    dying on it at run-dir create. A fleet-wide refusal
    returns the original block and the fleet-wide line.
    The machinery-chosen form needs no such read here:
    its pool (routecheck.load_face) already excludes
    every non-OK verdict, channel convictions included."""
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
    shape-mismatched (the T200650Z specimen — the
    placement verdict stood, the lease reads the session
    wrong-shaped), the fire fails over once to the next
    live venue that validates the job's shape at fire
    time and retries the acquire on it, the move stamped
    on the record (placement_failover). No validating
    venue: the original result stands — terminal only on
    a fleet-wide refusal. A resume's record-bound pin is
    untouched: replace.py's proven-absence failover is
    its form, and this leg never runs for it."""
    if (got["action"] not in ("pin-unavailable", "shape-mismatch")
            or resume or not pin_session):
        return (got, pin_session)
    alt = routecheck.best_alternative(
        var_dir=str(var_dir), runs_dir=str(runs_dir), skip=pin_session,
        required_shape=shape_id,
        shapes=routecheck.session_shapes(var_dir=str(var_dir)) or None)
    if not alt:
        return (got, pin_session)
    rec["placement_failover"] = {"from": pin_session, "to": alt,
                                 "verdict": got["action"]}
    rec["session_pin"] = alt
    return (acquire(rec, shape_id, caller, alt, min_window_s, resume), alt)


def bind_session(rec, session):
    """Bind the session a fire acquired onto its record:
    the record's session field and, when a placement
    block stands, the block's bound-session face — one
    act, so the block never names a session the record
    does not. A record carrying no block (a pre-cure
    birth, a resume's standing record) takes the session
    field alone. Returns the session, for the caller's
    own binding."""
    rec["session"] = session
    block = rec.get("placement")
    if isinstance(block, dict):
        block["session"] = session
    return session


def record_refusal(block, refusal, *, job, caller, runs_dir=None):
    """Write a refused fire's verdict face to the refusal
    store beside the run records: one JSON file per
    refusal, in the record idiom (the unified writer,
    indented JSON), named for the fire as a run record is
    named for its run — the job and the fire's second,
    with the writing process's pid against a same-second
    pair. Returns the path written."""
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

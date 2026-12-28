#!/usr/bin/env python3
"""The local dispatch's record birth (bin/venue-run):
the run-id resolution, the daemon-claim adoption, the
birth facts and stamps, the share stamp, and the birth
save, composed over the dispatch's facts.

The three births:

- A daemonized child (claims.spawn_daemon hands it the
  parent's minted id via the env) adopts the pre-claim —
  the Colab twin's form; unadopted, it mints a twin.
  The claim's facts stand (started_at, claim_by,
  daemon_child_pid); the birth facts land around them:
  session, target, caller, detached_launch, the job's
  bounds, the resolved shape.
- A resume's prepared record IS the run: stamped by the
  resume leaf, saved there, re-driven into its existing
  run dir. A resume with no record standing births fresh
  under the resume id, stamped resumed — a resurrection
  under a named id.
- A plain dispatch births the record literal: the job's
  own bounds from birth — its timeout and heartbeat
  declaration (the legs the classifier and the actuator
  read off the record).

The birth save: an adopted claim or a resume is already
the core's record (a plain save — a resume names its run
and keeps the plain save, the Colab form's resume
contract: overwriting its own torn or stamped prior is
the point); a fresh record is claimed atomically — a
same-second fire suffixes, never overwrites.

A fourth birth stands beside the three (held-state
plan, step 6): the held birth (birth_held_record) — a
fresh fire whose target reads saturated is born through
this leaf's plain form and parked in the same act, the
park that form's own stamp on its birth (the local
entry's claiming process is its launch driver, so no
parent claims it first): the record is claimed, the
hold block lands, and the dispatch exits on the held
print with no lease registration, no transport step,
and no launch behind it.

Split from the entry along the birth seam (the
local_attach precedent): the dispatch's facts arrive in
ctx, everything else in the seams dict, bound from the
entry module's globals at call time, so a monkeypatched
entry global is the binding this leaf calls. Returns
(rec, run_id) — the claim save may suffix the id.

The leaf also holds the birth's counterpart, the
pre-launch failure close (close_failed_dispatch): a
dispatch refused before any payload runs terminalizes
and stamps its consumption here, in the entry's one
form for all three refusal legs.
"""

from datetime import datetime, timezone


def _live_workers(seams, ctx, exclude_run_id) -> int:
    """The co-tenancy count a birth prices its share
    against: the store's live share workers on this
    birth's target (records.live_share_workers, bound as
    a seam by the entry). An entry that binds no such
    seam prices on no division — the pre-cure form, kept
    for seam sets composed before the binding existed."""
    counter = seams.get("live_share_workers")
    if counter is None:
        return 0
    return counter(
        seams["runs_dir"], target=ctx.get("target_id"),
        session=ctx.get("session"), exclude_run_id=exclude_run_id)


# The provisional share a fresh birth claims under
# while it prices: the ladder's second chunk (venue_
# actuate.SHARE_CHUNKS). Priced from the store's local
# concurrency: births are alone at claim time in just
# under half of local records and two-way in a fifth,
# so four simultaneous provisional claims exactly fill
# a 16-core host and a fifth birth's census already
# reads a full house — no racer ever prices on an
# empty store.
PROVISIONAL_SHARE = {"workers": 4, "free_fraction": None, "basis": "provisional-chunk"}


def _price_share(seams, ctx, gate_class, exclude_run_id):
    """Price a birth's share against the co-tenancy
    census (records.live_share_census, bound as a seam).
    The set is known exactly — and the exact division
    stands — only when the binding is named, every live
    tenant on it carries a share stamp, no record in the
    store is unreadable, and the census is unchanged
    across the pricing window; anything else prices the
    chunked fallback (venue_actuate.share_for). A seam
    set with no census binding prices the pre-census
    form (division only, chunked — the set cannot be
    certified from a sum alone)."""
    share_for = seams["venue_actuate"].share_for
    cores = (ctx["shape_entry"] or {}).get("cores")
    census_fn = seams.get("live_share_census")
    if census_fn is None:
        return share_for(
            ctx["venue_state"], cores, now_epoch=seams["epoch"](),
            gate_class=gate_class,
            live_workers=_live_workers(seams, ctx, exclude_run_id))

    def census():
        return census_fn(
            seams["runs_dir"], target=ctx.get("target_id"),
            session=ctx.get("session"), exclude_run_id=exclude_run_id)

    venue_cores = (ctx.get("venue_state") or {}).get("cores")
    first = census()
    known = (ctx.get("target_id") is not None
             and first["unstamped"] == 0 and first["unreadable"] == 0)
    share = share_for(
        ctx["venue_state"], cores, now_epoch=seams["epoch"](),
        gate_class=gate_class, live_workers=first["workers"], known_exact=known,
        venue_cores=venue_cores, demand=first.get("tenants", first["stamped"] + first["unstamped"]) + 1)
    if known:
        second = census()
        if second != first:
            # The set moved inside the pricing window —
            # a racer claimed or a tenant closed: it was
            # never known exactly, and the fresher census
            # prices the chunked fallback.
            share = share_for(
                ctx["venue_state"], cores, now_epoch=seams["epoch"](),
                gate_class=gate_class, live_workers=second["workers"], known_exact=False,
                venue_cores=venue_cores, demand=second.get("tenants", second["stamped"] + second["unstamped"]) + 1)
    return share


def birth_record(job_name, job, ctx, seams) -> tuple[dict, str]:
    claims = seams["claims"]
    manifest_shape = seams["manifest_shape"]
    resume_id = ctx["resume_id"]
    resume_rec = ctx["resume_rec"]
    target_pin = ctx["target_pin"]
    session = ctx["session"]
    shape_id = ctx["shape_id"]
    caller = ctx["caller"]
    acquired_record = ctx["acquired_record"]
    daemon_id = seams["environ"].get("VENUE_RUN_ID") if seams["environ"].get("VENUE_RUN_DAEMON_CHILD") else None
    if resume_id is not None:
        # A resume names its run: the id is the record's,
        # never a fresh mint, and no daemon claim rides it
        # (the daemonize parent refuses the combination
        # at its own parse).
        daemon_id = None
        run_id = resume_id
    else:
        run_id = daemon_id or f"{job_name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    if ctx.get("pre_adopted") is not None:
        rec = ctx["pre_adopted"]
    elif daemon_id and not ctx.get("adopt_attempted"):
        rec = claims.adopt(run_id, shape_id)
    else:
        rec = None
    preclaimed = rec is not None
    if resume_rec is not None:
        rec = resume_rec
        preclaimed = False
    elif preclaimed:
        rec.update({"shape": rec.get("shape") or shape_id,
                    "session": session, "caller": caller, "venue": "local", "detached_launch": True,
                    **({"target": acquired_record["target"]} if acquired_record.get("target") else {}),
                    "timeout_s": int(job.get("timeout_s") or 18000), "heartbeat": manifest_shape.heartbeat_of(job),
                    "heartbeat_max_age_s": manifest_shape.heartbeat_max_age_of(job)})
    else:
        rec = {"run_id": run_id, "job": job_name, "shape": shape_id, "session": session,
               **({"target": acquired_record["target"]} if acquired_record.get("target") else {}),
               "caller": caller, "venue": "local", "state": "starting", "birth_form": "local", "started_at": seams["now"](),
               "detached_launch": True, "timeout_s": int(job.get("timeout_s") or 18000),
               "heartbeat": manifest_shape.heartbeat_of(job), "heartbeat_max_age_s": manifest_shape.heartbeat_max_age_of(job)}
        if resume_id is not None:
            # The fresh birth under a resume id (no record
            # stood, or none could be read): the Colab
            # form's stamp — a resurrection under a named
            # id, born by the plain save below.
            rec["resumed"] = True
    if target_pin is not None:
        # The pin's record face: the requested target and
        # the target the registration resolved it to (the
        # Colab record's session_pin / pin_resolved pair,
        # in the local kind's vocabulary).
        rec["target_pin"] = target_pin
        rec["pin_resolved"] = acquired_record.get("target") or target_pin
    if ctx.get("transport") is not None:
        # The transport stamp (venue-parity census 2.9):
        # every local birth names the form the run ships
        # by — the manifest's branch declaration, or the
        # ssh-tree form, declared or defaulted — formed by
        # the dispatch (local_transport.stamp_for) in the
        # Colab stamp's shape, so transport accounting has
        # one shape across legs. A resume re-stamps from
        # its current manifest, the Colab form's rule: the
        # stamp describes this attempt's transport.
        rec["transport"] = ctx["transport"]
    if ctx["uploads"]:
        rec["uploads"] = [name for name, _data in ctx["uploads"]]
    if ctx["shard_stamp"] is not None:
        rec.update(ctx["shard_stamp"])
    if ctx["seal_entry"] is not None:
        rec["sealed"] = True
    if ctx["union_payload"] is not None:
        rec["constituents"] = ctx["union_payload"]["constituents"]
    # The share stamp: the job's parallelism share rides
    # the record, and into the run environment as
    # GATE_WORKERS when the state file sized it, overriding
    # the job form's $(nproc) default where the form reads
    # it. The gate class is known exactly where the birth
    # carries a union payload — the local gate form — and
    # only there: the stale-state floor engages for those
    # births, and no other birth's class is guessed.
    gate_class = ctx["union_payload"] is not None
    if preclaimed or resume_id is not None:
        # The record already stands in the store (an
        # adopted claim, a resume's own record): price
        # against the census with this run excluded, then
        # the plain save below's form.
        rec["share"] = _price_share(seams, ctx, gate_class, exclude_run_id=run_id)
        seams["save_record"](rec)
    else:
        # A fresh birth claims first under the provisional
        # chunk, then prices and saves again: a racer born
        # in the same instant claims on the same form, so
        # each birth's census sees the other at the chunk
        # instead of both reading an empty store into
        # near-full shares.
        rec["share"] = dict(PROVISIONAL_SHARE)
        run_id = seams["claim_first_save"](rec)
        rec["share"] = _price_share(seams, ctx, gate_class, exclude_run_id=run_id)
        seams["save_record"](rec)
    return rec, run_id


def birth_held_record(job_name, job, ctx, seams) -> tuple[dict | None, str | None]:
    """The held birth (held-state plan, step 6): a fresh
    fire to a saturated local target, born held.

    Composes the record in birth_record's plain form —
    the job's own bounds from birth, the target and its
    session named, the pin's face when a pin stands, the
    share stamp sized from the same venue state — with
    two stamps of its own: the placement block, composed
    before any claim in dispatch's order (placement.
    fire_face: a pinned fire's verdict entire, an unnamed
    fire's no-leg-ran face), and the park itself (held.
    park over the legs' reading, the target the session
    name, the state key the target id the sampler writes
    the target's file under). The claim is the plain
    birth's (claim_first_save — a same-second fire
    suffixes), and the park saves over it.

    Returns (rec, None) with the record born held, or
    (None, refusal) when the placement face refuses at
    the birth: the refusal is recorded in the refusal
    store here (dispatch's placement leg's own act) and
    no record is born."""
    manifest_shape = seams["manifest_shape"]
    hold = ctx["hold"]
    target_pin = ctx["target_pin"]
    block, refusal = seams["placement"].fire_face(
        hold["session"] if target_pin is not None else None,
        var_dir=seams["var_dir"], runs_dir=seams["runs_dir"],
        now_epoch=seams["epoch"]())
    if refusal is not None:
        seams["placement"].record_refusal(
            block, refusal, job=job_name, caller=ctx["caller"],
            runs_dir=seams["runs_dir"])
        return (None, refusal)
    run_id = f"{job_name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    rec = {"run_id": run_id, "job": job_name, "shape": ctx["shape_id"], "session": ctx["session"],
           **({"target": ctx["target_id"]} if ctx["target_id"] else {}),
           "caller": ctx["caller"], "venue": "local", "state": "starting", "birth_form": "local",
           "started_at": seams["now"](), "detached_launch": True,
           "timeout_s": int(job.get("timeout_s") or 18000),
           "heartbeat": manifest_shape.heartbeat_of(job),
           "heartbeat_max_age_s": manifest_shape.heartbeat_max_age_of(job)}
    if target_pin is not None:
        rec["target_pin"] = target_pin
        rec["pin_resolved"] = ctx["target_id"] or target_pin
    rec["placement"] = block
    rec["share"] = _price_share(seams, ctx, gate_class=False, exclude_run_id=None)
    run_id = seams["claim_first_save"](rec)
    seams["held"].park(
        rec, hold["reading"], state_key=hold["state_key"],
        target=hold["session"], held_at=seams["now"]())
    seams["save_record"](rec)
    return (rec, None)


def close_failed_dispatch(rec, error, caller, leg, seams) -> dict:
    """A local dispatch's pre-launch failure close — the
    birth leaf's counterpart: the surrogate staging, the
    prelaunch/transport window, and the launch step each
    refuse on the record before any payload runs. The
    close terminalizes through mark_terminal like every
    terminal transition, and stamps consumption in the
    same act (records.stamp_consumption): the dispatch's
    refusal is the delivery — the launching caller holds
    the failure on this return, and a failed-launch record
    no poll ever reaches otherwise reads unconsumed
    forever. Returns the verdict dict the entry prints."""
    seams["mark_terminal"](rec, "failed", error=error, finished_at=seams["now"]())
    seams["save_record"](rec)
    seams["stamp_consumption"](
        rec,
        f"closed by venue-runner: launch failure delivered to caller {caller} at "
        f"dispatch; no payload ran (outcome_class {rec.get('outcome_class') or 'launch'}; "
        f"leg: {leg})",
        collector=caller)
    return {"run_id": rec["run_id"], "state": "failed", "error": error}

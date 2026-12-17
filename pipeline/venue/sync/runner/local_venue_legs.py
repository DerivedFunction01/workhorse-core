#!/usr/bin/env python3
"""The local dispatch's venue-state legs (venue-state
mechanism, step 4): the shape's target resolution, the
--target pin, and the saturation read, composed before
the lease registration in bin/venue-run's local main.

The shape's target names the venue, and its state file —
read here, before the lease registration or any SSH
step — carries the saturation reading the hold
disposition prices (held-state plan, step 6, below) and
the free fraction the share stamp sizes from. A stale
or absent file refuses nothing and holds nothing: the
surface's silence is not a verdict.

The pin doctrine (census 1.6/5.2 — the Colab form's
--session discipline, ported): the named target binds,
or the launch refuses here, before the lease
registration, any record birth, or any SSH step beyond
the transport's own ensure — naming the pin and the
reason, never substituting the shape's machine. A
binding pin also names the venue-state surface the legs
read.
"""

import time

PIN_ENSURE_ATTEMPTS = 3
PIN_ENSURE_PAUSE_S = 20


def venue_state_legs(job_name, job, target_pin, seams, resume_id=None):
    """Resolve the dispatch's venue-state legs. Returns
    (error, legs): error is the refusal text (the caller
    fails with it), legs carries {shape_id, shape_entry,
    target_id, venue_state, hold} for the dispatch tail —
    hold the saturation disposition for a fresh fire
    (step 6, at the tail below), else None."""
    shape_id = job.get("shape") or "local"
    shape_entry, target_id, _shape_target = seams["shape_target"](shape_id)
    if target_pin is not None:
        pinned_target = seams["local_targets"]().get(target_pin)
        if pinned_target is None:
            return (f"job {job_name}: --target {target_pin!r} names no local target (config/lease.json venue_targets.local) — a pin is honoured or refused, never substituted", None)
        # Placement leg (route-check semantics, tracked):
        # the pin names a target, and a named placement is
        # re-validated against the fleet's ground truth
        # before the transport's ensure burns its retries
        # on it — a target the sampler verdicts STALE, or
        # one with no evidence at all, refuses here naming
        # the verdict and the live alternative.
        pin_session = pinned_target.get("session")
        route_refusal = seams["route_refusal"](pin_session) if pin_session else None
        if route_refusal:
            return (f"job {job_name}: {route_refusal}", None)
        # The pin's ensure is a launch-setup verdict, and
        # the route's establishment flaps at minute scale:
        # it is consulted under a bounded retry (the
        # adoption form's count) before the pin reads
        # unavailable — one False inside a flapping window
        # is a transport reading, not the target's state.
        answered = False
        for attempt in range(PIN_ENSURE_ATTEMPTS):
            if seams["ensure_transport"](pinned_target):
                answered = True
                break
            if attempt + 1 < PIN_ENSURE_ATTEMPTS:
                time.sleep(PIN_ENSURE_PAUSE_S)
        if not answered:
            return (f"job {job_name}: pin-unavailable: target {target_pin!r} does not answer — its transport could not be ensured; refusing the pinned launch rather than substituting another target", None)
        target_id = target_pin
    venue_state = None
    hold = None
    if target_id:
        venue_state = seams["load_state"](target_id)
        reading = seams["saturation_reading"](venue_state)
        if reading is not None:
            if resume_id is None:
                # The hold disposition (held-state plan,
                # step 6): a fresh fire to a saturated
                # target is parked at its birth, not
                # refused — the legs surface the reading,
                # its state key, and the target's session
                # name (the lease core's own resolution:
                # the target's configured session, else
                # the shape's, else the default), and the
                # entry's held birth stamps the park. The
                # refusal survives as the hold's terminal
                # bound and for the resume ruled below.
                target_rec = seams["local_targets"]().get(target_id) or {}
                session = target_rec.get("session") or (shape_entry or {}).get("session") or seams["default_session"]
                hold = {"state_key": target_id, "session": session, "reading": reading}
            else:
                resumed = seams["load_run_record"](resume_id)
                if resumed is None or resumed.get("state") != "held":
                    return (f"job {job_name}: {reading['refusal']}", None)
                # A held record's resume is the hold's own
                # fire: the resume leaf's composition
                # re-reads the predicate at fire time and
                # governs — the legs refuse nothing here.
    return (None, {"shape_id": shape_id, "shape_entry": shape_entry, "target_id": target_id, "venue_state": venue_state, "hold": hold})

#!/usr/bin/env python3
"""The local dispatch's venue-state legs (venue-state
mechanism, step 4): the shape's target resolution, the
--target pin, and the saturation read, composed before
the lease registration in bin/venue-run's local main.
"""

import time

import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


def venue_state_legs(job_name, job, target_pin, seams, resume_id=None):
    """Resolve the dispatch's venue-state legs. Returns
    (error, legs): error is the refusal text (the caller
    fails with it), legs carries {shape_id, shape_entry,
    """
    shape_id = job.get("shape") or "local"
    shape_entry, target_id, _shape_target = seams["shape_target"](shape_id)
    if target_pin is not None:
        pinned_target = seams["local_targets"]().get(target_pin)
        if pinned_target is None:
            return (f"job {job_name}: --target {target_pin!r} names no local target (config/lease.json venue_targets.local) — a pin is honoured or refused, never substituted", None)
        # Placement leg (route-check semantics, tracked):
        # the pin names a target, and a named placement is
        # re-validated against the fleet's ground truth
        pin_session = pinned_target.get("session")
        route_refusal = seams["route_refusal"](pin_session) if pin_session else None
        if route_refusal:
            return (f"job {job_name}: {route_refusal}", None)
        # The pin's ensure is a launch-setup verdict, and
        # the route's establishment flaps at minute scale:
        # it is consulted under a bounded retry (the
        answered = False
        for attempt in range(tunables.value("pin_ensure_attempts")):
            if seams["ensure_transport"](pinned_target):
                answered = True
                break
            if attempt + 1 < tunables.value("pin_ensure_attempts"):
                time.sleep(tunables.value("pin_ensure_pause_s"))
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
    return (None, {"shape_id": shape_id, "shape_entry": shape_entry, "target_id": target_id, "venue_state": venue_state, "hold": hold})

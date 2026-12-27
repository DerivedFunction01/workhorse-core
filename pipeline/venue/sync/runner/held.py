#!/usr/bin/env python3
"""The held state's face: the admission predicate's
reading of the venue-state surface, and the hold block
the holding dispatch stamps on the run record.

The held state (held-state plan, Decisions 1, 2, 5): a
fresh fire whose venue reads saturated on a fresh state
file is parked in its record as `held` instead of
refused (dispatch's pre-birth seam) or closed failed
(its post-acquire seam) — the scheduler's delay state
at admission, the admission-side twin of the husk cure.
This leaf is the composition, and the adoption's
fire-side acts beside it:

- saturation_reading prices one venue-state dict: the
  hold reading when the file is fresh and its state
  reads saturated — the classifier's verdict, read
  here, never recomputed — else None. A stale, absent,
  or unreadable file admits: the refusal family's
  standing discipline (a measure's silence is not a
  verdict), inherited exactly, so a dark sampler never
  parks the fleet's work.
- refusal_line composes the saturation refusal from the
  reading's fields — one construction, in
  venue_actuate.saturation_refusal's standing text,
  whose own callers (the local leg) keep their seam.
  The line is the terminal bound's outcome, delivered
  from the record when a hold outlives its window.
- hold_reading is the pre-birth seam's pass: the fleet
  file first, then the pinned session's when a pin
  names one — the first saturating reading wins, as
  the refusal's order stood.
- compose_hold / park stamp the hold block the plan
  names: the target and the face it stands on, the
  state file's key the reading came from, the reading
  entire, the hold's stamps and counters, and the exit
  slot the exits fill. The venue's memory fields ride
  the recorded reading as diagnosis only — never a
  predicate input (the classifier's doctrine, Decision
  5 of the plan).

Admission and the husk cure agree on what saturation
is by construction: both read the one classifier's
output from the one file — the venue state here, the
per-job verdicts there.

The adoption (step 2) rides the same leaf:
fire_reading is the fire-time re-read of the hold's
own surface — the reading that governs, a driver's
being advisory; note_reading leaves the
latest-reading bookkeeping every re-read owes;
rehold re-enters the hold with the attempt counted;
stamp_exit and name_exit_session close the block on
its exits; resume_outcome composes a resume's held
outcomes entire for dispatch's resume branch; and
spawn_held_daemon is the daemonize-resume parent's
act — the held verification and the spawn, in
claims.spawn_daemon's form, on a record already born.

The driver (step 4) completes the directive set the
adoption left unbuilt: replace_outcome is the
re-placement exit (Decision 3, exit B) — the pin
dropped, placement re-validated over the fleet's
faces through routecheck, the placement block
re-stamped in the unnamed form the acquire's
load-aware sort binds, the hold closed re-placement;
no admitting session re-holds and the attempt counts.
terminal_outcome is the terminal bound (exit C): the
hold closed terminal-bound, the record's close left
to dispatch's standing close, its error the refusal
composed over the hold's last reading. count_attempt
is the attempt bookkeeping for a re-evaluation fire
that leaves the standing block untouched.
"""

import os
import subprocess
import sys

from . import claims, placement, records, routecheck, venue_actuate
from .foundation import REPO, RUNS
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
_READING_KEYS = (
    "verdict", "venue", "pids_current", "pids_capacity",
    "sampled_at", "memory_current_bytes", "memory_max_bytes",
)


def saturation_reading(state, *, now_epoch, max_age_s=None):
    """The hold reading of one venue-state dict, or None
    when the surface does not hold: the state is absent
    or not a state dict, the file is stale past the
    standing freshness bound, or its verdict is not
    saturated. The reading carries the verdict, the
    occupancy table entire, the memory face as
    diagnosis, and the refusal line composed from the
    same fields."""
    if not isinstance(state, dict):
        return None
    bound = venue_actuate.STATE_FRESH_S if max_age_s is None else max_age_s
    if not venue_actuate._fresh(state, now_epoch, bound):
        return None
    if state.get("state") != "saturated":
        return None
    return {
        "verdict": "saturated",
        "venue": state.get("venue"),
        "pids_current": state.get("pids_current"),
        "pids_capacity": state.get("pids_capacity"),
        "sampled_at": state.get("sampled_at"),
        "memory_current_bytes": state.get("memory_current_bytes"),
        "memory_max_bytes": state.get("memory_max_bytes"),
        "refusal": refusal_line(state),
    }


def hold_reading(var_dir, pin_session, *, now_epoch):
    """The pre-birth seam's pass over the surface: the
    fleet file (`colab`) first, then the pinned
    session's when a pin names one — the first
    saturating reading wins, as the refusal's order
    stood. Returns (state_key, reading), or None when
    no file holds."""
    for key in ["colab"] + ([pin_session] if pin_session else []):
        reading = saturation_reading(
            venue_actuate.load_state(var_dir, key), now_epoch=now_epoch)
        if reading is not None:
            return (key, reading)
    return None


def refusal_line(state):
    """The saturation refusal line, composed from the
    state's fields — the one construction the hold's
    terminal bound delivers, in the standing text
    venue_actuate.saturation_refusal prints."""
    return (
        f"venue {state.get('venue')} is saturated "
        f"(venue-state: pids {state.get('pids_current')}/{state.get('pids_capacity')} "
        f"at {state.get('sampled_at')}) — new fires refuse until the table drains "
        "below the watermark"
    )


def compose_hold(reading, *, state_key, target, held_at, prior=None):
    """The hold block for a record entering the hold:
    the target (the pinned session, the acquired
    session, or None on an unpinned pre-birth hold) and
    the face it stands on (`session` when a target
    stands, else `fleet`), the state file's key the
    reading came from, the reading entire at the
    block's head, and the latest reading recorded whole
    beneath it. A re-hold over a prior block increments
    held_count and carries its attempts forward; exit
    stands None while held."""
    held_count = 1
    attempts = 0
    if isinstance(prior, dict):
        try:
            held_count = int(prior.get("held_count") or 0) + 1
            attempts = int(prior.get("attempts") or 0)
        except (TypeError, ValueError):
            held_count, attempts = 1, 0
    return {
        "target": target,
        "face": "session" if target else "fleet",
        "state_key": state_key,
        "verdict": reading["verdict"],
        "pids_current": reading["pids_current"],
        "pids_capacity": reading["pids_capacity"],
        "sampled_at": reading["sampled_at"],
        "held_at": held_at,
        "held_count": held_count,
        "attempts": attempts,
        "last_read_at": held_at,
        "last_reading": {key: reading.get(key) for key in _READING_KEYS},
        "exit": None,
    }


def park(rec, reading, *, state_key, target, held_at):
    """Park a record in the hold: state `held`, the hold
    block composed over any prior block the record
    carries. Returns the block; the stamp alone —
    park_and_save is the dispatch seams' saving form."""
    rec["hold"] = compose_hold(
        reading, state_key=state_key, target=target,
        held_at=held_at, prior=rec.get("hold"))
    rec["state"] = "held"
    return rec["hold"]


def park_and_save(rec, reading, *, state_key, target, held_at):
    """Park a record in the hold and save it — the
    dispatch seams' one act, at the claim (pre-birth)
    and after the un-registration (post-acquire).
    Returns the hold block."""
    block = park(rec, reading, state_key=state_key,
                 target=target, held_at=held_at)
    records.save_record(rec)
    return block


def fire_reading(rec, var_dir, *, now_epoch):
    """The adoption's fire-time re-read of the hold's
    own surface: (state, reading) — the state dict
    standing at the hold's state_key (None when no file
    stands) and its saturating reading (None when the
    surface admits at fire time)."""
    hold = rec.get("hold")
    key = hold.get("state_key") if isinstance(hold, dict) else None
    state = venue_actuate.load_state(var_dir, key)
    return state, saturation_reading(state, now_epoch=now_epoch)


def note_reading(rec, state, *, read_at):
    """The latest-reading bookkeeping every fire-time
    re-read leaves (Decision 2): last_read_at always;
    last_reading the state face when a state dict
    stands — its verdict may read drained, because the
    face is the reading taken, not only the readings
    that hold. A surface with no file leaves the prior
    face standing."""
    hold = rec.get("hold")
    if not isinstance(hold, dict):
        return
    hold["last_read_at"] = read_at
    if isinstance(state, dict):
        hold["last_reading"] = {
            "verdict": state.get("state"),
            "venue": state.get("venue"),
            "pids_current": state.get("pids_current"),
            "pids_capacity": state.get("pids_capacity"),
            "sampled_at": state.get("sampled_at"),
            "memory_current_bytes": state.get("memory_current_bytes"),
            "memory_max_bytes": state.get("memory_max_bytes"),
        }


def rehold(rec, reading, *, read_at):
    """Re-hold a record whose fire-time reading still
    saturates: the block re-composes over the prior in
    park's form (held_count incremented, attempts
    carried) and this attempt counts on top; the
    fire-time reading stands at the block's head and
    as its latest reading. Saves and returns the
    block."""
    prior = rec.get("hold")
    prior = prior if isinstance(prior, dict) else {}
    block = park(rec, reading, state_key=prior.get("state_key"),
                 target=prior.get("target"), held_at=read_at)
    block["attempts"] = int(block.get("attempts") or 0) + 1
    records.save_record(rec)
    return block


def count_attempt(rec):
    """Count one driver re-evaluation fire on a hold
    block that stands un-recomposed: the fire read the
    surface (note_reading's bookkeeping rides the same
    save) and the record stays held under the standing
    block — its held_at and held_count unmoved, its
    exit still open. The rehold path counts its own
    attempt in rehold's form; this is the count for the
    fires that re-place nothing and re-hold nothing
    (a replace fire that finds no admitting session
    over a drained target). Saves the record."""
    hold = rec.get("hold")
    if not isinstance(hold, dict):
        return
    hold["attempts"] = int(hold.get("attempts") or 0) + 1
    records.save_record(rec)


def stamp_exit(rec, via, *, at, session=None):
    """Close the record's hold block on an exit
    (Decision 2): {"via", "at"}, with the bound session
    named when the exit carries one — the launch exits
    name it, completed where the launch binds
    (name_exit_session). Returns the exit face, or
    None when the record carries no hold block."""
    hold = rec.get("hold")
    if not isinstance(hold, dict):
        return None
    face = {"via": via, "at": at}
    if session is not None:
        face["session"] = session
    hold["exit"] = face
    return face


def name_exit_session(rec, session):
    """Name the bound session on a closed hold's launch
    exit (admission; re-placement in its step): the
    exit is stamped at the fire-time reading, before
    the acquire binds, so the binding act completes
    the face. Any other exit, and a record with no
    closed hold, stands untouched."""
    hold = rec.get("hold")
    if not isinstance(hold, dict):
        return
    face = hold.get("exit")
    if isinstance(face, dict) and face.get("via") in ("admission", "re-placement"):
        face["session"] = session


def terminal_outcome(rec, *, read_at):
    """The terminal bound's outcome (step 4; Decision
    3, exit C): the hold outlived the window the job
    declared to run in, so the refusal the seams would
    have delivered at birth is delivered at the bound
    instead — the hold block closed terminal-bound and
    saved, and the refusal line composed over the
    hold's last reading, in refusal_line's one
    construction. The record's terminal close itself
    is dispatch's standing close_launch_failure, on
    the ("terminal", line) return: this composition
    stamps the exit and names the error, nothing
    more."""
    hold = rec.get("hold")
    hold = hold if isinstance(hold, dict) else {}
    stamp_exit(rec, "terminal-bound", at=read_at)
    records.save_record(rec)
    return ("terminal", refusal_line(hold.get("last_reading") or {}))


def replace_outcome(rec, var_dir, *, now_epoch, read_at):
    """The re-placement exit's composition (step 4;
    Decision 3, exit B): the driver's replace fire,
    adopted and re-read at fire time like every held
    fire (the bookkeeping note_reading leaves), then
    placement re-validated over the fleet's faces —
    the target's own verdict face, and the first other
    session reading OK (routecheck.best_alternative)
    beside it. Returns resume_outcome's kinds:

    - ("proceed", rec): a session admits — the pin is
      dropped entire (the record's placement block
      re-stamped in the unnamed form an unpinned fire
      is born with, its session face filled where the
      launch binds; the earlier invocation's pin
      request cleared off the record, so no resume
      derivation resurrects the target), the hold
      closed re-placement, and the dispatch proceeds
      unpinned on the same record and run id: the
      acquire's load-aware sort binds the admitting
      session.
    - ("reheld", print face): no session admits — the
      record stands held and the attempt counts: a
      re-hold in rehold's form when the hold's own
      surface still saturates, a counted attempt on
      the standing block when it has drained (the
      fleet, not the target, is what refuses)."""
    state, reading = fire_reading(rec, var_dir, now_epoch=now_epoch)
    note_reading(rec, state, read_at=read_at)
    hold = rec.get("hold")
    hold = hold if isinstance(hold, dict) else {}
    target = hold.get("target")
    face = None
    if target:
        face = routecheck.verdict_face(
            target, var_dir=str(var_dir), runs_dir=str(RUNS),
            now=now_epoch)
    admits = bool(face and face["verdict"] == "OK") or (
        routecheck.best_alternative(
            var_dir=str(var_dir), runs_dir=str(RUNS),
            skip=target, now=now_epoch)
        is not None
    )
    if not admits:
        if reading is not None:
            rehold(rec, reading, read_at=read_at)
        else:
            count_attempt(rec)
        return ("reheld", {"run_id": rec.get("run_id"),
                           "state": "held", "hold": rec["hold"]})
    block, _refusal = placement.fire_face(
        None, var_dir=var_dir, runs_dir=RUNS, now_epoch=now_epoch)
    rec["placement"] = block
    rec.pop("session_pin", None)
    stamp_exit(rec, "re-placement", at=read_at)
    return ("proceed", rec)


def resume_outcome(rec, var_dir, *, child, directive, now_epoch, read_at):
    """A resume's held outcomes, composed entire for
    dispatch's resume branch (steps 2 and 4; Decision
    3, exits A–D). The daemon child's fire (child=True)
    adopts the record through claims.adopt_held first;
    either fire then re-reads the hold's predicate at
    fire time — the fire-time reading governs, and a
    driver's earlier reading is advisory. Returns
    (kind, payload):

    - ("proceed", rec): the reading cleared — the
      hold's exit is stamped (admission for the
      child's fire, resume for a caller's own) and the
      dispatch proceeds entire on the returned record,
      the same run id. A replace fire's proceed is
      replace_outcome's: the pin dropped, the
      placement block re-stamped, the exit stamped
      re-placement.
    - ("reheld", print face): the reading still
      saturates — the record stands re-held with the
      attempt stamped and nothing launched; the fire
      exits on the face. A replace fire that finds no
      admitting session returns this face too.
    - ("terminal", line): the child's fire carries
      the terminal directive — the hold is closed
      terminal-bound and the line is the refusal the
      record closes failed with, over the last
      reading (terminal_outcome).
    - ("refuse", line): a directive outside the built
      set rides the child's fire — an unbuilt
      directive never silently admits; the record
      stands held, untouched. A caller's own resume
      carries no directive; a stray one in its env is
      not the driver's seam and is not read."""
    if child:
        if directive not in (None, "", "admit", "replace", "terminal"):
            return ("refuse", f"held exit directive {directive!r} is not built — the record stands held")
        adopted = claims.adopt_held(rec.get("run_id"))
        if adopted is not None:
            rec = adopted
        if directive == "terminal":
            return terminal_outcome(rec, read_at=read_at)
        if directive == "replace":
            return replace_outcome(
                rec, var_dir, now_epoch=now_epoch, read_at=read_at)
    state, reading = fire_reading(rec, var_dir, now_epoch=now_epoch)
    if reading is not None:
        rehold(rec, reading, read_at=read_at)
        return ("reheld", {"run_id": rec.get("run_id"), "state": "held", "hold": rec["hold"]})
    note_reading(rec, state, read_at=read_at)
    stamp_exit(rec, "admission" if child else "resume", at=read_at)
    return ("proceed", rec)


def spawn_held_daemon(job_name, args, run_id):
    """The daemonize-resume parent's act (step 2):
    verify the named record stands held — the
    combination fires held records only, and any other
    standing refuses here, named, before anything
    spawns — then spawn the child in
    claims.spawn_daemon's form (its own session, stdio
    on the run's daemon log, the run id in the daemon
    env), stamp the child's pid onto the record as its
    driver, and return (run_id, log_path). The
    directive the driver set (VENUE_RUN_HELD_EXIT)
    rides the inherited env to the child, whose
    adoption re-reads the predicate at fire time. No
    manifest validation rides this parent: the record
    already names its job, and a child that dies at its
    own load leaves the record held for the driver's
    next pass — never a launch-lost face over a run
    that was parked, not launched."""
    rec = records.load_run_record(run_id)
    if rec is None:
        raise ValueError(f"--daemonize --resume {run_id}: no record stands under that id — the combination fires a held record")
    if rec.get("state") != "held":
        raise ValueError(f"--daemonize --resume {run_id}: the record stands {rec.get('state')!r}, not held — the combination fires held records only")
    log_path = RUNS.parent / f"{run_id}.daemon.log"
    child_env = dict(env.mapping())
    child_env["VENUE_RUN_ID"] = run_id
    child_env["VENUE_RUN_DAEMON_CHILD"] = "1"
    child_args = [a for a in args if a != "--daemonize"]
    with open(log_path, "w") as log_fh:
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "bin" / "venue-run"), *child_args],
            stdout=log_fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True, cwd=str(REPO), env=child_env)
    rec["daemon_child_pid"] = proc.pid
    claims._stamp_birth_boot(rec)
    records.save_record(rec)
    return run_id, str(log_path)

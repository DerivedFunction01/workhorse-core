#!/usr/bin/env python3
"""The held state's face: the admission predicate's
reading of the venue-state surface, and the hold block
the holding dispatch stamps on the run record.
The held state (held-state plan, Decisions 1, 2, 5): a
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
    """
    if not isinstance(state, dict):
        return None
    bound = venue_actuate.state_fresh_s() if max_age_s is None else max_age_s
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
    """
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
    """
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
    """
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
    """
    rec["hold"] = compose_hold(
        reading, state_key=state_key, target=target,
        held_at=held_at, prior=rec.get("hold"))
    rec["state"] = "held"
    return rec["hold"]


def park_and_save(rec, reading, *, state_key, target, held_at):
    """Park a record in the hold and save it — the
    dispatch seams' one act, at the claim (pre-birth)
    and after the un-registration (post-acquire).
    """
    block = park(rec, reading, state_key=state_key,
                 target=target, held_at=held_at)
    records.save_record(rec)
    return block


def fire_reading(rec, var_dir, *, now_epoch):
    """The adoption's fire-time re-read of the hold's
    own surface: (state, reading) — the state dict
    standing at the hold's state_key (None when no file
    """
    hold = rec.get("hold")
    key = hold.get("state_key") if isinstance(hold, dict) else None
    state = venue_actuate.load_state(var_dir, key)
    return state, saturation_reading(state, now_epoch=now_epoch)


def note_reading(rec, state, *, read_at):
    """The latest-reading bookkeeping every fire-time
    re-read leaves (Decision 2): last_read_at always;
    last_reading the state face when a state dict
    """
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
    """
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
    """
    hold = rec.get("hold")
    if not isinstance(hold, dict):
        return
    hold["attempts"] = int(hold.get("attempts") or 0) + 1
    records.save_record(rec)


def stamp_exit(rec, via, *, at, session=None):
    """Close the record's hold block on an exit
    (Decision 2): {"via", "at"}, with the bound session
    named when the exit carries one — the launch exits
    """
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
    """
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
    """
    hold = rec.get("hold")
    hold = hold if isinstance(hold, dict) else {}
    stamp_exit(rec, "terminal-bound", at=read_at)
    records.save_record(rec)
    return ("terminal", refusal_line(hold.get("last_reading") or {}))


def replace_outcome(rec, var_dir, *, now_epoch, read_at):
    """The re-placement exit's composition (step 4;
    Decision 3, exit B): the driver's replace fire,
    adopted and re-read at fire time like every held
    """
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
    """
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
    """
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

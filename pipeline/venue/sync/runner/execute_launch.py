#!/usr/bin/env python3
"""The launch drive: the confirmed detached launch and its
confirmation against the venue — the second half of the
launch window (execute.py holds the window's first half:
the uploads, the seed and branch windows, the launch stamp
and the launcher file). Writes the confirmation reader,
fires the launch exec under the wall-budget timeout
discipline (a footprint-less timeout earns one re-fire;
a second earns the named channel-stall close), reads the
spawn's root_pid back, and settles the record into polling
— confirmed, or stamped unconfirmed with the failed read
noted — or closes it terminally (channel stall, or a
launch the confirmation read proves never landed).

drive_launch returns (exit_code, reader): an exit code is
a terminal close execute() returns at once; None means
the launch stands and the window proceeds (the reader
rides back for the poll). The window's beat and daemon-log
line arrive as callables — beat.LaunchBeat and execute's
_daemon_log_line keep their homes."""

import json
import sys
import os
import subprocess
import time

from .foundation import REPO, colab, lease, now
from .reader import read_reader, write_reader
from .records import mark_terminal, save_collector_evidence, stamp_collector, stamp_consumption, stamp_evidence
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
def _footprint_of(state) -> bool:
    return bool(state) and bool(state.get("job_pids") or state.get("exit_stamp") is not None or state.get("job_log_tail") or state.get("checkpoint"))


def drive_launch(rec, job, session, run_id, remote_out, launcher, beat, log_line):
    """Fire the launcher and confirm the launch; see the
    module docstring for the return contract."""
    # The launch exec's outcome is CHECKED, and the launch is
    # then confirmed against the venue before the record may
    # claim polling. Until this existed the exec's result was
    # ignored entirely — and its timeout re-raised through
    # the launcher — so a launch that never landed (the
    # daemon's exec lost under kernel saturation) left a
    # record claiming a run that did not exist, forever
    # (the consol records). The stamp wrapper opens
    # the job's log at spawn, so a landed launch has a
    # footprint (pids, log, checkpoint, or exit stamp) on
    # the first reader pass; total absence is a lost launch.
    reader = write_reader(run_id, remote_out, job.get("outputs", []))
    # The confirmation is a reader pass and shares the poll
    # timeout's discipline (a test that shrinks poll timeouts
    # shrinks this one too), capped at 120 s so a wedged
    # channel cannot hold the launcher for a full poll bound.
    confirm_timeout = int(env.get("VENUE_RUN_CONFIRM_TIMEOUT_S") or min(int(env.get("VENUE_RUN_POLL_TIMEOUT_S", "300")), 120))


    # A launch-exec TIMEOUT is not a failed launch: the
    # exec rides the same stalling channel as the uploads
    # (the upload wedge reached it solo — two resumes
    # died on "launch exec timed out" inside one stall
    # episode while the instance answered a probe exec in
    # seconds), and a timed-out bootstrap may already have
    # spawned the job, so re-firing blindly would spawn a
    # duplicate. The timeout discipline is the window's
    # wall-budget form (upload_window) carried to the
    # launch exec: read the footprint on a fresh call —
    # present, the launch confirms on that reading and no
    # second exec fires; absent, the bootstrap re-fires
    # ONCE inside the launch wall budget; still absent
    # after the re-fire's own timeout, the launch fails
    # with the named channel-stall error. The budget
    # (VENUE_RUN_LAUNCH_BUDGET_S, default 900) prices the
    # whole sequence: two execs at their 300 s bound plus
    # two confirmation reads at their 120 s cap.
    launch_error = None
    launch_timeout = int(env.get("VENUE_RUN_LAUNCH_TIMEOUT_S", "300"))
    launch_budget_s = float(env.get("VENUE_RUN_LAUNCH_BUDGET_S", "900"))
    launch_started = time.monotonic()
    lr = None
    cstate = None
    _confirm_error = None
    fires = 0
    stall_failed = False
    while True:
        fires += 1
        fire_timed_out = False
        launch_error = None  # each fire's outcome stands on its own
        beat()
        try:
            lr = colab("exec", "-s", session, "--timeout", "120", "-f", str(launcher), timeout=launch_timeout)
            if lr.returncode != 0 or "launched" not in lr.stdout:
                launch_error = f"launch exec rc {lr.returncode}: {(lr.stderr or lr.stdout).strip()[-200:]}"
        except subprocess.TimeoutExpired:
            fire_timed_out = True
            launch_error = "launch exec timed out"
        if not fire_timed_out:
            break
        cstate, _confirm_error = read_reader(session, reader, confirm_timeout)
        if _footprint_of(cstate):
            # The timed-out exec landed: the launch
            # confirms on this very reading, and no
            # second bootstrap ever fires.
            launch_error = None
            break
        if fires >= 2 or time.monotonic() - launch_started > launch_budget_s:
            stall_failed = True
            break
        # Absent, with budget for the one re-fire: the
        # reading just taken is spent — the re-fired
        # launch earns a fresh confirmation below.
        cstate = None
        _confirm_error = None
    if stall_failed:
        elapsed = time.monotonic() - launch_started
        stall_error = (f"channel stall: launch exec for {run_id} timed out on {fires} fire(s) across "
                       f"{elapsed:.0f}s with no job footprint on {session} (phase: launch exec) — the "
                       f"session's exec channel is stalling; the launch failed fast instead of stacking retries")
        lease.append_launch_outcome(REPO, session, "launch", False, "launch exec channel stall")
        mark_terminal(rec, "failed", error=stall_error)
        stamp_consumption(
            rec,
            f"closed by venue-runner: channel-stall failure delivered to the launching "
            f"caller ({rec.get('caller')}) at the foreground poll — the launch exec "
            "timed out with no job footprint; no payload ran",
            collector=rec.get("caller"))
        print(json.dumps({"run_id": run_id, "state": "failed", "error": stall_error}, indent=2))
        return 1, reader
    if launch_error is None and lr is not None:
        # The root_pid the launcher printed (above) rides
        # the record from here: every save below carries
        # it. An exec that failed or timed out read no
        # pid back, and an empty printed value stamps
        # nothing — root_pid is present only when read.
        for _line in lr.stdout.splitlines():
            _line = _line.strip()
            if _line.startswith("root_pid="):
                try:
                    rec["root_pid"] = int(_line.partition("=")[2])
                except ValueError:
                    pass
                break
    lease.append_launch_outcome(REPO, session, "launch", launch_error is None, launch_error or run_id)
    if cstate is None:
        cstate, _confirm_error = read_reader(session, reader, confirm_timeout)
    footprint = _footprint_of(cstate)
    if footprint:
        rec["state"] = "polling"
        rec["launch_phase"] = "launched"
        rec["launch_confirmed_at"] = now()
        log_line("launch confirmed")
        rec["last_evidence_at"] = rec["launch_confirmed_at"]
        # The confirmation is the claim's advance
        # (consolidation C2): the evidence face stamps
        # the confirmation leg and its source time, so
        # the claim-to-advance deadline's work is done
        # on the record's face.
        stamp_evidence(rec, "launch-confirmation", source_at=rec["launch_confirmed_at"])
        stamp_collector(rec, rec.get("caller"))
        # A confirmed launch is this attempt's truth: a
        # prior attempt's launch_lost / error (a resume
        # carries both on the record) die in this same
        # save — a record must never read confirmed and
        # lost at once (the record-truth item).
        rec.pop("launch_lost", None)
        rec.pop("error", None)
        # The machine that actually runs the job, from
        # the confirmation reader's own probe (cgroup-
        # aware): sizing reads the measured shape, not
        # the lease's declared one.
        machine = cstate.get("machine")
        if isinstance(machine, dict):
            rec["measured_shape"] = {**machine, "at": rec["launch_confirmed_at"]}
        save_collector_evidence(rec, rec.get("caller"))
    elif cstate is not None:
        # The channel answered and there is no footprint:
        # the launch is lost, and the record closes honestly
        # now instead of claiming a run that does not exist.
        mark_terminal(rec, "failed", launch_lost=True, error=f"launch never landed on {session} ({launch_error or 'no job footprint on the confirmation read'}); relaunch with --resume {run_id} to retry")
        stamp_consumption(
            rec,
            f"closed by venue-runner: launch-lost failure delivered to the launching "
            f"caller ({rec.get('caller')}) at the foreground poll — no job footprint "
            "on the confirmation read; the launch never landed",
            collector=rec.get("caller"))
        print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
        return 1, reader
    elif launch_error is None:
        # The venue accepted the launch (the exec printed
        # 'launched') but the confirmation read produced no
        # evidence — the refusing channel is the unknown, and
        # an accepted launch reads polling as it always has,
        # stamped unconfirmed with the failed read noted as
        # poll evidence. Reconciles confirm it, or close it
        # past the absence grace if nothing ever lands.
        rec["state"] = "polling"
        rec["launch_unconfirmed_at"] = now()
        rec["last_poll_error"] = _confirm_error
        stamp_collector(rec, rec.get("caller"))
        save_collector_evidence(rec, rec.get("caller"))
    else:
        # The launch exec itself failed AND the confirmation
        # read is unreadable: nothing is known, and the
        # record stays in the pre-polling "running" state,
        # stamped unconfirmed — polls reconcile it if the
        # job exists, and the sweep's stale-running rule
        # closes it if nothing ever confirms.
        rec["launch_unconfirmed_at"] = now()
        rec["last_poll_error"] = _confirm_error
        stamp_collector(rec, rec.get("caller"))
        save_collector_evidence(rec, rec.get("caller"))
    return None, reader

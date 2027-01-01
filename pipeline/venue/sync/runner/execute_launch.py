#!/usr/bin/env python3
"""The launch drive: the confirmed detached launch and its
confirmation against the venue — the second half of the
launch window (execute.py holds the window's first half:
the uploads, the seed and branch windows, the launch stamp
"""

import json
import sys
import os
import subprocess
import time
from typing import NamedTuple

from .foundation import REPO, colab, lease, now
from .output_names import collected_outputs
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


LAUNCHER_RUNNER = REPO / "sync" / "runner" / "remote" / "launcher.py"


class LauncherExec(NamedTuple):
    """The launch exec's parameterization (venue-refresh
    Step 12 remainder): the checked-in launcher runner
    under remote/, plus the per-run values it rides —
    the launch stamp (per-run job payload from
    build_launch_stamp) and the share's sized
    GATE_WORKERS, when the surface stamped one."""

    stamp: str
    gate_workers: "str | None"


def drive_launch(rec, job, session, run_id, remote_out, launcher, beat, log_line):
    """Fire the launcher and confirm the launch; see the
    module docstring for the return contract."""
    # The launch exec's outcome is CHECKED, and the launch is
    # then confirmed against the venue before the record may
    # claim polling. Until this existed the exec's result was
    reader = write_reader(run_id, remote_out, collected_outputs(job))
    # The confirmation is a reader pass and shares the poll
    # timeout's discipline (a test that shrinks poll timeouts
    # shrinks this one too), capped at 120 s so a wedged
    confirm_timeout = int(env.get("VENUE_RUN_CONFIRM_TIMEOUT_S") or min(int(env.get("VENUE_RUN_POLL_TIMEOUT_S", "300")), 120))


    # A launch-exec TIMEOUT is not a failed launch: the
    # exec rides the same stalling channel as the uploads
    # (the upload wedge reached it solo — two resumes
    launch_error = None
    launch_timeout = int(env.get("VENUE_RUN_LAUNCH_TIMEOUT_S", "300"))
    launch_budget_s = float(env.get("VENUE_RUN_LAUNCH_BUDGET_S", "900"))
    launch_started = time.monotonic()
    lr = None
    cstate = None
    _confirm_error = None
    fires = 0
    stall_failed = False
    # The launch exec rides the checked-in parameterized
    # launcher (remote/launcher.py): the stamp and the
    # run's out dir ride --env, never a generated script.
    launcher_env = [
        "--env", f"VENUE_STAMP={launcher.stamp}",
        "--env", f"VENUE_REMOTE_OUT={remote_out}",
    ]
    if launcher.gate_workers is not None:
        launcher_env += ["--env", f"VENUE_GATE_WORKERS={launcher.gate_workers}"]
    while True:
        fires += 1
        fire_timed_out = False
        launch_error = None  # each fire's outcome stands on its own
        beat()
        try:
            lr = colab("exec", "-s", session, "--timeout", "120", *launcher_env, "-f", str(LAUNCHER_RUNNER), timeout=launch_timeout)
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
        stamp_evidence(rec, "launch-confirmation", source_at=rec["launch_confirmed_at"])
        stamp_collector(rec, rec.get("caller"))
        # A confirmed launch is this attempt's truth: a
        # prior attempt's launch_lost / error (a resume
        # carries both on the record) die in this same
        rec.pop("launch_lost", None)
        rec.pop("error", None)
        # The machine that actually runs the job, from
        # the confirmation reader's own probe (cgroup-
        # aware): sizing reads the measured shape, not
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
        rec["state"] = "polling"
        rec["launch_unconfirmed_at"] = now()
        rec["last_poll_error"] = _confirm_error
        stamp_collector(rec, rec.get("caller"))
        save_collector_evidence(rec, rec.get("caller"))
    else:
        # The launch exec itself failed AND the confirmation
        # read is unreadable: nothing is known, and the
        # record stays in the pre-polling "running" state,
        rec["launch_unconfirmed_at"] = now()
        rec["last_poll_error"] = _confirm_error
        stamp_collector(rec, rec.get("caller"))
        save_collector_evidence(rec, rec.get("caller"))
    return None, reader

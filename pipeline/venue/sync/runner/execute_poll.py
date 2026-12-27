#!/usr/bin/env python3
"""The foreground poll and finalize: the launch window's
tail (execute.py holds the window through the detached
return). Polls the confirmation reader on the job's
cadence until a completion signal, the absence-grace
launch-lost verdict, or the exited-early verdict closes
the run; then finalize — with the bounded collection
hold when only the output transfer failed — the
consumption stamp on the delivery, the settle-time
branch retirement, and the result print. Returns the
exit code execute() returns."""

import json
import sys
import os
import time

from .foundation import now
from .manifest_shape import timeout_s_of
from .pull import finalize_run, pull_outputs, results_route
from .reader import _absence_grace_s, _launch_age_s, read_reader, register_poll_failure
from .records import mark_terminal, save_collector_evidence, stamp_collector, stamp_consumption
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
def poll_and_finalize(rec, job, session, run_id, remote_out, reader, usage_before):
    """Poll the launched job to its verdict and finalize
    it; see the module docstring."""
    deadline = time.time() + timeout_s_of(job)
    cadence = job.get("checkpoint_pull_seconds", 300)
    # A checkpoint poll that outlives its subprocess timeout
    # is a failed poll, not a dead poller (an
    # uncaught TimeoutExpired killed the poller mid-run and
    # stranded the record at polling while the payload
    # completed). The timeout is env-tunable for the same
    # reason the cadence is a manifest value: tests shrink it.
    poll_timeout = int(env.get("VENUE_RUN_POLL_TIMEOUT_S", "300"))
    state = {}
    while time.time() < deadline:
        time.sleep(cadence)
        # A failed poll — subprocess timeout or unreadable
        # answer — is counted, not fatal (an
        # uncaught TimeoutExpired killed the poller and
        # stranded the record at polling while the payload
        # completed); E11 bounds the count and classifies it.
        state, poll_error = read_reader(session, reader, poll_timeout)
        if state is None:
            if register_poll_failure(rec, session, poll_error, collector=rec.get("caller")) == "failed":
                stamp_consumption(
                    rec,
                    f"closed by venue-runner: failed verdict (poll-failure bound "
                    f"reached) delivered to the launching caller ({rec.get('caller')}) "
                    "at the foreground poll",
                    collector=rec.get("caller"))
                print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
                return 1
            continue
        done_units = (state.get("checkpoint") or {}).get("completed_units", 0)
        rec["last_checkpoint_units"] = done_units
        rec["last_evidence_at"] = now()
        stamp_collector(rec, rec.get("caller"))
        rec["poll_failures"] = 0
        save_collector_evidence(rec, rec.get("caller"))
        if job.get("outputs") and results_route(rec) != "branch":
            pull_outputs(rec, job, session, remote_out, state)
            save_collector_evidence(rec, rec.get("caller"))
        log = state.get("heartbeat_tail") or []
        # The checkpoint exit_code leg mirrors --poll's: a
        # payload whose checkpoint is its last act while its
        # process lingers has already decided its outcome,
        # and finalize reads that code as authoritative.
        if any("complete" in ln for ln in log) or (job.get("units") and done_units >= job["units"]) or state.get("exit_stamp") is not None or (state.get("checkpoint") or {}).get("exit_code") is not None:
            break
        if not state.get("job_pids") and not state.get("job_log_tail") and state.get("exit_stamp") is None and not state.get("checkpoint") and _launch_age_s(rec) > _absence_grace_s():
            # Total absence past the grace bound: no process,
            # no log, no checkpoint, no stamp — the launch
            # never landed (the confirmation read's one pass
            # can race a slow kernel; a grace of polls cannot).
            mark_terminal(rec, "failed", launch_lost=True, error=f"no job footprint on {session} {_absence_grace_s()}s after launch: the launch never landed; relaunch with --resume {run_id} to retry")
            stamp_consumption(
                rec,
                f"closed by venue-runner: launch-lost failure delivered to the launching "
                f"caller ({rec.get('caller')}) at the foreground poll — no job footprint "
                f"on {session} past the absence grace; the launch never landed",
                collector=rec.get("caller"))
            print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
            return 1
        if not state.get("job_pids") and state.get("job_log_tail"):
            # The launched process is gone and its launcher log
            # is all that exists: the job died before producing
            # a checkpoint — shell_job refusing a never-uploaded
            # --script file is the proven case (its
            # one-line refusal sat in this log while the poller
            # polled an empty out dir through two timeouts,
            # ~40 min of apparent progress). A completed job
            # always trips the completion check above in the
            # same poll, so reaching here means death, not
            # completion: fail with the log tail in hand.
            tail = "\n".join(state["job_log_tail"])
            mark_terminal(rec, "failed", error=(f"job exited before completing; remote log tail: {tail}")[-500:])
            stamp_consumption(
                rec,
                f"closed by venue-runner: exited-early failure delivered to the launching "
                f"caller ({rec.get('caller')}) at the foreground poll — the launched "
                "process is gone with no completion signal; the remote log tail is on "
                "the record",
                collector=rec.get("caller"))
            print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
            return 1
    stamp_collector(rec, rec.get("caller"))
    rc, result = finalize_run(rec, job, session, remote_out, state, usage_before)
    if result.get("state") == "collecting":
        # The payload is done; only the output transfer
        # failed. The finally below tears the session down
        # when this call returns, so the retries live here,
        # on the poll cadence inside a bounded hold: each
        # pass re-reads the session and finalize retries
        # the pull. On expiry one last finalize closes
        # without the hold and names the collection failure
        # on the record — closing is honest there because
        # the teardown ends collection either way.
        hold_deadline = time.time() + int(env.get("VENUE_RUN_COLLECTION_HOLD_S", "900"))
        while result.get("state") == "collecting" and time.time() < hold_deadline:
            time.sleep(cadence)
            state2, _hold_error = read_reader(session, reader, poll_timeout)
            if state2 is not None:
                state = state2
            stamp_collector(rec, rec.get("caller"))
            rc, result = finalize_run(rec, job, session, remote_out, state, usage_before)
        if result.get("state") == "collecting":
            rc, result = finalize_run(rec, job, session, remote_out, state, usage_before, hold=False)
    if result.get("state") != "collecting":
        # finalize_run terminalized the record and its
        # result returns to the launching caller here —
        # the delivery is the consumption, payload
        # exit 1 included.
        stamp_consumption(
            rec,
            f"closed by venue-runner: {result.get('state') or rec.get('state')} verdict "
            f"from finalize delivered to the launching caller ({rec.get('caller')}) "
            "at the foreground poll",
            collector=rec.get("caller"))
        # The settle-time retirement (the transport
        # cure): a branch-route run consumed at this
        # delivery retires its branch in the same act
        # when no unconsumed run stands on it. Best-
        # effort around the delivery — a failure is a
        # finding on the result, never a broken close.
        try:
            from .results_lifecycle import retire_branch_at_settle

            retirement = retire_branch_at_settle(rec)
        except Exception as exc:  # noqa: BLE001 — the delivery stands; the cadence pass is the backstop
            retirement = {"action": "retire-failed", "error": f"{type(exc).__name__}: {exc}"}
        if retirement is not None:
            result["results_retirement"] = retirement
    print(json.dumps(result, indent=2))
    return rc

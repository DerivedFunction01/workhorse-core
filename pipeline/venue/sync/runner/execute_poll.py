#!/usr/bin/env python3
"""The foreground poll and finalize: the launch window's
tail (execute.py holds the window through the detached
return). Polls the confirmation reader on the job's
cadence until a completion signal, the absence-grace
"""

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
def _bucket_poll_and_finalize(rec, job, run_id, usage_before):
    """The bucket rendezvous' poll (venue-refresh Step
    5, challenge surviving form): completion, progress,
    and death detection read the bucket on the standing
    cadence — a direct marker get per pass, the
    heartbeat read feeding the write-off clock — and
    no per-run polling rides venue execs. The record
    settles from the bucket-side marker alone."""
    from . import bucket as _bucket_mod
    from .records_collector import bucket_heartbeat_stale, settle_from_bucket

    deadline = time.time() + timeout_s_of(job)
    cadence = job.get("checkpoint_pull_seconds", 300)
    backend = _bucket_mod.load_backend()
    marker = None
    while time.time() < deadline:
        marker = settle_from_bucket(rec, backend=backend)
        if marker is not None:
            break
        if bucket_heartbeat_stale(rec, backend):
            mark_terminal(
                rec, "failed",
                error="bucket rendezvous: the run's heartbeat is stale past the write-off clock and no marker stands — the run is written off on the bucket face")
            break
        time.sleep(cadence)
    if marker is None and rec.get("state") not in ("failed", "complete"):
        mark_terminal(
            rec, "failed",
            error="bucket rendezvous: no completion marker stood within the job's timeout — the run is written off on the bucket face")
    if marker is not None:
        exit_code = marker.get("exit_code")
        state = "complete" if exit_code == 0 else "failed"
        mark_terminal(rec, state, exit_code=exit_code, finished_at=marker.get("finished_at"))
    result = {"run_id": run_id, "state": rec.get("state"), "route": "bucket"}
    if rec.get("route_degradation"):
        result["route_degradation"] = rec["route_degradation"]
    stamp_consumption(
        rec,
        f"closed by venue-runner: {result['state']} verdict settled from the "
        f"bucket-side marker alone, delivered to the launching caller "
        f"({rec.get('caller')}) at the foreground poll",
        collector=rec.get("caller"))
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "complete" else 1


def poll_and_finalize(rec, job, session, run_id, remote_out, reader, usage_before):
    """Poll the launched job to its verdict and finalize
    it; see the module docstring."""
    if results_route(rec) == "bucket":
        # Bucket-declared Colab runs settle from the
        # bucket side: the through-session completion
        # poll does not run for them (deleted, not
        # dual-run), and no pull leg rides them.
        return _bucket_poll_and_finalize(rec, job, run_id, usage_before)
    deadline = time.time() + timeout_s_of(job)
    cadence = job.get("checkpoint_pull_seconds", 300)
    # A checkpoint poll that outlives its subprocess timeout
    # is a failed poll, not a dead poller (an
    # uncaught TimeoutExpired killed the poller mid-run and
    poll_timeout = int(env.get("VENUE_RUN_POLL_TIMEOUT_S", "300"))
    state = {}
    while time.time() < deadline:
        time.sleep(cadence)
        # A failed poll — subprocess timeout or unreadable
        # answer — is counted, not fatal (an
        # uncaught TimeoutExpired killed the poller and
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
        if rec.get("state") == "held" or job.get("held"):
            # Held-session poll form: the poll carries the
            # session's output stream and checkpoint
            # progress on the record, not a state-only read
            # — a poll that only reads state is reporting,
            # and reporting does not hold a session.
            rec["held_progress_units"] = done_units
            rec["held_output_tail"] = (state.get("job_log_tail") or [])[-20:]
            save_collector_evidence(rec, rec.get("caller"))
        if job.get("outputs") and results_route(rec) != "branch":
            pull_outputs(rec, job, session, remote_out, state)
            save_collector_evidence(rec, rec.get("caller"))
        log = state.get("heartbeat_tail") or []
        # The checkpoint exit_code leg mirrors --poll's: a
        # payload whose checkpoint is its last act while its
        # process lingers has already decided its outcome,
        if any("complete" in ln for ln in log) or (job.get("units") and done_units >= job["units"]) or state.get("exit_stamp") is not None or (state.get("checkpoint") or {}).get("exit_code") is not None:
            break
        if not state.get("job_pids") and not state.get("job_log_tail") and state.get("exit_stamp") is None and not state.get("checkpoint") and _launch_age_s(rec) > _absence_grace_s():
            # Total absence past the grace bound: no process,
            # no log, no checkpoint, no stamp — the launch
            # never landed (the confirmation read's one pass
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
        stamp_consumption(
            rec,
            f"closed by venue-runner: {result.get('state') or rec.get('state')} verdict "
            f"from finalize delivered to the launching caller ({rec.get('caller')}) "
            "at the foreground poll",
            collector=rec.get("caller"))
        # The settle-time retirement (the transport
        # cure): a branch-route run consumed at this
        # delivery retires its branch in the same act
        try:
            from .results_lifecycle import retire_branch_at_settle

            retirement = retire_branch_at_settle(rec)
        except Exception as exc:  # noqa: BLE001 — the delivery stands; the cadence pass is the backstop
            retirement = {"action": "retire-failed", "error": f"{type(exc).__name__}: {exc}"}
        if retirement is not None:
            result["results_retirement"] = retirement
    print(json.dumps(result, indent=2))
    return rc

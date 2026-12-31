#!/usr/bin/env python3
"""The local entry's --resume preparation (bin/venue-run's
re-drive form; census 1.4): the verdict half of a local
resume, decided before any launch work, under the claims
discipline the Colab form's resume path (dispatch.py)
"""

import json
import os


def _remote_pid_alive(seams, target, pid):
    """Whether pid lives on the venue, read over the
    entry's ssh binding: True / False from the probe's own
    answer, None when the read itself could not be carried
    """
    try:
        r = seams["ssh"](
            target,
            f"kill -0 {int(pid)} 2>/dev/null && echo alive || echo dead",
            timeout=30)
    except Exception:  # noqa: BLE001 — the read is the verdict's evidence
        return None
    if r.returncode != 0:
        return None
    out = r.stdout.decode(errors="replace").strip()
    if out == "alive":
        return True
    if out == "dead":
        return False
    return None


def _confirm_unconfirmed(rec, seams):
    """One footprint pass over a non-terminal record whose
    launch was never confirmed. Returns an exit decision,
    or None when the re-drive proceeds (a readable absence,
    """
    fail = seams["fail"]
    run_id = rec["run_id"]
    target = seams["record_target"](rec)
    if target is None:
        return {"action": "exit", "code": fail(
            f"run {run_id}: no local venue target resolves for its record — "
            "a resume cannot read the run's venue state")}
    adapter = seams["adapter"](repo=seams["repo"], venue=seams["local_venue"])
    verdict = adapter.confirm_launch(rec, target)
    kind = verdict.get("verdict")
    if kind == "unknown":
        return {"action": "exit", "code": fail(
            f"run {run_id}: the run's venue state could not be read — "
            "a resume never re-drives blind")}
    if kind == "exit":
        # The run finished on the venue while its record
        # stood unconfirmed: finalize from the container's
        # own reading (the reconcile's form) and report the
        reading = seams["local_venue"].read_run_state(
            seams["repo"], rec, target=target)
        if reading.get("reading") != "exit":
            return {"action": "exit", "code": fail(
                f"run {run_id}: the run's venue reads disagree "
                "(a launch pass read an exit, the run read did not) — "
                "a resume never re-drives blind")}
        state = seams["finalize_local_record"](rec, reading)
        print(json.dumps({"run_id": run_id, "state": state}))
        return {"action": "exit", "code": 0 if state == "complete" else 1}
    if kind == "footprint":
        pid = verdict.get("root_pid")
        if pid is not None:
            alive = _remote_pid_alive(seams, target, pid)
            if alive is None:
                return {"action": "exit", "code": fail(
                    f"run {run_id}: the run's venue state could not be read — "
                    "a resume never re-drives blind")}
            if alive:
                # The launch landed and its job still runs:
                # the record missed its confirmation, nothing
                # more. Stamp the confirmation the launch
                rec["launch_confirmed_at"] = seams["now"]()
                rec["root_pid"] = pid
                if rec.get("state") == "starting":
                    rec["state"] = "running"
                rec["last_evidence_at"] = seams["now"]()
                seams["save_record"](rec)
                print(json.dumps({
                    "run_id": run_id, "attached": True,
                    "state": rec["state"], "reason": "launch-confirmed",
                    "collect_via": "--poll"}))
                return {"action": "exit", "code": 0}
        # A footprint whose job is gone (or never stamped a
        # pid): the re-drive clears the prior launch's
        # artifacts and relaunches into the same run dir.
        return None
    # "absent": the launch never landed — the re-drive case.
    return None


def prepare_resume(job_name, run_id, seams) -> dict:
    """Decide a local --resume before any launch work.
    See the module docstring for the decision forms and
    the verdict order."""
    fail = seams["fail"]
    claims = seams["claims"]
    refusal = claims.option_like_refusal(None, run_id)
    if refusal is not None:
        return {"action": "exit", "code": fail(refusal)}
    rec = seams["load_run_record"](run_id)
    if rec is None:
        # No record stands under the id (absent, or torn
        # past reading): the fresh birth under the resume
        # id is the entry's, as on the Colab form.
        return {"action": "proceed", "record": None}
    if rec.get("venue") != "local":
        return {"action": "exit", "code": fail(
            f"run {run_id} belongs to venue {rec.get('venue')!r}, not the "
            "local venue — resume it on its own venue's runner")}
    if rec.get("job") != job_name:
        return {"action": "exit", "code": fail(
            f"run {run_id} is a run of job {rec.get('job')!r}, not "
            f"{job_name!r} — a resume names the run's own job")}
    attach = claims.attach_verdict(rec)
    if attach is not None:
        print(json.dumps({"run_id": run_id, **attach}))
        return {"action": "exit", "code": 0}
    held_child = False
    if rec.get("state") == "held":
        # The held exits (held-state plan, step 6;
        # Decision 3), composed by held.resume_outcome as
        # on the Colab form: the daemon child's fire
        environ = seams["environ"]
        daemon_id = environ.get("VENUE_RUN_ID") if environ.get("VENUE_RUN_DAEMON_CHILD") else None
        child = bool(daemon_id) and daemon_id == run_id
        kind, payload = seams["held"].resume_outcome(
            rec, seams["var_dir"], child=child,
            directive=environ.get("VENUE_RUN_HELD_EXIT"),
            now_epoch=seams["epoch"](), read_at=seams["now"]())
        if kind == "refuse":
            return {"action": "exit", "code": fail(payload)}
        if kind == "reheld":
            print(json.dumps(payload))
            return {"action": "exit", "code": 0}
        if kind == "terminal":
            return {"action": "terminal", "record": rec, "error": payload}
        rec = payload
        held_child = child
    if rec.get("state") == "complete":
        return {"action": "exit", "code": fail(
            f"run {run_id} is complete — a resume re-drives an unfinished "
            "run; a completed run has nothing to resume")}
    if rec.get("state") in ("starting", "running", "polling") \
            and not rec.get("launch_confirmed_at"):
        decided = _confirm_unconfirmed(rec, seams)
        if decided is not None:
            return decided
    # The re-drive stamps (see the module docstring).
    if rec.get("state") == "claiming":
        claims.stamp_takeover(rec)
    elif rec.get("state") == "failed" and rec.get("launch_lost") \
            and rec.get("daemon_child_pid") is not None:
        claims.stamp_takeover(rec)
    elif rec.get("daemon_child_pid") is not None:
        rec["daemon_child_pid"] = os.getpid()
    # A resurrected run announces its NEW terminal state
    # afresh: the sweep's orphan event is history, not
    # this run's outcome.
    rec.pop("terminal_event_state", None)
    rec.pop("terminal_event_at", None)
    # A run that already launched keeps its launched state
    # across a resume; a record that never launched
    # re-stamps "starting" as before. The entry's launch
    if rec.get("state") in ("polling", "running"):
        rec.update(resumed=True, resumed_at=seams["now"]())
    else:
        rec.update(state="starting", resumed=True, resumed_at=seams["now"]())
    seams["save_record"](rec)
    return {"action": "proceed", "record": rec, "held_child": held_child}

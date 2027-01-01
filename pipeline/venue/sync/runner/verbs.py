#!/usr/bin/env python3
"""The non-launch verbs: --poll (one bounded reconcile of a
launched run — a held run's poll is the hold's own read,
the held-state plan's row 6), --wait (a bounded wait over
the local record only), --stop (the operator stop: end a
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .claims import ManifestUnreadable, load_manifest
from .foundation import JOBS, REPO, RUNS, TOKEN, lease, mirror, now
from .manifest_shape import timeout_s_of
from .pull import finalize_run, normalize_manifest_outputs, pull_outputs, results_route
from .output_names import collected_outputs
from .reader import _absence_grace_s, _launch_age_s, read_reader, register_poll_failure, write_reader
from .records import TERMINAL_STATES, claim_first_save, collector_stale, is_shard_parent, load_run_record, mark_terminal, newest_record_for_job, save_collector_evidence, save_record, shard_set_state, stamp_collector, stamp_consumption, stamp_evidence
from .sweep import finalize_local_record, orphan_sweep
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
def plant_git_identity(session: str, repo_ref: str, tree: str, caller: "str | None") -> int:
    """The plant verb, beside the key plant: set the source
    repo's configured git identity repo-locally in a session
    tree formed outside the seed path (a key clone, a branch
    """
    from .foundation import colab, git_identity, repo_registry

    local_path = None
    if Path(repo_ref).expanduser().is_dir():
        local_path = str(Path(repo_ref).expanduser())
    else:
        try:
            registry = repo_registry.load_local_registry(REPO)
            _repo_id, entry = repo_registry.get_entry(registry, repo_ref)
            local_path = entry["local_path"]
        except (ValueError, KeyError) as exc:
            print(f"venue-run plant-git-identity: cannot resolve repo {repo_ref!r}: {exc}", file=sys.stderr)
            return 2
    identity = git_identity.repo_identity(local_path)
    if identity is None:
        print(f"venue-run plant-git-identity: no complete repo-local identity (user.name + user.email) configured at {local_path} — nothing planted", file=sys.stderr)
        return 2
    run_id = datetime.now(timezone.utc).strftime("plant-git-identity-%Y%m%dT%H%M%SZ")
    rec = {
        "run_id": run_id,
        "job": "plant-git-identity",
        "session": session,
        "caller": caller,
        "tree": tree,
        "repo": repo_ref,
        "local_path": local_path,
        "git_identity": identity,
        "state": "starting",
        "started_at": now(),
    }
    # Same claim as a job launch's first save: the plant id is
    # second-resolution too, and a parallel plant must suffix
    # rather than absorb the earlier plant's record.
    run_id = claim_first_save(rec)
    payload = REPO / "var" / f"plant-git-identity-{run_id}.py"
    payload.parent.mkdir(parents=True, exist_ok=True)
    payload.write_text(git_identity.plant_payload(tree, identity["name"], identity["email"]))
    try:
        r = colab("exec", "-s", session, "--timeout", "120", "-f", str(payload), timeout=150)
        verdict = git_identity.parse_plant_output(getattr(r, "stdout", "") or "")
    except Exception as exc:  # the exec itself failed: the record says so
        verdict = {"planted": False, "error": f"exec failed: {exc}"[:300]}
    rec["plant"] = verdict
    rec["state"] = "complete" if verdict and verdict.get("planted") else "failed"
    if rec["state"] != "complete" and not (verdict and verdict.get("error")):
        rec["error"] = "plant readback did not match the source identity"
    rec["finished_at"] = now()
    save_record(rec)
    print(json.dumps(rec, indent=2))
    return 0 if rec["state"] == "complete" else 1


def close_out_lease(rec: dict) -> None:
    """The terminal close-out for a run reconciled by --poll:
    what the foreground poller's finally does — release the job
    registration (finish_job no-ops when none matches) and
    """
    if lease.load_config(REPO).get("enabled"):
        lease.finish_job(REPO, rec["run_id"])
    mirror("capture")


def _parent_derivation(rec: dict) -> dict:
    """A shard parent's derivation over its shard records
    alone (records.shard_set_state): no channel use, so
    both the poll and the wait forms may read it."""
    shard_records = [
        load_run_record(run_id) if run_id else None
        for run_id in rec.get("shard_run_ids") or []
    ]
    return shard_set_state(shard_records)


def _settle_parent(rec: dict, derived: dict) -> dict:
    """Mark a shard parent terminal from its derivation
    the first time the set settles: a failed set's error
    names its first failed shard, and the full failed
    """
    from . import local_attach

    return local_attach.settle_parent(rec, derived, {
        "terminal_states": TERMINAL_STATES,
        "mark_terminal": mark_terminal,
        "now": now,
        "stamp_consumption": stamp_consumption,
        "caller": env.get("VENUE_CALLER"),
    })


def _attach_fail(msg: str, code: int = 2) -> int:
    print(f"venue-run: {msg}", file=sys.stderr)
    return code


def _local_attach_seams() -> dict:
    """The attach leaf's seams bound from this package's
    machinery: the binding the unified attach verbs route
    a local record through, whichever entry served the
    """
    from . import local_attach

    seams = {
        "fail": _attach_fail,
        "repo": REPO,
        "venue": lease.local_venue,
        "runs": RUNS,
        "terminal_states": TERMINAL_STATES,
        "load_run_record": load_run_record,
        "finalize_local_record": finalize_local_record,
        "newest_record_for_job": newest_record_for_job,
        "mark_terminal": mark_terminal,
        "now": now,
        "is_shard_parent": is_shard_parent,
        "shard_set_state": shard_set_state,
        "stamp_consumption": stamp_consumption,
        "stamp_evidence": stamp_evidence,
        "save_record": save_record,
        "caller": env.get("VENUE_CALLER"),
        "poll_shard": lambda shard: poll_run(shard["run_id"]),
    }
    seams["record_target"] = lambda rec: local_attach.record_target(rec, seams)
    seams["rederive"] = lambda rec, target: local_attach.rederive(rec, target, seams)
    seams["poll"] = lambda rec, target: local_attach.poll(rec, target, seams)
    seams["wait"] = lambda rec, target, max_s, timeout_s: local_attach.wait(rec, target, max_s, timeout_s, seams)
    seams["stop_run_tree"] = lambda rec, target: lease.local_venue.stop_run_tree(REPO, rec, target=target)
    seams["finalize_pull"] = lambda rec: _stop_finalize_pull(rec)
    seams["close_out"] = close_out_lease
    seams["stop_shard"] = lambda shard, reason: stop_run(shard["run_id"], reason=reason)
    return seams


def _stop_finalize_pull(rec: dict) -> None:
    """The stop settle's declared-output pull for a local
    record: local_pull.finalize_pull, the same leg the
    shared local finalize rides."""
    from . import local_pull

    local_pull.finalize_pull(rec)


def _poll_parent(rec: dict) -> int:
    """The --poll form for a shard-set parent: the core
    parent implementation (local_attach.attach_parent)
    with this package's seams — every live shard polled
    """
    from . import local_attach

    rc = local_attach.attach_parent(
        rec, {"poll": True, "wait": False, "max": None}, _local_attach_seams())
    if rc == 3:
        return 3
    after = load_run_record(rec["run_id"]) or rec
    if after.get("state") in TERMINAL_STATES:
        return 0 if after["state"] == "complete" else 1
    return rc


def poll_run(run_id: str, decline_hold: bool = False) -> int:
    """One bounded reconcile of a launched run (E5): orphan
    sweep, one reader exec, one pull, one record update — nothing
    here waits, so any caller (an agent, a scheduler job) can
    """
    rec = load_run_record(run_id)
    if rec is None:
        # The target may name a job rather than a run: its
        # newest run in the core record store is the
        # attach target (records.newest_record_for_job).
        rec = newest_record_for_job(run_id)
        if rec is not None:
            run_id = rec["run_id"]
    if rec is None:
        print(f"venue-run --poll: no run record at {RUNS / f'{run_id}.json'}", file=sys.stderr)
        return 2
    if is_shard_parent(rec) and rec.get("state") != "held":
        # A shard-set parent has no session of its own:
        # its poll is the derivation over its shards,
        # never the single-run channel path below. A
        return _poll_parent(rec)
    if rec.get("venue") == "local":
        # One core attach verb: a local record polls
        # through the local attach leg, whichever entry
        # served the invocation.
        from . import local_attach

        return local_attach.attach(
            {"poll": True, "wait": False, "max": None}, run_id, _local_attach_seams())
    if not TOKEN.exists() and not env.get("COLAB_BIN"):
        print("venue-run: STAGED — no colab login yet. Run ops/bootstrap_local.sh, then the one-time login (see README).", file=sys.stderr)
        return 2
    manifest_path = JOBS / str(rec.get("job")) / "job.json"
    if not manifest_path.exists():
        print(f"venue-run --poll: no job manifest at {manifest_path}", file=sys.stderr)
        return 2
    try:
        # The poll load executes nothing — it reads the
        # manifest of a run already launched, for its
        # outputs — so it opts out of the load's
        job = load_manifest(manifest_path, check_tracked_state=False)
    except ManifestUnreadable as exc:
        print(f"venue-run --poll: {exc}", file=sys.stderr)
        return 2
    # Same load-time normalization the launch performs, so a
    # mapped-outputs manifest polls and pulls by plain names.
    normalize_manifest_outputs(job)
    orphan_sweep()
    rec = load_run_record(run_id) or rec
    if rec.get("state") in TERMINAL_STATES:
        # The consumption stamp: this poll read a terminal
        # record and returns its verdict to the poll's
        # caller — that delivery is the consumption the
        stamp_consumption(
            rec,
            f"closed by venue-runner: terminal {rec['state']} verdict delivered to the "
            f"--poll caller ({env.get('VENUE_CALLER') or 'unnamed'}) — the poll "
            "read the settled record and returned its state",
            collector=env.get("VENUE_CALLER"))
        print(json.dumps({"run_id": run_id, "state": rec["state"]}, indent=2))
        return 0 if rec["state"] == "complete" else 1
    if rec.get("state") == "held":
        # The held read (held-state plan, row 6): a held
        # record was never launched — no launch_session,
        # no remote_out — so the channel path below would
        print(json.dumps({"run_id": run_id, "state": "held", "hold": rec.get("hold")}, indent=2))
        return 3
    # Collection routes by the launch record: the session the
    # launch landed on, not the record's current binding — a
    # resume that died mid-window re-stamps "session" with its
    session = rec.get("launch_session") or rec.get("session")
    remote_out = rec.get("remote_out")
    if not session or not remote_out:
        print(json.dumps({"run_id": run_id, "state": rec.get("state"), "error": "record predates launch (no session/remote_out); --resume relaunches it"}, indent=2))
        return 1
    reader = write_reader(run_id, remote_out, collected_outputs(job))
    poll_timeout = int(env.get("VENUE_RUN_POLL_TIMEOUT_S", "300"))
    state, poll_error = read_reader(session, reader, poll_timeout)
    if state is None:
        if register_poll_failure(rec, session, poll_error, collector=env.get("VENUE_CALLER")) == "failed":
            # The poll-failure bound terminalized the record
            # and this poll returns the verdict to its caller:
            # the delivery is the consumption.
            stamp_consumption(
                rec,
                f"closed by venue-runner: failed verdict (poll-failure bound reached) "
                f"delivered to the --poll caller ({env.get('VENUE_CALLER') or 'unnamed'})",
                collector=env.get("VENUE_CALLER"))
            close_out_lease(rec)
            print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
            return 1
        print(json.dumps({"run_id": run_id, "state": rec["state"], "collector_stale": collector_stale(rec)}, indent=2))
        return 3
    rec["poll_failures"] = 0
    done_units = (state.get("checkpoint") or {}).get("completed_units", 0)
    rec["last_checkpoint_units"] = done_units
    rec["last_evidence_at"] = now()
    save_collector_evidence(rec, env.get("VENUE_CALLER"))
    if job.get("outputs") and results_route(rec) != "branch":
        pull_outputs(rec, job, session, remote_out, state)
        save_collector_evidence(rec, env.get("VENUE_CALLER"))
    log = state.get("heartbeat_tail") or []
    # The checkpoint's exit_code is a terminal leg of its own:
    # finalize treats it as the authoritative outcome, and a
    # payload that writes its checkpoint as its last act while
    complete = any("complete" in ln for ln in log) or (job.get("units") and done_units >= job["units"]) or state.get("exit_stamp") is not None or (state.get("checkpoint") or {}).get("exit_code") is not None
    if not complete and not state.get("job_pids") and not state.get("job_log_tail") and state.get("exit_stamp") is None and not state.get("checkpoint") and _launch_age_s(rec) > _absence_grace_s():
        # Total absence past the grace bound: the launch never
        # landed, and the record closes as launch-lost instead
        # of reading "still running" forever (the
        mark_terminal(rec, "failed", launch_lost=True, error=f"no job footprint on {session} {_absence_grace_s()}s after launch: the launch never landed; relaunch with --resume {run_id} to retry")
        stamp_consumption(
            rec,
            f"closed by venue-runner: launch-lost failure delivered to the --poll caller "
            f"({env.get('VENUE_CALLER') or 'unnamed'}) — no job footprint on "
            f"{session} past the absence grace; the launch never landed",
            collector=env.get("VENUE_CALLER"))
        close_out_lease(rec)
        print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
        return 1
    if not complete and not state.get("job_pids") and state.get("job_log_tail"):
        # The launched process is gone with no completion signal:
        # the same death the poll loop fails on (see main).
        tail = "\n".join(state["job_log_tail"])
        mark_terminal(rec, "failed", error=(f"job exited before completing; remote log tail: {tail}")[-500:])
        stamp_consumption(
            rec,
            f"closed by venue-runner: exited-early failure delivered to the --poll caller "
            f"({env.get('VENUE_CALLER') or 'unnamed'}) — the launched process is "
            "gone with no completion signal; the remote log tail is on the record",
            collector=env.get("VENUE_CALLER"))
        close_out_lease(rec)
        print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
        return 1
    past_deadline = False
    try:
        past_deadline = time.time() >= datetime.fromisoformat(rec["started_at"]).timestamp() + timeout_s_of(job)
    except (KeyError, ValueError):
        past_deadline = False
    if complete or past_deadline:
        stamp_collector(rec, env.get("VENUE_CALLER"))
        rc, result = finalize_run(rec, job, session, remote_out, state, rec.get("usage_before"))
        if result.get("state") == "collecting" and decline_hold:
            rc, result = finalize_run(rec, job, session, remote_out, state, rec.get("usage_before"), hold=False)
        if result.get("state") == "collecting":
            # Not a close: outputs probed present remotely
            # failed to transfer on this pass, so the record
            # stays non-terminal (finalize saved it with the
            print(json.dumps(result, indent=2))
            return 3
        # finalize_run terminalized the record and its
        # result returns to this poll's caller — the
        # delivery is the consumption, payload exit 1
        stamp_consumption(
            rec,
            f"closed by venue-runner: {result.get('state') or rec.get('state')} verdict "
            f"from finalize delivered to the --poll caller "
            f"({env.get('VENUE_CALLER') or 'unnamed'})",
            collector=env.get("VENUE_CALLER"))
        close_out_lease(rec)
        print(json.dumps(result, indent=2))
        return rc
    print(json.dumps({"run_id": run_id, "state": rec["state"], "collector_stale": collector_stale(rec), "collector": rec.get("collector")}, indent=2))
    return 3


def _colab_stop_adapter():
    """The Colab adapter in the runner package's own
    construction form (the sweep's): the funnel's colab,
    this repo, the lease package."""
    from .colab_adapter import ColabAdapter
    from .foundation import colab

    return ColabAdapter(colab_fn=colab, repo=REPO, lease_pkg=lease)


def _stop_parent(rec: dict, reason: str | None) -> int:
    """The stop form for a shard-set parent: stop each
    non-terminal shard through its own kind's stop verb,
    then derive and settle the parent through the standing
    """
    for shard_id in rec.get("shard_run_ids") or []:
        shard = load_run_record(shard_id) if shard_id else None
        if shard is not None and shard.get("state") not in TERMINAL_STATES:
            stop_run(shard["run_id"], reason=reason)
    derived = _settle_parent(rec, _parent_derivation(rec))
    print(json.dumps({"run_id": rec["run_id"], "state": derived["state"], "shards": derived}, indent=2))
    if derived["state"] == "running":
        return 3
    return 0 if derived["state"] == "complete" else 1


def stop_run(run_id: str, reason: str | None = None) -> int:
    """The operator stop: end a launched run's venue-side
    execution and settle its record. Resolution mirrors
    poll_run (a run id, or a job name's newest run). Each
    """
    from . import local_attach

    rec = load_run_record(run_id)
    if rec is None:
        rec = newest_record_for_job(run_id)
        if rec is not None:
            run_id = rec["run_id"]
    if rec is None:
        print(f"venue-run --stop: no run record for {run_id}", file=sys.stderr)
        return 2
    if is_shard_parent(rec) and rec.get("state") != "held":
        return _stop_parent(rec, reason)
    if rec.get("venue") == "local":
        return local_attach.attach(
            {"poll": False, "wait": False, "stop": True, "max": None, "reason": reason},
            run_id, _local_attach_seams())
    if rec.get("state") in TERMINAL_STATES:
        print(json.dumps({"run_id": run_id, "state": rec["state"]}, indent=2))
        return 0 if rec["state"] == "complete" else 1
    if rec.get("state") == "held":
        print(f"venue-run --stop: run {run_id} is held — it was never launched; nothing to stop", file=sys.stderr)
        return 2
    adapter = _colab_stop_adapter()
    verdict = adapter.stop_run(rec)
    if not verdict.get("stopped"):
        print(json.dumps({"run_id": run_id, "state": rec.get("state"), "stopped": False,
                          "form": verdict.get("form"), "detail": verdict.get("detail", "")}, indent=2))
        return 3
    poll_run(run_id)
    rec = load_run_record(run_id) or rec
    if rec.get("state") in TERMINAL_STATES:
        return 0 if rec["state"] == "complete" else 1
    settled = local_attach.settle_stopped(rec, verdict.get("form") or "session-stop", reason, {
        "mark_terminal": mark_terminal,
        "stamp_consumption": stamp_consumption,
        "now": now,
        "caller": env.get("VENUE_CALLER"),
        "close_out": close_out_lease,
    })
    print(json.dumps({"run_id": run_id, **settled, "form": verdict.get("form")}, indent=2))
    return 1


def wait_run(run_id: str, max_seconds: int) -> int:
    """A bounded wait over the LOCAL run record only (E13): zero
    channel use — no CLI call, no lease read — so waiting never
    becomes the polling loop it replaces. The loop is the
    """
    from . import local_attach

    rec = load_run_record(run_id)
    if rec is None:
        rec = newest_record_for_job(run_id)
        if rec is not None:
            run_id = rec["run_id"]
    if rec is None:
        print(f"venue-run --wait: no run record for {run_id}", file=sys.stderr)
        return 2
    if rec.get("venue") == "local":
        return local_attach.attach(
            {"poll": False, "wait": True, "max": max_seconds}, run_id, _local_attach_seams())

    def cycle(current: dict, seams: dict):
        if is_shard_parent(current):
            # A parent's wait reads the derivation over its
            # shard records (still zero channel use — the
            # wait contract): the parent settles here when
            derived = _settle_parent(current, _parent_derivation(current))
            if derived["state"] != "running":
                return (0 if derived["state"] == "complete" else 1), {
                    "run_id": run_id, "state": derived["state"],
                    "shards": derived}, 2
            return None
        state = current.get("state")
        if state == "complete":
            return 0, {"run_id": run_id, "state": state}, None
        if state in ("failed", "orphaned"):
            return 1, {"run_id": run_id, "state": state}, None
        return None

    def bound_out(current: dict):
        if is_shard_parent(current):
            derived = _parent_derivation(current)
            return {"run_id": run_id, "state": "running", "shards": derived}, 2
        return {
            "run_id": run_id, "state": current.get("state"),
            "collector_stale": collector_stale(current),
            "collector": current.get("collector")}, None

    seams = {"load_run_record": load_run_record, "fail": _attach_fail}
    return local_attach.wait_loop(run_id, max_seconds, seams, cycle, bound_out, poll_s=2)

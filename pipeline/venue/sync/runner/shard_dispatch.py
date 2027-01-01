"""The shard set's submission form: compose one job into
a SET of solo runs under one parent record, so a long job
fails — and re-fires — at shard granularity.
The form's trigger is the venue's fragility class, never
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
import importlib.util as _env_importlib
_env_spec = _env_importlib.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env_home = _env_importlib.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)



def _claimed_run_id(stdout: str) -> "str | None":
    """The run id a detached solo dispatch printed: the
    last JSON object in its stdout carrying a run_id."""
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict) and parsed.get("run_id"):
            return parsed["run_id"]
    # The dispatch prints one pretty JSON object; fall back
    # to a whole-output parse for shapes the line scan
    # cannot see.
    try:
        parsed = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(parsed, dict) and parsed.get("run_id"):
        return parsed["run_id"]
    return None


def _fire_shard(job_name, index, count, parent_id, flags, seams):
    """One shard's solo fire. Returns (run_id, None) on a
    confirmed detached launch, (None, error) otherwise."""
    env = dict(env_home.mapping())
    env["VENUE_SHARD_PARENT"] = parent_id
    env["VENUE_SHARD_INDEX"] = str(index)
    env["VENUE_SHARD_COUNT"] = str(count)
    argv = [sys.executable, str(seams["bin_path"]), job_name, "--detach"]
    if flags.get("caller"):
        argv += ["--caller", flags["caller"]]
    try:
        proc = subprocess.run(
            argv, env=env, capture_output=True, text=True,
            timeout=tunables.value("shard_fire_timeout_s"))
    except subprocess.TimeoutExpired:
        return None, f"shard {index}: dispatch timed out at {tunables.value("shard_fire_timeout_s")}s"
    run_id = _claimed_run_id(proc.stdout)
    if proc.returncode != 0 or run_id is None:
        tail = (proc.stderr or proc.stdout).strip()[-300:]
        return None, f"shard {index}: dispatch failed (exit {proc.returncode}): {tail}"
    return run_id, None


def _new_parent(job_name, count, flags, seams):
    """Claim the parent record and return it (its run_id
    claimed atomically through the record machinery, so
    two sets submitted in the same second never share a
    """
    run_id = f"{job_name}-shardset-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    rec = {
        "run_id": run_id,
        "job": job_name,
        "caller": flags.get("caller") or seams["caller_env"],
        "venue": seams["venue_kind"],
        "state": "starting",
        "started_at": seams["now"](),
    }
    seams["stamp_parent"](rec, [None] * count)
    seams["claim_first_save"](rec)
    return rec


def dispatch(job_name, flags, seams) -> int:
    """The --shards dispatch, routed from bin/venue-run's
    main with the entry's seams. Exit codes mirror the
    solo dispatch: 2 for a defective declaration, 1 for a
    """
    fail = seams["fail"]
    if flags.get("refire") is not None:
        return refire(job_name, flags["refire"], flags, seams)
    raw = flags.get("shards")
    try:
        count = int(raw)
    except (TypeError, ValueError):
        return fail(f"--shards must name a set size, got {raw!r}")
    if count < 1:
        return fail(f"--shards must name a set size of at least 1, got {count}")
    # Granularity is the caller's pricing, never the
    # machinery's: sharding is conditional on the venue's
    # failure horizon against the job's duration, so the
    history = seams["failure_history"](job_name, seams["venue_kind"])
    if (
        seams["venue_fragility"](seams["venue_kind"]) != "fragile"
        and history.get("history_class") != "fragile"
    ):
        return fail(
            f"venue class {seams['venue_kind']!r} is persistent and its failure history for this job family reads {history.get('history_class')!r} — the shard-set form prices fragile work only; fire the job whole through the solo form")
    manifest_path = seams["jobs_dir"] / job_name / "job.json"
    if not manifest_path.exists():
        return fail(f"no job manifest at {manifest_path}")
    try:
        seams["load_manifest"](manifest_path)
    except seams["manifest_unreadable"] as exc:
        # A job the load's dispatch-state guards refuse
        # (a diverged tracked job, an unsealed plaintext
        # job) refuses under its own name, not the
        if getattr(exc, "diverged", None) or getattr(exc, "unsealed", None):
            return fail(f"job {job_name}: {exc}")
        return fail(f"no job manifest at {manifest_path}")
    parent = _new_parent(job_name, count, flags, seams)
    # The parent carries its pricing evidence: the
    # failure-history reading the set's granularity was
    # declared against, so the price is auditable from
    parent["pricing_history"] = history
    seams["save_record"](parent)
    run_ids = []
    errors = []
    for index in range(count):
        run_id, error = _fire_shard(
            job_name, index, count, parent["run_id"], flags, seams)
        run_ids.append(run_id)
        if error is not None:
            errors.append(error)
    seams["stamp_parent"](parent, run_ids)
    if errors:
        parent["shard_launch_errors"] = errors
        seams["mark_terminal"](
            parent, "failed",
            error=f"{len(errors)} of {count} shards failed to launch",
            finished_at=seams["now"]())
        print(json.dumps(
            {"run_id": parent["run_id"], "state": "failed",
             "shard_run_ids": run_ids, "errors": errors}, indent=2))
        return 1
    parent.update(state="running")
    seams["save_record"](parent)
    print(json.dumps(
        {"run_id": parent["run_id"], "state": "running",
         "shard_run_ids": run_ids, "shard_count": count,
         "failure_history": history}, indent=2))
    return 0


def refire(job_name, parent_id, flags, seams) -> int:
    """The --refire dispatch: re-fire only the parent's
    incomplete shards (missing record, or terminal and not
    complete). Complete and running shards keep their runs;
    """
    fail = seams["fail"]
    parent = seams["load_run_record"](parent_id)
    if parent is None:
        return fail(f"no run record at {parent_id}")
    if not seams["is_shard_parent"](parent):
        return fail(f"run {parent_id} is not a shard-set parent")
    if parent.get("job") != job_name:
        return fail(
            f"shard set {parent_id} belongs to job {parent.get('job')!r}, not {job_name!r}")
    count = int(parent.get("shard_count") or len(parent["shard_run_ids"]))
    run_ids = list(parent["shard_run_ids"])
    refired = []
    errors = []
    for index in range(count):
        run_id = run_ids[index] if index < len(run_ids) else None
        rec = seams["load_run_record"](run_id) if run_id else None
        if rec is not None:
            if rec.get("state") == "complete":
                continue
            if rec.get("state") not in seams["terminal_states"]:
                continue
        new_id, error = _fire_shard(
            job_name, index, count, parent_id, flags, seams)
        if error is not None:
            errors.append(error)
            continue
        run_ids[index] = new_id
        refired.append({"shard_index": index, "run_id": new_id})
    if errors:
        print(json.dumps(
            {"run_id": parent_id, "state": parent.get("state"),
             "refired": refired, "errors": errors}, indent=2))
        return 1
    if not refired:
        print(json.dumps(
            {"run_id": parent_id, "state": parent.get("state"),
             "refired": [], "note": "no incomplete shards — nothing to re-fire"},
            indent=2))
        return 0
    seams["stamp_parent"](parent, run_ids)
    parent.update(state="running")
    parent.pop("finished_at", None)
    parent.pop("error", None)
    parent.pop("terminal_event_state", None)
    parent.pop("terminal_event_at", None)
    parent["refires"] = int(parent.get("refires") or 0) + 1
    parent["last_refire_at"] = seams["now"]()
    seams["save_record"](parent)
    print(json.dumps(
        {"run_id": parent_id, "state": "running", "refired": refired},
        indent=2))
    return 0


def build_local_seams(p: dict) -> dict:
    """The seams the dispatch consumes on the local entry,
    built from that entry's primitives (its manifest
    loader, the record machinery, its own path for the
    """
    return {
        "fail": p["fail"],
        "jobs_dir": p["jobs_dir"],
        "repo": p["repo"],
        "bin_path": p["bin_path"],
        "load_manifest": p["load_manifest"],
        "manifest_unreadable": p["manifest_unreadable"],
        "save_record": p["save_record"],
        "claim_first_save": p["claim_first_save"],
        "mark_terminal": p["mark_terminal"],
        "load_run_record": p["load_run_record"],
        "stamp_parent": p["stamp_parent"],
        "is_shard_parent": p["is_shard_parent"],
        "terminal_states": p["terminal_states"],
        "venue_kind": "local",
        "venue_fragility": p["venue_fragility"],
        "failure_history": p["failure_history"],
        "now": p["now"],
        "caller_env": p["caller_env"],
    }

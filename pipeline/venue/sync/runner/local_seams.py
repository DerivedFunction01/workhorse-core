#!/usr/bin/env python3
"""The local entry's seam dictionaries: the bindings the
attach, birth, surrogate, and resume leaves consume,
assembled from the entry module's globals at call time.
Leafed out of bin/venue-run along the seam-builder seam;
each function takes the entry's globals dict, so a
patched global in the entry is the binding the leaf
receives — the entry keeps one-line wrappers under its
own names (_attach_seams, _birth_seams, and the rest).
"""

import os
import sys
import time
from pathlib import Path
import importlib.util as _env_importlib
_env_spec = _env_importlib.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = _env_importlib.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)


def _job_records():
    """The attach leaf's database-form enumeration: the
    wrapper's for-job query, bound only under the
    database backend (the glob form stands otherwise)."""
    import importlib
    store = importlib.import_module("runner.records_store")
    if store.backend() != "db":
        return None
    return lambda job: store.default_store().for_jobs_newest_first([job])


def attach_seams(g) -> dict:
    return {
        "fail": g["_fail"],
        "repo": g["REPO"],
        "venue": g["local_venue"],
        "runs": g["RUNS"],
        "job_records": _job_records(),
        "terminal_states": g["TERMINAL_STATES"],
        "load_run_record": g["load_run_record"],
        "finalize_local_record": g["finalize_local_record"],
        "newest_record_for_job": g["_newest_record_for_job"],
        "record_target": g["_record_target"],
        "rederive": g["_rederive"],
        "checkpoint_pull": g["local_pull"].checkpoint_pull,
        "poll": g["_poll"],
        "wait": g["_wait"],
        "is_shard_parent": g["is_shard_parent"],
        "shard_set_state": g["shard_set_state"],
        "mark_terminal": g["mark_terminal"],
        "stamp_consumption": g["stamp_consumption"],
        "stamp_evidence": g["stamp_evidence"],
        "save_record": g["save_record"],
        "caller": env.get("VENUE_CALLER"),
        "now": g["now"],
        "stop_run_tree": lambda rec, target: g["local_venue"].stop_run_tree(g["REPO"], rec, target=target),
        "finalize_pull": g["local_pull"].finalize_pull,
        "close_out": g["close_out_lease"],
    }


def birth_seams(g) -> dict:
    """The seams the birth leaf (sync/runner/local_birth.py)
    consumes, bound from the entry's globals at call time."""
    return {
        "claims": g["claims"],
        "manifest_shape": g["manifest_shape"],
        "venue_actuate": g["venue_actuate"],
        "held": g["held"], "placement": g["placement"],
        "var_dir": Path(env.get("VENUE_RUNNER_VAR", g["REPO"] / "var")),
        "runs_dir": g["RUNS"],
        "save_record": g["save_record"],
        "live_share_workers": g["live_share_workers"],
        "live_share_census": g["live_share_census"],
        "claim_first_save": g["claim_first_save"],
        "mark_terminal": g["mark_terminal"],
        "stamp_consumption": g["stamp_consumption"],
        "now": g["now"],
        "environ": env.mapping(),
        "epoch": time.time,
    }


def surrogate_seams(g) -> dict:
    """The seams the surrogate staging leaf (sync/runner/
    local_surrogate.py) consumes, bound at call time."""
    return {
        "repo": g["REPO"],
        "bridge": g["surrogate_bridge"],
        "venue": g["local_venue"],
        "ssh": g["_ssh"],
    }


def resume_seams(g) -> dict:
    """The seams the resume leaf (sync/runner/
    local_resume.py) consumes, bound at call time."""
    return {
        "fail": g["_fail"],
        "repo": g["REPO"],
        "claims": g["claims"],
        "held": g["held"],
        "var_dir": Path(env.get("VENUE_RUNNER_VAR", g["REPO"] / "var")),
        "local_venue": g["local_venue"],
        "adapter": g["local_adapter"].LocalAdapter,
        "ssh": g["_ssh"],
        "load_run_record": g["load_run_record"],
        "save_record": g["save_record"],
        "finalize_local_record": g["finalize_local_record"],
        "record_target": g["_record_target"],
        "now": g["now"],
        "environ": env.mapping(), "epoch": time.time,
    }


def seal_seams(g) -> dict:
    return {
        "fail": g["_fail"],
        "jobs_dir": g["JOBS"],
        "repo": g["REPO"],
        "sealed": g["sealed"],
        "now": g["now"],
    }


def envelope_seams(g) -> dict:
    return {
        "fail": g["_fail"],
        "envelope": g["envelope"],
        "jobs_dir": g["JOBS"],
        "repo": g["REPO"],
        "load_manifest": g["load_manifest"],
        "manifest_unreadable": g["ManifestUnreadable"],
        "preflight_error": g["preflight_error"],
        "results_error": g["results_form"].results_error,
        "staged_uploads": g["manifest_shape"].staged_uploads,
        "heartbeat_of": g["manifest_shape"].heartbeat_of,
        "heartbeat_max_age_of": g["manifest_shape"].heartbeat_max_age_of,
        "lease": g["lease"],
        "sealed": g["sealed"],
        "save_record": g["save_record"],
        "claim_first_save": g["claim_first_save"],
        "mark_terminal": g["mark_terminal"],
        "now": g["now"],
        "record_target": g["_record_target"],
        "ensure_transport": g["local_venue"].ensure_transport,
        "ssh": g["_ssh"],
        "launch_step": g["_launch_step"],
        "wait": g["_wait"],
        "caller_env": os.environ.get("VENUE_CALLER"),
    }


def shard_seams(g) -> dict:
    return g["shard_dispatch"].build_local_seams({
        "fail": g["_fail"],
        "jobs_dir": g["JOBS"],
        "repo": g["REPO"],
        "bin_path": Path(g["__file__"]).resolve(),
        "load_manifest": g["load_manifest"],
        "manifest_unreadable": g["ManifestUnreadable"],
        "save_record": g["save_record"],
        "claim_first_save": g["claim_first_save"],
        "mark_terminal": g["mark_terminal"],
        "load_run_record": g["load_run_record"],
        "stamp_parent": g["stamp_parent"],
        "is_shard_parent": g["is_shard_parent"],
        "terminal_states": g["TERMINAL_STATES"],
        "venue_fragility": g["venue_fragility"],
        "failure_history": lambda job, venue: g["store_failure_history"](job=job, venue=venue),
        "now": g["now"],
        "caller_env": os.environ.get("VENUE_CALLER"),
    })


def dispatch_seams(g, db_iter) -> dict:
    return {
        "local_jobs": g["JOBS"],
        "colab_jobs": g["COLAB_JOBS"],
        "runs": g["RUNS"],
        "load_run_record": g["load_run_record"],
        "iter_records": db_iter,
    }

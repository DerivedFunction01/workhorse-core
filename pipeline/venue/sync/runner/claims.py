#!/usr/bin/env python3
"""Single-flight claims: one run id, one execution.
The twin-execution root: a daemonized fire's claim landed
AFTER the parent's
bounded wait had already declared it dead, and a lane
"""

import json
import os
import posixpath
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone

from .foundation import REPO, RUNS, env, epoch, now
from .manifest_form import form_error as _manifest_form_error, inject_form_defaults
from .manifest_shape import catalog_for_repo, catalog_shape_error, form_local_entries, manifest_base, manifest_entry_path, normalize_manifest, parse_transport, preflight_error, script_verdict_for, seal_entry_for
from .results_form import results_error as _results_declared_error
from .placement_preclaim import preclaim_refusal
from .records import claim_first_save, load_run_record, mark_terminal, save_record, venue_write_off_s
from .results_preclaim import results_preclaim_error
from .union_form import union_form as _union_form

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

from . import claims_manifest as _claims_manifest
from .claims_manifest import JobDiverged, JobUnsealed, ManifestUnreadable, diverged_job_files, load_manifest, unsealed_job_files

_claims_manifest.REPO = REPO

def option_like_refusal(job_name, resume) -> "str | None":
    """The refusal message for an option-like job name or
    resume id, or None when both names are clean. A token
    beginning with "-" in a name position is a flag consumed
    """
    if isinstance(job_name, str) and job_name.startswith("-"):
        return f"refusing option-like job name {job_name!r}: a flag was consumed as the job name"
    if isinstance(resume, str) and resume.startswith("-"):
        return f"refusing option-like run id {resume!r} for --resume: a flag was consumed as the run id"
    return None


def pid_alive(pid) -> bool:
    """True when pid names a live process. A pid we cannot
    signal for permission still exists; a missing or malformed
    pid is not evidence of life."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def pre_claim(job_name: str, run_id: str, shape_id, caller, venue=None) -> dict:
    """The daemonize parent's first save: claim the minted id
    in the claiming state and return the record as claimed
    (its run_id carries any collision suffix). Raises on a
    """
    born = now()
    deadline = datetime.now(timezone.utc) + timedelta(seconds=tunables.value("claim_deadline_s"))
    # Claim-to-advance binding (consolidation C2): the claim also carries
    # its launch-confirmation deadline, priced from the venue type's
    # write-off clock; claims_expire is its settle.
    advance = datetime.now(timezone.utc) + timedelta(seconds=venue_write_off_s(venue))
    rec = {
        "run_id": run_id,
        "job": job_name,
        "shape": shape_id,
        "state": "claiming",
        "started_at": born,
        "resumed": False,
        "claim_by": "daemonize-parent",
        "birth_form": "daemonize",
        "claim_deadline": deadline.isoformat(),
        "advance_deadline": advance.isoformat(),
        "advance_deadline_s": venue_write_off_s(venue),
    }
    if caller:
        rec["caller"] = caller
    if venue:
        rec["venue"] = venue
    claim_first_save(rec)
    return rec


def claim_lost(rec: dict) -> bool:
    """A claiming record is decidable as lost only when its
    deadline has passed AND its child pid is provably dead.
    Either fact alone leaves the claim undecided — a slow
    """
    if rec.get("state") != "claiming":
        return False
    deadline = epoch(rec.get("claim_deadline"))
    if deadline is None or time.time() <= deadline:
        return False
    return not pid_alive(rec.get("daemon_child_pid"))


def daemon_orphan(rec: dict) -> bool:
    """A daemonized launch whose driver is decidable as dead
    before its launch began: the record carries
    its daemon child's pid as the driver stamp, the launch
    """
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return False
    if rec.get("daemon_child_pid") is None:
        return False
    if rec.get("state") == "claiming":
        return claim_lost(rec)
    return not pid_alive(rec.get("daemon_child_pid"))


def attach_verdict(rec: dict):
    """None when a resume may proceed (terminal record, a
    decidable-lost claim, or an unconfirmed non-terminal
    record — the re-drive case); otherwise a dict describing
    """
    state = rec.get("state")
    if state == "claiming":
        if claim_lost(rec):
            return None
        return {"attached": True, "state": state, "reason": "claim-outstanding"}
    if state in ("starting", "running", "polling") and rec.get("launch_confirmed_at"):
        return {"attached": True, "state": state, "reason": "launch-confirmed", "collect_via": "--poll"}
    return None


def spawn_daemon(job_name: str, args: list, manifest_path, venue=None) -> tuple[str, str]:
    """The daemonize parent's act: pre-claim the minted id,
    spawn the child in its own session with stdio on the run's
    daemon log, stamp the child's pid onto the claim, and
    """
    job = load_manifest(manifest_path)
    seal_entry = seal_entry_for(job_name, REPO)
    if seal_entry is not None or _union_form(args):
        form_local_entries(
            job, Path(manifest_path).parent, sealed=seal_entry is not None
        )
    transport = parse_transport(job)
    pin_err = results_preclaim_error(job, args, transport, repo=REPO)
    script = job.get("script")
    script_path = manifest_entry_path(job, script, venue_root=REPO) if isinstance(script, str) and script else None
    if seal_entry is not None and isinstance(script, str) and script:
        script_path = Path(manifest_path).parent / (Path(script).name + ".sealed")
    # Job-form admission, in the attached pass's own order
    # (dispatch's admission): the form contract's defaults
    # are injected first, then its verdict enters the
    inject_form_defaults(job)
    shape_err = preflight_error(
        job,
        script_path=script_path,
        uploads_base=manifest_base(job, REPO),
        catalog_error=catalog_shape_error(job, catalog_for_repo(REPO)),
        results_error=_results_declared_error(job),
        shape_error=script_verdict_for(job),
        pin_error=pin_err,
        form_error=None if job.get("venue") == "local" else _manifest_form_error(job, job_name),
        sealed_files={f["name"] for f in seal_entry["files"]} if seal_entry else (),
    )
    if shape_err:
        raise ValueError(f"job manifest {manifest_path}: {shape_err}")
    # Repeat-failure leg (repeatcheck.dispatch_gate): a
    # daemonized fire is claimed by this parent BEFORE the
    # child exists, so the conviction check runs here —
    from . import repeatcheck as _repeatcheck
    from .foundation import lease as _lease

    _extra_args = []
    _repeat_override = None
    for _i, _a in enumerate(args):
        if _a == "--":
            # Everything after -- is the job's own argv
            # (dispatch's extraction idiom).
            _extra_args = args[_i + 1:]
            break
        if _a == "--repeat-override" and _i + 1 < len(args):
            # The fire's presented override (dispatch's own
            # extraction): the parent's gate below must
            # receive it — without the forward, the flag
            _repeat_override = args[_i + 1]
    _repeat_block = None
    if _lease is not None:
        _cfg = _lease.load_config(REPO)
        if isinstance(_cfg, dict):
            _repeat_block = _cfg.get("repeat_refusal")
    _candidate = {**job, "extra_args": _extra_args}
    if seal_entry is not None:
        _candidate["seal"] = {"hash": _repeatcheck.seal_identity(seal_entry)}
    _verdict, _override, _refusal = _repeatcheck.dispatch_gate(
        job_name,
        _candidate,
        runs_dir=RUNS,
        config=_repeat_block if isinstance(_repeat_block, dict) else None,
        target_venue=venue,
        override_reason=_repeat_override,
    )
    if _refusal is not None:
        raise ValueError(_refusal)
    # Placement and channel, composed before the claim on
    # dispatch's own terms (placement_preclaim): a
    # refusal-grade verdict met in the child strands this
    refusal = preclaim_refusal(job_name, args, repo=REPO, runs_dir=RUNS, venue=venue)
    if refusal is not None:
        raise ValueError(refusal)
    minted = f"{job_name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    # The claim carries the firing caller's identity:
    # resolved here, from the invocation's own claim
    # (the --caller flag, else $VENUE_CALLER), in the
    _caller_raw = None
    for _i, _a in enumerate(args):
        if _a == "--":
            break
        if _a == "--caller" and _i + 1 < len(args):
            _caller_raw = args[_i + 1]
    _caller = _lease.resolve_caller(REPO, flag=_caller_raw, env=env.get("VENUE_CALLER"))
    rec = pre_claim(job_name, minted, None, _caller, venue=venue)
    claimed = rec["run_id"]
    log_path = RUNS.parent / f"{claimed}.daemon.log"
    child_env = dict(env.mapping())
    child_env["VENUE_RUN_ID"] = claimed
    child_env["VENUE_RUN_DAEMON_CHILD"] = "1"
    child_args = [a for a in args if a != "--daemonize"]
    with open(log_path, "w") as log_fh:
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "bin" / "venue-run"), *child_args],
            stdout=log_fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True, cwd=str(REPO), env=child_env)
    rec["daemon_child_pid"] = proc.pid
    _stamp_birth_boot(rec)
    save_record(rec)
    return claimed, str(log_path)


def adopt(run_id: str, shape_id):
    """A daemonized child adopts its parent's pre-claim:
    the record moved to "starting", or None when no
    pre-claim stands (the caller claims for itself, as a
    """
    prior = load_run_record(run_id)
    if prior is None or prior.get("state") != "claiming" or prior.get("claim_by") != "daemonize-parent":
        return None
    prior.update(state="starting", claim_adopted_at=now())
    prior.setdefault("shape", shape_id)
    return prior


def adopt_held(run_id: str):
    """A held fire's child adopts the held record its
    parent verified (held-state plan, step 2): returns the
    record standing held, or None when no held record
    """
    prior = load_run_record(run_id)
    if prior is None or prior.get("state") != "held":
        return None
    return prior


def _stamp_birth_boot(rec: dict) -> None:
    """Stamp the record with its daemon driver's birth boot
    (the environment-kill face of the daemon-orphan settle):
    the one stamp both driver births write — spawn_daemon
    """
    from .foundation import boot_id

    if (boot := boot_id()) is not None:
        rec["daemon_boot_id"] = boot


def stamp_takeover(rec: dict) -> None:
    """Mark a resume's takeover of a decidable-lost claim, so
    the record carries both claims' facts. The driver stamp
    moves to the taking-over process: daemon_child_pid names
    """
    rec.update(claim_takeover_at=now(), claim_takeover_from=rec.get("daemon_child_pid"))
    rec["daemon_child_pid"] = os.getpid()
    _stamp_birth_boot(rec)


# The daemon-orphan settle and its closing pass live in
# driver_face, with the driver face they read (the
# corroboration the pid verdict alone never carried);
from .driver_face import settle_daemon_orphan, settle_daemon_orphans  # noqa: E402,F401

from .claims_expire import claim_advance_expired, settle_expired_claim, settle_expired_claims  # noqa: E402,F401 — claim-to-advance expiry, leafed along the driver_face seam

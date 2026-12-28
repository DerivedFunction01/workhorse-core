#!/usr/bin/env python3
"""Single-flight claims: one run id, one execution.

The twin-execution root (diagnosed from the Steam battery
record): a daemonized fire's claim landed AFTER the parent's
bounded wait had already declared it dead, and a lane
resuming the "dead" id relaunched it — two executions sharing
one run id and every piece of fixed per-mode session state
the payload keyed on it. The cure removes both faces:

- The daemonize PARENT claims the record itself, before it
  spawns the child, in a dedicated "claiming" state carrying
  a claim deadline. The record is pollable from the instant
  the parent prints the id — no window in which a launched
  run has no record, no "unconfirmed" verdict to misread as
  dead. The child ADOPTS its pre-claimed record instead.
- A resume keys on state. A record whose execution may still
  be alive — a claiming record whose loss is not decidable,
  or any non-terminal record whose launch was confirmed — is
  ATTACHED (the resume reports the live state and exits),
  never relaunched. A takeover is permitted only when the
  claim is decidable as lost: the deadline has passed AND
  the claimed child pid is provably dead. The takeover
  stamps itself, so the history shows both claims.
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
from .manifest_shape import form_local_entries, manifest_base, manifest_entry_path, normalize_manifest, parse_transport, preflight_error, script_verdict_for, seal_entry_for
from .placement_preclaim import preclaim_refusal
from .records import claim_first_save, load_run_record, mark_terminal, save_record, venue_write_off_s
from .results_preclaim import results_preclaim_error
from .union_form import union_form as _union_form

CLAIM_DEADLINE_S = 180

from . import claims_manifest as _claims_manifest
from .claims_manifest import JobDiverged, JobUnsealed, ManifestUnreadable, diverged_job_files, load_manifest, unsealed_job_files

_claims_manifest.REPO = REPO

def option_like_refusal(job_name, resume) -> "str | None":
    """The refusal message for an option-like job name or
    resume id, or None when both names are clean. A token
    beginning with "-" in a name position is a flag consumed
    as a value by a misparsed invocation — `--resume
    --detach` claimed a run record named --detach, and a
    --session record stood beside it (both
    quarantined by hand after days in results/runs/) — so
    the refusal fires at parse, before any record is
    written: no launch may claim an id that parses as an
    option, at creation or at resume."""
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
    failed claim — the parent then spawns nothing.

    The venue, when the parent passes one, is the kind its
    manifest resolution decided (entry_dispatch.resolve_job):
    it is stamped here because the record machinery's own
    default is this package's kind (records._prepare's
    setdefault over the lease foundation's VENUE) — a local
    job's daemonize claim stood stamped "colab" that way
    (the peel4 specimen)."""
    born = now()
    deadline = datetime.now(timezone.utc) + timedelta(seconds=CLAIM_DEADLINE_S)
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
    claim is not a dead one."""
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
    never began (no launch_at — the stamp the launch exec's
    own save writes), and the pid is provably dead. A claiming
    record keys on the claim's own lost test (deadline passed
    AND pid dead — claim_lost); a starting record on
    the dead pid alone, because the daemon child IS the
    launcher: dead, it launches nothing, at any record age.
    A live pid is never an orphan — a daemon queued behind
    the session launch lock sits in "starting" with its pid
    alive, healthy at any age — and the stamp follows the
    driver (a resume re-stamps it, by takeover or in place),
    so the test always names the process currently driving
    the run."""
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
    the live execution the resume attaches to."""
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
    return (claimed_id, log_path). A failed pre-claim raises —
    the parent then spawns nothing, so no execution ever
    exists without its record already on disk. The manifest
    is validated BEFORE the claim, through the same verdicts
    the attached flow runs at its load point (load_manifest,
    then the manifest_shape preflight pass: the shape
    verdicts, the script field, the declared files' presence,
    the branch pin's resolution): a manifest that cannot be
    read or is shape-invalid dooms the child at its own load
    or shape check, and either death, claimed first, would
    leave a record reading launch-lost over a run that never
    launched (the specimen-critic-gate specimen) — refusing
    here, named, with no record written, is the honest
    fire-time form of both deaths. The placement verdict
    composes here on the same terms (placement_preclaim),
    one seam later: the child's placement leg stands past
    the point its pre-claim is adopted, so a refusal-grade
    verdict met there strands the claim, and the child's leg
    remains the fire-time read for a fire that passes. The
    grouped (union) and sealed forms settle here exactly as
    the attached pass settles them: a register hit or the
    invocation's union tokens re-base the manifest's entries
    to their manifest-local names before the pass, and a
    sealed job's script presence reads its blob; a plain
    manifest never re-bases. The venue rides to the pre-claim
    so the claimed record carries the job's kind, not the
    record machinery's default."""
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
    # preflight as a settled string. Without the verdict
    # here a form-invalid manifest claimed first and died
    # in its child on the same verdict — the record stood
    # in "claiming" over a run that never launched (the
    # footprint-less replacement fires' claim-seam deaths).
    inject_form_defaults(job)
    shape_err = preflight_error(
        job,
        script_path=script_path,
        uploads_base=manifest_base(job, REPO),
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
    # a convicted fire refuses named, with no claim
    # written, instead of the child discovering the
    # refusal standing over an already-born record. The
    # child's own dispatch gate remains the backstop for
    # the non-daemon forms. A resume never reaches this
    # function (a fresh-launch form only), so no
    # continuation is read as a re-fire.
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
            # reached only the child's gate, which a
            # convicted fire never lives to see (the
            # daemonize form's override path inert; the
            # d1 re-fire specimen proceeded only on a
            # journaled store grant).
            _repeat_override = args[_i + 1]
    _repeat_block = None
    if _lease is not None:
        _cfg = _lease.load_config(REPO)
        if isinstance(_cfg, dict):
            _repeat_block = _cfg.get("repeat_refusal")
    _verdict, _override, _refusal = _repeatcheck.dispatch_gate(
        job_name,
        {**job, "extra_args": _extra_args},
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
    # parent's claim, so both faces compose here.
    refusal = preclaim_refusal(job_name, args, repo=REPO, runs_dir=RUNS, venue=venue)
    if refusal is not None:
        raise ValueError(refusal)
    minted = f"{job_name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    # The claim carries the firing caller's identity:
    # resolved here, from the invocation's own claim
    # (the --caller flag, else $VENUE_CALLER), in the
    # same resolution the child will re-run at its
    # entry. A claim born caller-null is anonymous —
    # the firing seat is unidentifiable from the
    # record while the claim stands, which is exactly
    # the window a bare re-fire hides in. An absent or
    # invalid claim resolves to None and the claim
    # stands unattributed, as the lease seam's own
    # discipline provides; a presented valid claim is
    # never dropped.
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
    self-minted launch does)."""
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
    stands under the id — None names a state change since
    the verification, and the caller proceeds on the
    record it loaded. The record does not move: the
    adoption's fire-time re-read decides whether it
    proceeds or re-holds."""
    prior = load_run_record(run_id)
    if prior is None or prior.get("state") != "held":
        return None
    return prior


def _stamp_birth_boot(rec: dict) -> None:
    """Stamp the record with its daemon driver's birth boot
    (the environment-kill face of the daemon-orphan settle):
    the one stamp both driver births write — spawn_daemon
    beside the pid stamp, stamp_takeover where it moves.
    An unbootable read stamps nothing, and an unstamped
    record never reaches the settle's boot read."""
    from .foundation import boot_id

    if (boot := boot_id()) is not None:
        rec["daemon_boot_id"] = boot


def stamp_takeover(rec: dict) -> None:
    """Mark a resume's takeover of a decidable-lost claim, so
    the record carries both claims' facts. The driver stamp
    moves to the taking-over process: daemon_child_pid names
    the run's current driver wherever a reader asks whether
    that driver still lives — a dead predecessor's pid would
    read as a dead driver for a run now driven live."""
    rec.update(claim_takeover_at=now(), claim_takeover_from=rec.get("daemon_child_pid"))
    rec["daemon_child_pid"] = os.getpid()
    _stamp_birth_boot(rec)


# The daemon-orphan settle and its closing pass live in
# driver_face, with the driver face they read (the
# corroboration the pid verdict alone never carried);
# re-exported here so every standing importer resolves
# the names exactly as before. The import rides the
# file's end: driver_face reads this module's predicates
# at call time, and the names it re-exports are its own.
from .driver_face import settle_daemon_orphan, settle_daemon_orphans  # noqa: E402,F401

from .claims_expire import claim_advance_expired, settle_expired_claim, settle_expired_claims  # noqa: E402,F401 — claim-to-advance expiry, leafed along the driver_face seam

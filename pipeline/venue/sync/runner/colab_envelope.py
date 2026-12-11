#!/usr/bin/env python3
"""The grouped envelope's Colab launch leg: the composition
(envelope_dispatch.dispatch, shared with the local entry)
hands its completed composition here through the
launch_grouped seam, and this leg drives it as ONE Colab
run — one envelope record on the lease's shared session,
one payload that executes the constituents in order
in-session, each in its own subdir of the run's upload
directory under its division's stamps.

The local leg launches its constituents concurrently over
SSH; the Colab form runs them in declaration order — the
grouped jobs share one session's kernel channel, and the
envelope's division already priced their shares, so order
is the form's contract here, not a serialization of the
venue. The envelope's exit is the first non-zero job exit
in order, 0 when all are green — the local launcher's
verdict rule, kept.

A Colab shape's catalog entry declares no core/pid
capacity (the CLI space names accelerators and memory, not
ceilings), so the envelope declaration declares it itself
(the capacity field, envelope.envelope_error's contract)
and declared_capacity below resolves it for the
composition's seam — the local form's config-declared
shape capacity in the declaration's own vocabulary.
"""

import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .execute import close_launch_failure, execute
from .foundation import REPO, colab, lease, now
from .launch import orphan_notes, transport_setup
from .manifest_shape import heartbeat_max_age_of, heartbeat_of
from .records import claim_first_save, save_record
from .replace import acquire_session

_ACQUIRE_REFUSALS = (
    "refused-budget",
    "create-failed",
    "shape-refused",
    "shape-mismatch",
    "caller-start-refused",
    "unknown-shape",
    "pin-unavailable",
)


def declared_capacity(shape_id, spec) -> "dict | None":
    """The Colab envelope's declared capacity: the
    declaration's own capacity field ({cores, pids}),
    resolved for envelope_dispatch's declared_capacity
    seam. Absent or malformed → None, and the composition
    refuses through the envelope leaf's table rule rather
    than inventing a capacity."""
    cap = spec.get("capacity") if isinstance(spec, dict) else None
    if not isinstance(cap, dict):
        return None
    cores, pids = cap.get("cores"), cap.get("pids")
    if isinstance(cores, bool) or isinstance(pids, bool):
        return None
    if isinstance(cores, int) and isinstance(pids, int) and cores > 0 and pids > 0:
        return {"cores": cores, "pids": pids}
    return None


def _wrapper_args(job: dict, run_id: str) -> list:
    """A constituent's manifest args for the in-session
    wrapper: an arg naming one of the job's uploads under
    /content points at the job's own subdir copy (the
    launch window's rewrite_upload_args rule, with the
    constituent's subdir as the run's directory); every
    other arg passes verbatim."""
    manifest = job["job"]
    names = {Path(u).name for u in manifest.get("uploads") or [] if isinstance(u, str)}
    base = f"/content/runs/{run_id}/{job['name']}"
    out = []
    for arg in manifest.get("args") or []:
        rewritten = arg
        if isinstance(arg, str):
            for upload_name in names:
                if arg == f"/content/{upload_name}":
                    rewritten = f"{base}/{upload_name}"
                    break
                if arg.startswith(f"/content/{upload_name}/"):
                    rewritten = f"{base}/{upload_name}" + arg[len("/content/" + upload_name):]
                    break
        out.append(rewritten)
    return out


def envelope_wrapper(jobs, run_id: str) -> str:
    """The generated in-session payload for one Colab
    envelope: run every constituent in declaration order,
    each in its own subdir of the run's upload directory
    with its division's env stamps (the local launcher's
    stamp set), stamp each job's root pid and exit file as
    the local launcher does, and exit with the first
    non-zero job exit in order (0 when all are green). A
    constituent's interpreter follows its script's form —
    Python by the Colab tree's convention, bash for a .sh
    script — and its declared out lands under the
    envelope's out dir in its own subdir."""
    entries = []
    for job in jobs:
        stamps = job["stamps"]
        script_name = job["script_name"]
        entries.append(
            {
                "name": job["name"],
                "script": script_name,
                "shell": script_name.endswith(".sh"),
                "args": _wrapper_args(job, run_id),
                "env": {
                    "GATE_WORKERS": str(stamps["workers"]),
                    "ENVELOPE_THREADS": str(stamps["thread_share"]),
                    "ENVELOPE_JOB_INDEX": str(job["index"]),
                    "ENVELOPE_JOB_COUNT": str(len(jobs)),
                    "OMP_THREAD_LIMIT": str(stamps["pool_cap"]),
                    "OPENBLAS_NUM_THREADS": str(stamps["pool_cap"]),
                    "MKL_NUM_THREADS": str(stamps["pool_cap"]),
                    "NUMEXPR_NUM_THREADS": str(stamps["pool_cap"]),
                },
            }
        )
    lines = [
        "import os, subprocess, sys",
        f"RUN_DIR = os.path.join(os.getcwd(), 'runs', {run_id!r})",
        "OUT = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else ''",
        f"JOBS = {entries!r}",
        "envelope_code = 0",
        "for job in JOBS:",
        "    job_dir = os.path.join(RUN_DIR, job['name'])",
        "    os.makedirs(os.path.join(job_dir, 'tmp'), exist_ok=True)",
        "    env = dict(os.environ)",
        "    env.update(job['env'])",
        "    env['TMPDIR'] = os.path.join(job_dir, 'tmp')",
        "    out_dir = os.path.join(os.getcwd(), OUT, job['name']) if OUT else ''",
        "    if out_dir:",
        "        os.makedirs(out_dir, exist_ok=True)",
        "    argv = ['bash', os.path.join(job_dir, job['script'])] if job['shell'] else [sys.executable, os.path.join(job_dir, job['script'])]",
        "    if out_dir:",
        "        argv += ['--out', out_dir]",
        "    argv += job['args']",
        "    with open(os.path.join(job_dir, 'output.log'), 'w') as log:",
        "        proc = subprocess.Popen(argv, cwd=job_dir, env=env, stdout=log, stderr=subprocess.STDOUT)",
        "        with open(os.path.join(job_dir, 'root.pid'), 'w') as fh:",
        "            fh.write(str(proc.pid))",
        "        code = proc.wait()",
        "    with open(os.path.join(job_dir, 'exit'), 'w') as fh:",
        "        fh.write(str(code))",
        "    print('envelope job %s: exit %s' % (job['name'], code), flush=True)",
        "    if envelope_code == 0 and code != 0:",
        "        envelope_code = code",
        "sys.exit(envelope_code)",
    ]
    return "\n".join(lines) + "\n"


def launch_grouped(facts, jobs) -> int:
    """The Colab envelope launch leg, driven by
    envelope_dispatch through its launch_grouped seam with
    the completed composition (facts: the envelope's name,
    spec, venue, shape, caller, constituents, budget,
    fraction, timeout, detach and pin; jobs: the composed
    per-job entries in declaration order). Births the one
    envelope record (venue "colab", constituents and the
    heartbeat declaration stamped as the local birth
    stamps its own), acquires the shape's shared session
    through the solo dispatch's own acquire, stages the
    constituents beside the generated wrapper, and hands
    the launch window (execute) a synthetic job whose
    script is the wrapper and whose extra uploads are the
    constituents' files under their per-job subdirs. Exit
    codes mirror the solo dispatch: 2 for a pre-birth
    refusal, 1 for an acquire or launch failure, execute's
    own verdict otherwise."""
    name = facts["name"]
    spec = facts["spec"]
    shape_id = facts["shape_id"]
    caller = facts["caller"]
    timeout_s = int(facts["timeout_s"])
    if not lease.load_config(REPO).get("enabled"):
        # An envelope is a grouped launch on the lease's
        # shared session; the lease-disabled fallback's
        # per-run session is a solo form and hosts no group.
        print(
            "venue-run: envelope dispatch requires the lease path (lease.enabled); "
            "the fallback per-job session is a solo form",
            file=sys.stderr,
        )
        return 2
    shapes = lease.catalog_shapes(REPO, colab)
    shape = shapes.get(shape_id)
    if shape is None:
        print(
            f"venue-run: envelope {name}: shape {shape_id!r} names no usable shape",
            file=sys.stderr,
        )
        return 2
    run_id = f"{name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    rec = {
        "run_id": run_id,
        "job": name,
        "envelope": True,
        "shape": shape_id,
        "caller": caller,
        "venue": "colab",
        "state": "starting",
        "birth_form": "envelope",
        "started_at": now(),
        "detached_launch": True,
        "timeout_s": timeout_s,
        "heartbeat": heartbeat_of(spec),
        "heartbeat_max_age_s": heartbeat_max_age_of(spec),
        "constituents": facts["constituents"],
        "envelope_budget": facts["budget"],
        "envelope_fraction": facts["fraction"],
    }
    run_id = claim_first_save(rec)
    rec["run_id"] = run_id
    # The transport stamp, the solo dispatch's own call: an
    # envelope declaration carries no branch transport, so
    # the stamp is the plain bundle form and no branch
    # window opens.
    transport, branch_err, branch_ctx = transport_setup(rec, {}, None)
    if branch_err is not None:
        close_launch_failure(rec, branch_err, "branch transport")
        print(json.dumps({"run_id": run_id, "state": "failed", "error": rec["error"]}, indent=2))
        return 1
    save_record(rec)
    try:
        usage_before = colab("usage", timeout=120).stdout.strip()
    except subprocess.TimeoutExpired:
        # Accounting context only — never a dead launcher.
        usage_before = ""
    pin_session = facts.get("pin_session")
    if pin_session:
        rec["session_pin"] = pin_session
    # The window floor the acquire ranks by, the solo
    # dispatch's rule: the run's timeout capped at an hour.
    window_floor_s = min(timeout_s, 3600)
    got = acquire_session(rec, shape_id, caller, pin_session, window_floor_s, None)
    if got["action"] in _ACQUIRE_REFUSALS:
        if got.get("probe"):
            rec["bind_probe"] = got["probe"]
        close_launch_failure(rec, json.dumps(got)[:300], "session acquire")
        for note in orphan_notes(shape_id, shape):
            print(note, file=sys.stderr)
        print(json.dumps({"run_id": run_id, "state": "failed", "lease": got}, indent=2))
        return 1
    rec["lease_action"] = got["action"]
    for key in ("bind_probe", "pin_resolved"):
        if got.get(key):
            rec[key] = got[key]
    if got.get("health_degraded"):
        rec["health_degraded"] = True
    session = got["record"]["session"]
    rec["session"] = session
    lease.touch_job(REPO, run_id, session=session)
    save_record(rec)
    # The payload staging: the wrapper and each
    # constituent's script and uploads under the run's var
    # staging, addressed into the run's upload directory
    # under per-job subdirs by the launch window's extra
    # uploads. The staging is this machine's copy only —
    # the window ships the bytes — and drops when it
    # returns.
    staging = REPO / "var" / f"envelope-{run_id}"
    extra_uploads = []
    for job in jobs:
        job_stage = staging / job["name"]
        job_stage.mkdir(parents=True, exist_ok=True)
        script_path = job_stage / job["script_name"]
        script_path.write_bytes(job["script"])
        extra_uploads.append((script_path, f"{job['name']}/{job['script_name']}"))
        for upload_name, upload_bytes in job["uploads"]:
            upload_path = job_stage / upload_name
            upload_path.write_bytes(upload_bytes)
            extra_uploads.append((upload_path, f"{job['name']}/{upload_name}"))
    wrapper_path = staging / "wrapper.py"
    wrapper_path.write_text(envelope_wrapper(jobs, run_id), encoding="utf-8")
    job = {
        "script": "wrapper.py",
        "manifest_dir": str(staging),
        "uploads": [],
        "args": [],
        "outputs": [],
        "timeout_s": timeout_s,
        "heartbeat": heartbeat_of(spec),
        "heartbeat_max_age_s": heartbeat_max_age_of(spec),
    }
    ctx = {
        "job_name": name,
        "job": job,
        "run_id": run_id,
        "rec": rec,
        "session": session,
        "shape": shape,
        "seed_ctx": None,
        "branch_ctx": branch_ctx,
        "transport": transport,
        "usage_before": usage_before,
        "extra_args": [],
        "detach_flag": bool(facts.get("detach")),
        "use_lease": True,
        "extra_uploads": extra_uploads,
    }
    try:
        return execute(ctx)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

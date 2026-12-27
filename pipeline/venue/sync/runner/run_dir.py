#!/usr/bin/env python3
"""The run's remote upload directory: its address
(run_upload_dir) and its creation leg
(_ensure_remote_dirs, behind the ensure_run_dir /
ensure_run_subdirs wrappers).

Moved out of launch.py along the file's own seam: the
launch front end stands in the file cap's growth band,
and this leg's cure (the phase wall budget and the
verify-before-retry read-back in _ensure_remote_dirs)
could not grow it there — the cap's discipline is
decomposition along real seams, not routing around a
near-cap file. launch re-exports the public names, so
every standing consumer resolves them exactly as
before.
"""

import os
import sys
import subprocess
import time

from .foundation import REPO, colab, json_object_from_output
from .upload_window import run_dir_attempt_timeout_s, run_dir_phase_budget_s
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
# One create attempt's subprocess bound, the backstop:
# the kernel --timeout 120 rides inside it, and the
# phase wall budget caps the bound each attempt
# actually carries at the budget's remainder
# (upload_window.run_dir_attempt_timeout_s), so the
# bound is a single-call backstop, never a budget
# multiplied by attempts.
RUN_DIR_ATTEMPT_TIMEOUT_S = 300


def run_upload_dir(run_id: str) -> str:
    """The run's remote upload directory, relative to the
    session root: runs/<run_id> (branch transport plan,
    Step 5). Every pre-launch upload of a run lands inside
    it. The bare /content/<basename> slot it replaces was
    one per session, so two launches to one session
    overwrote each other's same-named uploads between
    upload and launch — the mislanding class the per-session
    launch lock serialized the whole upload→launch window
    against. A directory keyed by the run id (claimed unique
    at the record's first save; a resume re-enters its own
    run's directory) makes the bytes a run launches on its
    own by construction, and consumers resolve them from
    it: the runner rewrites manifest args naming an upload
    (rewrite_upload_args), shell_job resolves its --script
    against it and exports it as $SHELL_JOB_UPLOADS, and
    the runner script itself lands inside it, so a job
    script's imports of uploaded modules resolve its own
    run's copies. Like the per-run out dir, no launch-path
    hand ever cleans it mid-session; it dies with the
    session — with one governed exception: the content
    reclamation leg (content_reclaim) may remove a run's
    directory mid-session once that run's record stands
    terminal in the local store, and only then. The one
    exception governs two ranges in the same words: the
    leg may likewise remove a run's detached output tree
    — the session-root tree the run's record names
    through its remote_out field — mid-session once that
    run's record stands terminal in the local store, and
    only then. A non-terminal run's directory or output
    tree, and a directory or output tree no record
    resolves, are never reclaimed."""
    return f"runs/{run_id}"


def _run_dir_stall_error(names: str, elapsed_s: float, budget_s: float) -> str:
    """The named channel-stall error for the create phase,
    in upload_window.channel_stall_error's shape (the one
    stall-string family every refusal in the launch window
    returns): the directories, the wall the phase burned
    against its budget, and the phase's name."""
    return (
        f"channel stall: creating {names} exceeded its {budget_s:.0f}s wall budget "
        f"after {elapsed_s:.0f}s (phase: run dir create) — the session's exec channel is "
        f"stalling; the launch failed fast instead of stacking retries"
    )


def _remote_dirs_exist(session: str, run_id: str, rels: list[str], tag: str, timeout: float) -> bool:
    """Read back whether every directory the create was
    asked for already stands on the session: a create
    attempt whose answer was lost may have landed far-side
    (the create is idempotent, and the far side keeps what
    it made), and an existing directory is the create's
    success, not another attempt. One bounded exec; any
    failure to answer — a stall, a refusal, an unreadable
    response — is no evidence either way and reads False,
    so the retry proceeds exactly as it would have without
    the read."""
    script = REPO / "var" / f"{tag}-exists-{run_id}.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "import json, os\n"
        "n = os.getcwd\n"
        "BASE = '/content' if n() == '/content' else n()\n"
        f"rels = {rels!r}\n"
        "print(json.dumps({'exists': all(os.path.isdir(os.path.join(BASE, rel)) for rel in rels)}))\n"
    )
    try:
        r = colab("exec", "-s", session, "--timeout", "120", "-f", str(script), timeout=max(1.0, timeout))
    except subprocess.TimeoutExpired:
        return False
    if r.returncode != 0:
        return False
    try:
        landed = json_object_from_output(r.stdout)
    except ValueError:
        return False
    return isinstance(landed, dict) and bool(landed.get("exists"))


def _ensure_remote_dirs(session: str, run_id: str, rels: list[str], tag: str, heartbeat=None) -> str | None:
    """Create remote directories under the session root
    before uploads land in them: an upload into a directory
    that does not exist fails on the far side (the
    kit-install precedent), and the plain upload carries no
    far-side mkdir of its own. A failure is a launch failure
    at this named stage, never a missing file discovered
    inside the job. The script addresses the session root
    the transfer layer's way (BASE: /content on a real VM,
    the working dir under the fake CLI). Returns an error
    string, or None.

    The create rides a bounded retry (the upload verify
    probe's discipline, env-tunable the same way:
    VENUE_RUN_DIR_ATTEMPTS / VENUE_RUN_DIR_BACKOFF_S). The
    diagnosed failure (VENUE DEFECT 2, leg b): the exec rides
    the CLI's HTTP transport to the session's exec proxy, and
    that transport's read timeout (~10 s, inside the CLI —
    no constant in this repo owns it; the repo-side bounds are
    the kernel --timeout 120 below and the subprocess bound)
    fires under proxy load while the session is healthy, so a
    single attempt turned a transient stall into a dead
    launch. A stall signature — a subprocess timeout, a
    timeout in the call's output, or an unreadable response —
    retries; a real far-side failure returns at once. The
    create is idempotent (makedirs exist_ok, and nothing else
    writes into the directory before this returns — uploads
    gate on it), so a timed-out attempt that landed far-side
    completes on the retry instead of poisoning it.

    The phase carries one wall budget (upload_window's
    run-dir phase budget, env VENUE_RUN_DIR_BUDGET_S),
    consulted between attempts with each attempt's bound
    capped at its remainder (the item-9 form): the pre-cure
    form consulted nothing between attempts, so a dead
    channel multiplied the full 300 s attempt bound by the
    attempt count — 930 s of silent burn a fire (the
    specimen face: five consecutive gate fires, each
    terminal at ~16 minutes on the timed-out string, zero
    payloads). And a stall signature now verifies before
    it retries: the timed-out attempt may have landed
    far-side while its answer was lost, so one existence
    read-back (_remote_dirs_exist) stands between attempts,
    itself bounded by the phase remainder — an existing
    directory is success, not another create stacked
    against a channel that already answered."""
    names = ", ".join(rels)
    script = REPO / "var" / f"{tag}-{run_id}.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "import json, os\n"
        "n = os.getcwd\n"
        "BASE = '/content' if n() == '/content' else n()\n"
        + "".join(
            f"os.makedirs(os.path.join(BASE, {rel!r}), exist_ok=True)\n" for rel in rels
        )
        + "print(json.dumps({'ok': True}))\n"
    )
    attempts = max(1, int(env.get("VENUE_RUN_DIR_ATTEMPTS", "3")))
    backoff = float(env.get("VENUE_RUN_DIR_BACKOFF_S", "10"))
    budget_s = run_dir_phase_budget_s()
    phase_started = time.monotonic()
    error = None
    for attempt in range(attempts):
        if attempt:
            elapsed = time.monotonic() - phase_started
            if elapsed > budget_s:
                return _run_dir_stall_error(names, elapsed, budget_s)
            if backoff:
                time.sleep(min(backoff * attempt, max(0.0, budget_s - elapsed)))
        if heartbeat is not None:
            heartbeat()
        attempt_timeout = run_dir_attempt_timeout_s(
            time.monotonic() - phase_started, RUN_DIR_ATTEMPT_TIMEOUT_S)
        try:
            r = colab("exec", "-s", session, "--timeout", "120", "-f", str(script), timeout=attempt_timeout)
        except subprocess.TimeoutExpired:
            error = f"run dir: creating {names} timed out"
            r = None
        if r is not None:
            ok = False
            try:
                landed = json_object_from_output(r.stdout)
                ok = isinstance(landed, dict) and bool(landed.get("ok"))
            except ValueError:
                ok = False
            if r.returncode == 0 and ok:
                return None
            error = f"run dir: creating {names} failed (rc {r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}"
            if r.returncode != 0 and "timeout" not in ((r.stderr or "") + (r.stdout or "")).casefold():
                return error
        if attempt + 1 < attempts:
            # The stall signature's verify-before-retry: the
            # attempt may have landed while its answer was
            # lost. The budget is consulted again before the
            # read-back spends against it.
            elapsed = time.monotonic() - phase_started
            if elapsed > budget_s:
                return _run_dir_stall_error(names, elapsed, budget_s)
            if heartbeat is not None:
                heartbeat()
            if _remote_dirs_exist(
                session, run_id, rels, tag,
                run_dir_attempt_timeout_s(elapsed, RUN_DIR_ATTEMPT_TIMEOUT_S),
            ):
                return None
    return error


def ensure_run_dir(session: str, run_id: str, heartbeat=None) -> str | None:
    """Create the run's remote upload directory before its
    first upload (see _ensure_remote_dirs)."""
    return _ensure_remote_dirs(session, run_id, [run_upload_dir(run_id)], "run-dir", heartbeat)


def ensure_run_subdirs(session: str, run_id: str, subdirs: list[str], heartbeat=None) -> str | None:
    """Create subdirectories of the run's upload directory
    (the grouped envelope's per-job dirs) under the same
    discipline as the run dir's own create: a staged upload
    addressed into a per-job subdir fails on the far side
    exactly as one addressed into a missing run dir does."""
    rels = [f"{run_upload_dir(run_id)}/{sub}" for sub in subdirs]
    return _ensure_remote_dirs(session, run_id, rels, "run-subdirs", heartbeat)

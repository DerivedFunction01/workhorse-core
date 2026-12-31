#!/usr/bin/env python3
"""The run's remote upload directory: its address
(run_upload_dir) and its creation leg
(_ensure_remote_dirs, behind the ensure_run_dir /
ensure_run_subdirs wrappers).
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
RUN_DIR_ATTEMPT_TIMEOUT_S = 300


def run_upload_dir(run_id: str) -> str:
    """The run's remote upload directory, relative to the
    session root: runs/<run_id> (branch transport plan,
    Step 5). Every pre-launch upload of a run lands inside
    """
    return f"runs/{run_id}"


def _run_dir_stall_error(names: str, elapsed_s: float, budget_s: float) -> str:
    """The named channel-stall error for the create phase,
    in upload_window.channel_stall_error's shape (the one
    stall-string family every refusal in the launch window
    """
    return (
        f"channel stall: creating {names} exceeded its {budget_s:.0f}s wall budget "
        f"after {elapsed_s:.0f}s (phase: run dir create) — the session's exec channel is "
        f"stalling; the launch failed fast instead of stacking retries"
    )


def _remote_dirs_exist(session: str, run_id: str, rels: list[str], tag: str, timeout: float) -> bool:
    """Read back whether every directory the create was
    asked for already stands on the session: a create
    attempt whose answer was lost may have landed far-side
    """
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
    """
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
    """
    rels = [f"{run_upload_dir(run_id)}/{sub}" for sub in subdirs]
    return _ensure_remote_dirs(session, run_id, rels, "run-subdirs", heartbeat)

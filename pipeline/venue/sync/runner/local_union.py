#!/usr/bin/env python3
"""The local entry's union-dispatch validation and clone
source (bin/venue-run's union form): the constituent
validator over the unified parse's repeatable-flag lists,
and the dispatching checkout's origin, the union gate's
"""

import json
import subprocess
from pathlib import Path


def union_payload(union_values, check_paths):
    """Validate a union dispatch's parsed flag lists.
    Returns None when the invocation carries no union
    flags, (payload, None) for a valid union dispatch, or
    """
    if not union_values and not check_paths:
        return None
    constituents = []
    for value in union_values:
        branch, sep, sha = value.rpartition("=")
        if (
            not sep
            or not branch
            or branch.startswith(("-", "/"))
            or branch.endswith(("/", ".lock"))
            or ".." in branch
            or any(ch.isspace() for ch in branch)
            or len(sha) != 40
            or any(ch not in "0123456789abcdefABCDEF" for ch in sha)
        ):
            return None, (
                f"--union {value!r} must name BRANCH=SHA "
                "with a full 40-hex SHA"
            )
        constituents.append({"branch": branch, "sha": sha})
    checked = []
    for value in check_paths:
        path = Path(value)
        if path.is_absolute() or ".." in path.parts or not value:
            return None, f"--check-path {value!r} must be a repo-relative path"
        checked.append(value)
    if len(constituents) < 2:
        return None, "union dispatch needs at least two --union BRANCH=SHA constituents"
    if not checked:
        return None, "union dispatch needs at least one --check-path PATH"
    return {"constituents": constituents, "check_paths": checked}, None


def stage_constituents(job_name, union_payload, seen, uploads, clone_src) -> str | None:
    """Stage the generated union file as the launch
    uploads' last file: the constituents payload plus the
    clone source, appended to uploads in place. Returns
    """
    if "constituents.json" in seen:
        return f"job {job_name}: declared upload constituents.json collides with the generated union file"
    src = clone_src()
    if not src:
        return "union dispatch needs the dispatching checkout's origin remote as the clone source"
    staged_payload = dict(union_payload)
    staged_payload["clone_src"] = src
    uploads.append(
        (
            "constituents.json",
            (json.dumps(staged_payload, indent=1) + "\n").encode(),
        )
    )
    return None


def clone_src(repo) -> str:
    """The dispatching checkout's own origin URL — the union
    gate's clone source, read at dispatch time. Dispatch
    material only: it rides the generated constituents file
    """
    origin = subprocess.run(
        ["git", "-C", str(repo), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
    )
    return origin.stdout.strip() if origin.returncode == 0 else ""

#!/usr/bin/env python3
"""Register-required component: a tracked surface's
set matches its tracked register exactly, every
tracked job's owner stands in the closed system set,
and every write surface carries ignore coverage.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

REGISTER_PATH = "pipeline/scheduling/jobs-register.json"
SURFACE_PREFIX = "pipeline/scheduling/jobs/"

# The closed set's owners: `none` for unowned machinery,
# plus the goal ids of the system's own machinery
# programs. Any other owner marks an instance job.
SYSTEM_OWNERS = frozenset({
    "none",
    "goal:workhorse-superapp-build",
    "goal:multi-venue-multi-account-venue-runner",
    "goal:workbench-viewer-server",
    "goal:15-minute-gap-closure-sweep",
})

# The known write surfaces: (directory, representative
# written file). A probe the ignore rules do not cover
# is a finding.
WRITE_SURFACES = (
    ("pipeline/scheduling/state", "probe-run-state.json"),
    ("pipeline/scheduling/bodies", "probe-body.md"),
    ("pipeline/scheduling/jobs-overlay", "probe-job.yaml"),
    ("pipeline/scheduling/staging", "probe-staging.tar.gz"),
    ("pipeline/venue/results/landings", "probe-landing.json"),
    ("pipeline/venue/var", "probe-state.json"),
    ("pipeline/platform/var", "probe-state.json"),
    ("pipeline/platform/state", "probe-layer.txt"),
    ("pipeline/attention/var", "probe-state.json"),
)


def compare(tracked_files, register_files):
    """(rows, failures): the exact-match verdict, both
    directions. tracked_files and register_files are file
    names within the surface."""
    tracked = set(tracked_files)
    registered = set(register_files)
    rows = [f"registered and tracked: {len(tracked & registered)}"]
    failures = []
    for name in sorted(tracked - registered):
        failures.append(
            f"tracked file with no register entry: {name}")
    for name in sorted(registered - tracked):
        failures.append(
            f"register entry with no tracked file: {name}")
    return rows, failures


def owner_bound(owners):
    """(rows, failures): the closed-set bound over the tracked
    jobs' declared owners; an owner outside SYSTEM_OWNERS, or
    no owner at all, is a failure a register entry cannot cure."""
    rows = []
    failures = []
    for name in sorted(owners):
        owner = owners[name]
        if owner is None:
            failures.append(
                f"tracked job with no declared owner: {name}")
        elif owner in SYSTEM_OWNERS:
            rows.append(f"system-owned job: {name}")
        else:
            failures.append(
                f"tracked job owned outside the system set: "
                f"{name} (owner: {owner}) — instance jobs are "
                f"declared in the untracked overlay")
    return rows, failures


def _declared_owner(text):
    """The owner value a job declaration states: the
    first top-level `owner:` line's value, or None."""
    for line in text.splitlines():
        if line.startswith("owner:"):
            return line[len("owner:"):].strip() or None
    return None


def probe_coverage(check_ignore):
    """(rows, failures) over the write surfaces;
    check_ignore(relpath) answers True when the ignore
    rules cover the path."""
    rows = []
    failures = []
    for directory, probe in WRITE_SURFACES:
        relpath = f"{directory}/{probe}"
        if check_ignore(relpath):
            rows.append(f"write surface covered: {directory}")
        else:
            failures.append(
                f"write surface with no ignore coverage: {directory}")
    return rows, failures


def _tracked_surface_files(repo_root):
    proc = subprocess.run(
        ["git", "ls-files", "--", "pipeline/scheduling/jobs"],
        cwd=repo_root, capture_output=True, text=True, check=True)
    return [line[len(SURFACE_PREFIX):]
            for line in proc.stdout.splitlines()
            if line.startswith(SURFACE_PREFIX)]


def _check_ignore(repo_root):
    def check(relpath):
        proc = subprocess.run(
            ["git", "check-ignore", "-q", "--", relpath],
            cwd=repo_root, capture_output=True, text=True)
        return proc.returncode == 0
    return check


def scan(repo_root):
    """(rows, failures, scanned): the register match and
    the ignore-coverage probes over the tree at repo_root."""
    root = Path(repo_root)
    register = json.loads((root / REGISTER_PATH).read_text())
    register_files = [entry["file"] for entry in register["entries"]]
    tracked_files = _tracked_surface_files(root)
    rows, failures = compare(tracked_files, register_files)
    owners = {}
    for name in tracked_files:
        if name.endswith(".yaml"):
            owners[name] = _declared_owner(
                (root / SURFACE_PREFIX / name).read_text())
    bound_rows, bound_failures = owner_bound(owners)
    rows += bound_rows
    failures += bound_failures
    probe_rows, probe_failures = probe_coverage(_check_ignore(root))
    rows += probe_rows
    failures += probe_failures
    return rows, failures, len(tracked_files)


def render(rows, failures, scanned):
    lines = [f"register-required: {scanned} tracked files "
             f"on the registered surface"]
    lines += [f"  {row}" for row in rows]
    lines += [f"  FINDING: {failure}" for failure in failures]
    return lines

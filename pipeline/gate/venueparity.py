#!/usr/bin/env python3
"""Venue-parity diff component: a change touching a
registered venue-kind surface file must carry its
parity register in the same change. Fails on a silent
one-sided landing, naming the surface files touched.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

REGISTER_REL = "pipeline/venue/tests/guards/venue_parity_register.json"
VENUE_PREFIX = "pipeline/venue/"


def evaluate(changed, surface_files, register_rel=REGISTER_REL):
    """The pure verdict: (rows, failures) over a change set;
    a failure names every surface file the change touched
    without the register riding in the same change."""
    surface = {VENUE_PREFIX + entry for entry in surface_files}
    touched = sorted(path for path in changed if path in surface)
    rows = [(path, "surface" if path in surface else "other")
            for path in sorted(changed)]
    failures = []
    if touched and register_rel not in changed:
        failures = [(
            register_rel, 0,
            "venue surface changed without its parity register: "
            + ", ".join(touched)
            + " — the landing's parity accounting (a register row: "
              "both, intrinsic-exception, or a named known-gap) "
              "rides in the same change")]
    return rows, failures


def _git_lines(root, args):
    try:
        out = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    if out.returncode != 0:
        return []
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def change_set(root):
    """The change the gate is judging, as repo-relative
    paths: the tree's diff against HEAD plus untracked
    files, or — a clean tree — HEAD's own commit diff."""
    changed = set(_git_lines(root, ["diff", "--name-only", "HEAD"]))
    changed.update(_git_lines(
        root, ["ls-files", "--others", "--exclude-standard"]))
    if not changed:
        changed = set(_git_lines(
            root, ["diff", "--name-only", "HEAD~1..HEAD"]))
    return changed


def scan(root, start, exceptions, tracked=False):
    """The leg's scan over the repo at `root`; a tree with no
    register is out of the population. `start`, `exceptions`,
    and `tracked` ride the shared leg signature; no exceptions."""
    register_path = Path(root) / REGISTER_REL
    if not register_path.is_file():
        return [], [], 0
    try:
        register = json.loads(register_path.read_text())
    except (OSError, ValueError) as exc:
        return [], [(REGISTER_REL, 0,
                      f"venue parity register unreadable: {exc}")], 1
    surface = register.get("surface_files")
    if not isinstance(surface, list) or not surface:
        return [], [(REGISTER_REL, 0,
                      "venue parity register declares no surface_files "
                      "set — the register itself is out of date; its "
                      "backfill rides in this change")], 1
    changed = change_set(root)
    rows, failures = evaluate(changed, surface)
    return rows, failures, len(changed)


def render(rows, failures, scanned):
    lines = [f"venue-parity diff: {scanned} changed file(s) judged"]
    for path, _line, message in failures:
        lines.append(f"FAIL {path}: {message}")
    if not failures:
        lines.append("venue-parity diff: clean")
    return lines


def main(argv):
    root = Path(argv[1]) if len(argv) > 1 else Path.cwd()
    rows, failures, scanned = scan(root, root, [])
    for line in render(rows, failures, scanned):
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(__import__("sys").argv))

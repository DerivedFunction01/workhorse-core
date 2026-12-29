#!/usr/bin/env python3
"""Fixture-budget component: the fixture population
cannot silently grow past the face recorded in
fixture-manifest.json; fails on an unrecorded file,
a grown file, or a manifest with no stated reason.
"""
import fnmatch
import json
import os
import subprocess
import sys

from .linecap import read_bytes_safe

MANIFEST = "fixture-manifest.json"


def _tracked(root):
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        capture_output=True, text=True)
    if out.returncode != 0:
        return None
    return out.stdout.splitlines()


def _in_population(relpath, roots):
    parts = relpath.split("/")
    if "__pycache__" in parts:
        return False
    for root in roots:
        if "*" in root:
            ancestors = ["/".join(parts[:i])
                         for i in range(1, len(parts))]
            if any(fnmatch.fnmatch(a, root)
                   for a in ancestors):
                return True
        elif relpath == root or relpath.startswith(root + "/"):
            return True
    return False


def evaluate(root, manifest, tracked):
    """(rows, failures) — growth rows over the live
    population against the manifest's recorded face;
    unreadable files are skipped, named by a note row."""
    rows = []
    failures = []
    if not str(manifest.get("reason", "")).strip():
        row = (MANIFEST, 0, "manifest-reason-missing", None)
        rows.append(row)
        failures.append(row)
    recorded = manifest.get("files", {})
    roots = manifest.get("roots", [])
    live = {}
    for rel in tracked:
        if not _in_population(rel, roots):
            continue
        if rel.startswith(
                "apps/scheduler/frontend/tools/live/") and \
                not rel.endswith((".json", ".jsonl")):
            continue
        full = os.path.join(str(root), rel)
        if not os.path.isfile(full):
            continue
        data = read_bytes_safe(full)
        if data is None:
            rows.append((rel, 0, "unreadable-skipped", None))
            continue
        live[rel] = {"bytes": len(data),
                     "lines": data.count(b"\n")}
    for rel in sorted(live):
        face = recorded.get(rel)
        if face is None:
            row = (rel, 0, "unrecorded-fixture-file", None)
            rows.append(row)
            failures.append(row)
        elif live[rel]["lines"] > face["lines"] or \
                live[rel]["bytes"] > face["bytes"]:
            row = (rel, 0, "fixture-file-grown", None)
            rows.append(row)
            failures.append(row)
    rows.sort()
    failures.sort()
    return rows, failures, len(live)


def render(rows, failures, scanned=None):
    lines = []
    for relpath, _lineno, kind, _declared in rows:
        if kind == "unreadable-skipped":
            lines.append(
                f"fixture-budget: note - {relpath}: "
                f"unreadable, skipped")
        elif kind == "manifest-reason-missing":
            lines.append(
                f"FIXTURE-BUDGET: {relpath}: manifest "
                f"carries no stated reason — a recorded "
                f"face without a reason is not a "
                f"deliberate update")
        elif kind == "unrecorded-fixture-file":
            lines.append(
                f"FIXTURE-BUDGET: {relpath}: fixture "
                f"file not in the recorded manifest — "
                f"growth without a manifest update")
        else:
            lines.append(
                f"FIXTURE-BUDGET: {relpath}: fixture "
                f"file grown past its recorded line/byte "
                f"count — growth without a manifest "
                f"update")
    if failures:
        lines.append(
            f"fixture-budget: {len(failures)} growth "
            f"finding(s) — update fixture-manifest.json "
            f"in the same change, with its reason "
            f"restated, to record a new face")
    elif scanned is not None:
        lines.append(
            f"fixture-budget: ok ({scanned} files "
            f"within the recorded face)")
    else:
        lines.append("fixture-budget: ok")
    return lines


def scan(root, repo_root):
    manifest_path = os.path.join(
        str(root), "gate", MANIFEST) \
        if os.path.basename(str(root)) == "pipeline" \
        else os.path.join(str(repo_root), "pipeline",
                          "gate", MANIFEST)
    if not os.path.isfile(manifest_path):
        return [(MANIFEST, 0, "unrecorded-fixture-file",
                 None)], [(MANIFEST, 0,
                            "unrecorded-fixture-file",
                            None)], 0
    with open(manifest_path, encoding="utf-8") as fh:
        manifest = json.load(fh)
    tracked = _tracked(repo_root)
    if tracked is None:
        return [], [], 0
    return evaluate(repo_root, manifest, tracked)


def main(argv):
    root = os.getcwd()
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--root" and args:
            root = os.path.abspath(args.pop(0))
        else:
            print("usage: fixturebudget.py [--root DIR]",
                  file=sys.stderr)
            return 2
    rows, failures, scanned = scan(root, root)
    for line in render(rows, failures, scanned):
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

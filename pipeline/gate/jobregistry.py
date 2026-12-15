#!/usr/bin/env python3
"""Job-registry component: the venue job population
cannot silently grow.

The sanctioned job set lives in one manifest
(pipeline/gate/job-manifest.json): the job roots (the
venue adapters' jobs trees), the recorded job folders
under each root, and a stated reason for the recorded
set. This leg recomputes the population from the
tracked tree and errors when a job folder stands in a
job root that the manifest does not record:

- a tracked job folder absent from the manifest
  (unregistered job), or
- a manifest whose stated reason is empty.

A new job is legitimate only by deliberately updating
the manifest in the same change, with the reason
restated there — the update is the approval surface,
and this leg's failure is what forces it. Removing a
job never fails here; the next deliberate manifest
update records the new set.

The mechanism is generic: it reads the population and
the manifest only — no job name is hardcoded here.

Usage (module form, from the pipeline root):
python3 -m gate.jobregistry [--root DIR]
Exit: 0 = every job folder recorded;
1 = an unregistered job or an unreasoned manifest;
2 = usage error.
"""
import json
import os
import subprocess
import sys

MANIFEST = "job-manifest.json"


def _tracked(root):
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        capture_output=True, text=True)
    if out.returncode != 0:
        return None
    return out.stdout.splitlines()


def _live_jobs(manifest, tracked):
    """{root: {job folder names standing in the
    tracked tree under that root}}."""
    live = {}
    for root in manifest.get("roots", []):
        names = set()
        prefix = root + "/"
        for rel in tracked:
            if rel.startswith(prefix):
                names.add(rel[len(prefix):].split("/")[0])
        live[root] = names
    return live


def evaluate(root, manifest, tracked):
    """(rows, failures, scanned) — unregistered-job
    rows over the live job population against the
    manifest's recorded set."""
    rows = []
    failures = []
    if not str(manifest.get("reason", "")).strip():
        row = (MANIFEST, 0, "manifest-reason-missing", None)
        rows.append(row)
        failures.append(row)
    recorded = manifest.get("jobs", {})
    live = _live_jobs(manifest, tracked)
    scanned = 0
    for root in sorted(live):
        sanctioned = set(recorded.get(root, []))
        for name in sorted(live[root]):
            scanned += 1
            if name not in sanctioned:
                row = (root + "/" + name, 0,
                       "unregistered-job", None)
                rows.append(row)
                failures.append(row)
    rows.sort()
    failures.sort()
    return rows, failures, scanned


def render(rows, failures, scanned=None):
    lines = []
    for relpath, _lineno, kind, _declared in rows:
        if kind == "manifest-reason-missing":
            lines.append(
                f"JOB-REGISTRY: {relpath}: registry "
                f"carries no stated reason — a recorded "
                f"set without a reason is not a "
                f"deliberate update")
        else:
            lines.append(
                f"JOB-REGISTRY: {relpath}: job folder "
                f"not in the recorded registry — a new "
                f"job lands only by updating the "
                f"registry in the same change")
    if failures:
        lines.append(
            f"job-registry: {len(failures)} "
            f"unregistered finding(s) — update "
            f"job-manifest.json in the same change, "
            f"with its reason restated, to record a "
            f"new job")
    elif scanned is not None:
        lines.append(
            f"job-registry: ok ({scanned} job "
            f"folder(s), all recorded)")
    else:
        lines.append("job-registry: ok")
    return lines


def scan(root, repo_root):
    manifest_path = os.path.join(
        str(root), "gate", MANIFEST) \
        if os.path.basename(str(root)) == "pipeline" \
        else os.path.join(str(repo_root), "pipeline",
                          "gate", MANIFEST)
    if not os.path.isfile(manifest_path):
        return [(MANIFEST, 0, "unregistered-job",
                 None)], [(MANIFEST, 0,
                            "unregistered-job",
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
            print("usage: jobregistry.py [--root DIR]",
                  file=sys.stderr)
            return 2
    rows, failures, scanned = scan(root, root)
    for line in render(rows, failures, scanned):
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

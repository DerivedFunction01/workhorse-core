#!/usr/bin/env python3
"""Re-sync the serve checkout to a landed target without losing
writer-path state.

The scheduler server executes this checkout's working tree, and
the writer path (bin/sched write / patch) admits tracked jobs
entries and bodies by writing that same working tree — the write
is the admission, and the change may stand uncommitted for as
long as it is meant to. A raw `git reset --hard <target>` after
a landing therefore restores those files to their committed
bytes silently: a gated jobs-entry flip reverted four times in
one evening that way, each landing's re-sync undoing it without
naming it.

This script is the only sanctioned re-sync form. It

1. censuses the tracked working-tree modifications,
2. holds the re-sync (exit 2, each file named with the
   disposition form it waits on — land, discard, or
   writer-path — never as an opaque count) when any
   modification stands outside the writer-path surface —
   nothing is silently discarded either,
3. snapshots the writer-path surface (tracked files under
   jobs/ and bodies/), resets to the target, and restores the
   snapshot byte-exact, printing one PRESERVED line per file
   carried over the reset — the landing's checklist face,
4. exits 1 naming any file whose restore cannot be verified.

Untracked files (the jobs overlay, state) are never touched:
a reset does not move them, and neither does this script.

Usage: serve_resync.py [--target REF] [--repo PATH] [--check]
       [--dispositions FILE]
--check censuses and reports without resetting.
--dispositions names a JSON file mapping held paths to the
disposition chosen for them (land, discard, or writer-path);
choices are validated and recorded on the hold's output —
recording a disposition never acts on it: the re-sync still
holds until the files themselves are resolved.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

WRITER_PATH_DIRS = ("jobs", "bodies")

# The dispositions a held file waits on, one of which the
# operator records for it before the hold can clear: land
# (commit the change), discard (drop the change), or
# writer-path (the file is writer-path state the census
# mis-split, so it is preserved like jobs/ and bodies/).
DISPOSITIONS = ("land", "discard", "writer-path")


def _held_entry(path, status, dispositions):
    return {"path": path, "status": status,
            "disposition_form": list(DISPOSITIONS),
            "disposition": dispositions.get(path)}


def _load_dispositions(raw_path):
    """The recorded dispositions ({path: choice}) from a
    JSON file; {} when none is named. An unknown choice is
    a usage refusal, named — never a silent ignore."""
    if raw_path is None:
        return {}
    data = json.loads(Path(raw_path).read_text())
    if not isinstance(data, dict):
        raise ValueError("dispositions file is not a JSON object")
    for path, choice in data.items():
        if choice not in DISPOSITIONS:
            raise ValueError(
                f"disposition for {path} is {choice!r}; "
                f"one of {', '.join(DISPOSITIONS)}")
    return data


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "core.fsync=none", *args],
        capture_output=True, text=True)


def _tracked_modifications(repo):
    """(path, status) for every tracked working-tree change."""
    proc = _git(repo, "status", "--porcelain", "--untracked-files=no")
    if proc.returncode != 0:
        raise RuntimeError(f"git status failed: {proc.stderr.strip()}")
    out = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        status, path = line[:2], line[3:]
        if " -> " in path:  # a rename: the destination is the live path
            path = path.split(" -> ", 1)[1]
        out.append((path.strip('"'), status))
    return out


def _scheduling_prefix(script_path, repo):
    """This tree's path inside its repo, from the script's own home."""
    rel = script_path.resolve().relative_to(repo.resolve())
    # <prefix>/ops/serve_resync.py -> <prefix>
    return rel.parent.parent.as_posix()


def census(repo, prefix):
    """Split tracked modifications into (preserved, held)."""
    preserved, held = [], []
    heads = tuple(f"{prefix}/{name}/" for name in WRITER_PATH_DIRS)
    for path, status in _tracked_modifications(repo):
        (preserved if path.startswith(heads) else held).append(
            (path, status))
    return preserved, held


def resync(repo, target, prefix, check_only=False, dispositions=None):
    dispositions = dispositions or {}
    preserved, held = census(repo, prefix)
    if held:
        entries = [_held_entry(p, s, dispositions) for p, s in held]
        for entry in entries:
            form = "|".join(entry["disposition_form"])
            chosen = entry["disposition"] or "unrecorded"
            print(f"HELD {entry['path']} disposition: {chosen} "
                  f"(form: {form})")
        print(json.dumps({"target": target, "held": entries,
                          "preserved": []}))
        return 2
    if check_only:
        for path, _status in preserved:
            print(f"WOULD-PRESERVE {path}")
        print(json.dumps({"target": target, "held": [], "preserved":
                          [p for p, _ in preserved]}))
        return 0
    snapshot = {}
    for path, _status in preserved:
        full = repo / path
        snapshot[path] = full.read_bytes() if full.exists() else None
    proc = _git(repo, "reset", "--hard", target)
    if proc.returncode != 0:
        print(f"serve_resync: reset to {target} failed: "
              f"{proc.stderr.strip()}", file=sys.stderr)
        return 1
    failed = []
    for path, data in snapshot.items():
        full = repo / path
        try:
            if data is None:
                full.unlink(missing_ok=True)
            else:
                full.write_bytes(data)
            standing = full.read_bytes() if full.exists() else None
            if standing != data:
                raise OSError("restored bytes do not match the snapshot")
        except OSError as exc:
            failed.append(path)
            print(f"RESTORE-FAILED {path}: {exc}", file=sys.stderr)
            continue
        print(f"PRESERVED {path}")
    print(json.dumps({"target": target, "held": [], "preserved":
                      [p for p, _ in preserved]}))
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default="origin/main",
                        help="ref the serve checkout re-syncs to")
    parser.add_argument("--repo", default=None,
                        help="repo root (default: derived from this "
                             "script's own location)")
    parser.add_argument("--check", action="store_true",
                        help="census and report only; reset nothing")
    parser.add_argument("--dispositions", default=None,
                        help="JSON file mapping held paths to their "
                             "recorded disposition (land, discard, "
                             "or writer-path); recorded, never acted "
                             "on by the re-sync itself")
    args = parser.parse_args(argv)
    try:
        dispositions = _load_dispositions(args.dispositions)
    except (OSError, ValueError) as exc:
        print(f"serve_resync: dispositions: {exc}", file=sys.stderr)
        return 2
    script = Path(__file__)
    repo = (Path(args.repo) if args.repo
            else script.resolve().parents[3])
    try:
        prefix = _scheduling_prefix(script, repo)
    except ValueError:
        # The script stands outside the repo (the specimens drive
        # it against a fixture repo): the layout mirrors this tree.
        prefix = "pipeline/scheduling"
    return resync(repo, args.target, prefix, check_only=args.check,
                  dispositions=dispositions)


if __name__ == "__main__":
    sys.exit(main())

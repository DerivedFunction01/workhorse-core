#!/usr/bin/env python3
"""Test-isolation state hash: a package's suite runs
wrapped in a snapshot of its real state files; any
difference after the run fails the leg even when
every test passes.
"""
import hashlib
import os


def state_snapshot(base, subpaths, exclude_first=(),
                   skipped=None):
    """{relative path: sha256} over base's state subpaths; a file
    is skipped when its first component is in exclude_first,
    or when unreadable — then named on the skipped list."""
    base = os.path.abspath(base)
    snapshot = {}
    for sub in subpaths:
        start = os.path.join(base, sub) if sub else base
        if not os.path.isdir(start):
            continue
        for dirpath, dirnames, filenames in os.walk(start):
            dirnames[:] = sorted(dirnames)
            for name in sorted(filenames):
                full = os.path.join(dirpath, name)
                within = os.path.relpath(full, start).replace(
                    os.sep, "/")
                if within.split("/", 1)[0] in exclude_first:
                    continue
                rel = os.path.relpath(full, base).replace(os.sep, "/")
                digest = hashlib.sha256()
                try:
                    with open(full, "rb") as fh:
                        for chunk in iter(
                                lambda: fh.read(1 << 20), b""):
                            digest.update(chunk)
                except OSError:
                    if skipped is not None:
                        skipped.append(rel)
                    continue
                snapshot[rel] = digest.hexdigest()
    return snapshot


def changed_paths(before, after):
    """Sorted paths whose digest differs or that exist on
    only one side of the comparison."""
    return sorted(
        path for path in set(before) | set(after)
        if before.get(path) != after.get(path)
    )


class IsolationGuard:
    """Context manager: snapshot on entry; on exit, `changed`
    lists what the wrapped run touched (empty = proof ok)."""

    def __init__(self, base, subpaths, exclude_first=()):
        self.base = base
        self.subpaths = subpaths
        self.exclude_first = tuple(exclude_first)
        self.before = {}
        self.changed = []
        self.skipped = []

    def __enter__(self):
        self.before = state_snapshot(
            self.base, self.subpaths, self.exclude_first,
            skipped=self.skipped)
        return self

    def __exit__(self, *exc):
        after = state_snapshot(
            self.base, self.subpaths, self.exclude_first,
            skipped=self.skipped)
        self.changed = changed_paths(self.before, after)
        return False

    def report(self):
        for path in sorted(set(self.skipped)):
            print("==> test-isolation: note - state file "
                  f"unreadable, skipped: {path}")
        if self.changed:
            print("==> test-isolation proof FAILED: "
                  "the suite changed real state")
            for path in self.changed:
                print(f"    state changed: {path}")
            return 1
        if self.before:
            print(f"==> test-isolation proof ok "
                  f"({len(self.before)} state file(s))")
        return 0

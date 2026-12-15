#!/usr/bin/env python3
"""Foreign-census pass (hourly): the gate's
foreign-content census over the principal tree's
full surface — commit messages over every local
branch, and untracked, non-ignored state outside
the machinery's declared state homes.

The census is the gate component
(pipeline/gate/foreigncensus.py) run in cadence
mode. Exit 0: clean, silent. Exit 3: findings —
the FOREIGN-CENSUS lines print and the job's
report rule speaks them. Exit 1: the census
itself could not run (no provisioned denylist,
no git read) — a machinery failure, reported as
one. The pass writes nothing.
"""
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(
    os.path.dirname(__file__),
    "..", "..", "..", ".."))
sys.path.insert(
    0, os.path.join(REPO_ROOT, "pipeline"))

from gate import foreigncensus  # noqa: E402


def main():
    literals, provisioned = foreigncensus._literals(
        REPO_ROOT)
    if not provisioned:
        print("FOREIGN-CENSUS: ERROR - required "
              "denylist not provisioned on the "
              "principal tree; census cannot run")
        return 1
    rows, failures, scanned = foreigncensus.scan(
        REPO_ROOT, REPO_ROOT,
        untracked=True, all_refs=True)
    if failures:
        for line in foreigncensus.render(
                rows, failures, scanned):
            print(line)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

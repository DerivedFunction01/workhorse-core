#!/usr/bin/env python3
"""Foreign-content census for the venue adapters tree (Step 13).

The standing detector for programme payload trees parked
under pipeline/venue/adapters/{local,colab}/jobs/: every
tree is named with its size, its owning programme (read from
the tree's job.json where it declares one), and its
disposition. This script is a detector only: it deletes
nothing, moves nothing, and calls no external service.

Disposition forms:
- standing: the tree's job.json declares a standing purpose
  (a job meant to be re-fired by name); kept deliberately,
  answered with that purpose.
- re-home-or-reap: single-use job state. Live payload
  re-homes to the owning programme's own repo, or to a
  bucket home through the venue HF adapter route (the
  adapter layer, Lane T Steps 3-5 form, on the Colab
  adapter's pattern) — never a direct HF coupling from
  core or census code. Terminal residue is reaped at
  verdict delivery (venue contract: single-use job state
  is reaped at verdict delivery).
"""

from __future__ import annotations

import argparse
import importlib.util as _ilu
import json
import os
import sys
from pathlib import Path

# The paths spine (paths.py at the package root) owns
# the root derivation; bound by path — the bootstrap
# form, as in the sibling ops reports.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent / "paths.py")
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

ADAPTER_ROUTE_DISPOSITION = (
    "re-home live payload to the owning programme's repo, or to a bucket "
    "home through the venue HF adapter route (adapter layer, Lane T "
    "Steps 3-5 form); reap terminal residue at verdict delivery"
)
STANDING_DISPOSITION = "standing: keep, answered with its standing purpose"


def _tree_bytes(root: Path) -> tuple[int, int]:
    total = 0
    count = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            count += 1
            try:
                total += (Path(dirpath) / name).stat().st_size
            except OSError:
                pass
    return total, count


def _job_decl(tree: Path) -> dict:
    try:
        parsed = json.loads((tree / "job.json").read_text())
    except (OSError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def census_tree(tree: Path) -> dict:
    decl = _job_decl(tree)
    owner = None
    for key in ("programme", "program", "caller", "owner"):
        value = decl.get(key)
        if isinstance(value, str) and value:
            owner = value
            break
    size, files = _tree_bytes(tree)
    standing = bool(decl.get("standing")) or decl.get("form") == "standing"
    return {
        "tree": tree.name,
        "path": str(tree),
        "bytes": size,
        "files": files,
        "owner": owner or "unattributed (owning lane to name)",
        "standing": standing,
        "disposition": STANDING_DISPOSITION if standing else ADAPTER_ROUTE_DISPOSITION,
    }


def census(root: Path) -> list[dict]:
    rows = []
    for venue in ("local", "colab"):
        jobs = root / "pipeline" / "venue" / "adapters" / venue / "jobs"
        if not jobs.is_dir():
            continue
        for tree in sorted(p for p in jobs.iterdir() if p.is_dir()):
            row = census_tree(tree)
            row["venue"] = venue
            rows.append(row)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(_paths.PIPELINE_ROOT.parent),
                    help="repo root (default: derived from this file)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = ap.parse_args()
    rows = census(Path(args.root))
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            print(f"{row['venue']}/{row['tree']}\t{row['bytes']} bytes\t{row['files']} files\t"
                  f"owner: {row['owner']}\tdisposition: {row['disposition']}")
        print(f"total: {len(rows)} trees, {sum(r['bytes'] for r in rows)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())

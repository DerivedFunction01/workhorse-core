#!/usr/bin/env python3
"""One actuation pass for the gap-closure sweep: the gap
actuations and the decision-class actuations in sequence,
each with its standing argv (--once --mode live); the pass
prints both legs' output and fails when either leg does."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    rc = 0
    for name in ("gap-actuate", "decision-actuate"):
        leg = subprocess.run(
            [sys.executable, str(ROOT / "bin" / name),
             "--once", "--mode", "live"])
        if leg.returncode != 0:
            rc = leg.returncode
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

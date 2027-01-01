#!/usr/bin/env python3
"""One watch pass carrying named legs: each leg is one of
the standing watch scripts, run with its standing argv and
no arguments; the pass prints every leg's output and exits
3 when any leg speaks in its exit-3 class, 1 when any leg
fails hard, else 0."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEGS = {
    "load": "load_venue_watch.py",
    "local-test": "local_test_watch.py",
    "file-registry": "file_registry.py",
    "card": "card_watch.py",
    "storage": "storage_watch.py",
}


def main(argv) -> int:
    names = argv[1:]
    if not names or any(n not in LEGS and n != "flap"
                        for n in names):
        print("usage: watch_pass.py <leg> [<leg> ...]",
              file=sys.stderr)
        return 2
    hard = 0
    speak = 0
    for name in names:
        if name == "flap":
            script = HERE.parent / "flap" / "flap_watch.py"
        else:
            script = HERE / LEGS[name]
        rc = subprocess.run(
            [sys.executable, str(script)]).returncode
        if rc == 3:
            speak = 3
        elif rc != 0:
            hard = 1
    return hard or speak


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

#!/usr/bin/env python3
"""The local run-state read (moved out of local_venue
for the file cap): one tri-state read of a local run's
container run dir. The lease module re-exports
read_run_state, so every standing caller
(venue.read_run_state) reads through the same name.
The reader's venue primitives — the run's target and
the ssh argv — are the lease module's own, resolved
at call time through the package, so the two modules
never carry each other's import order."""

import importlib
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

_RUN_ID_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def read_run_state(repo: Path, rec: dict, target: dict | None = None) -> dict:
    """One tri-state read of a local run's container run dir
    (the remote account's runs/<run_id>, the dispatch's
    own layout):

    - "exit": the exit file is present — exit_code, the
      output tail, and finished_at from the exit file's own
      mtime (the run's completion time, not the reader's).
    - "running": the run dir is present with no exit file yet.
    - "dead": the run dir is present with no exit file, and
      root.pid stands naming a process that is not alive —
      the launch wrapper is gone without writing the exit
      file (an OOM kill, an external kill), so the run
      cannot progress; the reading carries the pid. A
      standing root.pid whose process lives, or no
      root.pid at all (the launch window), reads "running".
    - "absent": no run dir at all.
    - "unknown": no target resolves, the run id is not
      path-safe, or the read itself failed — a lost read is
      never a verdict (the session_state rule).

    A pure read: it never starts a transport."""
    run_id = rec.get("run_id")
    if not isinstance(run_id, str) or not _RUN_ID_SAFE.match(run_id):
        return {"reading": "unknown"}
    if target is None:
        target = _lv().run_target(repo, rec)
    if target is None:
        return {"reading": "unknown"}
    remote = (
        f'd="$HOME/runs/{run_id}"; '
        'if [ -f "$d/exit" ]; then echo KIND=exit; '
        'echo "CODE=$(cat "$d/exit")"; '
        'echo "MTIME=$(stat -c %Y "$d/exit" 2>/dev/null)"; '
        "echo TAIL; tail -n 200 \"$d/output.log\" 2>/dev/null; "
        'elif [ -d "$d" ]; then '
        'pid=""; [ -f "$d/root.pid" ] && pid=$(tr -dc "0-9" < "$d/root.pid"); '
        'if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then '
        'echo KIND=dead; echo "PID=$pid"; '
        "else echo KIND=running; fi; "
        "else echo KIND=absent; fi"
    )
    try:
        r = subprocess.run(_lv().ssh_args(repo, target) + [remote], capture_output=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        return {"reading": "unknown"}
    if r.returncode != 0:
        return {"reading": "unknown"}
    lines = r.stdout.decode(errors="replace").splitlines()
    if not lines:
        return {"reading": "unknown"}
    if lines[0] == "KIND=running":
        return {"reading": "running"}
    if lines[0] == "KIND=absent":
        return {"reading": "absent"}
    if lines[0] == "KIND=dead":
        pid = None
        if len(lines) >= 2:
            try:
                pid = int(lines[1].split("=", 1)[1].strip())
            except (IndexError, ValueError):
                pid = None
        return {"reading": "dead", "root_pid": pid}
    if lines[0] != "KIND=exit" or len(lines) < 3:
        return {"reading": "unknown"}
    try:
        code = int(lines[1].split("=", 1)[1].strip())
    except (IndexError, ValueError):
        return {"reading": "unknown"}
    finished = None
    try:
        mtime = int(lines[2].split("=", 1)[1].strip())
        finished = datetime.fromtimestamp(mtime, timezone.utc).isoformat()
    except (IndexError, ValueError):
        pass
    tail = ""
    if len(lines) > 3 and lines[3] == "TAIL" and lines[4:]:
        tail = "\n".join(lines[4:]) + "\n"
    return {"reading": "exit", "exit_code": code, "finished_at": finished, "output_tail": tail}


def _lv():
    return importlib.import_module(".local_venue", __package__)


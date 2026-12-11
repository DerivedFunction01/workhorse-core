"""The venue-side reap payload: the local actuator's
kill instrument, homed as its own leaf.

The local reap rides one SSH exec running this payload
on the venue: sweep the run's match (the root's
descendants, the root's process group, every process
naming the run's directory) with TERM, wait the grace,
KILL the survivors, verify the table empty, and only
then write the run's exit file. Before anything is
signalled, the payload stats the run's declared
heartbeat across its own directories: a heartbeat fresh
inside its window holds the reap — the verdict names
the hold and the reading, and the entry stamps the
record's evidence clocks from it.

The payload is an embedded script because the venue
cannot import this package; its matching walk mirrors
venue_actuate's pure match functions and is pinned
against them by fixtures (tests/runner/
test_venue_actuate.py). build_reap_command embeds one
run's literals into the script; parse_reap_output reads
its one verdict line back. The constants the payload
carries — the reap exit code, the TERM grace, the
heartbeat default window — are homed here with it;
venue_actuate re-exports every moved name for its
standing consumers.
"""

import json

# The exit code a reap writes venue-side: 128 + SIGTERM, the
# code the tree would have reported had the TERM landed on
# the job itself.
REAP_EXIT_CODE = 143

# The TERM grace inside the reap payload before the KILL:
# the reconciliation charter's ~8 s.
TERM_GRACE_S = 8

# A declared heartbeat's default freshness window when the
# manifest names no window of its own: the classifier's
# grace (venue_classify.GRACE_S) — a payload proving life
# at least once per grace period is never the frozen tree
# the wedged verdict describes. The Colab leg's constant
# (colab_actuate.HEARTBEAT_DEFAULT_MAX_AGE_S), mirrored.
HEARTBEAT_DEFAULT_MAX_AGE_S = 600


# --- the reap payload (venue side) ---

_REAP_SCRIPT = """\
import json
import os
import signal
import sys
import time
from pathlib import Path

RUN_ID = __RUN_ID__
ROOT_PID = __ROOT_PID__
TERM_GRACE_S = __TERM_GRACE_S__
REAP_EXIT = __REAP_EXIT__
REMOTE_OUT = __REMOTE_OUT__
HEARTBEAT_NAME = __HEARTBEAT_NAME__
HEARTBEAT_MAX_AGE_S = __HEARTBEAT_MAX_AGE_S__


def read_table():
    procs = {}
    proc_root = Path("/proc")
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return procs
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            text = (entry / "stat").read_text()
        except OSError:
            continue
        rparen = text.rfind(")")
        if rparen < 0:
            continue
        fields = text[rparen + 2:].split()
        if len(fields) < 3:
            continue
        try:
            ppid = int(fields[1])
            pgid = int(fields[2])
        except ValueError:
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().replace(b"\\x00", b" ").decode(errors="replace")
        except OSError:
            cmdline = ""
        try:
            cwd = os.readlink(entry / "cwd")
        except OSError:
            cwd = ""
        procs[pid] = {"ppid": ppid, "pgid": pgid, "cmdline": cmdline, "cwd": cwd}
    return procs


def self_chain(procs):
    chain = set()
    pid = os.getpid()
    while pid and pid > 1 and pid not in chain:
        chain.add(pid)
        entry = procs.get(pid)
        pid = entry["ppid"] if entry else None
    return chain


def names_run_dir(proc, run_dir):
    if run_dir in (proc.get("cmdline") or ""):
        return True
    cwd = proc.get("cwd") or ""
    return cwd == run_dir or cwd.startswith(run_dir + "/")


def matching(procs, root_pid, run_dir, pgid, exclude):
    excluded = set(exclude) | {0, 1}
    matched = set()
    if root_pid is not None and root_pid in procs:
        children = {}
        for pid, proc in procs.items():
            children.setdefault(proc.get("ppid"), []).append(pid)
        stack = [root_pid]
        while stack:
            pid = stack.pop()
            if pid in matched:
                continue
            matched.add(pid)
            stack.extend(children.get(pid, []))
    group = pgid
    if group is None and root_pid is not None and root_pid in procs:
        group = procs[root_pid].get("pgid")
    if group is not None:
        for pid, proc in procs.items():
            if proc.get("pgid") == group:
                matched.add(pid)
    for pid, proc in procs.items():
        if names_run_dir(proc, run_dir):
            matched.add(pid)
    return sorted(matched - excluded)


def heartbeat_reading(run_dir):
    # The freshest mtime of the run's declared heartbeat
    # across its own directories, and the progress the
    # freshest file carries when it parses as JSON with a
    # numeric progress/count field — or (None, None) when
    # the job declares none or no heartbeat stands. The
    # payload rewrites the file on its own cadence through
    # stretches where it produces no output and burns no
    # CPU, so its freshness — read here, venue-side, at
    # the moment of the kill — is the life evidence the
    # CPU samples cannot see. The progress is evidence
    # only: the hold below keys on the mtime alone.
    if not HEARTBEAT_NAME:
        return None, None
    scope = [run_dir]
    if REMOTE_OUT:
        out = REMOTE_OUT if os.path.isabs(REMOTE_OUT) else str(Path.home() / REMOTE_OUT)
        if out != run_dir:
            scope.append(out)
    freshest = None
    freshest_path = None
    for d in scope:
        p = os.path.join(d, HEARTBEAT_NAME)
        try:
            m = os.path.getmtime(p)
        except OSError:
            continue
        if freshest is None or m > freshest:
            freshest, freshest_path = m, p
    progress = None
    if freshest_path is not None:
        try:
            data = json.loads(Path(freshest_path).read_text(errors="replace"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, bool):
            data = None
        if isinstance(data, (int, float)):
            progress = data
        elif isinstance(data, dict):
            for key in ("progress", "count", "decided", "completed"):
                value = data.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    progress = value
                    break
    return freshest, progress


def signal_all(pids, sig):
    sent = []
    for pid in pids:
        try:
            os.kill(pid, sig)
            sent.append(pid)
        except (ProcessLookupError, PermissionError):
            continue
    return sent


def main():
    run_dir = str(Path.home() / "runs" / RUN_ID)
    procs = read_table()
    exclude = self_chain(procs)
    root_entry = procs.get(ROOT_PID) if ROOT_PID is not None else None
    root_pgid = root_entry.get("pgid") if root_entry else None
    matched = matching(procs, ROOT_PID, run_dir, root_pgid, exclude)
    hb_mtime, hb_progress = heartbeat_reading(run_dir)
    if hb_mtime is not None and time.time() - hb_mtime <= HEARTBEAT_MAX_AGE_S:
        # The payload proved life venue-side at the moment
        # of the kill: its declared heartbeat stands fresh
        # inside its window. Signal nothing; the verdict
        # names the hold and the reading, and the entry
        # stamps the record's evidence clocks from it.
        verdict = {
            "run_id": RUN_ID,
            "root_pid": ROOT_PID,
            "matched": matched,
            "termed": [],
            "killed": [],
            "survivors": matched,
            "verified_gone": False,
            "exit_code": None,
            "exit_written": False,
            "held_heartbeat": True,
            "heartbeat_mtime": hb_mtime,
        }
        if hb_progress is not None:
            verdict["heartbeat_progress"] = hb_progress
        print("REAPJ " + json.dumps(verdict))
        return
    termed = signal_all(matched, signal.SIGTERM)
    deadline = time.time() + TERM_GRACE_S
    left = matching(read_table(), ROOT_PID, run_dir, root_pgid, exclude)
    while left and time.time() < deadline:
        time.sleep(0.5)
        left = matching(read_table(), ROOT_PID, run_dir, root_pgid, exclude)
    killed = []
    if left:
        killed = signal_all(left, signal.SIGKILL)
        time.sleep(1)
    final = matching(read_table(), ROOT_PID, run_dir, root_pgid, exclude)
    verified = not final
    exit_path = Path(run_dir) / "exit"
    exit_code = None
    exit_written = False
    if exit_path.exists():
        try:
            exit_code = int(exit_path.read_text().strip())
        except (OSError, ValueError):
            exit_code = None
    if verified and exit_code is None:
        try:
            exit_path.write_text(str(REAP_EXIT) + "\\n")
            exit_code = REAP_EXIT
            exit_written = True
        except OSError:
            pass
    print("REAPJ " + json.dumps({
        "run_id": RUN_ID,
        "root_pid": ROOT_PID,
        "matched": matched,
        "termed": termed,
        "killed": killed,
        "survivors": final,
        "verified_gone": verified,
        "exit_code": exit_code,
        "exit_written": exit_written,
    }))


main()
"""


def build_reap_command(
    run_id: str, root_pid, *, heartbeat=None, heartbeat_max_age_s=None, remote_out=None
) -> str:
    """The single SSH exec payload for one reap: sweep the
    run's whole match (tree, process group, run-dir name)
    with TERM, wait the grace, KILL the survivors, verify
    the table empty, and only then write the exit file.
    The run id and root pid are embedded as literals (the
    sampler payload's form); the run id is a dispatcher-
    minted name, never free text. The run's heartbeat
    declaration rides the same way (the record's stamped
    basename and its freshness window — the classifier's
    grace when the manifest declares no window of its
    own): the payload stats the heartbeat before it
    signals anything, and a fresh one holds the reap. A
    local record carries no remote_out today (the local
    job's own dir is its run dir); the scope leg stands
    for a record that ever carries one, resolved
    venue-side exactly as the Colab payload resolves its."""
    window = heartbeat_max_age_s if heartbeat_max_age_s else HEARTBEAT_DEFAULT_MAX_AGE_S
    script = (
        _REAP_SCRIPT.replace("__RUN_ID__", json.dumps(str(run_id)))
        .replace("__ROOT_PID__", json.dumps(root_pid))
        .replace("__TERM_GRACE_S__", str(TERM_GRACE_S))
        .replace("__REAP_EXIT__", str(REAP_EXIT_CODE))
        .replace("__REMOTE_OUT__", json.dumps(str(remote_out or "")))
        .replace("__HEARTBEAT_NAME__", json.dumps(str(heartbeat or "")))
        .replace("__HEARTBEAT_MAX_AGE_S__", str(int(window)))
    )
    return "python3 - <<'VENUE_REAP_EOF'\n" + script + "VENUE_REAP_EOF\n"


def parse_reap_output(text: str):
    """Reap payload output -> its verdict dict, or None when
    no REAPJ line arrived (the exec failed, timed out, or
    the venue answered something else — an unread reap is a
    hold, never a settle)."""
    for line in (text or "").splitlines():
        if line.startswith("REAPJ "):
            try:
                data = json.loads(line[6:])
            except ValueError:
                return None
            return data if isinstance(data, dict) else None
    return None

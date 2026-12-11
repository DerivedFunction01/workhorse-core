"""Forwarder revival: the serialized, evidence-barred half
of local_venue's transport keeping.

The defect this leaf cures: ensure_transport took its
stale verdict (port answers, SSH banner fails) independently
in every calling process and killed and relaunched on it
at once. Concurrent probe and dispatch callers raced — a
still-establishing relaunch read stale to the next caller,
which killed and relaunched again, and every kill severed
other consumers' in-flight launches. The substrate is by
design (the runtime proxy's per-shell credentials die
unpredictably; the forwarder re-reads its pin on every
CONNECT and keeps its outcomes in a state file beside the
pin) — the defect was the revival policy, and the policy
lives here:

- Revival is serialized cross-process: a per-target lock
  beside the pin wraps the stale-verdict → kill → relaunch
  sequence. A caller that finds a revival in progress
  waits for its outcome and re-reads the healed state
  rather than judging the establishing instance.
- A kill is licensed by the forwarder's own state file,
  never by one caller's banner reads: the instance must
  be older than the grace, its failure must have
  sustained across the window (failing_since), its
  overall last outcome must be a failure, and every
  credential source it has attempted must stand failing.
  A restock gets that whole window to take effect — the
  caller's banner reads themselves drive CONNECTs over
  the fresh credential — so the kill is the last resort.

The listener/kill cluster also homes here (it is the
revival's hand): the one process a revival may ever kill
is the marked forwarder actually listening on the
target's port.
"""

import json
import os
import time
from datetime import datetime
from pathlib import Path

from ..core import foundation

REVIVAL_GRACE_S = 60
REVIVAL_WINDOW_S = 60
REVIVAL_LOCK_WAIT_S = 90
_LOCK_STALE_S = REVIVAL_LOCK_WAIT_S + 120
_LOCK_POLL_S = 0.25

_FORWARDER_MARK = "local_compute_fwd"
_ESTABLISHED = "established"


def read_state(pin: Path) -> dict | None:
    """The forwarder's state record beside the pin, or None
    when it does not stand or does not parse — an absent
    record licenses nothing."""
    try:
        data = json.loads(Path(str(pin) + ".state.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _is_failure(outcome) -> bool:
    return isinstance(outcome, str) and outcome not in ("", _ESTABLISHED)


def kill_licensed(state: dict | None, now: datetime) -> bool:
    """Whether the state record licenses killing the
    instance it describes: old enough to be past its
    establishing grace, failing since before the window,
    failing overall, and failing on every credential
    source it has attempted. Anything short of the whole
    bar — a young instance, a fresh failure, one source
    still establishing, no record at all — is a heal-in-
    place state, never a kill."""
    if not state:
        return False
    now_s = now.timestamp()
    started = foundation.epoch(state.get("started_at"))
    if started is None or now_s - started < REVIVAL_GRACE_S:
        return False
    failing_since = foundation.epoch(state.get("failing_since"))
    if failing_since is None or now_s - failing_since < REVIVAL_WINDOW_S:
        return False
    if not _is_failure(state.get("last_outcome")):
        return False
    sources = state.get("sources")
    if not isinstance(sources, dict) or not sources:
        return False
    attempted = 0
    for entry in sources.values():
        if not isinstance(entry, dict):
            return False
        if not entry.get("attempts"):
            continue
        attempted += 1
        if not _is_failure(entry.get("last_outcome")):
            return False
    return attempted > 0


class revival_lock:
    """The per-target revival lock: a create-exclusive
    file beside the pin. Entering waits up to
    REVIVAL_LOCK_WAIT_S for a revival already in progress
    and reports whether the lock was taken — a caller
    that could not take it judges nothing. A lock older
    than the stale bound is a dead holder's and is broken.
    """

    def __init__(self, pin: Path):
        self._path = Path(str(pin) + ".revival.lock")
        self._held = False

    def __enter__(self) -> bool:
        deadline = time.monotonic() + REVIVAL_LOCK_WAIT_S
        while True:
            try:
                fd = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                try:
                    age = time.time() - self._path.stat().st_mtime
                except OSError:
                    age = 0.0
                if age > _LOCK_STALE_S:
                    try:
                        self._path.unlink()
                    except OSError:
                        pass
                    continue
                if time.monotonic() >= deadline:
                    return False
                time.sleep(_LOCK_POLL_S)
                continue
            except OSError:
                return False
            try:
                os.write(fd, f"{os.getpid()}\n".encode())
            finally:
                os.close(fd)
            self._held = True
            return True

    def __exit__(self, *exc) -> bool:
        if self._held:
            self._held = False
            try:
                self._path.unlink()
            except OSError:
                pass
        return False


def _listen_inodes(port: int, net_tcp: str) -> set[str]:
    """The socket inodes bound in LISTEN on a port, parsed from
    /proc/net/tcp-format text."""
    inodes = set()
    for line in net_tcp.splitlines()[1:]:
        parts = line.split()
        if len(parts) > 9 and parts[3] == "0A":
            try:
                if int(parts[1].split(":")[1], 16) == port:
                    inodes.add(parts[9])
            except (IndexError, ValueError):
                continue
    return inodes


def _listener_pid(target: dict) -> int | None:
    """The pid actually listening on the target's port, found
    by matching the listen socket's inode against /proc/*/fd:
    the one process a revival may ever kill, since it alone
    holds the port the target's clients dial."""
    port = int(target.get("port") or 22)
    inodes: set[str] = set()
    for name in ("tcp", "tcp6"):
        try:
            inodes |= _listen_inodes(port, Path(f"/proc/net/{name}").read_text())
        except OSError:
            continue
    if not inodes:
        return None
    try:
        procs = list(Path("/proc").glob("[0-9]*"))
    except OSError:
        return None
    for proc in procs:
        try:
            fds = list((proc / "fd").iterdir())
        except OSError:
            continue
        for fd in fds:
            try:
                link = os.readlink(fd)
            except OSError:
                continue
            if link.startswith("socket:[") and link[8:-1] in inodes:
                try:
                    return int(proc.name)
                except ValueError:
                    return None
    return None


def _proc_cmdline(pid: int) -> bytes:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return b""


def _kill_forwarders(target: dict) -> int:
    """SIGTERM the target's own forwarder: the process
    listening on the target's port, confirmed by the adapter
    script's name in its cmdline. Listener-scoped, never
    pattern-scoped — a caller whose command text merely
    mentions the forwarder path is not the forwarder (an
    earlier pattern match killed exactly such a caller
    mid-activation), and another target's forwarder listens
    on another port and is never this target's to take. The
    stale half of a revival: a forwarder whose credential
    died cannot heal in place when every candidate it holds
    is dead, so it makes room for the relaunch."""
    pid = _listener_pid(target)
    if pid is None or pid == os.getpid():
        return 0
    if _FORWARDER_MARK.encode() not in _proc_cmdline(pid):
        return 0
    try:
        os.kill(pid, 15)
        return 1
    except OSError:
        return 0

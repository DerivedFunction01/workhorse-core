"""Forwarder revival: the serialized, evidence-barred half
of local_venue's transport keeping.
The defect this leaf cures: ensure_transport took its
stale verdict (port answers, SSH banner fails) independently
"""

import json
import os
import time
from datetime import datetime
from pathlib import Path

from ..core import foundation

import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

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
    """
    if not state:
        return False
    now_s = now.timestamp()
    started = foundation.epoch(state.get("started_at"))
    if started is None or now_s - started < tunables.value("revival_grace_s"):
        return False
    failing_since = foundation.epoch(state.get("failing_since"))
    if failing_since is None or now_s - failing_since < tunables.value("revival_window_s"):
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
    tunables.value("revival_lock_wait_s") for a revival already in progress
    """

    def __init__(self, pin: Path):
        self._path = Path(str(pin) + ".revival.lock")
        self._held = False

    def __enter__(self) -> bool:
        deadline = time.monotonic() + tunables.value("revival_lock_wait_s")
        while True:
            try:
                fd = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                try:
                    age = time.time() - self._path.stat().st_mtime
                except OSError:
                    age = 0.0
                if age > (tunables.value("revival_lock_wait_s") + 120):
                    try:
                        self._path.unlink()
                    except OSError:
                        pass
                    continue
                if time.monotonic() >= deadline:
                    return False
                time.sleep(tunables.value("revival_lock_poll_s"))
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
    """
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
    """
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

"""The funnel-side writer route: one home for the venue sync
package's non-lease state writes (contract 15).
The writers homed here are the short-lived funnel-class
processes: the Colab CLI funnel's own state (the credential
"""

from __future__ import annotations

import errno
import sys
import importlib.util as _ilu
import os
import time
from pathlib import Path
_env_spec = _ilu.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "env.py"))
env = _ilu.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

# The paths spine (paths.py at the package root) owns the
# root derivation; bound by path — the bootstrap form.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent / "paths.py")
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

# The route's /ops caller: the workhorse machinery caller,
# registered in the scheduler's connector registry with the
# write-state scope (contract 04, §10.1); its raw token
CALLER = "workhorse"

# The denial signature: the flap denies the write syscalls
# with EPERM (the sandbox's fsync/open denial) or EDQUOT
# (the wave's quota face). Any other failure — a read-back
DENIAL_ERRNOS = frozenset({errno.EPERM, errno.EDQUOT})

DEFAULT_BACKOFF_S = (3.0, 8.0, 20.0)

# The /ops client's two transport faces, as its perform()
# publishes them in the WriterError detail: the request
# provably never left, or it was sent and its response was
_UNREACHABLE_MARK = "ops server unreachable"
_LOST_MARK = "response was lost"


class _InlineWriterError(Exception):
    """The WriterError shape for the no-platform-tree world:
    the platform writer's error contract (a name from its
    closed table, a detail), carried by this module when
    """

    def __init__(self, name, detail=""):
        super().__init__(detail or name)
        self.name = name
        self.detail = detail or name


def _load_module(name, cand):
    if cand.exists():
        spec = _ilu.spec_from_file_location(name, cand)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    return None


WRITER = _load_module("pipeline_platform_writer", _paths.PLATFORM_WRITER)
OPS_CLIENT = _load_module("pipeline_platform_ops_client", _paths.PLATFORM_OPS_CLIENT)

WriterError = WRITER.WriterError if WRITER is not None else _InlineWriterError


def _attempts(env) -> int:
    try:
        n = int(env.get("VENUE_WRITER_ATTEMPTS", ""))
    except ValueError:
        return tunables.value("writer_route_attempts")
    return n if n >= 1 else tunables.value("writer_route_attempts")


def _backoff(env) -> tuple:
    raw = env.get("VENUE_WRITER_BACKOFF_S", "")
    try:
        parts = tuple(float(p) for p in raw.split(",") if p.strip())
    except ValueError:
        return DEFAULT_BACKOFF_S
    if not parts or any(p < 0 for p in parts):
        return DEFAULT_BACKOFF_S
    return parts


def _is_denial(exc) -> bool:
    """True when the failure is a write denial: an OSError
    carrying EPERM/EDQUOT anywhere in the cause chain (the
    platform writer wraps the denied syscall into its
    """
    seen = set()
    cur = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, OSError) and cur.errno in DENIAL_ERRNOS:
            return True
        cur = cur.__cause__ if cur.__cause__ is not None else cur.__context__
    return False


def _is_transport_failure(exc) -> bool:
    return (
        getattr(exc, "name", None) == "io_error"
        and (_UNREACHABLE_MARK in exc.detail or _LOST_MARK in exc.detail)
    )


def _inline_write(path: Path, data: bytes, mode) -> None:
    """The staged protocol inline (contract 15): stage to a
    fresh sibling, fsync, read back and compare, stamp the
    mode, rename over. The last-resort form for a tree with
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.sched-tmp-{os.getpid()}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        with open(tmp, "rb") as fh:
            if fh.read() != data:
                raise WriterError("verify_failed", f"read-back mismatch for {path}")
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except WriterError:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise WriterError("io_error", str(exc)) from exc


def _local_write(path: Path, data: bytes, mode) -> None:
    """One local attempt: the platform writer where the tree
    provides it, else the protocol inline."""
    if WRITER is not None:
        WRITER.staged_write(str(path), data, mode=mode)
        return
    _inline_write(path, data, mode)


def _local_write_with_retry(path: Path, data: bytes, mode) -> None:
    """The local leg under denial retry: a denial is a wave,
    and the wave passes; a non-denial failure raises at
    once. Exhaustion raises the last denial with the target
    """
    attempts = _attempts(env.mapping())
    backoff = _backoff(env.mapping())
    for attempt in range(attempts):
        try:
            _local_write(path, data, mode)
            return
        except Exception as exc:  # noqa: BLE001 - classified below
            if not _is_denial(exc) or attempt == attempts - 1:
                raise
            time.sleep(backoff[min(attempt, len(backoff) - 1)])


def staged_write(path, data: bytes, mode: int | None = None) -> None:
    """Write bytes to path through the writer route: the
    /ops service performs it where the service answers; a
    transport failure falls back to the local staged
    """
    target = Path(path)
    if OPS_CLIENT is not None:
        try:
            OPS_CLIENT.staged_write(CALLER, str(target), data, mode=mode)
            return
        except OPS_CLIENT.WriterError as exc:
            if not _is_transport_failure(exc):
                if WRITER is not None and not isinstance(exc, WRITER.WriterError):
                    raise WRITER.WriterError(exc.name, exc.detail) from exc
                raise
            # Transport failure: the service did not answer
            # (or its answer was lost). Fall through to the
            # local leg — the same bytes, the same protocol.
    _local_write_with_retry(target, data, mode)

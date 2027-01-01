#!/usr/bin/env python3
"""The launch window's beat: its periodic witness writes,
guarded against the writer's transient classes.
The launch window (execute.execute) restamps the record
before each funnel call it makes — its own session create
"""

import os
import sys
import time

from .foundation import now
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
# The /ops client's two transport faces, as its
# perform() publishes them in the WriterError detail.
# Stated here, not imported — the client's constants
_UNREACHABLE_MARK = "ops server unreachable"
_LOST_MARK = "response was lost"



def _attempts(env) -> int:
    try:
        n = int(env.get("VENUE_BEAT_ATTEMPTS", ""))
    except ValueError:
        return tunables.value("beat_attempts")
    return n if n >= 1 else tunables.value("beat_attempts")


def _retry_s(env) -> float:
    try:
        s = float(env.get("VENUE_BEAT_RETRY_S", ""))
    except ValueError:
        return tunables.value("beat_retry_s")
    return s if s >= 0 else tunables.value("beat_retry_s")


def is_transient_write_failure(exc) -> bool:
    """True when the failure is one of the writer's
    transient transport classes. Classified by face
    (the error's name and detail), never by class
    """
    detail = getattr(exc, "detail", "") or ""
    return getattr(exc, "name", None) == "io_error" and (
        _UNREACHABLE_MARK in detail or _LOST_MARK in detail
    )


class LaunchBeat:
    """The window's beat and its witness-write guard.
    Callable as the heartbeat the launch helpers take
    (restamp launch_window_at, then a witness write);
    """

    def __init__(self, rec: dict, save, log) -> None:
        self._rec = rec
        self._save = save
        self._log = log
        self._failures = 0

    def __call__(self) -> None:
        self._rec["launch_window_at"] = now()
        self.witness_save()

    def witness_save(self) -> None:
        """One witness write under the guard: a
        transient writer failure is retried to the
        beat's bound, then recorded on the record's
        """
        attempts = _attempts(env.mapping())
        retry_s = _retry_s(env.mapping())
        for attempt in range(attempts):
            try:
                self._save(self._rec)
            except Exception as exc:  # noqa: BLE001 - classified below
                if not is_transient_write_failure(exc):
                    raise
                if attempt < attempts - 1:
                    time.sleep(retry_s)
                    continue
                self._failures += 1
                face = f"{exc.name}: {exc.detail}"
                self._rec["beat_failure"] = {
                    "at": now(),
                    "error": face[-300:],
                    "failures": self._failures,
                }
                self._log(
                    self._rec,
                    f"beat save failed ({face}); the window continues",
                )
                return
            if self._failures or "beat_failure" in self._rec:
                self._rec.pop("beat_failure", None)
                self._failures = 0
            return

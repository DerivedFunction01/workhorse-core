#!/usr/bin/env python3
"""The launch window's beat: its periodic witness writes,
guarded against the writer's transient classes.

The launch window (execute.execute) restamps the record
before each funnel call it makes — its own session create
and seed / launch execs, and every call inside the launch
helpers it threads through (launch.upload_one and kin) —
so the record's launch_window_at prices the window by
its last call: a live-but-slow window refreshes the
stale-starting clock (starting_settle reads the stamp as
launcher evidence) per call, and a dead one ages from
its last call instead of its birth. The stamp is a plain
stamp, not a dict like upload_progress: it carries no
facts beyond aliveness — launch_phase already names
where the window stands — so the clock reads it on its
one plain-key path. The same guard covers the window's
other periodic witness writes: the launch-phase stamp,
the per-file upload-progress stamp, the seed readback
annotation, the launch_at stamp. Every one of them is a
witness — its loss loses nothing but freshness, and the
next stamp supersedes it.

The death this guard cures: a witness write rides the
unified writer through the /ops service, and when the
service stands in a transient unreachable window (a
serve restart, an occupied route), the writer's
WriterError propagates out of the beat and kills the
launch daemon mid-window — three plant fires in one day
died in their upload phase with bytes_moved 0, their
records terminalizing failed / dispatch-blocked on the
machinery's clock while the sessions they were planting
stood healthy. The write's failure was never the
channel's and never the record's: the daemon was killed
by its own witness.

The guard: a witness write that fails on the writer's
TRANSIENT classes never propagates. The transient
classes are the /ops client's two transport faces,
published in its WriterError detail — io_error naming
"ops server unreachable" (the request provably never
left; nothing was performed) or "response was lost"
(the request was sent and its outcome is unknown; a
record save is a full replace of the record's current
state, so a repeat leaves the same state the lost
attempt would have — the client's own staged_write
construction). Anything else the writer raises is a
real failure and propagates unchanged: a refusal
(outside_scope, bad_request), a verify failure, a
server-side io_error carrying an OS error string (a
well-formed answer, final by the writer route's own
rule). The guard blunts nothing load-bearing: the
window's load-bearing saves — the state=running
transition, the launch-confirmation saves, the
detached-launch save, every mark_terminal — keep
calling records.save_record directly, exactly as
before, and a transient failure there still fails the
launch as it always has.

A failed witness write retries inside the beat's own
bound (BEAT_ATTEMPTS total tries, BEAT_RETRY_S apart;
env VENUE_BEAT_ATTEMPTS / VENUE_BEAT_RETRY_S, read at
call time, the writer route's env discipline): the
/ops client already rides its own ladder (4 attempts
over ~31 s) before it raises unreachable, so the
beat's retry is deliberately small — it covers the
seam where the ladder exhausts just before the serve
returns, and a standing outage cannot spin the
window, whose funnel calls price in minutes above
the beat's worst case. A write still failed across
the bound stamps the record's beat_failure face in
memory (it lands with the next successful save of
any kind) and logs the failure through the window's
own log line; the next successful witness write
clears the face and the consecutive count. A record
whose beat face stands stale is read by the
collection machinery as unknown, never as death —
the stale-starting clock prices hours, an outage
prices minutes.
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
# The /ops client's two transport faces, as its
# perform() publishes them in the WriterError detail.
# Stated here, not imported — the client's constants
# are its own surface's, and this leaf loads where
# only the writer's error contract exists (the writer
# route's own discipline for the same marks).
_UNREACHABLE_MARK = "ops server unreachable"
_LOST_MARK = "response was lost"

DEFAULT_ATTEMPTS = 2
DEFAULT_RETRY_S = 5.0


def _attempts(env) -> int:
    try:
        n = int(env.get("VENUE_BEAT_ATTEMPTS", ""))
    except ValueError:
        return DEFAULT_ATTEMPTS
    return n if n >= 1 else DEFAULT_ATTEMPTS


def _retry_s(env) -> float:
    try:
        s = float(env.get("VENUE_BEAT_RETRY_S", ""))
    except ValueError:
        return DEFAULT_RETRY_S
    return s if s >= 0 else DEFAULT_RETRY_S


def is_transient_write_failure(exc) -> bool:
    """True when the failure is one of the writer's
    transient transport classes. Classified by face
    (the error's name and detail), never by class
    identity: the writer's WriterError is loaded by
    path at several seams, and each load is a distinct
    class object carrying the same contract — the
    writer route's classification reads the face for
    the same reason."""
    detail = getattr(exc, "detail", "") or ""
    return getattr(exc, "name", None) == "io_error" and (
        _UNREACHABLE_MARK in detail or _LOST_MARK in detail
    )


class LaunchBeat:
    """The window's beat and its witness-write guard.

    Callable as the heartbeat the launch helpers take
    (restamp launch_window_at, then a witness write);
    witness_save() is the same write without the
    restamp, for the window's other witness stamps.
    `save` is the record save (records.save_record in
    the window) and `log` the window's daemon log line
    (execute._daemon_log_line) — both injected so the
    guard's specimens drive it over scripted saves."""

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
        beat_failure face and the daemon log — never
        raised. A non-transient failure raises
        unchanged, and a success clears the face."""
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

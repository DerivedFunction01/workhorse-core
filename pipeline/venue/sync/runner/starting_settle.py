#!/usr/bin/env python3
"""The stale-"starting" settle's clock and its Colab leg.

A record stranded in "starting" — its launcher died
before the launch landed — is settled on launcher-side
evidence alone. The clock (_freshest_launcher_stamp) is
shared with the local leg, which lives in
local_settle.py with its own clock; the Colab leg lives
here with the clock it reads. sweep.py re-exports the
bound and calls the leg from its census branch.
"""

from datetime import datetime, timezone

from .driver_face import driver_face
from .foundation import RUNS
from .records import checkpoint_terminal_face, mark_terminal, settle_from_terminal_face

# The stale-"starting" bound for the sweep: "starting" is a
# pre-launch state whose worst legitimate hold is one wedged
# upload call (subprocess bound 3600 s) plus the phases around
# it, so the bound sits at twice that call. Past it, with no
# fresher stamp or save, the launcher died before the launch.
STALE_STARTING_S = 7200


def _freshest_launcher_stamp(rec: dict, keys: tuple) -> float | None:
    """The freshest parseable launcher-side stamp among
    keys, plus the launch window's own stamps where the
    record carries them — the per-file progress stamp
    (upload_progress, execute's leg) and the window
    heartbeat (launch_window_at: execute stamps it before
    every funnel call the window makes, its own execs and
    the launch helpers' alike) — as an epoch, or None
    when nothing parses. The stale-starting legs' one
    clock: only stamps the launcher itself writes count,
    never the attendance stamps (last_evidence_at /
    collector_at) or the record file's mtime, which the
    reconciles' own attendance saves advance — a clock
    reading those could never age under attention, which
    is exactly how the local specimen survived 3.5 h
    attended. The heartbeat is what prices a window that
    lands no files for a long stretch — a branch clone, a
    seed apply, a stalled probe's retries: alive, it
    refreshes per funnel call; dead, the record ages from
    its last call, not from its birth."""
    stamps = []
    for key in keys:
        try:
            if rec.get(key):
                stamps.append(datetime.fromisoformat(rec[key]).timestamp())
        except ValueError:
            pass
    progress = rec.get("upload_progress")
    if isinstance(progress, dict):
        try:
            if progress.get("at"):
                stamps.append(datetime.fromisoformat(progress["at"]).timestamp())
        except ValueError:
            pass
    try:
        if rec.get("launch_window_at"):
            stamps.append(datetime.fromisoformat(rec["launch_window_at"]).timestamp())
    except ValueError:
        pass
    return max(stamps) if stamps else None


def _colab_starting_launch_test(rec: dict, terminal_state=None) -> dict | None:
    """The stale-"starting" settle for a COLAB record — the
    local leg's sibling (sweep._local_starting_launch_test),
    factored out of the census branch where it stood
    inline with a clock that read attendance stamps and
    the record file's mtime. The specimen class: a launch
    window whose firing process died mid-window (the
    upload wedge left sixteen records at
    starting / uploading with frozen evidence for hours)
    strands the record pre-launch, reading as in-flight
    work and holding its caller's claim evidence. The
    clock is the local leg's discipline, for its reason:
    launcher-side stamps only — started_at, resumed_at,
    claim_adopted_at, launch_at, and the window's per-file
    progress stamp inside the shared clock — never the
    attendance stamps or the file mtime attention
    rewrites. A live daemon driver defeats the settle at
    any age (the daemon-orphan branch's negative
    specimen: a daemon queued behind the session launch
    lock is healthy in this state with no fresher stamp),
    and a window still landing files keeps its progress
    stamp fresh and is never settled — as a window in a
    fileless stretch keeps its heartbeat fresh, one stamp
    per funnel call, and is never settled either. Past
    STALE_STARTING_S on that clock — twice the worst
    legitimate pre-launch hold, one wedged upload call's
    bound plus the phases around it — the record settles
    failed / launch-lost with its frozen launch phase
    named."""
    # The venue-side terminal face first (consolidation
    # C1, records.checkpoint_terminal_face — the shared
    # read, no per-path copy): a fresh reader state the
    # caller supplies, or a checkpoint face stamped on
    # the record by a fresh read, settles the record on
    # its venue-side verdict — a run that completed
    # venue-side never settles as a launch death because
    # its record face froze (the T203731Z specimen).
    face = checkpoint_terminal_face(terminal_state) if terminal_state is not None \
        else checkpoint_terminal_face(rec.get("venue_reader_state"))
    if face is not None and settle_from_terminal_face(rec, face):
        return {"run_id": rec["run_id"], "job": rec.get("job"), "action": f"settled {face['state']} from the venue-side checkpoint terminal face (exit {face['exit_code']}): the record face read launch-dead over a venue-side terminal run"}
    if rec.get("daemon_child_pid") is not None:
        # A record carrying a driver stamp is guarded by
        # the driver face (driver_face), not the bare pid
        # reading: a stamp that reads alive — or cannot be
        # read at all, a malformed stamp or a table that
        # cannot see the driver — is not decidable as dead,
        # and this clock never settles over it. A record
        # carrying no driver stamp has no face to read:
        # the clock below is its verdict, as before.
        if driver_face(rec)["reading"] != "dead":
            return None
    freshest = _freshest_launcher_stamp(rec, ("started_at", "resumed_at", "claim_adopted_at", "launch_at"))
    if freshest is None:
        try:
            freshest = (RUNS / f"{rec['run_id']}.json").stat().st_mtime
        except OSError:
            freshest = None
    age = datetime.now(timezone.utc).timestamp() - freshest if freshest is not None else 0
    if age <= STALE_STARTING_S:
        return None
    phase = rec.get("launch_phase") or "pre-launch"
    mark_terminal(rec, "failed", launch_lost=True, error=f"record still 'starting' {int(age // 60)} min after its freshest launcher stamp, frozen in launch phase '{phase}': the launcher died before the launch landed; relaunch with --resume {rec['run_id']} to retry")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (launch-lost): stale Colab 'starting' record whose launcher died mid-window (frozen phase named in the error); relaunch with --resume RUN_ID"}

#!/usr/bin/env python3
"""The stale-"starting" settle's clock and its Colab leg.
A record stranded in "starting" — its launcher died
before the launch landed — is settled on launcher-side
evidence alone. The clock (_freshest_launcher_stamp) is
"""

from datetime import datetime, timezone

from .driver_face import driver_face
from .foundation import RUNS
from .records import checkpoint_terminal_face, mark_terminal, settle_from_terminal_face

# The stale-"starting" bound for the sweep: "starting" is a
# pre-launch state whose worst legitimate hold is one wedged
# upload call (subprocess bound 3600 s) plus the phases around
import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


def stale_starting_s() -> float:
    return tunables.value("starting_stale_s")


def _freshest_launcher_stamp(rec: dict, keys: tuple) -> float | None:
    """The freshest parseable launcher-side stamp among
    keys, plus the launch window's own stamps where the
    record carries them — the per-file progress stamp
    """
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
    """
    # The venue-side terminal face first (consolidation
    # C1, records.checkpoint_terminal_face — the shared
    # read, no per-path copy): a fresh reader state the
    face = checkpoint_terminal_face(terminal_state) if terminal_state is not None \
        else checkpoint_terminal_face(rec.get("venue_reader_state"))
    if face is not None and settle_from_terminal_face(rec, face):
        return {"run_id": rec["run_id"], "job": rec.get("job"), "action": f"settled {face['state']} from the venue-side checkpoint terminal face (exit {face['exit_code']}): the record face read launch-dead over a venue-side terminal run"}
    if rec.get("daemon_child_pid") is not None:
        # A record carrying a driver stamp is guarded by
        # the driver face (driver_face), not the bare pid
        # reading: a stamp that reads alive — or cannot be
        if driver_face(rec)["reading"] != "dead":
            return None
    freshest = _freshest_launcher_stamp(rec, ("started_at", "resumed_at", "claim_adopted_at", "launch_at"))
    if freshest is None:
        try:
            freshest = (RUNS / f"{rec['run_id']}.json").stat().st_mtime
        except OSError:
            freshest = None
    age = datetime.now(timezone.utc).timestamp() - freshest if freshest is not None else 0
    if age <= tunables.value("starting_stale_s"):
        return None
    phase = rec.get("launch_phase") or "pre-launch"
    mark_terminal(rec, "failed", launch_lost=True, error=f"record still 'starting' {int(age // 60)} min after its freshest launcher stamp, frozen in launch phase '{phase}': the launcher died before the launch landed; relaunch with --resume {rec['run_id']} to retry")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (launch-lost): stale Colab 'starting' record whose launcher died mid-window (frozen phase named in the error); relaunch with --resume RUN_ID"}

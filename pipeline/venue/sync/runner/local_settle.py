#!/usr/bin/env python3
"""The sweep's local legs: the stale-state launch tests
and the evidence-age clock the local reconcile reads.
The local legs live here with their clock
(tunables.value("local_stale_running_s")), the mirror of starting_settle.py's
"""

import importlib
from datetime import datetime, timezone

from .starting_settle import _freshest_launcher_stamp


def _foundation():
    """The package's foundation module, resolved at
    call time: this leaf is import-cached across the
    suites' per-test foundation registrations, so a
    """
    return importlib.import_module(".foundation", __package__)


def _records():
    """The package's records module, resolved at call
    time on the same rule as _foundation."""
    return importlib.import_module(".records", __package__)

# A record still in "running" (the pre-confirmation state) this
# long after its start, with no fresher evidence, had its
# launcher die mid-launch: live launchers pass through the state
import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
# The stale-"starting" bound (STALE_STARTING_S) lives with


def _local_adapter():
    """The local adapter, through the sweep's own
    adapter seam (sweep._adapter, resolved at call
    time): the seam is the settlement table's one
    """
    return importlib.import_module(".sweep", __package__)._adapter("local")


def _local_starting_launch_test(rec: dict) -> dict | None:
    """The stale-"starting" test for a LOCAL record — the census
    branch's verdict ported to the leg that never had it: a
    dispatch dying after its uploads land but before its launch
    """
    try:
        confirm = _local_adapter().confirm_launch(rec)
    except Exception:  # noqa: BLE001 — adapter unavailable or pass unreadable: never a verdict
        return None
    if confirm.get("verdict") == "footprint":
        if confirm.get("root_pid") is not None and rec.get("root_pid") is None:
            rec["root_pid"] = confirm["root_pid"]
        rec.update(state="running", launch_confirmed_at=_foundation().now())
        _records().save_collector_evidence(rec, rec.get("caller"))
        return None
    if confirm.get("verdict") != "absent":
        return None
    freshest = _freshest_launcher_stamp(rec, ("started_at", "resumed_at", "claim_adopted_at"))
    if freshest is None:
        try:
            freshest = (_foundation().RUNS / f"{rec['run_id']}.json").stat().st_mtime
        except OSError:
            freshest = None
    age = datetime.now(timezone.utc).timestamp() - freshest if freshest is not None else 0
    if age <= tunables.value("starting_stale_s"):
        return None
    _records().mark_terminal(rec, "failed", launch_lost=True, error=f"record still 'starting' {int(age // 60)} min after its start: the launcher died before the launch landed; relaunch with --resume {rec['run_id']} to retry")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (launch-lost): stale 'starting' record whose launcher died pre-launch; relaunch with --resume RUN_ID"}


def _local_stale_running_test(rec: dict) -> dict | None:
    """The stale-"running" rescue for a LOCAL record — the
    census branch's verdict ported to the leg whose records
    carry no launch_session for a reader pass: a "running"
    """
    try:
        started_age = (datetime.now(timezone.utc) - datetime.fromisoformat(rec["started_at"])).total_seconds()
        evidence_age = (datetime.now(timezone.utc) - datetime.fromisoformat(rec["last_evidence_at"])).total_seconds() if rec.get("last_evidence_at") else None
    except (KeyError, ValueError):
        return None
    if started_age <= tunables.value("local_stale_running_s") or (evidence_age is not None and evidence_age <= tunables.value("local_stale_running_s")):
        return None
    try:
        confirm = _local_adapter().confirm_launch(rec)
    except Exception:  # noqa: BLE001 — adapter unavailable or pass unreadable: never a verdict
        return None
    if confirm.get("verdict") == "footprint":
        if confirm.get("root_pid") is not None and rec.get("root_pid") is None:
            rec["root_pid"] = confirm["root_pid"]
        rec["launch_confirmed_at"] = _foundation().now()
        _records().save_collector_evidence(rec, rec.get("caller"))
        return None
    if confirm.get("verdict") != "absent":
        return None
    _records().mark_terminal(rec, "failed", launch_lost=True, error=f"record still 'running' {int(started_age // 60)} min after start with no launch confirmation and no fresher evidence, and a pass over the run's container read no job footprint: the launcher died mid-launch; relaunch with --resume {rec['run_id']} to continue from its run-id")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (launch-lost): stale 'running' record whose launcher died mid-launch (container pass read no footprint); relaunch with --resume RUN_ID"}


def _evidence_age_s(rec: dict) -> float | None:
    """The record's evidence age in seconds (now minus
    last_evidence_at), or None when no evidence stamp
    stands or it does not parse."""
    raw = rec.get("last_evidence_at")
    if not raw:
        return None
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(raw))).total_seconds()
    except ValueError:
        return None

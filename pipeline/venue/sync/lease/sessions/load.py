"""Session load and warmth: the acquire sort's
spreading inputs (load-aware assignment).
Load is the count of a session's in-flight runs,
read from the runner's own results store
"""

from __future__ import annotations

import importlib.util as _tunables_ilu
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..core import foundation, run_store

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

NONTERMINAL_STATES = {"starting", "launching", "polling", "running", "active"}


def session_load(repo: Path, now_dt: datetime | None = None) -> dict[str, int]:
    """In-flight run counts per session name, from
    the results store under the venue root. Sessions
    with no in-flight runs are absent from the map
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    counts: dict[str, int] = {}
    horizon = now_dt - timedelta(minutes=tunables.value("load_window_minutes"))
    for record in run_store.records(repo):
        if record.get("state") not in NONTERMINAL_STATES:
            continue
        session = record.get("session")
        if not session:
            continue
        started_raw = record.get("started_at") or record.get("launch_at")
        started = None
        if isinstance(started_raw, str) and started_raw:
            try:
                started = foundation.parse_dt(started_raw)
            except ValueError:
                started = None
            if started is not None and started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
        if started is not None and started < horizon:
            continue
        counts[session] = counts.get(session, 0) + 1
    return counts


def is_warm(record: dict) -> bool:
    """True when the record's environment stands
    built: its provisioning reached a verdict, or it
    carries no provisioning field at all (a record
    """
    provisioning = record.get("provisioning")
    if not isinstance(provisioning, dict):
        return True
    return provisioning.get("state") == "verdict"

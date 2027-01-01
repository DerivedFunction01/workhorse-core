"""Launch-channel health: the adoption pool's memory of the
funnel's recent launch outcomes, per session.
The runner's launch path (uploads and their verify probes, the
seed exec, the launch exec) appends one journal line per channel
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ..core import foundation

import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
FAILURE_CLUSTER = 2


def launch_health_path(repo: Path) -> Path:
    return foundation.var_dir(repo) / "launch-health.jsonl"


def append_launch_outcome(repo: Path, session: str, stage: str, ok: bool, detail: str = "") -> None:
    """Append one launch-channel outcome. Best-effort: a failed
    append must never fail the launch it describes."""
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "session": session,
        "stage": stage,
        "ok": bool(ok),
        "detail": detail[:200],
    }
    try:
        path = launch_health_path(repo)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            fh.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def confirm_death(repo: Path, session: str, *, probe_ok: bool,
                  census_sessions) -> dict:
    """Two-signal death confirmation: a failed exec probe
    alone never writes a death verdict — the session
    census must also read the session absent. census_sessions"""
    if probe_ok:
        verdict = {"dead": False,
                   "signals": {"probe_ok": True, "census": "not-read"}}
        append_launch_outcome(repo, session, "death", True, "probe ok")
        return verdict
    if census_sessions is None:
        verdict = {"dead": False,
                   "signals": {"probe_ok": False, "census": "unreadable"}}
        append_launch_outcome(repo, session, "death", True,
                              "probe failed; census unreadable — no verdict")
        return verdict
    present = session in set(census_sessions)
    verdict = {"dead": not present,
               "signals": {"probe_ok": False,
                           "census": "present" if present else "absent"}}
    append_launch_outcome(
        repo, session, "death", not verdict["dead"],
        "probe failed; census " + ("present" if present else "absent"))
    return verdict


def launch_health(repo: Path, now_dt: datetime | None = None) -> dict:
    """{session: {"degraded": bool, "last_ok": ts|None,
    "last_fail": ts|None, "fails": int}} over the trailing
    window. A session is degraded when its most recent outcome
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    cutoff = now_dt - timedelta(minutes=tunables.value("lease_health_window_minutes"))
    health: dict = {}
    try:
        lines = launch_health_path(repo).read_text().splitlines()
    except OSError:
        return health
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
            at = foundation.parse_dt(entry["ts"])
            session = entry["session"]
        except (ValueError, KeyError, TypeError):
            continue
        if at < cutoff:
            continue
        slot = health.setdefault(session, {"degraded": False, "last_ok": None, "last_fail": None, "fails": 0, "_fails_since_ok": 0})
        if entry.get("ok"):
            slot["last_ok"] = entry["ts"]
            slot["_fails_since_ok"] = 0
        else:
            slot["last_fail"] = entry["ts"]
            slot["fails"] += 1
            slot["_fails_since_ok"] += 1
    for slot in health.values():
        slot["degraded"] = bool(
            (slot["last_fail"] and (slot["last_ok"] is None or slot["last_fail"] > slot["last_ok"]))
            or slot["_fails_since_ok"] >= FAILURE_CLUSTER
        )
        del slot["_fails_since_ok"]
    return health

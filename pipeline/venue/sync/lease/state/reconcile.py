"""Records-vs-channel reconciliation evidence.
The local record set and the channel's session list are two
readings of one fleet, and when they disagree — a session
live on the channel with no lease record, or a live lease
"""

import importlib.util as _tunables_ilu
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..core import foundation

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

# The dedup scan reads the journal's tail, not the whole
# file: a (session, kind) pair's last line inside the window
# is what the scan is for, and the sync-claims journal set
_TAIL_BYTES = 256 * 1024


def reconcile_journal_path(repo: Path) -> Path:
    return foundation.var_dir(repo) / "reconcile-journal.jsonl"


def _entries(repo: Path) -> list[dict]:
    path = reconcile_journal_path(repo)
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > _TAIL_BYTES:
                fh.seek(size - _TAIL_BYTES)
            raw = fh.read()
    except OSError:
        return []
    lines = raw.decode("utf-8", errors="replace").splitlines()
    if size > _TAIL_BYTES and lines:
        lines = lines[1:]
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def journal_disagreement(repo: Path, session: str, kind: str, local_reading: str, channel_reading: str, source: str, now_dt: datetime | None = None) -> bool:
    """Journal one records-vs-channel disagreement.
    kind is "live-no-record" (the channel lists the session;
    no lease record exists) or "record-no-session" (a lease
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    for entry in reversed(_entries(repo)):
        if entry.get("session") != session or entry.get("kind") != kind:
            continue
        if entry.get("local") == local_reading and entry.get("channel") == channel_reading:
            try:
                age = (now_dt - foundation.parse_dt(entry["ts"])).total_seconds()
            except (KeyError, TypeError, ValueError):
                age = None
            if age is not None and 0 <= age < tunables.value("journal_window_s"):
                return False
        break
    entry = {
        "ts": now_dt.isoformat(),
        "session": session,
        "kind": kind,
        "local": local_reading,
        "channel": channel_reading,
        "source": source,
    }
    try:
        path = reconcile_journal_path(repo)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            fh.write(json.dumps(entry) + "\n")
    except OSError:
        return False
    return True

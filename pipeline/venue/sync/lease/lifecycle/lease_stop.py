"""The lease stop: a recorded state every minting path
reads before it mints. Two levels - halt (no extensions,
no successor generations; standing sessions live out
their caps) and kill (standing Colab leases released).
The record stands in the shared var, written by whichever
surface the owner reaches; a chat word actuated through
bin/venue-lease-stop is the always-available surface, and
any other surface is a writer of the same record, never
the only path. The kill side broadcasts: every pass that
can release does, duplicates harmless, since release is
idempotent. The mint side stays singleton and gated:
minting under a standing stop is the defect.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from ..core import foundation, records

LEVELS = ("halt", "kill")
STOP_NAME = "lease-stop.json"


def _path(repo: Path) -> Path:
    return foundation.var_dir(repo) / STOP_NAME


def current(repo: Path) -> dict | None:
    """The standing stop, or None: {"level", "set_at",
    "source"} as recorded."""
    try:
        parsed = json.loads(_path(repo).read_text())
    except (OSError, ValueError):
        return None
    if isinstance(parsed, dict) and parsed.get("level") in LEVELS:
        return parsed
    return None


def set_stop(repo: Path, level: str, source: str,
             now_dt: datetime | None = None) -> dict:
    stop = {"level": level, "source": source,
            "set_at": (now_dt or datetime.now(timezone.utc)).isoformat()}
    foundation.staged_write(_path(repo), json.dumps(stop, indent=1).encode())
    return stop


def clear_stop(repo: Path) -> bool:
    """The resume: the owner's word again, recorded the
    same way - the record is removed, and every reader
    sees the mint paths open on its next read."""
    path = _path(repo)
    if not path.exists():
        return False
    path.unlink()
    return True


def mint_refusal(repo: Path) -> dict | None:
    """The gate every mint site reads first: a refusal
    face under a standing stop, else None."""
    stop = current(repo)
    if stop is None:
        return None
    return {"action": "refused-stop", "stop": stop["level"],
            "set_at": stop["set_at"]}


def execute_kill(colab, repo: Path) -> list[dict]:
    """Release every standing Colab lease, through the
    endings machinery's own release (stop the session,
    settle the spend, delete the record). Idempotent: a
    lease already released is simply absent on the next
    pass. Local targets are machines, not leases, and are
    never this act's subject."""
    from . import endings

    out = []
    for rec in records.all_records(repo):
        if (rec.get("venue") or foundation.VENUE) == "local":
            continue
        out.append(endings.release(colab, repo, reason="kill-stop",
                                   session=rec["session"]))
    return out

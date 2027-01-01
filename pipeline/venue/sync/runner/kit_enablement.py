"""Kit enablement: the Colab kit is planted on every
local venue, and enablement is a single fleet-wide
recorded state - default off, enabled for exactly one
node by the owner's manual act. The record carries an
epoch: the kit acts only while it holds the current
epoch, so a takeover (which increments it) fences a
returning former holder by construction - it reads its
own epoch superseded and stands down without acting.
Takeover grounds on positive evidence only: the holder's
own daemon stamps stopping as it goes down, and a stamp
standing past the bound, with a fresh-heartbeated standby
next in the config's priority order, is the whole case -
a failed route or pulse is a route fact and never
grounds a takeover. An owner-disabled node never
auto-enables, and the lease stop binds above enablement
on every node.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

RECORD_NAME = "kit-enablement.json"
VM_FLOOR = "vm"
import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


def _writer():
    """The record's write rides the platform writer
    directly, as the mirror's writes do - never the lease
    binding, whose performed-by form needs a server."""
    from ..lease.core import foundation

    if foundation.WRITER is not None:
        return foundation.WRITER.staged_write
    return foundation.staged_write


def _path(var_dir: Path) -> Path:
    return Path(var_dir) / RECORD_NAME


def _age_s(now: datetime, stamp) -> float | None:
    if not isinstance(stamp, str):
        return None
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return (now - at).total_seconds()


def read_record(var_dir) -> dict:
    try:
        parsed = json.loads(_path(var_dir).read_text())
    except (OSError, ValueError):
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    return {"holder": parsed.get("holder"),
            "epoch": int(parsed.get("epoch") or 0),
            "disabled": list(parsed.get("disabled") or []),
            "updated_at": parsed.get("updated_at"),
            "source": parsed.get("source")}


def _write(var_dir, record: dict, source: str, now: datetime) -> dict:
    record = {**record, "updated_at": now.isoformat(), "source": source}
    _writer()(str(_path(var_dir)),
              json.dumps(record, indent=1).encode())
    return record


def enable(var_dir, name: str, source: str,
           now: datetime | None = None) -> dict:
    """The owner's base act: this node holds the kit,
    under a new epoch; an earlier disable of the same
    node is lifted by the same word."""
    if stopping_bound_s is None:
        stopping_bound_s = tunables.value("kit_stopping_bound_s")
    now = now or datetime.now(timezone.utc)
    record = read_record(var_dir)
    record["holder"] = name
    record["epoch"] += 1
    record["disabled"] = [n for n in record["disabled"] if n != name]
    return _write(var_dir, record, source, now)


def disable(var_dir, name: str, source: str,
            now: datetime | None = None) -> dict:
    """Owner-disabled: the node never auto-enables, and
    disabling the holder vacates the duty (new epoch)
    until the owner enables another - no takeover is
    grounded by an owner's disable."""
    now = now or datetime.now(timezone.utc)
    record = read_record(var_dir)
    if name not in record["disabled"]:
        record["disabled"] = [*record["disabled"], name]
    if record["holder"] == name:
        record["holder"] = None
        record["epoch"] += 1
    return _write(var_dir, record, source, now)


def _standing(face: dict | None, now: datetime, fresh_s: int,
              stopping_bound_s: int) -> bool:
    """A chain node stands on its own positive faces: a
    fresh heartbeat of its own stamping, and no stopping
    stamp aged past the bound against it. A fresh stopping
    stamp under a fresh heartbeat is a daemon mid-restart
    - it stands, and nothing rolls on it."""
    if not face:
        return False
    age = _age_s(now, face.get("heartbeat_at"))
    if age is None or age > fresh_s:
        return False
    stopping_age = _age_s(now, face.get("stopping_at"))
    return stopping_age is None or stopping_age <= stopping_bound_s


def chain_seat(var_dir, chain, faces: dict,
               now: datetime | None = None,
               stopping_bound_s: int | None = None,
               fresh_s: int = 300) -> dict | None:
    """The chain's seat for this pass, after the pay
    monitor's forward chain: enablement sits at the
    highest standing node in the ordered chain and rolls
    down on the holder's loss - loss grounded on positive
    evidence only, the holder's own stopping stamp aged
    past the bound; silence grounds nothing and the seat
    does not move. Failback is the same walk from the
    top: a higher node standing fresh again resumes the
    seat at the next pass. Every roll increments the
    epoch, fencing the former holder. The chain's floor
    is the VM: when no node stands after a grounded
    loss, the seat is the floor (holder "vm"), and a node
    standing fresh again rolls the seat up off the
    floor. With no holder seated (never enabled, or
    vacated by an owner's disable) the chain seats
    nothing - the owner's enable is the base act."""
    now = now or datetime.now(timezone.utc)
    record = read_record(var_dir)
    holder = record["holder"]
    if holder is None:
        return None
    disabled = set(record["disabled"])
    eligible = [n for n in chain if n not in disabled]

    def seat(name, why):
        record["holder"] = name
        record["epoch"] += 1
        _write(var_dir, record, "chain", now)
        return {"action": "roll", "from": holder, "to": name,
                "epoch": record["epoch"], "why": why}

    if holder == VM_FLOOR:
        for name in eligible:
            if _standing(faces.get(name), now, fresh_s, stopping_bound_s):
                return seat(name, "floor-resume")
        return None
    holder_face = faces.get(holder) or {}
    stopping_age = _age_s(now, holder_face.get("stopping_at"))
    holder_lost = stopping_age is not None and stopping_age > stopping_bound_s
    if holder_lost:
        for name in eligible:
            if name != holder and _standing(faces.get(name), now, fresh_s, stopping_bound_s):
                return seat(name, "roll-down")
        return seat(VM_FLOOR, "floor")
    # Failback: the walk from the top - a higher eligible
    # node standing fresh resumes the seat.
    for name in eligible:
        if name == holder:
            break
        if _standing(faces.get(name), now, fresh_s, stopping_bound_s):
            return seat(name, "failback")
    return None


def grant_for(record: dict, name: str) -> dict | None:
    """The grant a node holds: its name under the record's
    current epoch, or nothing."""
    if record.get("holder") != name:
        return None
    return {"holder": name, "epoch": record["epoch"]}


def kit_may_act(grant: dict | None, name: str, now: datetime,
                confirm_fresh_s: int | None = None,
                stop: str | None = None) -> bool:
    """The fencing check in the kit's act path: act only
    holding a grant under the current epoch, freshly
    confirmed by the arbiter (a returning former holder's
    stale grant fails here until re-confirmed, and the
    arbiter never re-confirms a fenced holder), and only
    while no lease stop stands - the stop binds above
    enablement on every node."""
    if confirm_fresh_s is None:
        confirm_fresh_s = tunables.value("kit_confirm_fresh_s")
    if stop is not None or not grant:
        return False
    if grant.get("holder") != name or grant.get("epoch") is None:
        return False
    age = _age_s(now, grant.get("confirmed_at"))
    return age is not None and age <= confirm_fresh_s


def read_faces(var_dir, candidates) -> dict:
    """The arbiter's view: each candidate's mirrored
    heartbeat and stopping stamps, as they stand."""
    var_dir = Path(var_dir)
    faces = {}
    for name in candidates:
        face = {"heartbeat_at": None, "stopping_at": None}
        for key, fname in (("heartbeat_at", f"duty-heartbeat-{name}.json"),
                           ("stopping_at", f"duty-stopping-{name}.json")):
            try:
                parsed = json.loads((var_dir / fname).read_text())
                face[key] = parsed.get("at") if isinstance(parsed, dict) else None
            except (OSError, ValueError):
                pass
        faces[name] = face
    return faces

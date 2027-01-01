#!/usr/bin/env python3
"""The UNKNOWN decision rule (stall-cure step 4): a run
whose state cannot be determined — its venue read
unresolved, its evidence frozen on the channel seam —
is a state with a deadline, never a parking lot.
"""

import time
from datetime import datetime, timezone

from .foundation import epoch
from .records import TERMINAL_STATES, checkpoint_terminal_face, evidence_face, mark_terminal, save_record, settle_from_terminal_face

import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


def _iso(at_epoch: float) -> str:
    return datetime.fromtimestamp(at_epoch, tz=timezone.utc).isoformat()


def _windows(rec: dict) -> int:
    value = rec.get("unknown_windows")
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _anchor(rec: dict) -> "float | None":
    """The current window's start: the extension stamp
    once extended, else the first-sight stamp."""
    if _windows(rec) >= 1:
        anchor = epoch(rec.get("unknown_extended_at"))
        if anchor is not None:
            return anchor
    return epoch(rec.get("unknown_since"))


def unknown_decision(rec: dict, *, at_epoch: float, evidence_advanced: bool = False) -> dict:
    """The decision the rule makes for one record at
    at_epoch, given the re-probe's outcome. Pure: stamps
    nothing. Actions: none (terminal), clear (evidence
    """
    if rec.get("state") in TERMINAL_STATES:
        return {"action": "none", "reason": "terminal"}
    if evidence_advanced and rec.get("unknown_since"):
        return {"action": "clear", "reason": "evidence-advanced"}
    if not rec.get("unknown_since"):
        return {
            "action": "spare",
            "window": 1,
            "deadline_epoch": at_epoch + tunables.value("unknown_window_s"),
        }
    anchor = _anchor(rec)
    if anchor is None:
        return {
            "action": "spare",
            "window": _windows(rec) + 1,
            "deadline_epoch": at_epoch + tunables.value("unknown_window_s"),
        }
    age = at_epoch - anchor
    if age < tunables.value("unknown_window_s"):
        return {
            "action": "spare",
            "window": _windows(rec) + 1,
            "remaining_s": round(tunables.value("unknown_window_s") - age, 1),
            "deadline_epoch": anchor + tunables.value("unknown_window_s"),
        }
    if _windows(rec) < tunables.value("unknown_max_windows") - 1:
        return {
            "action": "extend",
            "window": _windows(rec) + 2,
            "deadline_epoch": at_epoch + tunables.value("unknown_window_s"),
        }
    return {"action": "dead-letter", "window": tunables.value("unknown_max_windows")}


def settle_unknown(
    rec: dict,
    *,
    at_epoch: "float | None" = None,
    evidence_advanced: bool = False,
    terminal_state=None,
    mark=None,
    save=None,
) -> dict:
    """Apply unknown_decision to a live record: stamp the
    window bookkeeping and save, or — at the second
    deadline — settle the record orphaned through
    """
    if at_epoch is None:
        at_epoch = time.time()
    mark = mark if mark is not None else mark_terminal
    save = save if save is not None else save_record
    decision = unknown_decision(
        rec, at_epoch=at_epoch, evidence_advanced=evidence_advanced
    )
    action = decision["action"]
    if action in ("extend", "dead-letter") and evidence_face(rec, at_epoch=at_epoch)["fresh"]:
        decision = {"action": "clear", "reason": "evidence-face-fresh"}
        action = "clear"
    if action == "dead-letter" and terminal_state is not None:
        face = checkpoint_terminal_face(terminal_state)
        if face is not None:
            settle_from_terminal_face(rec, face)
            return {"run_id": rec.get("run_id"), "action": "terminal-face",
                    "state": face["state"], "exit_code": face["exit_code"]}
    if action == "clear":
        for key in ("unknown_since", "unknown_windows", "unknown_extended_at", "unknown_deadline"):
            rec.pop(key, None)
        rec["unknown_cleared_at"] = _iso(at_epoch)
        save(rec)
    elif action == "spare":
        if not rec.get("unknown_since"):
            rec["unknown_since"] = _iso(at_epoch)
            rec["unknown_windows"] = 0
            rec["unknown_deadline"] = _iso(at_epoch + tunables.value("unknown_window_s"))
            save(rec)
    elif action == "extend":
        rec["unknown_windows"] = _windows(rec) + 1
        rec["unknown_extended_at"] = _iso(at_epoch)
        rec["unknown_deadline"] = _iso(at_epoch + tunables.value("unknown_window_s"))
        save(rec)
    elif action == "dead-letter":
        mark(
            rec,
            "orphaned",
            verdict="UNKNOWN_DEAD_LETTER",
            unknown_windows=tunables.value("unknown_max_windows"),
            dead_lettered_at=_iso(at_epoch),
            error=(
                "run state stayed UNKNOWN across "
                f"{tunables.value("unknown_max_windows")} decision windows "
                f"({tunables.value("unknown_window_s")}s each) with no advancing evidence: "
                "written off to the dead-letter list for off-critical-path "
                "review; relaunch with --resume "
                f"{rec.get('run_id')} to retry under changed conditions"
            ),
        )
    return {"run_id": rec.get("run_id"), **decision}

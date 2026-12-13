#!/usr/bin/env python3
"""The UNKNOWN decision rule (stall-cure step 4): a run
whose state cannot be determined — its venue read
unresolved, its evidence frozen on the channel seam —
is a state with a deadline, never a parking lot.

The rule, over the record's own stamps:

- First sight: stamp-and-spare one supervision interval
  (UNKNOWN_WINDOW_S, 15 minutes). unknown_since is
  stamped; the caller's active re-probe runs inside the
  window and its outcome is the next call's input.
- Evidence advanced (the probe found the run alive and
  its progress counter moved): the UNKNOWN stamps clear
  and the ordinary paths govern the record again.
- First deadline reached with no advance: ONE explicit
  extension — unknown_windows becomes 1, a new deadline
  one window out is stamped on the record
  (unknown_deadline), never an open-ended wait.
- Second deadline reached: the item is written off —
  settled orphaned with verdict UNKNOWN_DEAD_LETTER and
  a dead_lettered_at stamp, for off-critical-path review.
  No record consumes a third window.

The decision function is pure over the record and the
probe outcome the caller supplies (this leaf makes no
venue reads, like venue_actuate's decision seam);
settle_unknown applies it, stamping and saving through
injectable seams so the suites drive it with fakes.
Legacy records carry none of the unknown_* stamps and
read as first sight.
"""

import time
from datetime import datetime, timezone

from .foundation import epoch
from .records import TERMINAL_STATES, checkpoint_terminal_face, evidence_face, mark_terminal, save_record, settle_from_terminal_face

UNKNOWN_WINDOW_S = 900
UNKNOWN_MAX_WINDOWS = 2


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
    advanced under UNKNOWN), spare (inside a window),
    extend (first deadline, no advance), dead-letter
    (second deadline, no advance)."""
    if rec.get("state") in TERMINAL_STATES:
        return {"action": "none", "reason": "terminal"}
    if evidence_advanced and rec.get("unknown_since"):
        return {"action": "clear", "reason": "evidence-advanced"}
    if not rec.get("unknown_since"):
        return {
            "action": "spare",
            "window": 1,
            "deadline_epoch": at_epoch + UNKNOWN_WINDOW_S,
        }
    anchor = _anchor(rec)
    if anchor is None:
        return {
            "action": "spare",
            "window": _windows(rec) + 1,
            "deadline_epoch": at_epoch + UNKNOWN_WINDOW_S,
        }
    age = at_epoch - anchor
    if age < UNKNOWN_WINDOW_S:
        return {
            "action": "spare",
            "window": _windows(rec) + 1,
            "remaining_s": round(UNKNOWN_WINDOW_S - age, 1),
            "deadline_epoch": anchor + UNKNOWN_WINDOW_S,
        }
    if _windows(rec) < UNKNOWN_MAX_WINDOWS - 1:
        return {
            "action": "extend",
            "window": _windows(rec) + 2,
            "deadline_epoch": at_epoch + UNKNOWN_WINDOW_S,
        }
    return {"action": "dead-letter", "window": UNKNOWN_MAX_WINDOWS}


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
    mark_terminal with the UNKNOWN_DEAD_LETTER verdict.
    Returns the decision, with the run id attached.

    Two shared-read guards ride the deadline actions
    (consolidation C1, both from records.py — no
    per-path copies): a record whose evidence face is
    fresh at a deadline (evidence_face) is treated as
    evidence-advanced, never extended or dead-lettered
    on a stale projection (the T143046Z shape: written
    off on a face frozen for hours while its session
    read live); and a venue-side terminal face supplied
    by the caller's fresh read (checkpoint_terminal_
    face) settles the record on its venue verdict
    instead of the dead-letter."""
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
            rec["unknown_deadline"] = _iso(at_epoch + UNKNOWN_WINDOW_S)
            save(rec)
    elif action == "extend":
        rec["unknown_windows"] = _windows(rec) + 1
        rec["unknown_extended_at"] = _iso(at_epoch)
        rec["unknown_deadline"] = _iso(at_epoch + UNKNOWN_WINDOW_S)
        save(rec)
    elif action == "dead-letter":
        mark(
            rec,
            "orphaned",
            verdict="UNKNOWN_DEAD_LETTER",
            unknown_windows=UNKNOWN_MAX_WINDOWS,
            dead_lettered_at=_iso(at_epoch),
            error=(
                "run state stayed UNKNOWN across "
                f"{UNKNOWN_MAX_WINDOWS} decision windows "
                f"({UNKNOWN_WINDOW_S}s each) with no advancing evidence: "
                "written off to the dead-letter list for off-critical-path "
                "review; relaunch with --resume "
                f"{rec.get('run_id')} to retry under changed conditions"
            ),
        )
    return {"run_id": rec.get("run_id"), **decision}

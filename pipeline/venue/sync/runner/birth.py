#!/usr/bin/env python3
"""The birth face: a fresh record's claiming launcher, and
the launch-lost verdict that reads it.
Every fresh record is born at one seam (records.
claim_first_save), and the claim stamps the record's birth
"""

from .claims import pid_alive
from .driver_face import driver_face, settle_licensed, withhold_settle
from .records import _pass_records, checkpoint_terminal_face, is_shard_parent, mark_terminal, settle_from_terminal_face


def launch_lost(rec: dict) -> bool:
    """True exactly when the record's birth face decides
    it lost: "starting", the launch never began (no
    launch_at, no launch_confirmed_at — a session stamp
    """
    if rec.get("state") != "starting":
        return False
    if is_shard_parent(rec):
        return False
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return False
    if rec.get("resumed_at"):
        return False
    form = rec.get("birth_form")
    if not form or form == "daemonize":
        return False
    if rec.get("daemon_child_pid") is not None:
        return False
    pid = rec.get("birth_pid")
    if not isinstance(pid, int) or pid <= 0:
        return False
    return not pid_alive(pid)


def settle_launch_lost(rec: dict, terminal_state=None) -> dict:
    """The birth-lost settle, the daemon-orphan settle's
    twin: the driver face is read first (driver_face —
    the birth pid is the face's driver stamp where no
    """
    # The venue-side terminal face first (consolidation
    # C1, the shared records read): a supplied fresh
    # reader state carrying a checkpoint terminal
    if terminal_state is not None:
        term_face = checkpoint_terminal_face(terminal_state)
        if term_face is not None and settle_from_terminal_face(rec, term_face):
            return {"run_id": rec["run_id"], "job": rec.get("job"), "action": f"settled {term_face['state']} from the venue-side checkpoint terminal face (exit {term_face['exit_code']}): the record face read launch-dead over a venue-side terminal run"}
    face = driver_face(rec)
    if not settle_licensed(face):
        return withhold_settle(rec, face, "birth-lost")
    mark_terminal(rec, "failed", launch_lost=True, error=f"record still 'starting' with its birth launcher (pid {rec.get('birth_pid')}, form '{rec.get('birth_form')}') dead and no launch begun: the launcher died after claiming the record, before the launch landed; relaunch with --resume {rec['run_id']} to retry")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (launch-lost): birth-lost 'starting' record whose birth launcher died pre-launch; relaunch with --resume RUN_ID"}


def settle_launch_losts() -> list[dict]:
    """The birth-lost closing pass over the record store,
    claims.settle_daemon_orphans' sibling: every
    "starting" record the birth face decides as lost
    """
    findings = []
    for rec in _pass_records():
        if rec.get("state") != "starting":
            continue
        try:
            if launch_lost(rec):
                finding = settle_launch_lost(rec)
                if not finding.get("withheld"):
                    findings.append(finding)
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
    return findings

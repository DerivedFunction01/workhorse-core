#!/usr/bin/env python3
"""The driver face: corroboration for the pid-decidable
settles, and the daemon-orphan settle that reads it.
The daemon-orphan verdict (claims.daemon_orphan) and the
birth-lost verdict (birth.launch_lost) are pid verdicts:
"""

import time

import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

# Every package handle below resolves at call time, never
# at this module's load: the settles' importers load this
# leaf implicitly under stub packages whose foundation and


def _driver_pid(rec: dict):
    """The record's driver pid stamp: the daemon child's,
    where the record carries one, else the birth
    launcher's. Either is the pid its settle's verdict
    """
    pid = rec.get("daemon_child_pid")
    if pid is None:
        pid = rec.get("birth_pid")
    return pid


def _pid_leg(rec: dict):
    """The pid leg: True when the driver pid stands alive,
    False when it positively reads dead, None when the
    stamp cannot be read at all (absent, malformed, a
    """
    pid = _driver_pid(rec)
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    from .claims import pid_alive

    return pid_alive(pid)


def _heartbeat_leg(rec: dict, now_epoch: float):
    """The heartbeat leg: True when the driver's own
    writing stands fresh inside the window, False when
    a stamp or the daemon log stands and reads older
    """
    from .foundation import RUNS
    from .starting_settle import _freshest_launcher_stamp

    freshest = _freshest_launcher_stamp(rec, ("claim_adopted_at", "launch_at"))
    try:
        log_stat = (RUNS.parent / f"{rec.get('run_id')}.daemon.log").stat()
    except OSError:
        log_stat = None
    if log_stat is not None and log_stat.st_size > 0:
        log_mtime = log_stat.st_mtime
        freshest = log_mtime if freshest is None else max(freshest, log_mtime)
    if freshest is None:
        return None
    return now_epoch - freshest <= tunables.value("starting_stale_s")


def driver_face(rec: dict, *, now_epoch: float | None = None) -> dict:
    """The record's driver face: the two legs and the
    composed reading ("alive" / "dead" / "unread"), in
    the corroboration vocabulary — a leg that positively
    """
    if now_epoch is None:
        now_epoch = time.time()
    pid = _pid_leg(rec)
    heartbeat = _heartbeat_leg(rec, now_epoch)
    if pid is True or heartbeat is True:
        reading = "alive"
    elif pid is False:
        reading = "dead"
    else:
        reading = "unread"
    return {"pid_alive": pid, "heartbeat_fresh": heartbeat, "reading": reading}


def settle_licensed(face: dict) -> bool:
    """A pid-decidable settle is licensed exactly when
    the driver face positively reads death: the pid leg
    dead and no leg reading life. Alive and unread both
    """
    return face["reading"] == "dead"


def withhold_settle(rec: dict, face: dict, settle: str) -> dict:
    """The withheld settle's one form: the face stamps on
    the record (saved — the record is the face's standing
    home), the record stands unterminated, and the
    """
    from .foundation import now
    from .records import save_record

    rec["driver_face"] = {**face, "settle": settle, "at": now()}
    save_record(rec)
    return {
        "run_id": rec["run_id"],
        "job": rec.get("job"),
        "withheld": True,
        "action": f"settle withheld ({settle}): the record's driver face reads {face['reading']} — no terminal verdict on the pid face while a live face contradicts it or the face cannot be read; the face is stamped on the record",
    }


def settle_daemon_orphan(rec: dict) -> dict:
    """The daemon-orphan settle in one form for every leg
    that reaches it (the sweep's census branch, the local
    reconcile, the collector's standing pass below): the
    """
    from .records import mark_terminal

    face = driver_face(rec)
    if not settle_licensed(face):
        return withhold_settle(rec, face, "daemon-orphan")
    error = f"record still '{rec['state']}' with its daemon driver (pid {rec.get('daemon_child_pid')}) dead and no launch begun: the daemonized launch died before the launch landed; relaunch with --resume {rec['run_id']} to retry"
    action = f"marked failed (launch-lost): daemon-orphaned '{rec['state']}' record whose daemon driver died pre-launch; relaunch with --resume RUN_ID"
    if isinstance(born_boot := rec.get("daemon_boot_id"), str) and born_boot:
        from .foundation import boot_id

        if (live_boot := boot_id()) and live_boot != born_boot:
            error = f"record still '{rec['state']}' with its daemon driver (pid {rec.get('daemon_child_pid')}) dead and no launch begun: the daemon driver died with the machine instance (boot {born_boot[:8]} -> {live_boot[:8]}): the daemonized launch died before the launch landed; re-fire as a fresh daemonize fire of the sealed job"
            action = f"marked failed (launch-lost): daemon-orphaned '{rec['state']}' record whose daemon driver died with the machine instance (boot {born_boot[:8]} -> {live_boot[:8]}); re-fire as a fresh daemonize fire of the sealed job"
    mark_terminal(rec, "failed", launch_lost=True, error=error)
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": action}


def settle_daemon_orphans() -> list[dict]:
    """The daemon-orphan closing pass over the record store:
    every non-terminal record in "claiming" or "starting"
    whose daemon driver is decidable as dead terminalizes
    """
    from .claims import daemon_orphan
    from .records import _pass_records

    findings = []
    for rec in _pass_records():
        if rec.get("state") not in ("claiming", "starting"):
            continue
        try:
            if daemon_orphan(rec):
                finding = settle_daemon_orphan(rec)
                if not finding.get("withheld"):
                    findings.append(finding)
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
    return findings

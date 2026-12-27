#!/usr/bin/env python3
"""The driver face: corroboration for the pid-decidable
settles, and the daemon-orphan settle that reads it.

The daemon-orphan verdict (claims.daemon_orphan) and the
birth-lost verdict (birth.launch_lost) are pid verdicts:
each decides a record lost on its driver pid's death,
read through claims.pid_alive. A pid reading is one
reader's view of a process table, though, and it can read
dead falsely — a reader in another pid namespace (a poll
driven through the scheduler's ops route, whose process
cannot see the daemon's table at all) reads every pid as
absent, live or not. The specimen: a --poll against a
daemonized run that stood bound and uploading, its daemon
child alive and stamping its launch-window heartbeat
minutes before, ran the orphan sweep, whose daemon-orphan
leg attempted mark_terminal failed / launch-lost on the
pid reading alone; only a lost record write left the run
unterminated. The pid face had no corroboration and no
contradiction check, so its false reading was the whole
evidence.

The cure is the reaper's corroboration discipline
(venue_classify's, over the venue faces) carried to the
record's driver: a settle on a projection — here the pid
face — never lands while a live face contradicts it, and
an unread face is never death evidence. The driver face
reads two legs, each tri-state (True / False / None, an
unread leg None):

- the pid leg: the record's driver pid (daemon_child_pid,
  else birth_pid) through claims.pid_alive. A missing or
  malformed stamp is the leg unread, never a dead driver —
  pid_alive's own False for a malformed stamp is a type
  refusal, not a death reading, and the face says so.
- the heartbeat leg: the driver's own writing on the
  record — the freshest of the stamps only the driver
  writes (claim_adopted_at, launch_at, and the launch
  window's own stamps the shared launcher clock folds in:
  launch_window_at, stamped before every funnel call the
  window makes, and upload_progress) — plus, for a
  daemonized run, its daemon log's mtime, the child's
  stdio. Fresh inside the window (the stale-starting
  bound, STALE_STARTING_S: twice the worst legitimate
  pre-launch hold, one wedged upload call plus the phases
  around it) the leg reads life; a stamp or log standing
  older than the window reads no-advance; nothing standing
  is the leg unread. The claim's own stamps the parent
  writes (started_at, claim_deadline) are NOT the driver's
  writing and never count: a daemon that died at claim
  time leaves them fresh, and the settle for that shape
  stays prompt on the pid leg alone.

The reading composes the legs as the reaper's face
reading does: "alive" when any leg positively reads life
(a live pid, or the driver's own writing fresh — either
contradicts a death settle outright), "dead" when the
pid leg positively reads death and no leg reads life,
"unread" when the pid leg cannot be read at all. A
pid-decidable settle is licensed exactly on "dead": a
corroborated-live driver blocks it, and an indeterminate
face blocks it too — unknown is not orphan, in the
standing status vocabulary. A blocked settle stamps the
face on the record (driver_face, with the settle's name
and the read time) and returns a withheld finding: the
record stands unterminated, and the face is on the record
for the next reader — the sweep's report carries the
withheld finding on the legs that return findings, and
the standing passes filter withheld findings out of
their terminaled lists, so a summary never counts a
withheld record as settled.

The daemon-orphan settle lives here with the face it
reads (it stood in claims, whose file stands in the
growth band; claims re-exports both names, and every
standing importer — the sweep's branches, the local
reconcile, the tests — resolves them exactly as before).
The verdicts themselves do not move: claims.daemon_
orphan and claims.claim_lost stay the pure pid-face
predicates their other readers (the attach verdict, the
resume discipline) rely on, and birth.launch_lost
likewise — corroboration is the settles' discipline,
not the predicates'.
"""

import json
import time

# Every package handle below resolves at call time, never
# at this module's load: the settles' importers load this
# leaf implicitly under stub packages whose foundation and
# records bindings are re-registered per load, and a
# load-time binding would keep the first registration's
# record store. Call-time resolution is the family's own
# discipline for the same reason (verbs' attach seams).


def _driver_pid(rec: dict):
    """The record's driver pid stamp: the daemon child's,
    where the record carries one, else the birth
    launcher's. Either is the pid its settle's verdict
    names as the driver."""
    pid = rec.get("daemon_child_pid")
    if pid is None:
        pid = rec.get("birth_pid")
    return pid


def _pid_leg(rec: dict):
    """The pid leg: True when the driver pid stands alive,
    False when it positively reads dead, None when the
    stamp cannot be read at all (absent, malformed, a
    bool — a stamp that names no process)."""
    pid = _driver_pid(rec)
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    from .claims import pid_alive

    return pid_alive(pid)


def _heartbeat_leg(rec: dict, now_epoch: float):
    """The heartbeat leg: True when the driver's own
    writing stands fresh inside the window, False when
    a stamp or the daemon log stands and reads older
    than the window, None when no driver-written face
    stands to read. The window is the stale-starting
    bound (starting_settle.STALE_STARTING_S), the one
    home for the pre-launch hold's price. The daemon
    log counts only when it carries bytes: the file is
    the daemonize parent's artifact, created empty at
    spawn before the child ran, so an empty log's spawn
    mtime is the parent's write, not the driver's —
    counting it read a stillborn claim's spawn instant
    as two hours of life and withheld the claim's own
    lost-test settle behind the starting window."""
    from .foundation import RUNS
    from .starting_settle import STALE_STARTING_S, _freshest_launcher_stamp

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
    return now_epoch - freshest <= STALE_STARTING_S


def driver_face(rec: dict, *, now_epoch: float | None = None) -> dict:
    """The record's driver face: the two legs and the
    composed reading ("alive" / "dead" / "unread"), in
    the corroboration vocabulary — a leg that positively
    reads life withholds a death settle, a leg unread is
    never evidence either way."""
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
    withhold — corroborated life because the driver
    stands, unread because unknown is not orphan."""
    return face["reading"] == "dead"


def withhold_settle(rec: dict, face: dict, settle: str) -> dict:
    """The withheld settle's one form: the face stamps on
    the record (saved — the record is the face's standing
    home), the record stands unterminated, and the
    finding names the hold and its reading, so the
    sweep's report and the next reader see why the
    settle did not land."""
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
    driver face is read first, and only a face that
    positively reads death licenses the settle — the
    record then terminalizes failed / launch-lost naming
    its dead driver, and the finding names the re-drive.
    A face reading alive or unread withholds the settle
    (withhold_settle): the record stands, its face
    stamped."""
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
    through settle_daemon_orphan, on the record's own stamps
    alone — the one settle class that needs no venue read,
    so it rides the standing collector beside the sweep's
    never-evidenced pass and closes records the census
    branches never reach: a local record (reconciled before
    the census, and its session is no Colab name for the
    census gate) and a claim whose venue stamp names no
    leg at all (the peel4 stub: venue "colab", session
    None, never detached). The stale-starting verdict does
    NOT ride here: on the Colab leg it needs a session read,
    and it stays the census sweep's. A record whose driver
    face withholds its settle (corroborated alive, or the
    face unread) is not a finding here: the face is stamped
    on its record by the withheld settle, and this pass's
    list names terminaled records only, so the collector's
    summary never counts a withheld record as settled.
    Per-record non-raising: one bad record never stops
    the pass."""
    from .claims import daemon_orphan
    from .foundation import RUNS

    findings = []
    if not RUNS.exists():
        return findings
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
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

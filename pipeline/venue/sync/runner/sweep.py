#!/usr/bin/env python3
"""The sweep: reconcile non-terminal run records against the
live session list — orphaned sessions, launches whose launcher
died mid-launch (stale "running"), and launches that died
before landing (stale "starting"). Settlement reads every
record through its venue kind's adapter (venue_alive +
read_run) and one decision table over (aliveness × reading ×
evidence age × the record's own bound): a resolved exit
finalizes, a running reading freshens the evidence, an absent
reading orphans only past the record's own bound, and an
unresolved reading is never a verdict below the
consecutive-failure bound. One class needs no venue read at
all: a record whose evidence never advanced past its own
timeout is terminal on its own clocks
(terminal_stale_never_evidenced), and that pass closes
every sweep and rides the standing collector's reap cycle
— as does the daemon-orphan pass (claims.settle_daemon_
orphans), the settle for claiming and starting records
whose daemon driver is decidable as dead, which the local
reconcile also takes record-by-record — and the birth-lost
pass (birth.settle_launch_losts), the settle for starting
records whose claiming launcher is provably dead on the
record's birth face, before any launch stamp landed. The
collection-hold pass (settle_stale_collection_holds)
closes the remaining frozen face: a record in a collection
hold whose poller died mid-hold, decidable from the hold's
own stamps past the foreground hold bound, settled by one
decline-hold poll on the same heartbeat.
"""

import contextlib
import sys
import io
import json
import os
import time
from datetime import datetime, timezone

import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
from .foundation import REPO, RUNS, colab, lease, now
from .birth import settle_launch_losts
from .collection_settle import settle_stale_collection_holds
from .claims import daemon_orphan, settle_daemon_orphan, settle_daemon_orphans
from .records import TERMINAL_STATES, collector_stale, emit_terminal_event, finalize_local_record, mark_terminal, progress_units, save_record, save_collector_evidence, stamp_collector, stamp_terminal_consumption_evidence
from .unknown_settle import settle_unknown
from .reader import POLL_FAILURE_BOUND, launch_reading, read_reader, write_reader
from .starting_settle import STALE_STARTING_S, _colab_starting_launch_test, _freshest_launcher_stamp
from .local_settle import STALE_RUNNING_S, _evidence_age_s, _local_starting_launch_test, _local_stale_running_test
from .local_timeout import reap_record


def _never_evidenced(rec: dict) -> bool:
    """The record's evidence never advanced past its birth:
    no collector stamp, and last_evidence_at still reads its
    started_at (records._prepare initializes the two equal;
    every successful session or container read since would
    have advanced the evidence stamp)."""
    if rec.get("collector_at"):
        return False
    started, evidence = rec.get("started_at"), rec.get("last_evidence_at")
    if not started or not evidence:
        return False
    try:
        return datetime.fromisoformat(str(evidence)).timestamp() == datetime.fromisoformat(str(started)).timestamp()
    except ValueError:
        return False


def _evidenced(rec: dict) -> bool:
    """The record's evidence HAS advanced past its birth —
    positively: a collector stamp, or a last_evidence_at
    later than its started_at. The complement of
    _never_evidenced is not enough: a record carrying no
    evidence stamps at all (a registration plant, written
    directly and never saved by the record machinery) has
    no evidence of a launch ever landing, and neither
    settlement row is its to be judged by."""
    if rec.get("collector_at"):
        return True
    started, evidence = rec.get("started_at"), rec.get("last_evidence_at")
    if not started or not evidence:
        return False
    try:
        return datetime.fromisoformat(str(evidence)).timestamp() != datetime.fromisoformat(str(started)).timestamp()
    except ValueError:
        return False


def _past_own_bound(rec: dict) -> bool:
    """Now is past the record's own budget: started_at plus
    its timeout_s (the local reconcile's standing default
    when the record carries none)."""
    try:
        started = datetime.fromisoformat(str(rec["started_at"])).timestamp()
        bound = float(rec.get("timeout_s") or 18000)
    except (KeyError, TypeError, ValueError):
        return False
    return datetime.now(timezone.utc).timestamp() - started > bound


def _orphan(rec: dict) -> None:
    """The orphan write: terminal state, the noted stamp,
    and the one terminal event (the second save lands the
    event's own stamp when it appended)."""
    rec["state"] = "orphaned"
    rec["orphan_noted_at"] = now()
    save_record(rec)
    if emit_terminal_event(rec):
        save_record(rec)


def _timeout_killed(rec: dict, error: str) -> None:
    """The TIMEOUT_KILLED settle form for a local run the
    sweep closes on its own timeout (venue_actuate's
    timeout_killed_fields form, issued by the sweep): a
    run killed past its bound produced no verdict of its
    own, so the record terminalizes failed carrying the
    sweep's verdict and the run's last progress counter —
    a verdictless orphan write is not the form for a
    timeout the runner itself can name."""
    mark_terminal(
        rec,
        "failed",
        verdict="TIMEOUT_KILLED",
        reaped={
            "reason": "timeout",
            "verdict": "TIMEOUT_KILLED",
            "issued_by": "sweep",
            "at": now(),
            "last_progress_units": progress_units(rec),
        },
        error=error,
    )


# -- the settlement table's read legs -----------------------
#
# Every settlement verdict below reads through the record's
# venue adapter. The adapters load lazily and per process:
# a harness whose stub foundation cannot load one (the
# adapter modules read foundation handles the stub does not
# carry) degrades to the standing legs the adapters wrap —
# the same reads, without the contract types — so no
# settlement verdict ever depends on the seam having loaded.

_ADAPTERS: dict = {}

# The consecutive-failure bound for an evidenced record's
# unresolved reads: the reader's own poll-failure bound, one
# home for the number.
SETTLEMENT_READ_FAILURE_BOUND = POLL_FAILURE_BOUND


def _adapter(venue: str):
    """The venue kind's adapter, loaded lazily and cached;
    None when it cannot load in this process."""
    if venue in _ADAPTERS:
        return _ADAPTERS[venue]
    adapter = None
    try:
        if venue == "local":
            from .local_adapter import LocalAdapter

            adapter = LocalAdapter(repo=REPO, venue=lease.local_venue)
        elif venue == "colab":
            from .colab_adapter import ColabAdapter

            adapter = ColabAdapter(colab_fn=colab, repo=REPO, lease_pkg=lease)
    except Exception:  # noqa: BLE001 — an unloadable adapter degrades to the standing legs
        adapter = None
    _ADAPTERS[venue] = adapter
    return adapter


def _local_reading(rec: dict) -> dict:
    """One local container reading in dict form, through
    the local adapter when it loads, else the lease leg it
    wraps."""
    adapter = _adapter("local")
    if adapter is not None:
        try:
            return adapter.read_run(rec).as_dict()
        except Exception:  # noqa: BLE001 — degrade to the standing leg
            pass
    try:
        return lease.local_venue.read_run_state(REPO, rec)
    except Exception:  # noqa: BLE001 — one record never blocks the sweep
        return {}


def _colab_reading(rec: dict) -> dict:
    """One Colab reader reading in dict form, through the
    Colab adapter when it loads, else the reader pass it
    wraps (the adapter's own mapping, restated over the
    standing legs)."""
    adapter = _adapter("colab")
    if adapter is not None:
        try:
            return adapter.read_run(rec).as_dict()
        except Exception:  # noqa: BLE001 — degrade to the standing leg
            return {"reading": "unknown"}
    session = rec.get("launch_session") or rec.get("session")
    remote_out = rec.get("remote_out")
    if not session or not remote_out:
        return {"reading": "unknown"}
    reader = write_reader(str(rec.get("run_id")), remote_out, [])
    confirm_timeout = int(env.get("VENUE_RUN_CONFIRM_TIMEOUT_S") or min(int(env.get("VENUE_RUN_POLL_TIMEOUT_S", "300")), 120))
    state, _err = read_reader(session, reader, confirm_timeout)
    if state is None:
        return {"reading": "unknown"}
    if state.get("exit_stamp") is not None:
        return {"reading": "exit", "exit_code": state["exit_stamp"], "finished_at": None, "output_tail": "\n".join(state.get("job_log_tail") or [])}
    if state.get("job_pids") or state.get("checkpoint") or state.get("job_log_tail"):
        return {"reading": "running"}
    return {"reading": "absent"}


def _note_unresolved_read(rec: dict) -> dict | None:
    """Account one unresolved adapter read over an EVIDENCED
    record past its own bound: the count stamps on the
    record (settlement_read_failures), and at the
    consecutive-failure bound the record terminalizes
    failed with the bound named. Below the bound an
    unresolved read is never a verdict: the count is
    stamped and the record stands. The seam this closes
    (specimen teal-delta-62): an evidenced Colab record
    whose session stood listed but unreadable had no
    terminal seam at all — the census verdict needs
    absence, and the reader's poll-failure leg classifies
    only toward absence too; the record outlived its own
    budget indefinitely, readable by no one."""
    failures = int(rec.get("settlement_read_failures") or 0) + 1
    rec["settlement_read_failures"] = failures
    if failures < SETTLEMENT_READ_FAILURE_BOUND:
        save_record(rec)
        return None
    mark_terminal(
        rec,
        "failed",
        error=(
            f"record past its own timeout bound with its venue read unresolved across "
            f"{failures} consecutive settlement passes (bound {SETTLEMENT_READ_FAILURE_BOUND}): "
            f"no read has advanced this run's evidence within its budget and the venue "
            f"read still resolves nothing; relaunch with --resume {rec['run_id']} to continue "
            f"from its remote run-id"
        ),
    )
    return {
        "run_id": rec["run_id"],
        "job": rec.get("job"),
        "action": f"marked failed: evidenced record past its own bound whose venue read stayed unresolved across {failures} consecutive settlement passes (bound {SETTLEMENT_READ_FAILURE_BOUND})",
    }


def _clear_unresolved_reads(rec: dict) -> bool:
    """A resolved reading clears the unresolved-read count;
    returns True when a count stood to clear (the caller
    saves with its own write)."""
    if rec.get("settlement_read_failures"):
        rec["settlement_read_failures"] = 0
        return True
    return False


def _colab_evidenced_leg(rec: dict) -> dict | None:
    """The settlement table's evidenced row for a Colab
    record: one adapter read. A resolved exit reading
    stands for the poll path (its pull is the finalize
    evidence — this leg never finalizes a Colab record from
    a bare read); a running reading freshens the evidence;
    an absent reading stands (the census and poll legs own
    absence verdicts); an unresolved reading counts toward
    the failure bound."""
    reading = _colab_reading(rec)
    kind = reading.get("reading")
    if kind == "running":
        _clear_unresolved_reads(rec)
        rec["last_evidence_at"] = now()
        save_record(rec)
        return None
    if kind in ("exit", "absent"):
        if _clear_unresolved_reads(rec):
            save_record(rec)
        return None
    return _note_unresolved_read(rec)


def _local_reconcile(rec: dict) -> dict | None:
    """The settlement table's local leg: reconcile one
    non-terminal local-venue record against its container
    through the local adapter's read, never the Colab
    census: the local session is not a Colab
    session and never appears in the live list, so the
    census branch below orphaned every finished local run
    by construction — records froze at "running" and
    flipped to "orphaned" carrying neither exit code nor
    completion time. The container read is the record's
    truth: an exit reading finalizes it (finalize_local_
    record, this leg's finalize); a running reading
    freshens its evidence (last_evidence_at advances on a
    real read, as session reads do); a dead reading (the
    container stands, its root process gone, no exit
    file) settles the record failed on a confirming
    second read; an absent reading orphans past the
    record's own timeout_s — and, for a launch-confirmed
    record whose evidence has gone stale past the
    stale-running bound, on a confirming second absent
    read in the same pass: a vanished run dir is a
    readable verdict, and the timeout stands as the
    backstop for unconfirmed and never-evidenced records,
    not as the ordinary wait. An unresolved reading is
    never a verdict below the failure bound: over a
    never-evidenced record past its bound the backstop
    below closes it on its own clocks; over an evidenced
    one it counts toward the settlement failure bound.
    A "claiming" or "starting" record first takes the
    daemon-orphan test (claims.daemon_orphan — the stronger
    verdict, decidable from the record's own stamps, as in
    the census branch's order); a "starting" record then
    takes the stale-starting launch test above, and a
    "running" record with no launch confirmation the
    stale-running test; the handling below governs rescued
    records too."""
    if rec.get("state") in ("claiming", "starting") and daemon_orphan(rec):
        return settle_daemon_orphan(rec)
    if rec.get("state") == "starting":
        if (finding := _local_starting_launch_test(rec)) is not None:
            return finding
    if rec.get("state") == "running" and not rec.get("launch_confirmed_at"):
        if (finding := _local_stale_running_test(rec)) is not None:
            return finding
    reading = _local_reading(rec)
    kind = reading.get("reading")
    if kind == "exit":
        _clear_unresolved_reads(rec)
        state = finalize_local_record(rec, reading)
        return {"run_id": rec["run_id"], "job": rec.get("job"), "action": f"finalized {state} from the container's exit file (exit {reading['exit_code']})"}
    if kind == "running":
        _clear_unresolved_reads(rec)
        rec["last_evidence_at"] = now()
        save_record(rec)
        return None
    if kind == "dead":
        # A confirmed dead container settles in this
        # pass: the wrapper is gone without an exit
        # file, so no later read can find the run
        # alive. The confirmation is a second read
        # agreeing on the kind (the local adapter's
        # declared confirmation discipline); the
        # settle is failed — never launch-lost (the
        # launch landed and was confirmed) and never
        # orphaned (the container face was read, not
        # absent).
        confirm = _local_reading(rec)
        if confirm.get("reading") != "dead":
            return None
        _clear_unresolved_reads(rec)
        pid = reading.get("root_pid") or rec.get("root_pid")
        mark_terminal(rec, "failed", error=f"the run's container stands with no exit file and its root process (pid {pid}) is gone: the run died without a verdict (an OOM or external kill, or damage to its working tree); relaunch with --resume {rec['run_id']} to retry")
        return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed: confirmed dead container (root process gone, no exit file)"}
    if kind == "absent":
        cleared = _clear_unresolved_reads(rec)
        if _past_own_bound(rec):
            _timeout_killed(rec, "the container holds no run dir past the record's own timeout bound: the run is settled by its timeout, without a verdict of its own")
            return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (TIMEOUT_KILLED); the container holds no run dir past the record's own timeout bound"}
        if rec.get("launch_confirmed_at"):
            # A launch-confirmed record whose evidence
            # has gone stale and whose container a
            # second read confirms absent: the run dir
            # is gone and the run with it (the
            # vanishing class) — orphan in this pass,
            # not at the timeout. A missing evidence
            # stamp is stale by the stale-running
            # rule's own convention.
            age = _evidence_age_s(rec)
            if age is None or age > STALE_RUNNING_S:
                confirm = _local_reading(rec)
                if confirm.get("reading") == "absent":
                    _orphan(rec)
                    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked orphaned; the container holds no run dir on a confirmed second read and its evidence is stale, well inside the record's own timeout bound"}
        if cleared:
            save_record(rec)
        return None
    # The read resolved nothing (an "unknown" reading or a
    # failed read). The never-evidenced backstop: over a
    # record no reader has ever seen alive, whose own
    # budget has expired, there is no live claim left for
    # the read to protect: the record is terminal on its own
    # clocks, whatever the venue-side truth was (specimen:
    # a gate whose evidence stream died at launch, whose
    # record read "running" ~100 min past its timeout expiry
    # because every reconcile of it resolved nothing). Over
    # an EVIDENCED record the same unresolved read counts
    # toward the settlement failure bound instead — past
    # the bound, the record terminalizes failed with the
    # bound named; below it, the record stands.
    if _past_own_bound(rec):
        if _never_evidenced(rec):
            _timeout_killed(rec, "no evidence ever advanced and the record's own timeout expired with its container read unresolved: the run is settled by its timeout, without a verdict of its own")
            return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (TIMEOUT_KILLED); no evidence ever advanced and the record's own timeout expired with its container read unresolved"}
        if _evidenced(rec):
            return _note_unresolved_read(rec)
    # The UNKNOWN deadline (unknown_settle): a record no
    # read resolved and no backstop above closed stands
    # UNKNOWN, and UNKNOWN is a state with a deadline, not
    # a parking lot — one stamp-and-spare window, one
    # explicit extension, then the dead-letter settle.
    # settle_unknown stamps and saves through the record
    # store's own seams; only its dead-letter action is a
    # finding here — the window bookkeeping is the
    # record's, read by the next pass.
    _unknown = settle_unknown(rec, at_epoch=time.time())
    if _unknown["action"] == "dead-letter":
        return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "dead-lettered (UNKNOWN_DEAD_LETTER); the run's state stayed UNKNOWN across two decision windows with no advancing evidence"}
    return None


def terminal_stale_never_evidenced() -> list[dict]:
    """The settlement table's closing pass over non-terminal
    records in the launched states (running, polling),
    in two rows:

    - never-evidenced, past its own bound, local: closed
      through the local reconcile — the container read
      first, the write-off only on the read's own verdicts.
    - evidenced, past its own bound, collector-stale,
      Colab: one adapter read through the evidenced leg —
      an unresolved read counts toward the settlement
      failure bound, at which the record terminalizes
      failed with the bound named (the teal-delta-62 hole:
      an evidenced record on a listed-but-unreadable
      session had no seam — the census needs absence, the
      poll-failure leg classifies only toward absence).
      Local evidenced records take the same row through
      the reconcile in the sweep and collector legs, their
      every-read path; this pass's Colab row is the form
      for the venue whose records no reconcile loop reads.

    The pass is a CLOSING verdict, never a pre-emptive one:
    inside orphan_sweep it runs after the reconcile loop
    has had its read at every record, and on the reap
    cycle's collector ride it runs ahead of that pass's
    bounded loop, so the class completes on the standing
    heartbeat even when a full sweep — one read per
    record — starves its tail. The read is owed: this pass
    once wrote records off read-free on their own clocks,
    and the verdict was false over every completed run it
    met (a consumer program's gates and probes: exit
    files standing, records orphaned as dispatch-blocked)
    — a past-bound set is small, and one read per record
    is the price of the record's truth. "starting" records
    keep the read in their path (the launch may still
    land). Per-record non-raising: one bad record never
    stops the pass."""
    findings = []
    if not RUNS.exists():
        return findings
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("state") not in ("running", "polling"):
            continue
        try:
            if _never_evidenced(rec) and _past_own_bound(rec):
                if rec.get("venue") != "local":
                    # A never-evidenced Colab record is the
                    # census discipline's, never this pass's
                    # to write off.
                    continue
                finding = _local_reconcile(rec)
            elif rec.get("venue") == "local":
                continue
            elif _evidenced(rec) and _past_own_bound(rec) and collector_stale(rec):
                finding = _colab_evidenced_leg(rec)
            else:
                continue
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
        if finding:
            findings.append(finding)
    return findings
def orphan_sweep() -> tuple[list[dict], bool]:
    """Reconcile non-terminal run records against live sessions.

    Membership is exact-name, through the lease core's live-list
    parser (lease.live_sessions) — never substring on raw stdout:
    a name that textually collides with a live one must not read
    as alive, and a partial list must not read as a census. An
    unreadable list (None) reconciles nothing Colab-side — the
    session_state rule, that no caller may act on a list it
    could not read; local-venue records reconcile against their
    container first and never wait on the census. A
    torn record is skipped, never fatal: one damaged file must
    not block the reconcile of every other run (it blocked every
    runner entry in the write-denial flap). The sweep runs on the
    reconcile cadences (--poll, --sweep), never on the launch
    path. Returns (findings, live_list_readable)."""
    findings = []
    if not RUNS.exists():
        return findings, True
    live = lease.live_sessions(colab, REPO)
    live_names = {entry["session"] for entry in live} if live is not None else set()
    confirmed_absent: set[str] = set()
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("venue") == "local" and rec.get("state") not in TERMINAL_STATES:
            finding = _local_reconcile(rec)
            if finding:
                findings.append(finding)
            if rec.get("state") not in TERMINAL_STATES:
                findings.extend(reap_record(rec))
            continue
        if live is None:
            continue
        # A launched record reconciles against the session its
        # launch landed on (launch_session), not a later
        # resume's re-stamped binding — the poll's routing
        # (VENUE DEFECT 2, leg c). Pre-launch records carry no
        # launch_session; their binding is the record's
        # session, unchanged.
        eff_session = rec.get("launch_session") or rec.get("session")
        if rec.get("state") in ("running", "polling", "starting") and eff_session and eff_session in live_names:
            # A live sighting resets the absence clock, whatever
            # branch below then handles the record.
            lease.foundation.clear_absent_stamp(REPO, eff_session)
        if rec.get("state") in ("running", "polling", "starting") and eff_session and eff_session not in live_names:
            # Orphaning needs the absence confirmed across
            # observations: the live list comes back
            # partial under load, so a name missing from one list
            # is as often the list's flicker as the session's
            # death — one sweep's reading orphaned healthy,
            # evidence-carrying runs all evening. The lease
            # core's shared absence stamp carries the clock:
            # first absence stamps and spares the run; a later
            # sweep still absent past the window orphans.
            # Co-tenants share the session's stamp: once one
            # record's confirmation clears it, its siblings must
            # not read the cleared stamp as a first absence —
            # the pass remembers the confirmation itself.
            if eff_session not in confirmed_absent:
                since = lease.foundation.absent_since(REPO, eff_session)
                now_dt = datetime.now(timezone.utc)
                if since is None or (now_dt - since).total_seconds() < lease.foundation.ABSENT_CONFIRM_S:
                    lease.foundation.stamp_absent(REPO, eff_session, since or now_dt, now_dt)
                    continue
                confirmed_absent.add(eff_session)
                lease.foundation.clear_absent_stamp(REPO, eff_session)
            rec["state"] = "orphaned"
            rec["orphan_noted_at"] = now()
            save_record(rec)
            if emit_terminal_event(rec):
                save_record(rec)
            findings.append({"run_id": rec["run_id"], "job": rec["job"], "action": "marked orphaned; relaunch with --resume RUN_ID to continue from its remote run-id"})
        elif rec.get("state") == "running" and rec.get("remote_out") and not rec.get("launch_confirmed_at"):
            # Stale-running: the launcher died between stamping
            # "running" and confirming the launch (a killed
            # launcher — flap, signal — lands here even with the
            # launch path's timeout guards). "running" is a
            # minutes-long state for any live launcher, and an
            # actively reconciled run keeps last_evidence_at
            # fresh, so staleness on both clocks earns the
            # record one reader pass over its launch session —
            # the pass, not the clocks, decides (below). The remote_out gate is
            # the discriminator: a launched record always carries
            # it (stamped in the same save as "running"), while a
            # registration-style record without one is co-tenancy
            # evidence the sweep has never touched.
            try:
                started_age = (datetime.now(timezone.utc) - datetime.fromisoformat(rec["started_at"])).total_seconds()
                evidence_age = (datetime.now(timezone.utc) - datetime.fromisoformat(rec["last_evidence_at"])).total_seconds() if rec.get("last_evidence_at") else None
            except (KeyError, ValueError):
                started_age, evidence_age = 0, None
            if started_age > STALE_RUNNING_S and (evidence_age is None or evidence_age > STALE_RUNNING_S):
                # Time alone never writes the run off: one
                # reader pass over the launch session decides
                # (VENUE DEFECT 2, leg c — a launch that had
                # landed on a healthy session was written off
                # launch-lost because its confirmation window
                # outlived the client that waited on it). A
                # footprint rescues the record to polling for
                # collection; a readable total absence is the
                # proven no-launch and the write-off proceeds;
                # an unreadable pass is unknown and the record
                # stays collectable for a later pass.
                verdict = launch_reading(rec)
                if verdict == "footprint":
                    rec["state"] = "polling"
                    rec["launch_confirmed_at"] = now()
                    rec["last_evidence_at"] = now()
                    save_record(rec)
                    findings.append({"run_id": rec["run_id"], "job": rec["job"], "action": "launch confirmed on a sweep reader pass over the launch session; record moved to polling for collection"})
                elif verdict == "absent":
                    mark_terminal(rec, "failed", launch_lost=True, error=f"record still 'running' {int(started_age // 60)} min after start with no launch confirmation and no fresher evidence, and a reader pass over the launch session read no job footprint: the launcher died mid-launch; relaunch with --resume {rec['run_id']} to continue from its remote run-id")
                    findings.append({"run_id": rec["run_id"], "job": rec["job"], "action": "marked failed (launch-lost): stale 'running' record whose launcher died mid-launch (reader pass read no footprint); relaunch with --resume RUN_ID"})
        elif rec.get("state") in ("claiming", "starting") and (eff_session in live_names or not eff_session) and daemon_orphan(rec):
            # Daemon-orphaned: decidable NOW, by the driver
            # stamp, without the stale-starting branch's
            # two-hour wait — a dead daemon launches nothing,
            # and every hour the record reads as pre-launch it
            # holds its caller's claim evidence as in-flight
            # work (six daemonized fires whose
            # daemons died silently sat in "starting" until
            # their callers gave up on them). The resume is
            # the re-drive: it attaches or takes over under
            # the claims discipline and relaunches the id.
            findings.append(settle_daemon_orphan(rec))
        elif rec.get("state") == "starting" and (eff_session in live_names or not eff_session):
            # Stale-"starting": the Colab leg of the
            # stale-starting settle (_colab_starting_launch_
            # test) — a launcher that died before its launch
            # landed, judged on launcher-side stamps alone.
            # Co-tenancy is not at risk here: registration-
            # style records are planted in "running", a state
            # this branch never touches.
            if (finding := _colab_starting_launch_test(rec)) is not None:
                findings.append(finding)
    # The never-evidenced pass closes the sweep: the loop
    # above has had its read at every record — what it
    # finalized or freshened has left the class — and what
    # remains never-evidenced past its own bound terminals
    # here on its own clocks. (In the sweep the pass is the
    # trailing guarantee; its standing completion ride is
    # the reap cycle's collector pass, where it runs ahead
    # of a bounded loop.)
    findings.extend(terminal_stale_never_evidenced())
    return findings, live is not None


# The standing collector. A detached run collects only when
# someone polls it, and a consumer that waits on the record
# file instead wedges silently — the record reads "polling"
# forever over a finished run (formation-laneb-scoped:
# its gate completed session-side in a minute and
# the record sat uncollected for 36+ minutes until an
# unrelated boot reconcile noticed). The lease reap cycle is
# the runner's standing heartbeat, so this pass rides it (and
# the --collect-stale verb): stale detached records get the
# same poll the verb runs, and stale local records get the
# local reconcile — the standing collection local records
# never had. Caps keep one pass bounded — a poll costs a
# reader exec plus any pull it lands, a local reconcile one
# container read.
COLLECT_PASS_MAX = 3
COLLECT_PASS_BUDGET_S = 240
COLLECTOR_CALLER = "collector-sweep"


def _evidence_epoch(rec: dict) -> float:
    stamp = rec.get("collector_at") or rec.get("last_evidence_at") or rec.get("started_at")
    try:
        return datetime.fromisoformat(str(stamp)).timestamp()
    except (TypeError, ValueError):
        return 0.0


def collect_stale_detached(budget_s: int = COLLECT_PASS_BUDGET_S, max_records: int = COLLECT_PASS_MAX) -> dict:
    """One bounded collection pass over stale detached records.

    Candidates: non-terminal, collector-stale at the standing
    600 s bound, and detached_launch — stalest first. The
    stamp is every dispatch's record-birth contract on both
    venue kinds now (the local leg's claim stamps it like
    the Colab detach form), so the flag alone names the set
    a standing collector owes; the dual candidate rule and
    its dual cap this pass used to carry existed only
    because the local birth never stamped it. Candidates
    are driven by venue kind under the collector-sweep
    attribution: Colab through poll_run, local through the
    local reconcile (the container read being their truth),
    under the one cap and the pass budget. The outcome is
    read back from the record: finalized = now terminal,
    attended = a stamp advanced. Per-record non-raising:
    one bad record never stops the pass, and a pass failure
    never breaks the reap duty that hosts it."""
    from .verbs import poll_run  # lazy: verbs imports this module

    summary: dict = {"checked": 0, "attended": [], "finalized": [], "errors": [], "capped": False, "terminaled_never_evidenced": [], "terminaled_daemon_orphaned": [], "terminaled_birth_lost": [], "terminaled_collection_holds": [], "terminal_stamped_consumed": []}
    if not RUNS.exists():
        return summary
    # The pass clock starts here, at the pass's head: the
    # budget is the child's whole allowance (the reap
    # grants it as its remaining command budget), and
    # every phase below — the verdict passes, the
    # candidate loop, and the consumption backstop last —
    # draws on the one clock.
    started = time.monotonic()
    # The reap cycle hosts this pass, so the never-evidenced
    # class rides the standing heartbeat as the collector
    # does: ahead of the capped collection loop, and
    # non-raising so it never breaks the reap duty. The
    # daemon-orphan class rides the same heartbeat beside
    # it (claims.settle_daemon_orphans): decidable from the
    # record's own stamps, it is the settle for the claiming
    # and starting records no census cadence reaches. The
    # birth-lost class rides beside it on the same terms
    # (birth.settle_launch_losts): a starting record whose
    # claiming launcher is provably dead on its birth face
    # is decidable from its stamps alone, at any age.
    try:
        summary["terminaled_never_evidenced"] = [f["run_id"] for f in terminal_stale_never_evidenced()]
    except Exception:  # noqa: BLE001 — never break the hosting reap
        summary["errors"].append({"run_id": None, "error": "never_evidenced_pass_failed"})
    try:
        summary["terminaled_daemon_orphaned"] = [f["run_id"] for f in settle_daemon_orphans()]
    except Exception:  # noqa: BLE001 — never break the hosting reap
        summary["errors"].append({"run_id": None, "error": "daemon_orphan_pass_failed"})
    try:
        summary["terminaled_birth_lost"] = [f["run_id"] for f in settle_launch_losts()]
    except Exception:  # noqa: BLE001 — never break the hosting reap
        summary["errors"].append({"run_id": None, "error": "birth_lost_pass_failed"})
    try:
        summary["terminaled_collection_holds"] = [f["run_id"] for f in settle_stale_collection_holds()]
    except Exception:  # noqa: BLE001 — never break the hosting reap
        summary["errors"].append({"run_id": None, "error": "collection_hold_pass_failed"})
    candidates = []
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("state") in TERMINAL_STATES:
            continue
        if rec.get("detached_launch") is not True:
            continue
        if collector_stale(rec):
            candidates.append(rec)
    candidates.sort(key=_evidence_epoch)
    summary["checked"] = len(candidates)
    previous_caller = env.get("VENUE_CALLER")
    env.put("VENUE_CALLER", COLLECTOR_CALLER)
    processed = 0
    try:
        for rec in candidates:
            if time.monotonic() - started > budget_s:
                summary["capped"] = True
                break
            if processed >= max_records:
                break
            processed += 1
            is_local = rec.get("venue") == "local"
            run_id = str(rec.get("run_id"))
            before = rec.get("collector_at") or rec.get("last_evidence_at")
            try:
                if is_local:
                    save_collector_evidence(rec, COLLECTOR_CALLER)
                    _local_reconcile(rec)
                else:
                    with contextlib.redirect_stdout(io.StringIO()):
                        poll_run(run_id)
            except Exception as exc:  # noqa: BLE001 — isolation per record
                summary["errors"].append({"run_id": run_id, "error": type(exc).__name__})
                continue
            try:
                after = json.loads((RUNS / f"{run_id}.json").read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if after.get("state") in TERMINAL_STATES:
                summary["finalized"].append(run_id)
            elif (after.get("collector_at") or after.get("last_evidence_at")) != before:
                summary["attended"].append(run_id)
    finally:
        if previous_caller is None:
            env.unset("VENUE_CALLER")
        else:
            env.put("VENUE_CALLER", previous_caller)
    # The consumption backstop rides the same heartbeat —
    # LAST, on the budget the phases above did not spend:
    # terminal records whose collection stands on the
    # record (pulled outputs) take their consumption stamp
    # here when no delivery point stamped them. It rode
    # first when the collector cure landed, facing a
    # ~5,900-record pre-cure backlog at one routed write
    # per stamp: every pass burned its whole budget in
    # the backstop and was killed before this candidate
    # loop ran, and running local records went unevidenced
    # for over an hour behind live venue writers (the
    # rd3 / beacon7b freeze). Its records are already
    # terminal — a stamp deferred to a later pass costs
    # nothing — so the backstop takes the pass's deadline
    # and never the evidence loop's time.
    try:
        summary["terminal_stamped_consumed"] = stamp_terminal_consumption_evidence(
            COLLECTOR_CALLER, deadline=started + budget_s)
    except Exception:  # noqa: BLE001 — never break the hosting reap
        summary["errors"].append({"run_id": None, "error": "consumption_backstop_pass_failed"})
    return summary

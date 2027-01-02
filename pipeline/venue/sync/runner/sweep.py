#!/usr/bin/env python3
"""The sweep: reconcile non-terminal run records against the
live session list — orphaned sessions, launches whose launcher
died mid-launch (stale "running"), and launches that died
before landing (stale "starting"). Settlement reads every
"""

import contextlib
import sys
import io
import os
import time
from datetime import datetime, timezone

import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
from .foundation import REPO, colab, lease, now
from .birth import settle_launch_losts
from .collection_settle import settle_stale_collection_holds
from .claims import daemon_orphan, settle_daemon_orphan, settle_daemon_orphans
from .records import TERMINAL_STATES, _pass_records, collector_stale, emit_terminal_event, finalize_local_record, load_run_record, mark_terminal, progress_units, save_record, save_collector_evidence, stamp_collector, stamp_terminal_consumption_evidence
from .unknown_settle import settle_unknown
from .reader import launch_reading, poll_failure_bound, read_reader, write_reader
from .starting_settle import _colab_starting_launch_test, _freshest_launcher_stamp
from .local_settle import _evidence_age_s, _local_starting_launch_test, _local_stale_running_test
from .local_timeout import reap_record


def _never_evidenced(rec: dict) -> bool:
    """The record's evidence never advanced past its birth:
    no collector stamp, and last_evidence_at still reads its
    started_at (records._prepare initializes the two equal;
    """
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
    """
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
    """The orphan write, through mark_terminal like every
    terminal transition: the noted stamp and the finish
    stamp land on the one stamp, and the terminal hooks
    """
    stamp = now()
    mark_terminal(rec, "orphaned", orphan_noted_at=stamp, finished_at=stamp)


def _timeout_killed(rec: dict, error: str) -> None:
    """The TIMEOUT_KILLED settle form for a local run the
    sweep closes on its own timeout (venue_actuate's
    timeout_killed_fields form, issued by the sweep): a
    """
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

_ADAPTERS: dict = {}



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
    """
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
    """
    failures = int(rec.get("settlement_read_failures") or 0) + 1
    rec["settlement_read_failures"] = failures
    if failures < poll_failure_bound():
        save_record(rec)
        return None
    mark_terminal(
        rec,
        "failed",
        error=(
            f"record past its own timeout bound with its venue read unresolved across "
            f"{failures} consecutive settlement passes (bound {poll_failure_bound()}): "
            f"no read has advanced this run's evidence within its budget and the venue "
            f"read still resolves nothing; relaunch with --resume {rec['run_id']} to continue "
            f"from its remote run-id"
        ),
    )
    return {
        "run_id": rec["run_id"],
        "job": rec.get("job"),
        "action": f"marked failed: evidenced record past its own bound whose venue read stayed unresolved across {failures} consecutive settlement passes (bound {poll_failure_bound()})",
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
    """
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
    """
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
            age = _evidence_age_s(rec)
            if age is None or age > tunables.value("local_stale_running_s"):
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
    if _past_own_bound(rec):
        if _never_evidenced(rec):
            _timeout_killed(rec, "no evidence ever advanced and the record's own timeout expired with its container read unresolved: the run is settled by its timeout, without a verdict of its own")
            return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "marked failed (TIMEOUT_KILLED); no evidence ever advanced and the record's own timeout expired with its container read unresolved"}
        if _evidenced(rec):
            return _note_unresolved_read(rec)
    # The UNKNOWN deadline (unknown_settle): a record no
    # read resolved and no backstop above closed stands
    # UNKNOWN, and UNKNOWN is a state with a deadline, not
    _unknown = settle_unknown(rec, at_epoch=time.time())
    if _unknown["action"] == "dead-letter":
        return {"run_id": rec["run_id"], "job": rec.get("job"), "action": "dead-lettered (UNKNOWN_DEAD_LETTER); the run's state stayed UNKNOWN across two decision windows with no advancing evidence"}
    return None


def terminal_stale_never_evidenced() -> list[dict]:
    """The settlement table's closing pass over non-terminal
    records in the launched states (running, polling),
    in two rows:
    """
    findings = []
    for rec in _pass_records():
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
    """
    findings = []
    live = lease.live_sessions(colab, REPO)
    live_names = {entry["session"] for entry in live} if live is not None else set()
    confirmed_absent: set[str] = set()
    for rec in _pass_records():
        # The snapshot predates this pass's own acts: a
        # parent's reap settles its shards mid-pass, and a
        # stale snapshot reconciled over the settled record
        # would displace its terminal pair. Re-read before
        # reconciling; a record terminal since the snapshot
        # is this pass's own work, already done.
        fresh = load_run_record(rec["run_id"])
        if fresh is None or fresh.get("state") in TERMINAL_STATES:
            continue
        rec = fresh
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
        eff_session = rec.get("launch_session") or rec.get("session")
        if rec.get("state") in ("running", "polling", "starting") and eff_session and eff_session in live_names:
            # A live sighting resets the absence clock, whatever
            # branch below then handles the record.
            lease.foundation.clear_absent_stamp(REPO, eff_session)
        if rec.get("state") in ("running", "polling", "starting") and eff_session and eff_session not in live_names:
            # Orphaning needs the absence confirmed across
            # observations: the live list comes back
            # partial under load, so a name missing from one list
            if eff_session not in confirmed_absent:
                since = lease.foundation.absent_since(REPO, eff_session)
                now_dt = datetime.now(timezone.utc)
                if since is None or (now_dt - since).total_seconds() < lease.foundation.absent_confirm_s():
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
            try:
                started_age = (datetime.now(timezone.utc) - datetime.fromisoformat(rec["started_at"])).total_seconds()
                evidence_age = (datetime.now(timezone.utc) - datetime.fromisoformat(rec["last_evidence_at"])).total_seconds() if rec.get("last_evidence_at") else None
            except (KeyError, ValueError):
                started_age, evidence_age = 0, None
            if started_age > tunables.value("local_stale_running_s") and (evidence_age is None or evidence_age > tunables.value("local_stale_running_s")):
                # Time alone never writes the run off: one
                # reader pass over the launch session decides
                # (VENUE DEFECT 2, leg c — a launch that had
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
            findings.append(settle_daemon_orphan(rec))
        elif rec.get("state") == "starting" and (eff_session in live_names or not eff_session):
            # Stale-"starting": the Colab leg of the
            # stale-starting settle (_colab_starting_launch_
            # test) — a launcher that died before its launch
            if (finding := _colab_starting_launch_test(rec)) is not None:
                findings.append(finding)
    # The never-evidenced pass closes the sweep: the loop
    # above has had its read at every record — what it
    # finalized or freshened has left the class — and what
    findings.extend(terminal_stale_never_evidenced())
    return findings, live is not None


# The standing collector. A detached run collects only when
# someone polls it, and a consumer that waits on the record
# file instead wedges silently — the record reads "polling"
COLLECT_PASS_MAX = 3
COLLECTOR_CALLER = "collector-sweep"


def _evidence_epoch(rec: dict) -> float:
    stamp = rec.get("collector_at") or rec.get("last_evidence_at") or rec.get("started_at")
    try:
        return datetime.fromisoformat(str(stamp)).timestamp()
    except (TypeError, ValueError):
        return 0.0


def collect_stale_detached(budget_s: int | None = None, max_records: int = COLLECT_PASS_MAX) -> dict:
    """One bounded collection pass over stale detached records.
    Candidates: non-terminal, collector-stale at the standing
    600 s bound, and detached_launch — stalest first. The
    """
    if budget_s is None:
        budget_s = tunables.value("sweep_collect_budget_s")
    from .verbs import poll_run  # lazy: verbs imports this module

    summary: dict = {"checked": 0, "attended": [], "finalized": [], "errors": [], "capped": False, "terminaled_never_evidenced": [], "terminaled_daemon_orphaned": [], "terminaled_birth_lost": [], "terminaled_collection_holds": [], "terminal_stamped_consumed": []}
    # The pass clock starts here, at the pass's head: the
    # budget is the child's whole allowance (the reap
    # grants it as its remaining command budget), and
    started = time.monotonic()
    # The reap cycle hosts this pass, so the never-evidenced
    # class rides the standing heartbeat as the collector
    # does: ahead of the capped collection loop, and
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
    for rec in _pass_records():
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
            after = load_run_record(run_id)
            if after is None:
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
    try:
        summary["terminal_stamped_consumed"] = stamp_terminal_consumption_evidence(
            COLLECTOR_CALLER, deadline=started + budget_s)
    except Exception:  # noqa: BLE001 — never break the hosting reap
        summary["errors"].append({"run_id": None, "error": "consumption_backstop_pass_failed"})
    return summary

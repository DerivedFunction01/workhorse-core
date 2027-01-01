#!/usr/bin/env python3
"""The reader path: the reader payload (the checked-in
parameterized runner under remote/), one bounded
reader exec, and the poll-failure classification (E11) that
decides whether a failing poll means a flaky reader, a busy
kernel, or a session that died with its payload.
"""

import json
import sys
import os
import subprocess
from datetime import datetime, timezone
from typing import NamedTuple

from .foundation import REPO, colab, json_object_from_output, lease, now
from .records import mark_terminal, save_collector_evidence, save_record, stamp_collector
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
# E11: consecutive poll failures before the poller classifies the
# session. The classification itself uses the reap pass's reduced
# read budget (2 attempts x 45 s), so one classification costs a
POLL_FAILURE_BOUND = 3
# A launched job's footprint (its launcher log, opened by the
# stamp wrapper at spawn) exists from the launch instant; total
# absence of footprint this long after the launch exec is a
LAUNCH_ABSENCE_GRACE_S = 600


def _absence_grace_s() -> int:
    """The launch-absence grace: env-tunable for the reason the
    poll timeout is (tests shrink it), defaulting to the
    constant."""
    return int(env.get("VENUE_RUN_ABSENCE_GRACE_S", str(LAUNCH_ABSENCE_GRACE_S)))


def _launch_age_s(rec: dict) -> float:
    """Seconds since the launch exec fired (launch_at), falling
    back to the run's start for records that predate the stamp.
    Unparseable stamps read as 0 — an absence verdict never
    """
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(rec.get("launch_at") or rec.get("started_at"))).total_seconds()
    except (TypeError, ValueError):
        return 0.0


READER_RUNNER = REPO / "sync" / "runner" / "remote" / "reader.py"


class ReaderExec(NamedTuple):
    """One reader exec's parameterization (venue-refresh
    Step 12 remainder): the checked-in reader runner
    under remote/, plus the run's remote out dir and
    declared output names every poll of the run shares.
    write_reader builds it; read_reader execs it."""

    remote_out: str
    outputs: tuple


def write_reader(run_id: str, remote_out: str, outputs: list) -> ReaderExec:
    """The reader exec's parameterization: checkpoint,
    heartbeat tail, launcher log tail, payload pids —
    plus each declared output's size/mtime, the change
    evidence pull_outputs skips on (E6). The payload
    itself is the checked-in runner (remote/reader.py);
    the run id named the per-run generated file this
    replaces and names nothing now.
    """
    return ReaderExec(remote_out, tuple(outputs))


def read_reader(session: str, reader: ReaderExec, poll_timeout: int) -> tuple[dict | None, str | None]:
    """One bounded reader exec. Returns (state, None) on a
    readable poll, (None, error) on a failed one — a subprocess
    timeout and an unparseable answer are the same class here:
    """
    try:
        chk = colab(
            "exec", "-s", session, "--timeout", "120",
            "--env", f"VENUE_REMOTE_OUT={reader.remote_out}",
            "--env", f"VENUE_OUTPUTS={json.dumps(list(reader.outputs))}",
            "-f", str(READER_RUNNER), timeout=poll_timeout)
    except subprocess.TimeoutExpired:
        return None, f"checkpoint poll timed out at {now()}"
    if chk.returncode != 0:
        # A refused exec is positive evidence about the
        # channel, not an unreadable answer: the refusal's
        # own content (the CLI's stderr) is the error, so
        # the record's poll face names the refusal instead
        # of collapsing it into the no-state class.
        detail = (chk.stderr or chk.stdout or "").strip()[-200:]
        return None, f"checkpoint poll refused (rc {chk.returncode}) at {now()}: {detail}"
    try:
        return json_object_from_output(chk.stdout), None
    except (ValueError, json.JSONDecodeError):
        return None, f"checkpoint poll returned no readable state at {now()}"


def launch_reading(rec: dict) -> str:
    """One reader pass over the session the run's launch
    landed on, for the sweep's stale-"running" verdict:
    "footprint" (the launch landed — job pids, an exit
    """
    session = rec.get("launch_session") or rec.get("session")
    remote_out = rec.get("remote_out")
    if not session or not remote_out:
        return "unknown"
    reader = write_reader(str(rec.get("run_id")), remote_out, [])
    confirm_timeout = int(env.get("VENUE_RUN_CONFIRM_TIMEOUT_S") or min(int(env.get("VENUE_RUN_POLL_TIMEOUT_S", "300")), 120))
    state, _err = read_reader(session, reader, confirm_timeout)
    if state is None:
        return "unknown"
    if state.get("job_pids") or state.get("exit_stamp") is not None or state.get("job_log_tail") or state.get("checkpoint"):
        return "footprint"
    return "absent"


def register_poll_failure(rec: dict, session: str, error: str, collector: "str | None" = None) -> str:
    """Count one consecutive poll failure (E11) and, at the
    bound, classify the session at the reap pass's reduced read
    budget. Confirmed absent fails the run fast — the payload
    """
    rec["last_poll_error"] = error
    rec["poll_failures"] = int(rec.get("poll_failures") or 0) + 1
    # A failed read is still a collector touch (the collector
    # is attending; the channel is not answering) — it stamps
    # collector_at but never last_evidence_at.
    stamp_collector(rec, collector)
    save_collector_evidence(rec, collector)
    if rec["poll_failures"] < POLL_FAILURE_BOUND:
        return "continue"
    diag: dict = {}
    verdict = lease.session_state(colab, session, diag, attempts=lease._REAP_READ_ATTEMPTS, timeout=lease._REAP_READ_TIMEOUT_S)
    rec["last_classification"] = {"verdict": verdict, "at": now(), **diag}
    if verdict == "absent":
        mark_terminal(
            rec,
            "failed",
            error=(
                f"session {session} confirmed absent after {rec['poll_failures']} consecutive poll failures; "
                f"the payload died with its session — relaunch with --resume {rec['run_id']} to continue from its remote run-id"
            ),
        )
        return "failed"
    if verdict == "alive":
        rec["poll_failures"] = 0
        rec["poll_unresolved_classifications"] = 0
        rec["poll_unresolved_anchor"] = rec.get("last_evidence_at")
    elif verdict == "unknown":
        # The classification resolved nothing either, and
        # the count standing is not a bound: a failed poll
        # stamps collector_at, so the record never reads
        evidence = rec.get("last_evidence_at")
        if rec.get("poll_unresolved_anchor") != evidence:
            rec["poll_unresolved_classifications"] = 0
            rec["poll_unresolved_anchor"] = evidence
        rec["poll_unresolved_classifications"] = int(rec.get("poll_unresolved_classifications") or 0) + 1
        if rec["poll_unresolved_classifications"] >= POLL_FAILURE_BOUND:
            mark_terminal(
                rec,
                "failed",
                error=(
                    f"no readable checkpoint across {rec['poll_failures']} consecutive polls, with the session "
                    f"classification unresolved across {rec['poll_unresolved_classifications']} consecutive "
                    f"classifications (bound {POLL_FAILURE_BOUND}): the collection never read the run's outcome — "
                    f"a collection failure, not a payload verdict; relaunch with --resume {rec['run_id']} to "
                    f"continue from its remote run-id"
                ),
            )
            return "failed"
    save_collector_evidence(rec, collector)
    return "continue"

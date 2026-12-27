#!/usr/bin/env python3
"""The reader path: the per-run reader payload, one bounded
reader exec, and the poll-failure classification (E11) that
decides whether a failing poll means a flaky reader, a busy
kernel, or a session that died with its payload.
"""

import json
import sys
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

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
# bounded ~90 s worst case, never the standard ~370 s.
POLL_FAILURE_BOUND = 3
# A launched job's footprint (its launcher log, opened by the
# stamp wrapper at spawn) exists from the launch instant; total
# absence of footprint this long after the launch exec is a
# launch that never landed, not a slow start.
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
    fires on a clock it cannot read."""
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(rec.get("launch_at") or rec.get("started_at"))).total_seconds()
    except (TypeError, ValueError):
        return 0.0


def write_reader(run_id: str, remote_out: str, outputs: list) -> Path:
    """The per-run reader payload: checkpoint, heartbeat tail,
    launcher log tail, payload pids — plus each declared output's
    size/mtime, the change evidence pull_outputs skips on (E6),
    and the machine block (nproc, MemTotal, cgroup limits) the
    launch confirmation stamps on the run record as its
    measured shape."""
    reader = REPO / "var" / f"read-{run_id}.py"
    reader.parent.mkdir(parents=True, exist_ok=True)
    reader.write_text(
        "import json, os, subprocess\n"
        "from pathlib import Path\n"
        f"d = Path({remote_out!r})\n"
        "ck = d / 'checkpoint.json'\n"
        "log = d / 'heartbeat.log'\n"
        "rp = d / 'results-push.json'\n"
        f"jlog = Path({remote_out + '.log'!r})\n"
        f"names = {json.dumps(outputs)}\n"
        "def _stat(p):\n"
        "    try:\n"
        "        s = p.stat()\n"
        "        return {'size': s.st_size, 'mtime': s.st_mtime}\n"
        "    except OSError:\n"
        "        return None\n"
        "def _ecode(p):\n"
        "    try:\n"
        "        return int(p.read_text().strip())\n"
        "    except (OSError, ValueError):\n"
        "        return None\n"
        "def _mem_total():\n"
        "    try:\n"
        "        for ln in Path('/proc/meminfo').read_text().splitlines():\n"
        "            if ln.startswith('MemTotal:'):\n"
        "                return int(ln.split()[1]) * 1024\n"
        "    except (OSError, ValueError, IndexError):\n"
        "        pass\n"
        "    return None\n"
        "def _cg_int(p):\n"
        "    try:\n"
        "        n = int(Path(p).read_text().strip())\n"
        "        return n if 0 <= n < 2**60 else None\n"
        "    except (OSError, ValueError):\n"
        "        return None\n"
        "def _mem_limit():\n"
        "    v = _cg_int('/sys/fs/cgroup/memory.max')\n"
        "    return v if v is not None else _cg_int('/sys/fs/cgroup/memory/memory.limit_in_bytes')\n"
        "def _cpu_limit():\n"
        "    try:\n"
        "        parts = Path('/sys/fs/cgroup/cpu.max').read_text().split()\n"
        "        if len(parts) == 2 and parts[0] != 'max':\n"
        "            return int(parts[0]) / int(parts[1])\n"
        "    except (OSError, ValueError, ZeroDivisionError):\n"
        "        pass\n"
        "    q = _cg_int('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')\n"
        "    p = _cg_int('/sys/fs/cgroup/cpu/cpu.cfs_period_us')\n"
        "    return q / p if q and p else None\n"
        "machine = {'nproc': os.cpu_count(), 'mem_total_bytes': _mem_total(), 'mem_limit_bytes': _mem_limit(), 'cpu_limit': _cpu_limit()}\n"
        f"ecode = Path({remote_out + '.exit-code'!r})\n"
        "out = {'checkpoint': json.loads(ck.read_text()) if ck.exists() else None,\n"
        "       'heartbeat_tail': log.read_text().strip().split('\\n')[-3:] if log.exists() else [],\n"
        "       'job_log_tail': jlog.read_text(errors='replace').strip().split('\\n')[-5:] if jlog.exists() else [],\n"
        "       'exit_stamp': _ecode(ecode),\n"
        "       'results_push': json.loads(rp.read_text()) if rp.exists() else None,\n"
        f"       'job_pids': subprocess.run(['pgrep','-f',{remote_out!r}], capture_output=True, text=True).stdout.split(),\n"
        "       'heartbeat_pids': subprocess.run(['pgrep','-f','heartbeat_job'], capture_output=True, text=True).stdout.split(),\n"
        "       'machine': machine,\n"
        "       'outputs': {n: _stat(d / n) for n in names}}\n"
        "print(json.dumps(out))\n"
    )
    return reader


def read_reader(session: str, reader: Path, poll_timeout: int) -> tuple[dict | None, str | None]:
    """One bounded reader exec. Returns (state, None) on a
    readable poll, (None, error) on a failed one — a subprocess
    timeout and an unparseable answer are the same class here:
    this poll produced no evidence (E11 counts both)."""
    try:
        chk = colab("exec", "-s", session, "--timeout", "120", "-f", str(reader), timeout=poll_timeout)
    except subprocess.TimeoutExpired:
        return None, f"checkpoint poll timed out at {now()}"
    try:
        return json_object_from_output(chk.stdout), None
    except (ValueError, json.JSONDecodeError):
        return None, f"checkpoint poll returned no readable state at {now()}"


def launch_reading(rec: dict) -> str:
    """One reader pass over the session the run's launch
    landed on, for the sweep's stale-"running" verdict:
    "footprint" (the launch landed — job pids, an exit
    stamp, a log tail, or a checkpoint, the launch
    confirmation's own test), "absent" (a readable pass
    with no footprint at all: the launch provably never
    landed), or "unknown" (the pass itself could not be
    read — a timeout is a lost response, never a proven
    negative)."""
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
    died with its session, and the record carries the resume
    note. Alive means the reader, not the session, is flaky: the
    count resets. Unknown resolves nothing: the count stands,
    so the next failure classifies again — but the unresolved
    classifications accumulate on their own counter, and at
    the same bound the run closes on a collection-failure
    face (the polls kept failing and no read ever resolved
    the session — a fact about the collection, never a
    verdict on the payload). The counter is anchored on the
    evidence stamp: a successful poll advances
    last_evidence_at, which this leg never stamps, so a
    streak whose anchor has since advanced was broken by a
    read that landed and restarts. Returns "failed" when
    this failure ended the run, else "continue"."""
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
        # collector-stale and no settlement leg's staleness
        # gate ever engages — a run in this state polled
        # indefinitely (the stuck-polling class). The
        # unresolved classifications count toward the
        # poll-failure bound on their own counter, anchored
        # on the evidence stamp: a read that lands advances
        # the stamp and breaks the streak.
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

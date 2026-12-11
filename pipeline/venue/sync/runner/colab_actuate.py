"""The venue-state actuator's Colab leg (venue unification,
W4): parity for the local actuator over the Colab venue's
own channels.

The decision leaf is shared (venue_actuate.reap_decisions,
read with pidless=True — a Colab state file carries no
process table, so its jobs stand pidless by construction).
The leaf's reap suspension rides with it: a run whose
caller's program the declaration suspends is never
reaped on this leg either, and the pass names it
reap-suspended in its results, in the local pass's form.
The leaf's corroboration requirement rides with it too:
before the decisions are taken, the pass reads each
wedged candidate's reader state in-session — the fresh
face this venue offers — and supplies it as the run's
corroboration face (pids standing under the run's own
directories read the tree alive; none standing reads
the root pid dead and the run's scope gone, the
reader's selection being directory-scoped; an unread
reader supplies no face and corroborates nothing). A
candidate the seam withholds is named
reap-uncorroborated in the results, and no reap payload
runs for it. A run born on another instance is not
pre-read and is exempt from the gate (the seam's
`ungated` set): the instance-lost leg below takes its
own reader read and settles or holds it there.
What differs is only transport and settlement evidence:

- Execute: the reap rides the runner's in-session channel —
  a payload file through the sync/cli.py funnel's colab()
  exec, never a bare CLI invocation. The payload's
  selection is the launch stamp's own reap selection
  (launch.REAP_SELECT_SOURCE, the shipped form the unit
  tests exec): a process is the run's when its working
  directory or one of its open files sits under one of the
  run's own directories — the Step 5 upload dir
  (runs/<run_id>/) or the run's out dir — and nothing else
  is ever signalled. TERM, the actuator's grace, KILL the
  survivors, verify by re-selection; the verdict rides
  back as the shared REAPJ line (venue_actuate's parser).
- Hold on a fresh heartbeat: a run whose record declares
  a heartbeat (the manifest's declaration, stamped on the
  record at launch) is checked before any signal — the
  driver stats the file in the run's own directories, and
  a heartbeat inside its freshness window holds the reap:
  the payload is alive by its own proof, the pass stamps
  the record's heartbeat_at / last_evidence_at from the
  reading, and nothing settles.
- Hold on a fresh declared output: the same pre-kill
  stat covers the run's declared outputs (the manifest's
  outputs, stamped on the record at launch beside the
  heartbeat). A payload can produce output for long
  stretches while burning no CPU and advancing no
  evidence clock the venue reads — the harvest form, a
  progress file flushed per unit of work — so the
  evidence-clock verdict cannot see its production. A
  declared output inside the same freshness window holds
  the reap on the same terms: the pass stamps the
  record's output_at / output_file / last_evidence_at
  from the reading, and nothing settles.
- Instance-lost settle: a run whose record names a
  birth instance (launch_session, stamped at every
  launch) other than the session this pass acts on is
  never reaped here. Every renewal swaps the lease onto
  a fresh instance and stops the old one, so that run's
  tree died with its birth instance and nothing on this
  instance is its to kill; a reader read that verifies
  no job pids stand for it settles it failed as
  instance-lost — never wedged, which would blame the
  payload for its host's death.
- Settle: from the reader's state (reader.write_reader /
  read_reader), through records.mark_terminal — never the
  local finalize, whose truth is a container exit file
  this venue does not have. A verified-gone tree with the
  payload's own exit stamp standing settles by that stamp;
  a verified-gone tree with no stamp settles failed at the
  reap exit code (143); a reader that answers nothing, or
  still names job pids, settles nothing — a reap that
  cannot be verified on this venue is a hold, exactly as
  on the local leg.

The pass is seam-driven so the suite drives it over fakes:
every venue touch (the exec, the reader read, the record
writes) arrives through the seams dict, bound to the real
machinery by default.
"""

import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .foundation import REPO, colab, epoch, now
from .records import TERMINAL_STATES, load_run_record, mark_terminal, save_record
from .venue_actuate import (
    REAP_EXIT_CODE,
    TERM_GRACE_S,
    load_state,
    parse_reap_output,
    reap_decisions,
    timeout_killed_fields,
)

# The state file's freshness licence for acting at all —
# the local entry's bound (bin/venue-state-actuate's
# ACTUATE_FRESH_S): two sampler cycles plus slack, minutes
# never hours. A Colab state file is written by the reap
# pass on its own cadence; a dark surface reaps nothing.
STATE_FRESH_S = 600

# One reap exec's bounds: the kernel-side exec timeout the
# reader path uses (120 s — the payload's TERM grace is
# ~8 s with a KILL and three table reads behind it), and
# the subprocess bound around it, the poll path's default.
REAP_KERNEL_TIMEOUT_S = 120
REAP_EXEC_TIMEOUT_S = 300

# A declared heartbeat's default freshness window when the
# manifest names no window of its own: the classifier's
# grace (venue_classify.GRACE_S) — a payload proving life
# at least once per grace period is never the frozen tree
# the wedged verdict describes.
HEARTBEAT_DEFAULT_MAX_AGE_S = 600

# The reader read that settles a reap: the poll path's
# default subprocess bound.
READ_TIMEOUT_S = 300


def colab_state_sessions(var_dir, local_ids) -> list[str]:
    """The Colab sessions with a state file in var_dir:
    every venue-state-<name>.json stem that is neither a
    configured local target nor the fleet aggregate
    ("colab" — its jobs are the per-session jobs counted
    twice, so the aggregate never decides)."""
    var_dir = Path(var_dir)
    sessions = []
    for path in sorted(var_dir.glob("venue-state-*.json")):
        name = path.name[len("venue-state-") : -len(".json")]
        if name and name != "colab" and name not in local_ids:
            sessions.append(name)
    return sessions


# --- the in-session reap payload ---

_DRIVER = """
import json, os, signal, time

RUN_ID = __RUN_ID__
REMOTE_OUT = __REMOTE_OUT__
TERM_GRACE_S = __TERM_GRACE_S__
HEARTBEAT_NAME = __HEARTBEAT_NAME__
HEARTBEAT_MAX_AGE_S = __HEARTBEAT_MAX_AGE_S__
OUTPUT_NAMES = __OUTPUT_NAMES__
OUTPUT_MAX_AGE_S = __OUTPUT_MAX_AGE_S__


def _table():
    procs = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        cwd = None
        fds = None
        pgid = None
        try:
            cwd = os.readlink("/proc/%d/cwd" % pid)
        except OSError:
            pass
        try:
            fds = []
            for fd in os.listdir("/proc/%d/fd" % pid):
                try:
                    fds.append(os.readlink("/proc/%d/fd/%s" % (pid, fd)))
                except OSError:
                    pass
        except OSError:
            pass
        try:
            pgid = os.getpgid(pid)
        except OSError:
            pass
        procs.append({"pid": pid, "cwd": cwd, "fds": fds, "pgid": pgid})
    return procs


def _select():
    scope = [os.path.abspath(os.path.join("runs", RUN_ID))]
    if REMOTE_OUT:
        scope.append(os.path.abspath(REMOTE_OUT))
    reaped, _left = _reap_select(_table(), scope, os.getpid(), None)
    return reaped


def _heartbeat_mtime():
    # The freshest mtime of the run's declared heartbeat
    # across its own directories, or None when the job
    # declares none or no heartbeat stands. The payload
    # rewrites the file on its own cadence through
    # stretches where it produces no output and burns no
    # CPU, so its freshness — read here, in-session, at
    # the moment of the kill — is the life evidence the
    # venue-side evidence clock cannot see.
    if not HEARTBEAT_NAME:
        return None
    scope = [os.path.abspath(os.path.join("runs", RUN_ID))]
    if REMOTE_OUT:
        scope.append(os.path.abspath(REMOTE_OUT))
    freshest = None
    for d in scope:
        try:
            m = os.path.getmtime(os.path.join(d, HEARTBEAT_NAME))
        except OSError:
            continue
        if freshest is None or m > freshest:
            freshest = m
    return freshest


def _outputs_freshest():
    # The freshest mtime among the run's declared outputs
    # across its own directories, and the name that
    # carried it — or (None, None) when the job declares
    # no outputs or none stands. A payload can produce
    # output for long stretches while burning no CPU and
    # advancing no evidence clock the venue reads (the
    # harvest form: a progress file flushed per unit of
    # work, inside stretches the sampler reads as frozen
    # evidence), so a declared output's freshness — read
    # here, in-session, at the moment of the kill — is
    # production evidence of exactly the standing the
    # heartbeat's is.
    if not OUTPUT_NAMES:
        return None, None
    scope = [os.path.abspath(os.path.join("runs", RUN_ID))]
    if REMOTE_OUT:
        scope.append(os.path.abspath(REMOTE_OUT))
    freshest = None
    freshest_name = None
    for name in OUTPUT_NAMES:
        for d in scope:
            try:
                m = os.path.getmtime(os.path.join(d, name))
            except OSError:
                continue
            if freshest is None or m > freshest:
                freshest, freshest_name = m, name
    return freshest, freshest_name


def main():
    matched = _select()
    hb = _heartbeat_mtime()
    if hb is not None and time.time() - hb <= HEARTBEAT_MAX_AGE_S:
        print("REAPJ " + json.dumps({
            "run_id": RUN_ID,
            "matched": matched,
            "killed": [],
            "survivors": matched,
            "verified_gone": False,
            "exit_code": None,
            "held_heartbeat": True,
            "heartbeat_mtime": hb,
        }))
        return
    out_mtime, out_name = _outputs_freshest()
    if out_mtime is not None and time.time() - out_mtime <= OUTPUT_MAX_AGE_S:
        # The payload proved production in-session at the
        # moment of the kill: a declared output stands
        # fresh inside the window the frozen-evidence
        # verdict judges over. Signal nothing; the
        # verdict names the hold and the reading, and the
        # entry stamps the record's evidence clocks from
        # it.
        print("REAPJ " + json.dumps({
            "run_id": RUN_ID,
            "matched": matched,
            "killed": [],
            "survivors": matched,
            "verified_gone": False,
            "exit_code": None,
            "held_output": True,
            "output_mtime": out_mtime,
            "output_name": out_name,
        }))
        return
    for pid in matched:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + TERM_GRACE_S
    survivors = _select()
    while survivors and time.time() < deadline:
        time.sleep(0.5)
        survivors = _select()
    killed = []
    for pid in survivors:
        try:
            os.kill(pid, signal.SIGKILL)
            killed.append(pid)
        except OSError:
            pass
    if killed:
        time.sleep(1)
    final = _select()
    print("REAPJ " + json.dumps({
        "run_id": RUN_ID,
        "matched": matched,
        "killed": killed,
        "survivors": final,
        "verified_gone": not final,
        "exit_code": None,
    }))


main()
"""


def build_reap_source(
    run_id: str, remote_out, *, heartbeat=None, heartbeat_max_age_s=None, outputs=None
) -> str:
    """The in-session reap payload's source: the launch
    stamp's selection (launch.REAP_SELECT_SOURCE, verbatim
    — the tested selection is the shipped one) plus the
    actuator driver: scope the run's own directories, TERM
    the selection, wait the grace, KILL the survivors,
    verify by re-selection, and print the REAPJ verdict.
    The run id and out dir are embedded as literals (the
    reader payload's form); both are dispatcher-minted
    names, never free text. The run's heartbeat declaration
    rides the same way (a dispatcher-stamped basename and
    its freshness window — the classifier's grace when the
    manifest declares no window of its own): the driver
    stats the heartbeat before it signals anything, and a
    fresh one holds the reap. The run's declared outputs
    ride the same way again (the record's stamped names,
    the same window): the driver stats them beside the
    heartbeat, and a fresh one holds the reap on the same
    terms — production the evidence clock cannot see."""
    from .launch import REAP_SELECT_SOURCE

    window = heartbeat_max_age_s if heartbeat_max_age_s else HEARTBEAT_DEFAULT_MAX_AGE_S
    driver = (
        _DRIVER.replace("__RUN_ID__", json.dumps(str(run_id)))
        .replace("__REMOTE_OUT__", json.dumps(str(remote_out or "")))
        .replace("__TERM_GRACE_S__", str(TERM_GRACE_S))
        .replace("__HEARTBEAT_NAME__", json.dumps(str(heartbeat or "")))
        .replace("__HEARTBEAT_MAX_AGE_S__", str(int(window)))
        .replace("__OUTPUT_NAMES__", json.dumps([str(name) for name in (outputs or [])]))
        .replace("__OUTPUT_MAX_AGE_S__", str(int(window)))
    )
    return REAP_SELECT_SOURCE + driver


def write_reap_payload(
    run_id: str, remote_out, *, heartbeat=None, heartbeat_max_age_s=None, outputs=None
) -> Path:
    """The per-run reap payload file, beside the reader
    payloads in var/ (the reader path's form)."""
    payload = REPO / "var" / f"reap-{run_id}.py"
    payload.parent.mkdir(parents=True, exist_ok=True)
    payload.write_text(
        build_reap_source(
            run_id,
            remote_out,
            heartbeat=heartbeat,
            heartbeat_max_age_s=heartbeat_max_age_s,
            outputs=outputs,
        )
    )
    return payload


def execute_reap(session, decision, rec, *, exec_fn=None):
    """Run one reap payload over the funnel's exec channel
    and return its parsed verdict, or None when the exec
    never produced one (transport down, timeout,
    unparseable output) — an unread reap is a hold, never
    a settle."""
    payload = write_reap_payload(
        decision["run_id"],
        rec.get("remote_out"),
        heartbeat=rec.get("heartbeat"),
        heartbeat_max_age_s=rec.get("heartbeat_max_age_s"),
        outputs=rec.get("outputs"),
    )
    run = exec_fn or colab
    try:
        chk = run(
            "exec",
            "-s",
            session,
            "--timeout",
            str(REAP_KERNEL_TIMEOUT_S),
            "-f",
            str(payload),
            timeout=REAP_EXEC_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_reap_output(chk.stdout)


def read_run_state(session, rec, *, read_fn=None):
    """One reader read of the run's session-side state (the
    settle leg's evidence), or None when the read produced
    no evidence."""
    if read_fn is not None:
        return read_fn(session, rec)
    from .reader import read_reader, write_reader

    reader = write_reader(rec["run_id"], rec.get("remote_out") or "", [])
    state, _err = read_reader(session, reader, READ_TIMEOUT_S)
    return state


def settle_fields(reader_state, decision, *, session, at, rec=None):
    """What a post-reap reader state licenses, as a
    (state, mark_terminal fields) pair, or None when it
    licenses nothing: an unread reader, or one still
    naming job pids (the tree is not verified gone on the
    venue's own evidence). A standing exit stamp is the
    payload's own finish racing the reap — it settles by
    the stamp; no stamp over a verified-gone tree settles
    failed at the reap exit code. The decision's evidence
    rides in the `reaped` block, the owning lane's
    notification on the record face (the local leg's
    form).

    A TIMEOUT decision with no standing stamp carries
    the reaper's own verdict (venue_actuate's
    timeout_killed_fields): TIMEOUT_KILLED, with the
    run's last progress counter attached from its record
    — a verdictless timeout is a runner defect, so the
    reaper issues the verdict itself."""
    if reader_state is None:
        return None
    if reader_state.get("job_pids"):
        return None
    stamp = reader_state.get("exit_stamp")
    if stamp is None and decision["reason"] == "timeout":
        fields = timeout_killed_fields(decision, rec or {}, at=at)
        fields["error"] = (
            f"venue-state actuator reap (timeout): the run's tree on "
            f"{session} was killed venue-side past its timeout and verified "
            f"gone, with no exit stamp standing — the reaper's verdict is "
            f"TIMEOUT_KILLED — relaunch with --resume {decision['run_id']} to retry"
        )
        return "failed", fields
    exit_code = stamp if stamp is not None else REAP_EXIT_CODE
    fields = {
        "exit_code": exit_code,
        "reaped": {
            "reason": decision["reason"],
            "at": at,
            "exit_code": exit_code,
            **decision["evidence"],
        },
    }
    if stamp is not None:
        return ("complete" if stamp == 0 else "failed"), fields
    fields["error"] = (
        f"venue-state actuator reap ({decision['reason']}): the run's tree on "
        f"{session} was killed venue-side and verified gone, with no exit "
        f"stamp standing — relaunch with --resume {decision['run_id']} to retry"
    )
    return "failed", fields


def instance_lost_fields(decision, *, session, birth_session, at):
    """What an instance-lost settle stamps, as
    mark_terminal fields: failed at the reap exit code,
    with a `reaped` block whose reason is the instance
    change — the birth instance and the instance the
    lease now stands on as the evidence, never a wedged
    verdict or the CPU samples of a tree this instance
    never hosted. The error names the change and the
    resume retry, in the settle legs' form."""
    return {
        "exit_code": REAP_EXIT_CODE,
        "reaped": {
            "reason": "instance-lost",
            "at": at,
            "exit_code": REAP_EXIT_CODE,
            "birth_session": birth_session,
            "session": session,
            "age_s": decision["evidence"].get("age_s"),
            "timeout_s": decision["evidence"].get("timeout_s"),
        },
        "error": (
            f"venue-state actuator reap (instance-lost): the run's birth instance "
            f"{birth_session} is gone — the lease now stands on {session} and the "
            f"run's tree died with its instance — relaunch with --resume "
            f"{decision['run_id']} to retry"
        ),
    }


def pass_session(session, var_dir, *, now_epoch=None, seams=None) -> dict:
    """Act on one Colab session's state file. Returns the
    pass's report line, in the local pass's shape plus the
    venue key. Raises on this tool's own defects (the
    entry's per-target guard names them)."""
    seams = seams or {}
    _load_state = seams.get("load_state", load_state)
    _load_record = seams.get("load_record", load_run_record)
    _execute = seams.get("execute_reap", execute_reap)
    _read = seams.get("read_state", read_run_state)
    _mark = seams.get("mark_terminal", mark_terminal)
    _save = seams.get("save_record", save_record)
    _now = seams.get("now", now)
    if now_epoch is None:
        now_epoch = time.time()
    state = _load_state(var_dir, session)
    if state is None:
        return {"target": session, "venue": "colab", "action": "no-state"}
    sampled = epoch(state.get("sampled_at"))
    if sampled is None or now_epoch - sampled > STATE_FRESH_S:
        return {"target": session, "venue": "colab", "action": "stale-state"}
    records_by_run_id = {}
    for job in state.get("jobs", []):
        run_id = job.get("run_id")
        if run_id is not None:
            records_by_run_id[run_id] = _load_record(run_id) or {}
    # The corroboration faces: one fresh reader read per
    # wedged candidate, taken before the decisions — the
    # decision seam's requirement, supplied from this
    # venue's own evidence. A run born on another instance
    # is skipped (the instance-lost leg reads for itself),
    # and a suspended run's read is a read only: the seam
    # still names it reap-suspended, and nothing executes.
    corroboration = {}
    ungated = set()
    for job in state.get("jobs", []):
        if job.get("verdict") != "wedged" or not job.get("tree_alive"):
            continue
        run_id = job.get("run_id")
        if run_id is None:
            continue
        rec = records_by_run_id.get(run_id) or {}
        if rec.get("state") in TERMINAL_STATES:
            continue
        birth_session = rec.get("launch_session") or rec.get("session")
        if birth_session and birth_session != session:
            # Exempt from the corroboration gate: the
            # instance-lost leg below settles this run on
            # its own reader read, so the decision must
            # reach it instead of the uncorroborated list.
            ungated.add(run_id)
            continue
        reader_state = _read(session, rec)
        if reader_state is None:
            continue
        if reader_state.get("job_pids"):
            corroboration[run_id] = {"root_pid_alive": True, "run_dir_present": True}
        else:
            corroboration[run_id] = {"root_pid_alive": False, "run_dir_present": False}
    decisions, suspended, uncorroborated = reap_decisions(
        state,
        records_by_run_id,
        now_epoch=now_epoch,
        pidless=True,
        corroboration=corroboration,
        ungated=ungated,
    )
    results = []
    for entry in suspended:
        results.append(
            {
                "run_id": entry["run_id"],
                "action": "reap-suspended",
                "caller": entry["caller"],
                "reason": entry["reason"],
            }
        )
    for entry in uncorroborated:
        results.append(
            {
                "run_id": entry["run_id"],
                "action": "reap-uncorroborated",
                "caller": entry["caller"],
                "reason": entry["reason"],
                "face": entry["face"],
            }
        )
    for decision in decisions:
        run_id = decision["run_id"]
        rec = records_by_run_id.get(run_id) or {}
        if rec.get("state") in TERMINAL_STATES:
            results.append(
                {"run_id": run_id, "action": "already-terminal", "reason": decision["reason"]}
            )
            continue
        birth_session = rec.get("launch_session") or rec.get("session")
        if birth_session and birth_session != session:
            # The run's current incarnation launched on an
            # instance this lease no longer stands on:
            # every renewal swaps onto a fresh instance and
            # stops the old one, so its tree died with its
            # birth instance. No reap payload runs — nothing
            # on this instance is this run's to kill. A
            # reader read verifies the close (no job pids
            # stand for the run here); unverifiable is a
            # hold, as everywhere in this pass.
            reader_state = _read(session, rec)
            if reader_state is None or reader_state.get("job_pids"):
                results.append(
                    {
                        "run_id": run_id,
                        "action": "reap-held",
                        "reason": "instance-lost",
                        "survivors": (reader_state or {}).get("job_pids") or [],
                    }
                )
                continue
            fields = instance_lost_fields(
                decision, session=session, birth_session=birth_session, at=_now()
            )
            _mark(rec, "failed", **fields)
            results.append(
                {
                    "run_id": run_id,
                    "action": "reaped",
                    "reason": "instance-lost",
                    "exit_code": fields["exit_code"],
                }
            )
            continue
        parsed = _execute(session, decision, rec)
        if parsed and parsed.get("held_heartbeat"):
            # The payload proved life in-session at the
            # moment of the kill: its heartbeat stood fresh
            # inside its window. Nothing settles; the proof
            # stamps the record's evidence clocks, so the
            # next samples read the run advancing and the
            # frozen-evidence verdict clears on its own.
            mtime = parsed.get("heartbeat_mtime")
            if mtime is not None:
                rec["heartbeat_at"] = datetime.fromtimestamp(
                    float(mtime), tz=timezone.utc
                ).isoformat()
            rec["last_evidence_at"] = _now()
            _save(rec)
            results.append(
                {
                    "run_id": run_id,
                    "action": "reap-held-heartbeat",
                    "reason": decision["reason"],
                    "heartbeat_mtime": mtime,
                }
            )
            continue
        if parsed and parsed.get("held_output"):
            # The payload proved production in-session at
            # the moment of the kill: a declared output
            # stood fresh inside its window while the
            # run's evidence clock read frozen. Nothing
            # settles; the proof stamps the record's
            # evidence clock and the output reading itself
            # (output_at / output_file), so the next
            # samples read the run advancing and the
            # frozen-evidence verdict clears on its own.
            mtime = parsed.get("output_mtime")
            if mtime is not None:
                rec["output_at"] = datetime.fromtimestamp(
                    float(mtime), tz=timezone.utc
                ).isoformat()
            if parsed.get("output_name") is not None:
                rec["output_file"] = parsed["output_name"]
            rec["last_evidence_at"] = _now()
            _save(rec)
            results.append(
                {
                    "run_id": run_id,
                    "action": "reap-held-output",
                    "reason": decision["reason"],
                    "output_mtime": mtime,
                    "output_name": parsed.get("output_name"),
                }
            )
            continue
        if not parsed or not parsed.get("verified_gone") or parsed.get("survivors"):
            results.append(
                {
                    "run_id": run_id,
                    "action": "reap-held",
                    "reason": decision["reason"],
                    "survivors": (parsed or {}).get("survivors") or [],
                }
            )
            continue
        reader_state = _read(session, rec)
        settled = settle_fields(reader_state, decision, session=session, at=_now(), rec=rec)
        if settled is None:
            results.append(
                {
                    "run_id": run_id,
                    "action": "reap-held",
                    "reason": decision["reason"],
                    "survivors": (reader_state or {}).get("job_pids") or [],
                }
            )
            continue
        state_name, fields = settled
        _mark(rec, state_name, **fields)
        results.append(
            {
                "run_id": run_id,
                "action": "reaped",
                "reason": decision["reason"],
                "exit_code": fields["exit_code"],
            }
        )
    return {"target": session, "venue": "colab", "state": state.get("state"), "reaps": results}

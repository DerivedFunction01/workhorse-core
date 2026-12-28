"""The local entry's attach path: the container-state
readers a --poll/--wait serves from, the record resolution
an attach target names, and the attach route itself.

bin/venue-run loads this leaf by path (its _load_runner_leaf
form) and binds the seams at call time from its own module
globals — the repo root, the venue module, the runner's
record machinery, the entry's fail verb — so the leaf
carries no import of the entry, and a test's monkeypatch
of an entry global is the binding the leaf calls. The
bodies are the entry's own, moved along this seam:
dispatch stays in the entry; everything that only reads a
run's state and serves an attach verdict lives here.
"""

import json
import time
from pathlib import Path

# Control-read warmup discipline (the read-side sibling of
# the launch discipline): a --poll fires right after
# ensure_transport, whose success is the transport's port
# answering — not SSH carrying over the tunnel, which can
# lag the port by longer than one read (the launch steps'
# recorded warmup). A single read in that window comes back
# "unknown" and the call would serve venue_unreachable over
# a healthy venue — the specimen was a hand-diagnosed
# kex-reset window during the strip staging, read as a
# venue failure. The poll therefore retries an "unknown"
# reading inside the call, on a bounded backoff; a resolved
# reading (exit / running / absent) is served at once and
# never re-read, and an "unknown" that survives every
# attempt is served as before — a lost read is still never
# a verdict.
READ_BACKOFF_S = (5, 15)
POLL_S = 5

# The one --wait default bound, both venue kinds: an
# attach with no --max waits at most this long (capped by
# the record's own timeout_s when it carries one, in
# wait_loop). The Colab router's --wait default is this
# same number (sync/runner/main.py).
WAIT_DEFAULT_MAX_S = 3600


def wait_loop(run_id: str, bound_s, seams: dict, cycle, bound_out, poll_s: int = POLL_S) -> int:
    """The one --wait loop: the record-watch definition both
    venue kinds share. Reload the record, run the caller's
    settlement cycle, repeat until the cycle settles the run
    or the bound expires. The bound is bound_s (the caller's
    --max, or WAIT_DEFAULT_MAX_S), capped by the record's
    own timeout_s when it carries one.

    cycle(rec, seams) returns (exit_code, out_dict, indent)
    when the run has settled — the loop prints the face and
    returns the code — or None to keep watching. At the
    bound, bound_out(rec) -> (out_dict, indent) is printed
    and the loop returns 3 (still running). A record that
    vanishes mid-wait fails through the seams' fail verb.

    What differs per venue is only the cycle: the local
    cycle drives the confirmed container poll (the local
    adapter's declared confirmation discipline — two
    agreeing reads before an exit is believed), and the
    Colab cycle is a pure record watch, zero channel use,
    whose settlement the unified sweep and the standing
    collector guarantee. The loop, the bound, and the exit
    codes are one."""
    rec = seams["load_run_record"](run_id)
    if rec is None:
        return seams["fail"](f"no run record for {run_id}")
    bound = WAIT_DEFAULT_MAX_S if bound_s is None else bound_s
    if rec.get("timeout_s"):
        bound = min(bound, int(rec["timeout_s"]))
    deadline = time.monotonic() + bound
    while True:
        settled = cycle(rec, seams)
        if settled is not None:
            rc, out, indent = settled
            print(json.dumps(out, indent=indent))
            return rc
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            out, indent = bound_out(rec)
            print(json.dumps(out, indent=indent))
            return 3
        time.sleep(min(poll_s, remaining))
        rec = seams["load_run_record"](run_id)
        if rec is None:
            return seams["fail"](f"run record for {run_id} vanished mid-wait")


def read_state(rec: dict, target: dict, seams: dict) -> dict:
    """The poll's container reading, through the warmup
    retry: the first non-"unknown" reading, or the last
    "unknown" when every attempt reads lost."""
    venue = seams["venue"]
    reading = venue.read_run_state(seams["repo"], rec, target=target)
    for backoff in READ_BACKOFF_S:
        if reading["reading"] != "unknown":
            break
        time.sleep(backoff)
        reading = venue.read_run_state(seams["repo"], rec, target=target)
    return reading


def confirmed_exit(rec: dict, target: dict, reading: dict, seams: dict) -> dict | None:
    """The confirmation read behind every terminal verdict
    this path serves: an "exit" reading is believed only
    when a second, independent read of the run's own exit
    file agrees on the code. A single anomalous read —
    whatever its source — cannot carry a verdict alone;
    a contested read is served as no verdict (the poll
    reports running, the reader pass leaves the face), and
    the next poll cycle reads the file again. Returns the
    reading when confirmed, else None."""
    confirm = seams["venue"].read_run_state(seams["repo"], rec, target=target)
    if confirm.get("reading") == "exit" and confirm.get("exit_code") == reading["exit_code"]:
        return reading
    return None


def poll(rec: dict, target: dict, seams: dict) -> dict:
    """One poll of the run's container state, through the
    lease core's tri-state reader (local_venue.read_run_state):
    a confirmed exit file finalizes the record through the
    runner's shared local finalize — terminal state from
    the code, completion time from the exit file's own
    mtime; no exit file yet is "running"; an unreadable
    container is "running" with the unreachable flag — a
    lost read is never a verdict, and neither is a single
    unconfirmed one."""
    reading = read_state(rec, target, seams)
    if reading["reading"] == "exit":
        if confirmed_exit(rec, target, reading, seams) is None:
            return {"state": "running", "exit_unconfirmed": True}
        state = seams["finalize_local_record"](rec, reading)
        return {"state": state, "exit_code": reading["exit_code"]}
    if reading["reading"] == "dead":
        # The container stands with its root process
        # gone and no exit file: the run cannot
        # progress. Served as a named non-verdict
        # (this poll's flag form) — the settlement
        # sweep owns the terminal write, on its own
        # confirming read.
        return {"state": "running", "venue_dead": True}
    # The checkpoint leg (venue-parity census 3.6): a
    # still-running run whose job declares a checkpoint
    # cadence takes its interim output pull on this poll,
    # through the entry's seam — an undeclared job's poll
    # is untouched, and a pull failure never bends the
    # verdict this poll serves.
    checkpoint = seams.get("checkpoint_pull")
    if checkpoint is not None:
        try:
            checkpoint(rec, target, seams)
        except Exception:  # noqa: BLE001 — a pull never breaks a poll
            pass
    if reading["reading"] == "unknown":
        return {"state": "running", "venue_unreachable": True}
    # A positive running read is evidence, and the record
    # must carry it: the Colab poll stamps last_evidence_at
    # on every successful read (verbs.poll_run), and until
    # this leg did the same a local run's evidence face
    # advanced only when some other leg happened to stamp
    # it — live runs read evidence-frozen at birth while
    # their venue trees advanced (the record-evidence lag,
    # classes 8b/5). The read is the evidence: its source
    # time is the read's own time. A dead reading stamps
    # nothing — the settlement sweep owns that face, and
    # advancing evidence over a dead tree would mask the
    # staleness the write-off pricing reads.
    stamp = seams.get("stamp_evidence")
    save = seams.get("save_record")
    if stamp is not None and save is not None:
        stamp(rec, "local-poll", source_at=seams["now"]())
        save(rec)
    return {"state": "running"}


def rederive(rec: dict, target: dict, seams: dict) -> dict | None:
    """The reader pass over a terminal record face: the
    container's exit file outranks the record, so a face it
    contradicts — an orphan flip over a finished run (the
    decxc shape: face "orphaned", run dir holding exit 0),
    a launch-time failure the detached run outlived — is
    re-derived from the container through the shared
    finalize. A face the exit file confirms, and any
    non-exit reading, stands as written. Returns the
    derived outcome, or None when the face stands."""
    reading = seams["venue"].read_run_state(seams["repo"], rec, target=target)
    if reading["reading"] != "exit":
        return None
    if confirmed_exit(rec, target, reading, seams) is None:
        return None
    code = reading["exit_code"]
    state = "complete" if code == 0 else "failed"
    if rec.get("state") == state and rec.get("exit_code") == code:
        return None
    seams["finalize_local_record"](rec, reading)
    return {"state": state, "exit_code": code, "rederived": True}


def wait(rec: dict, target: dict, max_s: int, timeout_s: int, seams: dict) -> int:
    """The local --wait: the shared wait_loop whose cycle is
    the confirmed container poll — the settlement leg the
    local adapter's confirmation discipline declares (an
    exit is believed only on a second agreeing read, inside
    poll). The bound is min(max_s, timeout_s), the form
    this path has always used; wait_loop's own timeout_s
    cap reads the same record value."""

    def cycle(current: dict, seams: dict):
        out = poll(current, target, seams)
        if out["state"] != "running":
            return (0 if out["state"] == "complete" else 1), {"run_id": current["run_id"], **out}, 2
        return None

    def bound_out(current: dict):
        return {"run_id": current["run_id"], "state": "running", "note": "wait bound reached; the run continues detached"}, 2

    return wait_loop(rec["run_id"], min(max_s, timeout_s), seams, cycle, bound_out)


_ADAPTER = None


def _adapter():
    """The local adapter (the sibling local_adapter.py),
    loaded by path and cached: target resolution's one home
    is its resolve_target, reached lazily so this leaf's
    load never carries the adapter's."""
    global _ADAPTER
    if _ADAPTER is None:
        import importlib.util

        path = Path(__file__).with_name("local_adapter.py")
        spec = importlib.util.spec_from_file_location("venue_local_adapter", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _ADAPTER = module
    return _ADAPTER


def record_target(rec: dict, seams: dict) -> dict | None:
    """The SSH target a run record belongs to. The rule's
    one home is the local adapter's resolve_target; this
    binding passes the seams' venue module through, so the
    entry's bound (or a test's faked) local_venue is the
    module the adapter's chain reads through."""
    return _adapter().resolve_target(seams["repo"], rec, venue=seams["venue"])


def _claimant_pid(rec: dict):
    pid = rec.get("daemon_child_pid")
    if pid is None:
        pid = rec.get("birth_pid")
    return pid


def _pid_alive(pid) -> bool:
    import os

    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def claim_face(rec: dict) -> dict:
    """The attach face of a pre-composition record: a
    claim stands (a daemonize parent's pre-claim, or an
    adopted claim whose birth composition has not landed
    its target yet) and nothing venue-side exists — no
    container, no tree, nothing a target resolution could
    name. The face is the record's own evidence: the
    claim's state and birth form, its claimant pid and
    that pid's liveness, and the two deadlines the claim
    stands under (its claim deadline and its launch-
    confirmation deadline)."""
    pid = _claimant_pid(rec)
    return {
        "state": rec.get("state"),
        "phase": "pre-composition",
        "birth_form": rec.get("birth_form"),
        "claimant_pid": pid,
        "claimant_alive": _pid_alive(pid),
        "claim_deadline": rec.get("claim_deadline"),
        "advance_deadline": rec.get("advance_deadline"),
    }


def pre_composition(rec: dict, target) -> bool:
    """A record is pre-composition when no target
    resolves for it and it stands in a pre-launch state:
    the claim is the whole run, and the attach verbs
    answer from the record (claim_face) instead of
    refusing for want of a venue."""
    return target is None and rec.get("state") in ("claiming", "starting")


def newest_record_for_job(job_name: str, seams: dict) -> dict | None:
    """The newest local run record for a job name — the
    attach target when a --poll/--wait names the job rather
    than a run id. Run ids are <job>-<UTC timestamp>, so
    the job's records are the <job>-*.json files; the
    newest is the greatest started_at among them. Under
    the database backend the seams carry job_records (the
    wrapper's for-job query, newest first): its first
    local record for the job is that same newest."""
    job_records = seams.get("job_records")
    if job_records is not None:
        for rec in job_records(job_name):
            if rec is not None and rec.get("job") == job_name \
                    and rec.get("venue") == "local":
                return rec
        return None
    best = None
    try:
        files = sorted(seams["runs"].glob(f"{job_name}-*.json"))
    except OSError:
        return None
    for f in files:
        rec = seams["load_run_record"](f.stem)
        if rec is None or rec.get("job") != job_name or rec.get("venue") != "local":
            continue
        if best is None or str(rec.get("started_at") or "") >= str(best.get("started_at") or ""):
            best = rec
    return best



def _stamp_parent_consumption(rec: dict, derived: dict, seams: dict, state: str, delivery: str) -> None:
    """The consumption stamp for a shard parent whose
    verdict an attach reading delivers: a parent has no
    session and no outputs of its own, so its verdict
    exists only as the derivation the attach poll/wait
    returns to its caller — the parent record is the
    delivery, and the stamp names the set's derived
    counts as shard_set_state serves them. The stamp
    rides the seams' stamp_consumption when the binding
    carries one (the runner package's and the local
    entry's bindings do; a binding without it settles
    exactly as before). First stamp wins, so a settle
    followed by later attach reads never rewrites it."""
    stamp = seams.get("stamp_consumption")
    if stamp is None:
        return
    caller = seams.get("caller") or rec.get("caller")
    stamp(
        rec,
        f"closed by venue-runner: shard-set {state} verdict delivered to the "
        f"attach caller ({caller or 'unnamed'}) — {derived['complete']} of "
        f"{derived['count']} shards complete, {derived['settled']} settled, "
        f"failed shard indices {derived['failed_indices']}; {delivery}",
        collector=caller)


def settle_parent(rec: dict, derived: dict, seams: dict) -> dict:
    """Settle a shard-set parent from its derivation, the
    first time the set settles: the parent is marked
    terminal with the derivation — a failed set's error
    names its first failed shard ("shard k of M failed")
    and the full failed set rides the record as
    failed_shards. Returns the derivation. THE one settle
    implementation: this leaf's parent reading and the
    Colab verbs' parent legs (verbs._settle_parent) both
    bind it, each through its own seams."""
    if derived["state"] != "running" and rec.get("state") not in seams["terminal_states"]:
        fields = {"finished_at": seams["now"]()}
        if derived["state"] == "failed":
            first = derived["failed_indices"][0]
            fields["error"] = (
                f"shard {first} of {derived['count']} failed")
            fields["failed_shards"] = derived["failed_indices"]
        seams["mark_terminal"](rec, derived["state"], **fields)
        # The settle is the delivery: settle_parent is
        # only ever called from an attach poll/wait
        # reading, whose return carries this verdict to
        # its caller — so the consumption stamp lands
        # here, on the record mark_terminal just made
        # genuinely terminal, never on a running set.
        _stamp_parent_consumption(
            rec, derived, seams, derived["state"],
            "the parent record is the delivery (this settle is the attach poll/wait's return)")
    return derived


def _parent_reading(rec: dict, seams: dict) -> dict:
    """One reading of a shard set: every non-terminal shard
    is polled through its venue kind's single-run poll,
    then the set's state is derived from the shard records
    alone (records.shard_set_state) and settled through
    settle_parent. The shard poll is the seams' poll_shard
    when the caller provides one (the runner package's
    binding routes each shard to its own kind's poll);
    without it, the local form composes it from the
    record's target and this leaf's poll, as the local
    entry's seams always have."""
    shard_records = []
    for run_id in rec.get("shard_run_ids") or []:
        shard = seams["load_run_record"](run_id) if run_id else None
        if shard is not None and shard.get("state") not in seams["terminal_states"]:
            poll_shard = seams.get("poll_shard")
            if poll_shard is not None:
                poll_shard(shard)
                shard = seams["load_run_record"](run_id) or shard
            elif shard.get("venue") == "local":
                target = seams["record_target"](shard)
                if target is not None:
                    seams["venue"].ensure_transport(target)
                    seams["poll"](shard, target)
                    shard = seams["load_run_record"](run_id) or shard
        shard_records.append(shard)
    derived = seams["shard_set_state"](shard_records)
    return settle_parent(rec, derived, seams)


def attach_parent(rec: dict, flags: dict, seams: dict) -> int:
    """The --poll/--wait route for a shard-set parent: the
    parent has no container of its own — its verdict is
    the derivation over its shards. A parent already
    terminal serves its face with the current derivation
    as its summary; a live parent is read (and settled,
    when its shards have settled) by _parent_reading.
    Exit codes mirror the single-run attach: poll returns
    3 while the set runs and 0 once settled; wait returns
    0 on complete, 1 on a settled failure, 3 at its bound."""
    fail = seams["fail"]
    mode = "--wait" if flags["wait"] else "--poll"
    if rec.get("state") in seams["terminal_states"]:
        shard_records = [
            seams["load_run_record"](run_id) if run_id else None
            for run_id in rec.get("shard_run_ids") or []
        ]
        derived = seams["shard_set_state"](shard_records)
        # A parent terminalized elsewhere (a dispatch-time
        # launch failure, a pre-cure settle) is consumed
        # here instead: this attach read returns its
        # settled verdict to its caller, the same delivery
        # the single-run poll's terminal early return
        # stamps. First stamp wins — a parent the settle
        # already stamped keeps its note.
        _stamp_parent_consumption(
            rec, derived, seams, rec["state"],
            "the attach read the settled parent and returned its state")
        print(json.dumps(
            {"run_id": rec["run_id"], "state": rec["state"],
             "shards": derived}, indent=2))
        return 0 if rec["state"] == "complete" else 1
    if mode == "--poll":
        derived = _parent_reading(rec, seams)
        print(json.dumps(
            {"run_id": rec["run_id"], "state": derived["state"],
             "shards": derived}, indent=2))
        return 3 if derived["state"] == "running" else 0
    max_s = WAIT_DEFAULT_MAX_S
    if flags.get("max") is not None:
        try:
            max_s = int(flags["max"])
        except ValueError:
            return fail("--max must be an integer number of seconds")

    def cycle(current: dict, seams: dict):
        derived = _parent_reading(current, seams)
        if derived["state"] != "running":
            return (0 if derived["state"] == "complete" else 1), {
                "run_id": current["run_id"], "state": derived["state"],
                "shards": derived}, 2
        return None

    def bound_out(current: dict):
        shard_records = [
            seams["load_run_record"](run_id) if run_id else None
            for run_id in current.get("shard_run_ids") or []
        ]
        derived = seams["shard_set_state"](shard_records)
        return {
            "run_id": current["run_id"], "state": "running",
            "shards": derived,
            "note": "wait bound reached; the set continues detached"}, 2

    return wait_loop(rec["run_id"], max_s, seams, cycle, bound_out)


def settle_stopped(rec: dict, form: str, reason, seams: dict, provenance=None) -> dict:
    """The operator stop's settle, for a run whose
    venue-side execution the stop act has confirmed ended
    and whose own faces did not settle it: the record
    carries the stop's provenance (operator_stop — the
    caller, the reason, the time, the stop form) and
    settles failed with exit 143, the SIGTERM exit the
    run died by, through the one terminal write. The
    declared-output pull rides the settle when the
    caller's seams carry it (best-effort, the finalize
    form: a pull failure never breaks the settle), the
    consumption stamp names the stop as the delivery, and
    the lease close-out runs when the seams carry it.
    THE one stop settle: the local entry's stop route and
    the runner verbs' stop legs both bind it, each through
    its own seams.

    provenance, when the caller passes one, is a
    (key, stamp) pair naming the act that ended the run
    in place of the operator default — the timeout
    reaper settles through this same home under its own
    key ("timeout_reap") and stamp, so a machine act
    never carries an operator's name; the consumption
    note follows the act named by the reason either
    way. The default is the operator_stop construction,
    unchanged."""
    caller = seams.get("caller") or rec.get("caller")
    if provenance is None:
        key = "operator_stop"
        stamp = {
            "by": caller,
            "reason": reason or "operator stop",
            "at": seams["now"](),
            "form": form,
        }
        note = (
            f"closed by venue-runner: run ended by operator stop ({reason or 'operator stop'}) "
            f"and settled failed/143 — the stop verdict was delivered to the stop "
            f"caller ({caller or 'unnamed'})")
    else:
        key, stamp = provenance
        note = (
            f"closed by venue-runner: run ended by {reason} "
            f"and settled failed/143 — the verdict stands on the record "
            f"for the run's caller ({caller or 'unnamed'})")
    rec[key] = stamp
    seams["mark_terminal"](rec, "failed", exit_code=143, finished_at=seams["now"]())
    finalize_pull = seams.get("finalize_pull")
    if finalize_pull is not None:
        try:
            finalize_pull(rec)
        except Exception:  # noqa: BLE001 — a pull never breaks the settle it rides
            pass
    stamp_consumption = seams.get("stamp_consumption")
    if stamp_consumption is not None:
        stamp_consumption(rec, note, collector=caller)
    close_out = seams.get("close_out")
    if close_out is not None:
        close_out(rec)
    return {"state": "failed", "exit_code": 143, "stopped": True}


def stop_run_single(rec: dict, reason, seams: dict, provenance=None) -> tuple:
    """One local run's stop: resolve its target, bring the
    transport up, run the venue's tree stop (the seams'
    stop_run_tree binding of local_venue.stop_run_tree),
    then give the run's own faces one chance — one
    confirmed poll, under which the launch wrapper may
    have written its exit file as the tree died, and the
    shared finalize settles and pulls from it. Still
    non-terminal after the poll: settle_stopped. Returns
    (exit_code, out): 0 when the poll settled the run
    complete, 1 on a failed settle (the stop's own or the
    exit file's), 3 when the stop is unconfirmed — the
    record then stands exactly as it stood, still
    running. A target that does not resolve fails through
    the seams' fail verb (out None).

    provenance, when the caller names one (the timeout
    reaper's (key, stamp) pair), is stamped on the record
    the moment the stop confirms — before the poll — so
    the act's stamp stands whichever face settles the
    run, its own exit file or the settle below, which
    stamps the same pair again on its own write. The
    operator path names none and stamps nothing here."""
    target = seams["record_target"](rec)
    if target is None:
        if pre_composition(rec, None):
            # A pre-composition claim has nothing venue-
            # side to stop: the claimant process IS the
            # run. Terminate it if it lives, then the one
            # stop settle closes the record — the firing
            # seat's early exit from a claim it no longer
            # wants, instead of a hand kill of the child.
            import os
            import signal

            pid = _claimant_pid(rec)
            if _pid_alive(pid):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
            out = settle_stopped(rec, "claim-term", reason, seams, provenance=provenance)
            return (0 if out.get("state") == "complete" else 1), {"run_id": rec["run_id"], **out}
        return seams["fail"]("no local venue target resolves for this run (config/lease.json venue_targets.local)"), None
    seams["venue"].ensure_transport(target)
    stopper = seams.get("stop_run_tree")
    if stopper is not None:
        verdict = stopper(rec, target)
    else:
        verdict = seams["venue"].stop_run_tree(seams["repo"], rec, target=target)
    if not verdict.get("stopped"):
        return 3, {"run_id": rec["run_id"], "state": rec.get("state"), "stopped": False,
                   "form": "tree-term", "detail": verdict.get("detail", "")}
    if provenance is not None:
        key, stamp = provenance
        rec[key] = stamp
        save = seams.get("save_record")
        if save is not None:
            save(rec)
    seams["poll"](rec, target)
    rec = seams["load_run_record"](rec["run_id"]) or rec
    if rec.get("state") in seams["terminal_states"]:
        return (0 if rec["state"] == "complete" else 1), {
            "run_id": rec["run_id"], "state": rec["state"], "stopped": True,
            "form": "tree-term", "pids": verdict.get("pids", [])}
    settled = settle_stopped(rec, "tree-term", reason, seams, provenance=provenance)
    return 1, {"run_id": rec["run_id"], **settled,
               "form": "tree-term", "pids": verdict.get("pids", [])}


def _stop_parent_reading(rec: dict, reason, seams: dict) -> dict:
    """The stop reading of a shard set: every non-terminal
    shard is stopped through its own kind's stop — the
    seams' stop_shard when the caller provides one (the
    runner package's binding routes each shard to its own
    kind's stop verb); without it, a local shard composes
    from this leaf's single-run stop, as the local entry's
    seams always have — then the set derives from the
    shard records alone and settles through settle_parent,
    the derivation the attach poll serves."""
    shard_records = []
    for run_id in rec.get("shard_run_ids") or []:
        shard = seams["load_run_record"](run_id) if run_id else None
        if shard is not None and shard.get("state") not in seams["terminal_states"]:
            stop_shard = seams.get("stop_shard")
            if stop_shard is not None:
                stop_shard(shard, reason)
                shard = seams["load_run_record"](run_id) or shard
            elif shard.get("venue") == "local":
                stop_run_single(shard, reason, seams)
                shard = seams["load_run_record"](run_id) or shard
        shard_records.append(shard)
    derived = seams["shard_set_state"](shard_records)
    return settle_parent(rec, derived, seams)


def stop(flags: dict, target_token, seams: dict) -> int:
    """The --stop route: end the named run's venue-side
    execution and settle its record. Resolution mirrors
    attach (a run id, or a job name's newest run). A
    terminal record serves its face — 0 complete, 1
    otherwise. A held record refuses through the fail
    verb (exit 2): it was never launched, there is nothing
    to stop. A shard parent stops each shard through its
    own kind and settles by the derivation. A stop the
    venue does not confirm returns 3 with the record
    standing exactly as it stood."""
    fail = seams["fail"]
    rec = seams["load_run_record"](target_token) if target_token else None
    if rec is None and target_token:
        rec = seams["newest_record_for_job"](target_token)
    if rec is None:
        return fail("--stop attaches to an existing run: name a run id, or a job name that has at least one run")
    if rec.get("venue") != "local":
        return fail(f"run {rec['run_id']} is not a local-venue run")
    if rec.get("state") == "held":
        return fail(f"run {rec['run_id']} is held — it was never launched; nothing to stop")
    if seams["is_shard_parent"](rec):
        if rec.get("state") in seams["terminal_states"]:
            print(json.dumps({"run_id": rec["run_id"], "state": rec["state"]}, indent=2))
            return 0 if rec["state"] == "complete" else 1
        derived = _stop_parent_reading(rec, flags.get("reason"), seams)
        print(json.dumps(
            {"run_id": rec["run_id"], "state": derived["state"],
             "shards": derived}, indent=2))
        if derived["state"] == "running":
            return 3
        return 0 if derived["state"] == "complete" else 1
    if rec.get("state") in seams["terminal_states"]:
        print(json.dumps({"run_id": rec["run_id"], "state": rec["state"]}, indent=2))
        return 0 if rec["state"] == "complete" else 1
    rc, out = stop_run_single(rec, flags.get("reason"), seams)
    if out is not None:
        print(json.dumps(out, indent=2))
    return rc


def attach(flags: dict, target_token, seams: dict) -> int:
    """The --poll/--wait route: resolve the attach target's
    record and serve its verdict. Attach, never dispatch:
    an invocation carrying an attach flag resolves to an
    existing run record or fails here — it can never fall
    through to the entry's job path, whose bare job name is
    the only dispatch spelling. (The defect this closes:
    `venue-run <job> --wait` read as a dispatch and re-fired
    the job — a second execution of work believed to be a
    poll.)"""
    fail = seams["fail"]
    venue = seams["venue"]
    if flags.get("stop"):
        return stop(flags, target_token, seams)
    mode = "--wait" if flags["wait"] else "--poll"
    rec = seams["load_run_record"](target_token) if target_token else None
    if rec is None and target_token:
        rec = seams["newest_record_for_job"](target_token)
    if rec is None:
        return fail("--poll/--wait attach to an existing run: name a run id, or a job name that has at least one run")
    if rec.get("venue") != "local":
        return fail(f"run {rec['run_id']} is not a local-venue run")
    if seams["is_shard_parent"](rec):
        # A shard-set parent has no container: its attach
        # is the derivation over its shards, never the
        # single-run container path below. (A local parent
        # exists when a set was admitted on a fragile
        # failure history against this persistent venue.)
        return attach_parent(rec, flags, seams)
    if rec.get("state") in seams["terminal_states"]:
        # A terminal face is accepted only after the
        # reader pass: the container's exit file outranks
        # the record (Step 2's poll half), so a face it
        # contradicts is re-derived before it is served.
        target = seams["record_target"](rec)
        if target is not None:
            venue.ensure_transport(target)
            derived = seams["rederive"](rec, target)
            if derived is not None:
                print(json.dumps({"run_id": rec["run_id"], **derived}, indent=2))
                return 0 if derived["state"] == "complete" else 1
        print(json.dumps({"run_id": rec["run_id"], "state": rec["state"]}, indent=2))
        return 0 if rec["state"] == "complete" else 1
    target = seams["record_target"](rec)
    if pre_composition(rec, target):
        # The claim is the whole run so far: serve its
        # face from the record. A wait rides the claim —
        # reloading the record on the poll cycle until the
        # birth composes (the target resolves and the
        # ordinary path below takes over), the record
        # terminalizes, or the wait's bound expires.
        if mode == "--poll":
            print(json.dumps({"run_id": rec["run_id"], **claim_face(rec)}, indent=2))
            return 3
        max_s = WAIT_DEFAULT_MAX_S
        if flags.get("max") is not None:
            try:
                max_s = int(flags["max"])
            except ValueError:
                return fail("--max must be an integer number of seconds")
        waited = 0
        while waited < max_s:
            time.sleep(POLL_S)
            waited += POLL_S
            fresh = seams["load_run_record"](rec["run_id"])
            if fresh is None:
                return fail(f"run {rec['run_id']} vanished from the record store during the wait")
            rec = fresh
            if rec.get("state") in seams["terminal_states"]:
                print(json.dumps({"run_id": rec["run_id"], "state": rec["state"]}, indent=2))
                return 0 if rec["state"] == "complete" else 1
            target = seams["record_target"](rec)
            if not pre_composition(rec, target):
                break
        else:
            print(json.dumps({"run_id": rec["run_id"], **claim_face(rec)}, indent=2))
            return 3
    if target is None:
        return fail("no local venue target resolves for this run (config/lease.json venue_targets.local)")
    venue.ensure_transport(target)
    if mode == "--poll":
        out = seams["poll"](rec, target)
        print(json.dumps({"run_id": rec["run_id"], **out}, indent=2))
        # The twins' shared still-running verdict (BT5):
        # 3 while the run is still running, as venue-run's
        # poll has always read; a poll that settles the run
        # keeps this tool's standing 0.
        return 3 if out["state"] == "running" else 0
    max_s = WAIT_DEFAULT_MAX_S
    if flags.get("max") is not None:
        try:
            max_s = int(flags["max"])
        except ValueError:
            return fail("--max must be an integer number of seconds")
    return seams["wait"](rec, target, max_s, int(rec.get("timeout_s") or 18000))

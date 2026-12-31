#!/usr/bin/env python3
"""Run records: persistence, terminal states, the outbox event.

A run's record is the runner's state of record, held in
the runs database (results/runs.db) behind the store
wrapper (records_store), the only door.
"""

import sys
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .foundation import REPO, RUNS, now
from . import records_store
from .records_store import TerminalWriteRefused
from .records_face import (
    WRITE_OFF_CLOCK_S,
    _prepare,
    checkpoint_terminal_face,
    evidence_face,
    merge_standing_evidence,
    stamp_evidence,
    venue_write_off_s,
)
from .records_shards import (
    SHARD_ENV_KEYS,
    TERMINAL_STATES,
    is_shard,
    is_shard_parent,
    shard_set_state,
    shard_stamp_from_env,
    stamp_parent,
)
from .records_share import live_share_census, live_share_workers
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)


def is_terminal_face(rec: dict) -> bool:
    """A record's terminal face: its state is terminal,
    or it carries finished_at. A disposition can stamp
    the terminal facts (finished_at, error, a verdict)
    without moving the state; readers take the face,
    not the state field alone."""
    return rec.get("state") in TERMINAL_STATES or bool(
        rec.get("finished_at"))


# The terminal pair: the fields a terminal transition
# stamps and no later write rewinds — state, its error
# and exit code, the finish stamp, the terminal-event
# stamps, and the derived outcome class.
TERMINAL_PAIR = ("state", "error", "exit_code", "finished_at", "terminal_event_state", "terminal_event_at", "outcome_class")


def write_record(rec: dict, runs_dir) -> None:
    """Write one record into the record store: the
    wrapper's save (runs_dir is the retired file store's
    address, kept in the signature; the database is the
    store whatever it names)."""
    records_store.save_record(rec)


def save_record(rec: dict) -> None:
    # Through the unified writer (S5, plan §4.15): the plain
    # in-place write this was is exactly the truncate-then-
    # denied class the writer's protocol makes impossible —
    # a denied save now leaves the standing record intact.
    write_record(rec, RUNS)


# A fresh launch's id is minted from a second-resolution
# timestamp, so two launches of the same job inside one
# second mint the same id — and with unconditional saves,
# the second run silently absorbed the first's record and
# results dir (specimen: parallel shards of one job
# launched in the same second; one record survived, the
# other shard's outputs were lost, no error at either
# launch). The first save therefore CLAIMS the id: the
# store inserts only under a free id, suffixing -2, -3, …
# until one answers. The claim is the first save — no
# placeholder window — and the common case keeps the
# unsuffixed id byte-identical.
CLAIM_ATTEMPTS = 100


def claim_first_save(rec: dict) -> str:
    """Write a fresh run's record for the first time, claiming
    its run_id atomically; returns the claimed id (rec updated
    to match). Raises RuntimeError when no suffix within
    CLAIM_ATTEMPTS is free — loud, never an overwrite."""
    # The birth face (birth.py): the claim stamps the
    # claiming process's pid and the form the record was
    # claimed under — the claim site's own declaration
    # (claims.pre_claim's daemonize, local_birth's local,
    # colab_envelope's envelope), defaulting to the
    # foreground dispatch's — so a launcher that dies
    # after the claim, before any launch stamp lands, is
    # decidable from the record alone. Stamped here and
    # nowhere else: save_record never rewrites the birth
    # stamps, so an adopted or resumed record keeps the
    # birth it was claimed with.
    rec["birth_pid"] = os.getpid()
    rec.setdefault("birth_form", "foreground")
    # Claim-to-advance binding (consolidation C2): the
    # claim carries its launch-confirmation deadline,
    # priced from the venue type's write-off clock
    # (venue_write_off_s) off the record's birth. A
    # claimant silent past it is decidable as dead by
    # claims.settle_expired_claim; a confirmed launch
    # inside it clears the deadline's work.
    born_epoch = datetime.fromisoformat(
        str(rec.get("started_at") or now())).timestamp()
    rec["advance_deadline_s"] = venue_write_off_s(rec.get("venue"))
    rec["advance_deadline"] = datetime.fromtimestamp(
        born_epoch + rec["advance_deadline_s"], tz=timezone.utc).isoformat()
    _prepare(rec)
    return records_store.claim_first_save(rec)


def settle_from_terminal_face(rec: dict, face: "dict | None") -> bool:
    """Settle a record from a venue-side terminal face
    (checkpoint_terminal_face): the face's state and
    exit code land through mark_terminal, with the
    face stamped on the record as its evidence. False
    when no face stands — the caller's own settle then
    governs. The one terminal-face settle: a run that
    completed venue-side never settles as a launch
    death because its record face froze."""
    if not face:
        return False
    stamp_evidence(rec, face.get("leg") or "checkpoint",
                   at=face.get("sampled_at"))
    rec["venue_terminal_face"] = face
    mark_terminal(rec, face["state"], exit_code=face["exit_code"],
                  finished_at=face.get("sampled_at"))
    return True


# The collector-evidence family stands in
# records_collector (its seam); records re-exports its
# names and injects the layer's verbs it calls back.
from .records_collector import (
    COLLECTOR_STALE_S,
    collector_stale,
    progress_units,
    save_collector_evidence,
    stamp_collector,
    stamp_consumption,
    stamp_progress,
)


def load_run_record(run_id: str) -> dict | None:
    return records_store.load_run_record(run_id)


from . import records_collector as _records_collector

_records_collector.save_record = save_record
_records_collector.load_run_record = load_run_record
_records_collector.TERMINAL_PAIR = TERMINAL_PAIR


def newest_record_for_job(job_name: str) -> dict | None:
    """The newest run record a job name resolves to, across
    every venue kind in the core store: greatest started_at
    wins, run id breaks a tie. The attach verb's target
    resolution lives here — an attach addressed by job name
    names the job's latest run wherever it ran; the
    venue-specific leaves keep their own scoped forms for
    their own guards. None when the job has no record."""
    return records_store.newest_record_for_job(job_name)


# Shard composition: a long job's work splits into a SET of
# solo runs under one parent record, so the set fails — and
# re-fires — at shard granularity. The stamps are the
# composition's whole contract, defined here so every
# reader (the set's submission leaf, the parent reading in
# the attach path, and the callers building against the
# set) reads one shape:
#
# - a SHARD record carries shard_parent (the parent's run
#   id), shard_index (0-based within the set), and
#   shard_count (the set's size);
# - the PARENT record carries shard_run_ids (the shard run
#   ids in index order) and shard_count;
# - a plain run carries neither.
#
# The env stamp reader, the shard predicates, and the
# set's derived state live in records_shards.py and are
# re-exported above; a shard's own script reads the
# indices back as SHARD_PARENT / SHARD_INDEX /
# SHARD_COUNT in its launch environment (the launch
# wrapper stamps them from the record).


# Venue fragility and failure-history pricing live in
# records_history.py (leafed along the history seam, the
# records_shards.py precedent) and are re-exported here,
# so existing importers of records.<name> are unchanged.
# The store read is this module's one wrapper over the
# store's database.
from .records_history import (  # noqa: E402
    HISTORY_FRAGILE_MIN_EVENTS,
    HISTORY_FRAGILE_MIN_RATE,
    HISTORY_STEADY_MIN_RUNS,
    HISTORY_WINDOW_DAYS,
    VENUE_FRAGILITY,
    failure_history,
    job_family,
    venue_fragility,
)
def store_failure_history(**scope) -> dict:
    """failure_history over the run-record store itself
    (the records_history leaf's read, over the store's
    database)."""
    return records_store.store_failure_history(**scope)



def _pass_records():
    """Yield every record a store-wide pass reads: the
    database's assembled records."""
    yield from records_store.iter_records()


def stamp_terminal_consumption_evidence(collector: str, deadline: "float | None" = None) -> list:
    """The collector's consumption backstop, over the
    record store (the store_failure_history precedent: a
    store-wide pass homed here): a terminal record that
    never took a consumption stamp at a delivery point,
    but whose collection stands on the record itself — a
    non-empty pulled accounting, or pulled outputs
    standing in results/<run_id>/ — is stamped from that
    on-record evidence, naming it, under the standing
    collector's name. This is the backstop for the
    completes whose finalize pulled their outputs before
    the delivery-point stamps existed. A terminal record
    with no on-record evidence (a failed diag with
    pulled=False and no results dir) stays unstamped for
    its owning lane: the backstop never blanket-stamps.
    Per-record non-raising, like every pass the reap
    cycle hosts (the sweep's collector pass calls it).

    A deadline (time.monotonic form) bounds the scan:
    at the deadline the pass stops and returns what it
    stamped, and the unstamped remainder is a later
    pass's work. The bound is the pass's honesty about
    its backlog: these records are already terminal, so
    a deferred stamp costs nothing, while an unbounded
    scan at the head of the collector pass starved the
    evidence loop behind it for over an hour on the
    landing night (a ~5,900-record pre-cure backlog,
    nine consecutive collector passes killed at the
    reap's command budget before their candidate loop
    ran — the rd3 / beacon7b evidence freeze)."""
    stamped = []
    for rec in _pass_records():
        if deadline is not None and time.monotonic() >= deadline:
            break
        if rec.get("state") not in TERMINAL_STATES:
            continue
        if rec.get("collected_at"):
            continue
        names = []
        pulled = rec.get("pulled")
        if isinstance(pulled, list):
            names = [str(e["path"]) for e in pulled if isinstance(e, dict) and e.get("path")]
        if not names:
            results_dir = REPO / "results" / str(rec.get("run_id"))
            try:
                if results_dir.is_dir():
                    names = [p.name for p in sorted(results_dir.iterdir()) if p.is_file()]
            except OSError:
                names = []
        if not names:
            continue
        try:
            note = (
                f"closed by venue-runner (collector backstop): terminal {rec.get('state')} "
                f"record carries pulled outputs on record ({', '.join(names)}) in "
                f"results/{rec.get('run_id')}/ — the collection stands on the record; "
                "no separate consumption account was recorded")
            if stamp_consumption(rec, note, collector=collector):
                stamped.append(str(rec.get("run_id")))
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
    return stamped


def outbox_path() -> Path:
    # The UI outbox lives in the runner var dir (the panel's own
    # var_dir() convention: $VENUE_RUNNER_VAR, else the repo's var).
    return records_store.outbox_path()


def emit_terminal_event(rec: dict) -> bool:
    """Append the run's one run-terminal event to the UI outbox.

    The lease core already appends its own kinds there (the
    lease-extended chain the adoption census reads is the
    precedent); a run's terminal transition is the runner's kind.
    Guarded on the record: terminal_event_state stamps the state
    the event announced, so a second terminal observation of the
    same run (a --poll after the foreground poller finished, a
    sweep after a finalize) never double-announces — while a
    resumed run, whose resume clears the stamp, announces its new
    terminal state afresh. Best-effort: a failed append stamps
    nothing, so a later transition may retry it. Returns True
    when it appended."""
    if rec.get("terminal_event_state") == rec.get("state"):
        return False
    return records_store.emit_terminal_event(rec)


# Post-terminal hooks: work a terminal transition itself
# triggers, registered by the module that owns the work
# (pull registers the collection contention re-offer). A
# hook runs after the transition's saves, on the terminal
# record; a hook that raises never breaks the transition
# it rides — the terminal write already landed.
_TERMINAL_HOOKS: list = []


def register_terminal_hook(hook) -> None:
    """Register a callable(rec) run on every terminal
    transition mark_terminal performs."""
    _TERMINAL_HOOKS.append(hook)


def mark_terminal(rec: dict, state: str, **fields) -> None:
    """Move a launched run to a terminal state: record update,
    save, and its exactly-one run-terminal outbox event. The
    transition stamps finished_at itself when neither the
    call nor the record carries one — a terminal record
    without a finish stamp reads as never terminated to
    outcome-column consumers, and the orphan-class callers
    (the sweep's orphan write, the daemon-orphan settle,
    the dead-letter settle) carried none. A supplied face
    or reading value always wins, as does a finish the
    record already carries (the correction form's kept
    stamp)."""
    if not fields.get("finished_at") and not rec.get("finished_at"):
        fields["finished_at"] = now()
    rec.update(state=state, **fields)
    save_record(rec)
    if emit_terminal_event(rec):
        save_record(rec)
    for hook in list(_TERMINAL_HOOKS):
        try:
            hook(rec)
        except Exception:  # noqa: BLE001 — a hook never breaks the terminal write it rides
            pass


def correct_terminal(rec: dict, state: str, *, evidence: str, exit_code=None) -> None:
    """Correct a terminal record's verdict on named
    evidence: the standing terminal state was the
    machinery's own error (a collector or harvest miss
    that terminalized as the payload's verdict — the
    T010000Z / T220126Z shape), and the evidence outside
    the record establishes the true one. The correction
    carries its provenance on the record's face
    (terminal_correction: the prior state and error, the
    evidence, the time), keeps the run's own finished_at
    — the payload's finish, not the correction's — and
    announces the corrected state afresh through the
    terminal event, on the resume form (the event stamps
    cleared first), so the outbox trail reads both
    verdicts in order. The write passes the terminal
    guard on the correction form only; a correction
    without evidence, onto a non-terminal record, or to
    the standing state itself is refused here, named."""
    standing = rec.get("state")
    if standing not in TERMINAL_STATES:
        raise ValueError(f"record {rec.get('run_id')}: correct_terminal on a non-terminal record (state {standing!r})")
    if state not in TERMINAL_STATES or state == standing:
        raise ValueError(f"record {rec.get('run_id')}: correction target {state!r} is not a different terminal state")
    if not evidence:
        raise ValueError(f"record {rec.get('run_id')}: a terminal correction carries its evidence")
    rec["terminal_correction"] = {
        "from_state": standing,
        "from_error": rec.get("error"),
        "evidence": evidence,
        "at": now(),
    }
    rec.pop("terminal_event_state", None)
    rec.pop("terminal_event_at", None)
    rec.pop("error", None)
    mark_terminal(rec, state, exit_code=exit_code)


def finalize_local_record(rec: dict, reading: dict) -> str:
    """Finalize one local-venue record from its container
    reading (an "exit" reading): the terminal state derives
    from the exit code, the completion time is the exit
    file's own mtime (the reading's finished_at), and the
    record lands through mark_terminal like every terminal
    transition. The one finalize path for local records —
    shared by the sweep's local branch and bin/venue-run's
    poll pass (launch-path plan, Step 2). Returns the
    derived state."""
    code = reading["exit_code"]
    state = "complete" if code == 0 else "failed"
    mark_terminal(rec, state, exit_code=code, output_tail=reading.get("output_tail", ""), finished_at=reading.get("finished_at") or now())
    # The declared-output pull (venue-parity census 3.5):
    # a settled local run's declared outputs land in
    # results/<run_id>/ through the pull leaf, with the
    # declared-vs-pulled accounting stamped on the record
    # — the Colab finalize's collection leg, on the local
    # finalize every local settle reaches. Best-effort by
    # design, like the bridge teardown below: a pull
    # failure never breaks the finalize it rides.
    try:
        from . import local_pull

        local_pull.finalize_pull(rec)
    except Exception:  # noqa: BLE001 — never break the hosting finalize
        pass
    # The consumption stamp (records.stamp_consumption):
    # this finalize is a local record's collection point —
    # the declared outputs it pulled into results/<run_id>/
    # are the delivery the owning caller collects. Stamp
    # when the pull landed at least one declared output, or
    # when the job declares no outputs at all (the finalize
    # itself is then the whole delivery). A pull that
    # landed nothing stamps nothing: the record stays
    # visibly unconsumed, the t19b shape (payload exited 0,
    # its declared tar never collected). An unreadable
    # manifest establishes neither leg, so it stamps
    # nothing either. Best-effort, like the pull above.
    try:
        from . import local_pull
        from .pull import declared_outputs

        _job = local_pull.local_job(rec.get("job"))
        if _job is not None:
            _declared = declared_outputs(_job)
            _pulled = rec.get("pulled") or []
            if not _declared:
                stamp_consumption(
                    rec,
                    f"closed by venue-runner: local finalize settled the run ({state}); "
                    "the job declares no outputs, so the finalize itself is the delivery "
                    "to the owning caller",
                    collector=rec.get("caller"))
            elif _pulled:
                stamp_consumption(
                    rec,
                    f"closed by venue-runner: local finalize pulled {len(_pulled)} declared "
                    f"output(s) into results/{rec['run_id']}/ — the collection the owning "
                    "caller polls",
                    collector=rec.get("caller"))
    except Exception:  # noqa: BLE001 — never break the hosting finalize
        pass
    if rec.get("surrogate"):
        # The surrogate bridge's lifetime is the run's: the
        # settle that finalizes the record stops it (the
        # self-expire bound is the backstop for a record no
        # settle ever reads). Best-effort by design — a
        # teardown failure never breaks the finalize. The
        # stop reports whether the bridge was still alive
        # when the settle reached it; that liveness is
        # stamped on the record, so a bridge that died
        # mid-run is a named fact (its stderr stands in
        # the record's bridge_log) rather than a caller's
        # unexplained stall.
        try:
            from . import surrogate_bridge

            alive = surrogate_bridge.stop_bridge(REPO, rec)
            if alive is not None:
                rec["surrogate"]["bridge_alive_at_settle"] = alive
                save_record(rec)
        except Exception:  # noqa: BLE001 — never break the hosting finalize
            pass
    return state

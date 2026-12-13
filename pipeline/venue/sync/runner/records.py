#!/usr/bin/env python3
"""Run records: persistence, terminal states, the outbox event.

A run's record (results/runs/<run_id>.json) is the runner's
state of record; this leaf owns writing it, reading it back,
and the exactly-one run-terminal event a terminal transition
appends to the UI outbox.
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .foundation import REPO, RUNS, VENUE, now, staged_write
from .outcome import classify_outcome
from .records_shards import (
    SHARD_ENV_KEYS,
    TERMINAL_STATES,
    is_shard,
    is_shard_parent,
    shard_set_state,
    shard_stamp_from_env,
    stamp_parent,
)


def _prepare(rec: dict) -> None:
    # Shape uniformity: last_evidence_at exists
    # on every record from its first save — initialized to
    # the record's birth, so a never-collected record's
    # evidence age reads as its whole life (the orphan
    # signal the restart-reconciliation sweep keys on)
    # instead of the field being absent and indistinguishable
    # from a reader's bug. Successful session reads are its
    # only later writers; a failed read never freshens it.
    if not rec.get("last_evidence_at") and rec.get("started_at"):
        rec["last_evidence_at"] = rec["started_at"]
    # Progress counter and freshness stamps (stall-cure
    # step 4): progress_units mirrors the checkpoint-units
    # stamp the poll legs already write
    # (last_checkpoint_units) as a monotonic counter — a
    # stale reader never rewinds it — and progress_at is
    # the evidence time that counter reading rests on.
    # observed_at is this write's own time; source_event_at
    # is the time of the evidence the write rests on (the
    # freshest evidence stamp the record carries, else its
    # birth), so a reader prices evidence age from the pair
    # (observed minus source) instead of guessing which of
    # the record's stamps is fresh. Legacy records gain
    # all three on their next save; nothing is backfilled.
    legacy_units = rec.get("last_checkpoint_units")
    if isinstance(legacy_units, int) and not isinstance(legacy_units, bool):
        standing = rec.get("progress_units")
        if not isinstance(standing, int) or isinstance(standing, bool):
            standing = None
        if standing is None or legacy_units > standing:
            rec["progress_units"] = legacy_units
            rec["progress_at"] = rec.get("last_evidence_at") or rec.get("started_at")
    rec["observed_at"] = now()
    rec["source_event_at"] = (
        rec.get("last_evidence_at") or rec.get("started_at") or rec["observed_at"]
    )
    # The evidence face (consolidation C1): every save
    # stamps WHEN this record's evidence was sampled and
    # WHICH leg sampled it, beside the source stamp the
    # evidence rests on — so a settle path prices a
    # reading's age from the face itself (evidence_face
    # below) instead of treating the record as current.
    # A writer that knows its leg stamps evidence_leg
    # before saving (stamp_evidence); an unstamped write
    # reads as the generic record-write leg.
    rec["evidence_sampled_at"] = rec["observed_at"]
    rec["evidence_source_at"] = rec["source_event_at"]
    if not rec.get("evidence_leg"):
        rec["evidence_leg"] = "record-write"
    # Venue key (S5, plan §7 V1): stamped at write time, like
    # the lease records'; no reader defaults it (§10.3).
    rec.setdefault("venue", VENUE)
    # Outcome class (wall-clock plan, step 2): derived on
    # every save from the record's own evidence through the
    # one classifier (outcome.classify_outcome), so a
    # terminal record from either venue's writer carries the
    # same separation of never-ran causes from ran verdicts.
    # A non-terminal record carries no class — a resumed run
    # sheds its prior attempt's class with its state.
    outcome = classify_outcome(rec)
    if outcome is not None:
        rec["outcome_class"] = outcome
    else:
        rec.pop("outcome_class", None)


class TerminalWriteRefused(Exception):
    """A write that would displace a standing terminal
    record's terminal pair is refused at the write layer."""


# The terminal pair: the fields a terminal transition
# stamps and no later write rewinds — state, its error
# and exit code, the finish stamp, the terminal-event
# stamps, and the derived outcome class.
TERMINAL_PAIR = ("state", "error", "exit_code", "finished_at", "terminal_event_state", "terminal_event_at", "outcome_class")


def _terminal_guard(rec: dict, target: Path) -> None:
    """Terminal monotonicity at the one write layer: a
    standing terminal record's terminal pair is never
    rewound by a later save. A same-state terminal write
    passes (the disposition and consumption stamp forms);
    a resume re-drive passes on its own form (resumed
    stamped, the terminal-event stamps cleared — every
    re-drive site stamps it); a terminal correction passes
    on its own form (the terminal_correction stamp
    carrying its evidence, the terminal-event stamps
    cleared — correct_terminal is its only writer);
    anything else that would
    carry a terminal record back to a non-terminal state,
    or to a different terminal state, is refused here,
    named. The specimen is the collector's stale whole-
    record save displacing a settle's terminal mark
    entire (the d3-remainder T141449Z specimen): the
    displaced record read polling again, and a later
    re-terminalization would have emitted a second
    terminal event."""
    try:
        standing = json.loads(target.read_text())
    except (OSError, ValueError):
        return
    if not isinstance(standing, dict) or standing.get("state") not in TERMINAL_STATES:
        return
    if rec.get("state") == standing.get("state"):
        return
    if rec.get("resumed") is True and "terminal_event_state" not in rec:
        return
    correction = rec.get("terminal_correction")
    if isinstance(correction, dict) and correction.get("evidence") and "terminal_event_state" not in rec:
        return
    raise TerminalWriteRefused(
        f"record {rec.get('run_id')}: standing record is terminal ({standing.get('state')}); "
        f"a write carrying state {rec.get('state')!r} would displace its terminal pair — "
        "post-terminal evidence lands through stamp_consumption / "
        "stamp_terminal_consumption_evidence, or the collector's save_collector_evidence; "
        "a verdict correction lands through correct_terminal"
    )


def write_record(rec: dict, runs_dir) -> None:
    """Write one record into a named record store: the
    _prepare stamps plus the unified writer, addressed
    by the caller. save_record is this write addressed
    at the runner's own store; a leaf that keeps its
    facts in the same store (repeatcheck's override
    grants) writes through here too, so every store
    fact rides the one write layer."""
    _prepare(rec)
    store = Path(runs_dir)
    store.mkdir(parents=True, exist_ok=True)
    target = store / f"{rec['run_id']}.json"
    _terminal_guard(rec, target)
    staged_write(target, json.dumps(rec, indent=2).encode())


def save_record(rec: dict) -> None:
    # Through the unified writer (S5, plan §4.15): the plain
    # in-place write this was is exactly the truncate-then-
    # denied class the writer's protocol makes impossible —
    # a denied save now leaves the standing record intact.
    write_record(rec, RUNS)


# A fresh launch's id is minted from a second-resolution
# timestamp, so two launches of the same job inside one second
# mint the same id — and with unconditional saves, the second
# run silently absorbed the first's record and results dir
# (specimen: parallel shards of one job launched in
# the same second; one record survived, the other shard's
# outputs were lost, no error at either launch). The first
# save therefore CLAIMS the id: an exclusive-create write that
# never overwrites an existing record file (live, terminal,
# or torn), suffixing -2, -3, … until a free id answers. The
# claim is the first save — no placeholder window — and the
# common case keeps the unsuffixed id byte-identical.
#
# The claim itself is atomic (Chair VIII
# commission): the original exclusive-create wrote the bytes
# directly into the claimed file, so a write denied mid-write
# by the host's flap — or a process killed mid-write — left
# a 0-byte or torn file AT the claimed name: the id stayed
# consumed, the record read as a phantom run, and a
# dispositioned record zeroed this way had to be
# reconstructed by hand (specimens: specimen-gate
# …T072747Z born 0-byte; this seat's clone-probe …T092512Z
# likewise). The claim now stages the complete bytes beside
# the target through the unified writer, then claims the
# name with os.link — a hard link is an exclusive create
# whose content is already complete: the name either appears
# with the full record or not at all. A rename would
# silently overwrite the very occupant the claim exists to
# refuse; a link refuses it (FileExistsError) exactly as
# O_EXCL did. A DENIED link creates nothing and consumes no
# id — the same candidate retries a few times against the
# wave's single-operation denials, then the launch fails
# loudly with the id still free for its retry.
CLAIM_ATTEMPTS = 100
CLAIM_LINK_RETRIES = 3
CLAIM_LINK_RETRY_S = 0.3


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
    RUNS.mkdir(parents=True, exist_ok=True)
    base = rec["run_id"]
    for n in range(1, CLAIM_ATTEMPTS + 1):
        candidate = base if n == 1 else f"{base}-{n}"
        rec["run_id"] = candidate
        payload = json.dumps(rec, indent=2).encode()
        stage = RUNS / f".{candidate}.json.claim-{os.getpid()}"
        target = RUNS / f"{candidate}.json"
        try:
            staged_write(stage, payload)
            for attempt in range(CLAIM_LINK_RETRIES + 1):
                try:
                    os.link(stage, target)
                    break
                except FileExistsError:
                    raise
                except PermissionError:
                    if attempt == CLAIM_LINK_RETRIES:
                        raise
                    time.sleep(CLAIM_LINK_RETRY_S)
        except FileExistsError:
            continue
        finally:
            stage.unlink(missing_ok=True)
        return candidate
    rec["run_id"] = base
    raise RuntimeError(f"no free run id for {base} in {CLAIM_ATTEMPTS} attempts")


# A non-terminal record whose collector has not touched it
# in this bound reads as unattended (collector_stale) —
# the display bound; the scheduler's restart sweep applies
# its own longer escalation bound to the same stamps.
COLLECTOR_STALE_S = 600

# The write-off clock by venue type (AGENTS.md): one
# cadence (15 min) on an ephemeral session venue, two
# cadences (30 min) on a persistent local machine. The
# one pricing the claim-to-advance deadline
# (claim_first_save) and the evidence face's freshness
# bound (evidence_face) both read.
WRITE_OFF_CLOCK_S = {"colab": 900, "local": 1800}


def venue_write_off_s(venue=None) -> int:
    """The write-off clock for a venue kind: ephemeral
    (Colab-class) 900 s, persistent (local) 1800 s; a
    kind outside the mapping prices as ephemeral — the
    shorter clock is the conservative read for a claim
    or a freshness bound."""
    return WRITE_OFF_CLOCK_S.get(venue or "", 900)


def _stamp_epoch(value) -> "float | None":
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def stamp_evidence(rec: dict, leg: str, *, at: "str | None" = None,
                   source_at: "str | None" = None) -> None:
    """Stamp the record's evidence face from a named leg:
    the leg that sampled the evidence, when it sampled
    it, and the evidence's own time when the leg knows
    it. The settle paths read the face through
    evidence_face; a writer names its leg here instead
    of leaving the generic record-write stamp."""
    rec["evidence_leg"] = leg
    rec["evidence_sampled_at"] = at or now()
    if source_at:
        rec["evidence_source_at"] = source_at
        rec["last_evidence_at"] = source_at


def evidence_face(rec: dict, *, at_epoch: "float | None" = None) -> dict:
    """The record's evidence face as the settle paths
    consume it (consolidation C1): the sample stamp, the
    sampling leg, the source stamp the evidence rests
    on, the evidence's age at at_epoch, and whether the
    face is fresh — age inside the venue type's
    write-off clock. A face with no parseable source
    stamp is never fresh: an unpriceable reading bars
    an irreversible settle priced on it. This is the
    ONE freshness read; the settle paths consume it,
    none carries a copy."""
    if at_epoch is None:
        at_epoch = time.time()
    source_at = rec.get("evidence_source_at") or rec.get("source_event_at") \
        or rec.get("last_evidence_at") or rec.get("started_at")
    source_epoch = _stamp_epoch(source_at)
    age = (at_epoch - source_epoch) if source_epoch is not None else None
    return {
        "sampled_at": rec.get("evidence_sampled_at") or rec.get("observed_at"),
        "source_at": source_at,
        "leg": rec.get("evidence_leg") or "record-write",
        "age_s": round(age, 1) if age is not None else None,
        "fresh": age is not None and age <= venue_write_off_s(rec.get("venue")),
    }


def checkpoint_terminal_face(state, *, leg: str = "checkpoint",
                             sampled_at: "str | None" = None) -> "dict | None":
    """The venue-side terminal face in one reader state,
    or None when the state carries no terminal reading:
    a checkpoint dict's exit_code (the checkpoint face —
    the probe read-scope rule: a run's verdict reads
    from its checkpoint, never a sibling wrapper), an
    exit reading's exit_code, or an exit stamp. The
    face names its state, exit code, sampling leg, and
    sample time; settle_from_terminal_face is its one
    consumer-side settle, shared by the settle paths."""
    if not isinstance(state, dict):
        return None
    code = None
    checkpoint = state.get("checkpoint")
    if isinstance(checkpoint, dict) and checkpoint.get("exit_code") is not None:
        code = checkpoint.get("exit_code")
    elif state.get("reading") == "exit" and state.get("exit_code") is not None:
        code = state.get("exit_code")
    elif state.get("exit_code") is not None and "checkpoint" not in state:
        code = state.get("exit_code")
    elif state.get("exit_stamp") is not None:
        code = state.get("exit_stamp")
    if code is None:
        return None
    try:
        code = int(code)
    except (TypeError, ValueError):
        return None
    return {
        "terminal": True,
        "state": "complete" if code == 0 else "failed",
        "exit_code": code,
        "leg": leg,
        "sampled_at": sampled_at or now(),
    }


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


def stamp_collector(rec: dict, caller: "str | None" = None) -> None:
    """One collector touch: the launching poll loop, a --poll
    reconcile, a finalize — every process that works the
    record toward its terminal state stamps when it touched
    the record and, when it knows its name, who it is. A
    record frozen after its collector's death (the VM
    restart class) is then self-describing: who was
    collecting, and when they stopped."""
    rec["collector_at"] = now()
    if caller:
        rec["collector"] = caller


def save_collector_evidence(rec: dict, caller: "str | None" = None) -> dict:
    """The collector's write, replacing the bare save at
    every collector/finalize write path: attendance is
    stamped (stamp_collector) and the write MERGES
    against the standing record instead of replacing it,
    so a collector carrying a stale in-memory dict —
    loaded before a settle landed, or before another
    writer's stamp — cannot displace what it never saw.
    Against a standing terminal record, the writer's
    evidence lands on the standing record with the
    terminal pair (TERMINAL_PAIR) held from the standing
    side — the post-terminal landing the write layer's
    guard names — and the merged record is what saves
    (a same-state terminal write, which the guard
    passes). Against a live record, fields the writer's
    dict lacks are preserved from the standing side.
    Returns the record as saved."""
    stamp_collector(rec, caller)
    standing = load_run_record(rec["run_id"])
    if standing is None:
        save_record(rec)
        return rec
    if standing.get("state") in TERMINAL_STATES:
        if rec.get("state") == standing.get("state"):
            save_record(rec)
            return rec
        merged = dict(standing)
        for key, value in rec.items():
            if key not in TERMINAL_PAIR:
                merged[key] = value
        stamp_collector(merged, caller)
        save_record(merged)
        return merged
    for key, value in standing.items():
        rec.setdefault(key, value)
    save_record(rec)
    return rec


def progress_units(rec: dict) -> "int | None":
    """The record's progress counter: progress_units when
    stamped, else the legacy checkpoint-units stamp the
    poll legs write (last_checkpoint_units), else None —
    a record that has never reported progress reads None,
    never 0, so "no progress signal" stays distinguishable
    from "progress at zero"."""
    for key in ("progress_units", "last_checkpoint_units"):
        value = rec.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def stamp_progress(rec: dict, units, *, at: "str | None" = None) -> bool:
    """Advance the record's progress counter to units,
    stamping progress_at with the evidence time. The
    counter is monotonic: a stamp at or below the standing
    counter (a stale reader reporting late) is a no-op
    returning False, as is a non-integer stamp."""
    try:
        units = int(units)
    except (TypeError, ValueError):
        return False
    standing = progress_units(rec)
    if standing is not None and units <= standing:
        return False
    rec["progress_units"] = units
    rec["progress_at"] = at or now()
    return True


def stamp_consumption(rec: dict, note: str, *, collector: "str | None" = None, save: bool = True) -> bool:
    """The consumption stamp pair: collected_at + closure_note.

    Distinct from stamp_collector (attendance): a terminal
    record is consumed when its verdict or outputs are
    delivered to / collected by the caller that owns it —
    a poll returning the verdict, a finalize returning its
    result, a dispatch handing its launch failure to the
    launching caller. Terminal is not consumed (the
    supervision measure's own rule: the collector's stamp
    is the recording, and recording is not consumption), so
    mark_terminal never calls this; the delivery points do.

    First stamp wins: a record already carrying collected_at
    is a no-op returning False, so every delivery point may
    call it without coordinating with the others. Stamps
    only a terminal record — a non-terminal record has no
    verdict to consume yet. The note names the consumption
    evidence (who consumed, what landed or was acted on)."""
    if rec.get("state") not in TERMINAL_STATES:
        return False
    if rec.get("collected_at"):
        return False
    rec["collected_at"] = now()
    rec["closure_note"] = note
    if collector:
        rec["collector"] = collector
    if save:
        save_record(rec)
    return True


def collector_stale(rec: dict, at: "float | None" = None) -> bool:
    """Derived, never stored: a non-terminal record is
    collector-stale when its freshest collector stamp
    (collector_at, falling back through last_evidence_at
    to started_at for pre-cure records) is older than
    COLLECTOR_STALE_S. Staleness names ATTENDANCE only —
    the job's truth stays session-side, resolved by a poll."""
    if rec.get("state") in TERMINAL_STATES:
        return False
    stamp = rec.get("collector_at") or rec.get("last_evidence_at") or rec.get("started_at")
    if not stamp:
        return False
    try:
        epoch = datetime.fromisoformat(str(stamp)).timestamp()
    except ValueError:
        return False
    return (time.time() if at is None else at) - epoch > COLLECTOR_STALE_S


def load_run_record(run_id: str) -> dict | None:
    try:
        rec = json.loads((RUNS / f"{run_id}.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return rec if isinstance(rec, dict) else None


def newest_record_for_job(job_name: str) -> dict | None:
    """The newest run record a job name resolves to, across
    every venue kind in the core store: greatest started_at
    wins, run id breaks a tie. The attach verb's target
    resolution lives here — an attach addressed by job name
    names the job's latest run wherever it ran; the
    venue-specific leaves keep their own scoped forms for
    their own guards. None when the job has no record."""
    if not RUNS.exists():
        return None
    best = None
    best_key = None
    for path in RUNS.glob("*.json"):
        rec = load_run_record(path.stem)
        if rec is None or rec.get("job") != job_name:
            continue
        key = (str(rec.get("started_at") or ""), str(rec.get("run_id") or ""))
        if best_key is None or key > best_key:
            best, best_key = rec, key
    return best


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
# The store read is this module's one wrapper: the leaf
# takes its directory, records passes its own RUNS.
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
from .records_history import store_failure_history as _store_failure_history


def store_failure_history(**scope) -> dict:
    """failure_history over the run-record store itself
    (the records_history leaf's read, over this module's
    RUNS)."""
    return _store_failure_history(RUNS, **scope)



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
    if not RUNS.exists():
        return stamped
    for path in sorted(RUNS.glob("*.json")):
        if deadline is not None and time.monotonic() >= deadline:
            break
        try:
            rec = json.loads(path.read_text())
        except (ValueError, OSError):
            continue
        if not isinstance(rec, dict):
            continue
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
    return Path(os.environ.get("VENUE_RUNNER_VAR", REPO / "var")) / "ui-outbox.jsonl"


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
    path = outbox_path()
    seq = 0
    try:
        lines = path.read_text().splitlines()
        for line in reversed(lines):
            if line.strip():
                try:
                    seq = int(json.loads(line).get("seq", 0))
                except (ValueError, json.JSONDecodeError):
                    seq = len(lines)
                break
    except OSError:
        seq = 0
    event = {
        "seq": seq + 1,
        "ts": now(),
        "kind": "run-terminal",
        "detail": {"run_id": rec["run_id"], "job": rec.get("job"), "caller": rec.get("caller"), "state": rec["state"], "session": rec.get("session"), "venue": rec.get("venue")},
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            fh.write(json.dumps(event) + "\n")
    except OSError:
        return False
    rec["terminal_event_state"] = rec["state"]
    rec["terminal_event_at"] = event["ts"]
    return True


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
    save, and its exactly-one run-terminal outbox event."""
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

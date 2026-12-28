#!/usr/bin/env python3
"""The evidence face (consolidation C1): when a record's
evidence was sampled, which leg sampled it, and the
shared reads every settle path prices on that face —
the freshness bound and the venue-side terminal face.

Leafed out of records.py along the records_history.py
seam; records re-exports every name here, so existing
importers of records.<name> are unchanged. The write
side of the face lives here too: _prepare, the stamps
every save lays, beside the merge and the named-leg
stamp (stamp_evidence) it pairs with on the read side.
"""

import time
from datetime import datetime

from .foundation import VENUE, epoch, now
from .outcome import TERMINAL_STATES, classify_outcome

# The write-off clock by venue type (AGENTS.md): one
# cadence (15 min) on an ephemeral session venue, two
# cadences (30 min) on a persistent local machine. The
# one pricing the claim-to-advance deadline
# (records.claim_first_save) and the evidence face's
# freshness bound both read.
WRITE_OFF_CLOCK_S = {"colab": 900, "local": 1800}


def venue_write_off_s(venue=None) -> int:
    """The write-off clock for a venue kind: ephemeral
    (Colab-class) 900 s, persistent (local) 1800 s; a
    kind outside the mapping prices as ephemeral — the
    shorter clock is the conservative read for a claim
    or a freshness bound."""
    return WRITE_OFF_CLOCK_S.get(venue or "", 900)


def _stamp_epoch(value) -> "float | None":
    return epoch(value)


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


def merge_standing_evidence(rec: dict, standing) -> None:
    """Evidence-face monotonicity at the write layer: a
    save whose copy carries an older evidence stamp than
    the standing record's, and no fresher sampling act
    of its own, never rewinds the face. The specimen is
    a run's long-lived monitor parent saving its stale
    in-memory copy on its own cadence: every venue-
    process stamp another leg laid was restored to the
    parent's loaded values within one save cycle, so
    live runs read frozen at birth and priced as
    write-off candidates on a face the machinery itself
    corrupted. The sampling-act guard is the line: a
    writer that sampled evidence for this write (a
    reconcile pass's deliberate stamp, priced from its
    own reading) carries a sampled-at at least as fresh
    as the standing record's and its stamp governs,
    however old its source; a cargo stamp — an old
    sampled-at under a newer standing face — is carried
    forward to the standing face instead. An
    unparseable stamp on either side bars the merge —
    an unpriceable reading never moves a face."""
    if not isinstance(standing, dict):
        return
    standing_epoch = _stamp_epoch(
        standing.get("last_evidence_at")
        or standing.get("evidence_source_at"))
    if standing_epoch is None:
        return
    rec_epoch = _stamp_epoch(
        rec.get("last_evidence_at")
        or rec.get("evidence_source_at")
        or rec.get("started_at"))
    if rec_epoch is not None and rec_epoch >= standing_epoch:
        return
    standing_sampled = _stamp_epoch(standing.get("evidence_sampled_at"))
    rec_sampled = _stamp_epoch(rec.get("evidence_sampled_at"))
    if standing_sampled is None:
        return
    if rec_sampled is not None and rec_sampled >= standing_sampled:
        return
    for key in ("last_evidence_at", "evidence_leg",
                "evidence_sampled_at", "evidence_source_at",
                "source_event_at"):
        if standing.get(key) is not None:
            rec[key] = standing[key]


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


def evidence_face(rec: dict, *, at_epoch: "float | None" = None) -> dict:
    """The record's evidence face as the settle paths
    consume it: the sample stamp, the sampling leg, the
    source stamp the evidence rests on, the evidence's
    age at at_epoch, and whether the face is fresh —
    age inside the venue type's write-off clock. A face
    with no parseable source stamp is never fresh: an
    unpriceable reading bars an irreversible settle
    priced on it. This is the ONE freshness read; the
    settle paths consume it, none carries a copy."""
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
    sample time; records.settle_from_terminal_face is
    its one consumer-side settle, shared by the settle
    paths."""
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


def binding_where(target=None, session=None,
                  exclude_run_id=None, qual=""):
    """(where, params) for the live set on one venue binding:
    non-terminal, non-held records, a target-carrying
    record matched on its target, else on its session."""
    clauses = [f"{qual}state NOT IN (?, ?, ?)",
               f"{qual}state != 'held'"]
    params = list(TERMINAL_STATES)
    if target is not None and session is not None:
        clauses.append(
            f"(({qual}target IS NOT NULL AND {qual}target = ?)"
            f" OR ({qual}target IS NULL AND {qual}session = ?))")
        params += [target, session]
    elif target is not None:
        clauses.append(f"{qual}target = ?")
        params.append(target)
    elif session is not None:
        clauses.append(f"{qual}session = ?")
        params.append(session)
    if exclude_run_id is not None:
        clauses.append(f"{qual}run_id != ?")
        params.append(exclude_run_id)
    return "WHERE " + " AND ".join(clauses), tuple(params)

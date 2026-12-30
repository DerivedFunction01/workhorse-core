#!/usr/bin/env python3
"""The replacement candidacy of the gap actuation leg:
which frozen or husk-ripened runs may be re-placed,
and on what basis — the candidacy cure's home, a leaf
of bin/gap-actuate in the gap_husk / gap_held form.

The defect this leaf cures: candidacy once rested on
the run record's evidence clock alone — frozen_evidence
in the overview is (now − last_evidence_at) past a
bound — and the leg fired any candidate standing on
it. A venue-attended run's evidence clock freezes at
launch (evidence advances only on runner-side
attendance: a poll, a reconcile, a collection), so
the basis convicted live, driver-managed runs whose
only fault was that nothing runner-side had touched
their records — the s01 duplicate fire, a second
carrier launched against a driver-managed run still
polling on its venue, is the standing specimen.

The split this leaf plans on:

- A candidate whose ONLY basis is the evidence clock
  — frozen evidence with no corroboration behind it,
  or a husk ripening whose face is an evidence face
  (the overview's husk_face, bin/gap_husk.py: the
  ripening stands on the projection leg's evidence
  names, not on a process read) — is NOT fireable.
  The plan marks it evidence-only; the pass records
  it as a named measure and delivers it to the run's
  owning lane (post_evidence_only, the
  sampler-staleness form), and issues no fire.
- A fire requires a corroborated basis: a husk
  ripening on a process face (the sampler's per-tree
  read — the local leg's form, and the Colab process
  read as it lands), or an attendant-absence face
  (the run's registered attendant standing stale on
  the overview's attendant face, bin/gap_attendant.py:
  the attendant stood, and stopped).
- A run whose attendant stands fresh is never a
  candidate on any basis: it enters no plan at all.
  Its replacement belongs to its attendant.
- A run whose job matches a declared family
  exclusion is never a candidate on any basis
  either: the family is retired, so even a true
  stall fires nothing — the family has no live
  form to succeed into, and a successor could
  only duplicate work another form carries. The
  declarations are the operator's, held in the
  leg's state dir (exclusions.json) and handed
  to this leaf by bin/gap-actuate each pass; an
  absent or unreadable declaration excludes
  nothing, and a malformed entry excludes
  nothing it cannot compile to.
- A run under a disposition of record is never a
  replacement candidate either (register C9): the
  owning seat's disposition act writes a
  dispositions store (dispositions.json, the
  exclusions form) naming the run — a "hold", an
  "adopted-carrier", or a "do-not-collect" — and
  the candidacy is barred outright, planned as a
  disposition-held measure, never a fire and
  never an evidence-only ping. The T210955Z
  specimen is the defect this cures: a replacement
  fired minutes before a program hold the leg had
  no intake to read.
- Re-placement is bounded and priced in time: a
  frozen run prices at most REPLACEMENT_MAX_ATTEMPTS
  fires across its whole life, and each attempt
  after a successor stands the next one off by a
  backoff that doubles per attempt from the
  ephemeral write-off clock. The attempts ride the
  leg's replacement state (an attempts list per run;
  a legacy entry naming one successor reads as that
  one attempt). A candidate at the bound plans
  attempts-exhausted and is delivered to its owning
  lane in the evidence-only form; a candidate inside
  its backoff plans as such and fires when it lapses.
  The bound prices the candidate's own chain only:
  another live run of the same job is no bar —
  parallel carriage is the fleet's normal form, and
  the warm-run pins in the actuate suite are that
  contract's standing form. The union-gate pile-up
  (four re-placements of one frozen run in sixteen
  minutes, each successor dying at transport) is
  the specimen the bound and backoff cure: priced
  in time, that stream cannot form.
- Candidacy prices only a fresh evidence face
  (register C1): a run entry carrying Lane A's
  stamped face contract — evidence_sampled_at
  and evidence_leg on the record, the face the
  records layer's evidence_face read serves (the
  sample_time / source_leg spellings are read as
  the same fields) — whose sample is older than
  its venue type's clock (900 s ephemeral, 1800 s
  persistent, the write-off clock's own bounds)
  prices no replacement: its corroboration is
  voided and it plans evidence-only, exactly as
  an uncorroborated candidate does. An entry
  carrying no stamped face yet (a pre-contract
  record) proceeds on its standing corroboration
  — that gap is the contract's exposure, named
  in the plan, and closes when every entry
  carries the stamp.

Every other leg behavior — held admissions, collects,
the pass fire budget, the recorded-successor dedup —
is unchanged in form and stays in bin/gap-actuate.
This leaf licenses no reap and fires nothing itself:
it plans, and it posts the one measure ping.
"""

import re
from datetime import timedelta
from pathlib import Path

# The parse intent's home for this cluster is the
# workrecord lib's util — the same seam bin/gap_husk
# and bin/gap-overview bind, loaded the same way;
# never copied here.
import importlib.util as _importlib_util
import sys as _sys
import types as _types

HERE = Path(__file__).resolve()
PIPELINE_ROOT = HERE.parents[2]  # pipeline
_LIB_DIR = PIPELINE_ROOT / "workrecord" / "lib"
if "workrecord_lib" not in _sys.modules:
    _pkg = _types.ModuleType("workrecord_lib")
    _pkg.__path__ = [str(_LIB_DIR)]
    _sys.modules["workrecord_lib"] = _pkg
_util_spec = _importlib_util.spec_from_file_location(
    "workrecord_lib.util", str(_LIB_DIR / "util.py")
)
_util = _importlib_util.module_from_spec(_util_spec)
_sys.modules["workrecord_lib.util"] = _util
_util_spec.loader.exec_module(_util)

parse_iso = _util.parse_instant

# The write-off clock's bounds, by venue type: an
# evidence face older than its venue's clock is a
# frozen projection, not a current reading (the
# supervision rules' write-off clock: one cadence
# on an ephemeral venue, two on a persistent one).
FACE_CLOCK_S = {
    "ephemeral": 900,
    "colab": 900,
    "persistent": 1800,
    "local": 1800,
}
FACE_CLOCK_DEFAULT_S = 900

DISPOSITION_KINDS = ("hold", "adopted-carrier", "do-not-collect")

# The re-placement bound and its backoff: at most
# this many fires price against one frozen run, and
# the wait before attempt n+1 doubles per attempt
# from the ephemeral write-off clock (900 s).
REPLACEMENT_MAX_ATTEMPTS = 3
REPLACEMENT_BACKOFF_BASE_S = 900


def _parse_stamp(raw):
    """A datetime from an ISO stamp, or None — the
    workrecord util's parse, bound above."""
    if not isinstance(raw, str) or not raw:
        return None
    return parse_iso(raw)


def face_reading(run, now):
    """The run entry's stamped evidence face (Lane
    A's contract: evidence_sampled_at + evidence_leg,
    served by the records layer's evidence_face;
    sample_time + source_leg are read as the same
    fields) priced against its venue type's clock.
    face_fresh is None when the entry carries no
    stamp — the pre-contract face, which prices
    nothing either way — True inside the clock,
    False past it."""
    sample_raw = run.get("evidence_sampled_at") or run.get("sample_time")
    leg = run.get("evidence_leg") or run.get("source_leg")
    sample = _parse_stamp(sample_raw)
    reading = {
        "sample_time": sample_raw,
        "source_leg": leg,
        "face_age_s": None,
        "face_clock_s": FACE_CLOCK_S.get(
            str(
                run.get("venue_kind") or run.get("venue_type")
                or run.get("venue") or ""
            ).lower(),
            FACE_CLOCK_DEFAULT_S,
        ),
        "face_fresh": None,
    }
    if sample is None or now is None:
        return reading
    reading["face_age_s"] = int((now - sample).total_seconds())
    reading["face_fresh"] = (
        0 <= reading["face_age_s"] <= reading["face_clock_s"]
    )
    return reading


def disposition_for(run, dispositions, kinds=None):
    """The disposition of record naming this run,
    or None: an entry matches on its run_id, on a
    "job" regex in the exclusions form, and on its
    caller when it names one. An entry that is not
    a mapping, names no kind in the disposition
    vocabulary (or outside `kinds` when given), or
    names a pattern that does not compile matches
    nothing."""
    for entry in dispositions or []:
        if not isinstance(entry, dict):
            continue
        kind = entry.get("kind")
        if kind not in DISPOSITION_KINDS:
            continue
        if kinds is not None and kind not in kinds:
            continue
        if entry.get("caller") and run.get("caller") \
                and entry["caller"] != run.get("caller"):
            continue
        if entry.get("run_id"):
            if entry["run_id"] == run.get("run_id"):
                return entry
            continue
        pattern = entry.get("job")
        job = run.get("job")
        if isinstance(pattern, str) and pattern \
                and isinstance(job, str):
            try:
                if re.compile(pattern).match(job):
                    return entry
            except re.error:
                continue
    return None


def _exclusion_patterns(exclusions):
    """The compiled job patterns of the declared
    family exclusions: each entry names its family
    as a "job" regex, matched from the job name's
    head. An entry that is not a mapping, names no
    pattern, or names one that does not compile is
    skipped — it excludes nothing."""
    patterns = []
    for entry in exclusions or []:
        if not isinstance(entry, dict):
            continue
        pattern = entry.get("job")
        if not isinstance(pattern, str) or not pattern:
            continue
        try:
            patterns.append(re.compile(pattern))
        except re.error:
            continue
    return patterns


def attempts_of(prior):
    """The recorded replacement attempts of one
    frozen run, oldest first: the state's attempts
    list where it stands; a legacy entry naming one
    successor (the pre-bound form) reads as that one
    attempt, at its recorded stamp."""
    if not isinstance(prior, dict):
        return []
    attempts = prior.get("attempts")
    if isinstance(attempts, list):
        return [a for a in attempts if isinstance(a, dict)]
    if prior.get("successor_run_id"):
        return [
            {
                "successor_run_id": prior["successor_run_id"],
                "at": prior.get("at"),
            }
        ]
    return []


def plan_replacements(overview, state, exclusions=(),
                      dispositions=(), now=None):
    """The candidate runs of this overview — frozen on
    their evidence clock, or husk-ripened on the
    sampler's verdict — each with its basis, its
    corroboration reading, and its dedup reading
    against the leg's replacement state: a candidate
    whose recorded successor stands non-terminal in
    this same overview is already re-placed and is not
    re-fired. A candidate is fireable only on a
    corroborated basis (a process-face husk ripening,
    or an attendant-absence face) standing on a fresh
    stamped evidence face; a candidate with neither is
    planned evidence-only. A run whose attendant
    stands fresh is excluded entirely, and so is a run
    whose job matches a declared family exclusion —
    the exclusion is consulted at the head of the
    plan, before any basis is read. A run under a
    disposition of record is planned disposition-held:
    candidacy barred outright, no fire, no ping. A
    candidate's recorded attempts price against it:
    at the attempt bound it plans attempts-exhausted,
    inside its backoff it plans with the lapse stamp.
    The candidate's record is left to terminalize on
    its own clock either way — this leg never reaps,
    so the wedged verdict's corroboration-gated reap
    stays at venue_actuate's decision seam."""
    if now is None:
        now = _parse_stamp(overview.get("as_of"))
    excluded = _exclusion_patterns(exclusions)
    standing = {r.get("run_id") for r in overview.get("runs") or []}
    planned = []
    for run in overview.get("runs") or []:
        job = run.get("job")
        if isinstance(job, str) and any(
            pattern.match(job) for pattern in excluded
        ):
            continue
        frozen = bool(run.get("frozen_evidence"))
        husk = bool(run.get("husk_ripened"))
        if not (frozen or husk):
            continue
        basis = "+".join(
            part
            for part, stands in (
                ("frozen-evidence", frozen),
                ("husk-verdict", husk),
            )
            if stands
        )
        face = face_reading(run, now)
        disposition = disposition_for(run, dispositions)
        if disposition is not None:
            planned.append(
                {
                    "run": run,
                    "basis": basis,
                    "fireable": False,
                    "corroboration": None,
                    "attendant": run.get("attendant")
                    if isinstance(run.get("attendant"), dict)
                    else None,
                    "successor_standing": False,
                    "prior_successor": None,
                    "disposition": disposition,
                    "face": face,
                    "attempts": 0,
                    "attempts_exhausted": False,
                    "backoff_until": None,
                }
            )
            continue
        attendant = run.get("attendant")
        if not isinstance(attendant, dict):
            attendant = None
        if attendant is not None and attendant.get("fresh"):
            continue
        corroboration = None
        if husk and run.get("husk_face") != "evidence":
            corroboration = "process-face"
        elif attendant is not None:
            corroboration = "attendant-absence"
        if face["face_fresh"] is False:
            # A stamped face past its venue clock is a
            # frozen projection: it corroborates
            # nothing, whatever stands beside it.
            corroboration = None
        prior = (state.get("replacements") or {}).get(run.get("run_id"))
        successor = prior.get("successor_run_id") if prior else None
        attempts = attempts_of(prior)
        attempt_count = len(attempts)
        exhausted = attempt_count >= REPLACEMENT_MAX_ATTEMPTS
        backoff_until = None
        if attempts and now is not None and not exhausted:
            last = _parse_stamp(attempts[-1].get("at"))
            if last is not None:
                wait_s = REPLACEMENT_BACKOFF_BASE_S * (
                    2 ** (attempt_count - 1)
                )
                until = last + timedelta(seconds=wait_s)
                if now < until:
                    backoff_until = until.isoformat()
        planned.append(
            {
                "run": run,
                "basis": basis,
                "fireable": (
                    corroboration is not None
                    and not exhausted
                    and backoff_until is None
                ),
                "corroboration": corroboration,
                "attendant": attendant,
                "successor_standing": bool(
                    successor and successor in standing
                ),
                "prior_successor": successor,
                "disposition": None,
                "face": face,
                "attempts": attempt_count,
                "attempts_exhausted": exhausted,
                "backoff_until": backoff_until,
            }
        )
    return planned


def post_evidence_only(outbox, run, plan, target_chat, now,
                       body_ref):
    """The evidence-only measure's delivery: an
    agent-due ping in the scheduler outbox for the
    run's owning lane, in the sampler-staleness form —
    coalesced per run while it stands, so a candidate
    that stays evidence-only across passes is one
    standing item, never a stream. Returns the ping
    id."""
    detail = {
        "kind": "evidence-only",
        "target_chat": target_chat,
        "run_id": run.get("run_id"),
        "job": run.get("job"),
        "caller": run.get("caller"),
        "programme": run.get("programme"),
        "basis": plan["basis"],
        "evidence_age_s": run.get("evidence_age_s"),
        "verdict": run.get("verdict"),
    }
    ping, _created = outbox.add_or_coalesce(
        f"gap-actuate-evidence-only-{run.get('run_id')}",
        now, "agent-due", body_ref=body_ref,
        detail=detail, now=now,
    )
    return ping.get("id")

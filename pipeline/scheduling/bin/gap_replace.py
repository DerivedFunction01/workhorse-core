#!/usr/bin/env python3
"""Replacement candidacy of the gap actuation leg: which frozen or husk-ripened runs may be re-placed, and on what basis. A leaf of bin/gap-actuate; it plans and posts the one measure ping, licenses no reap, and fires nothing itself. Other leg behavior (held admissions, collects, fire budget, recorded-successor dedup) stays in bin/gap-actuate.
Evidence clock alone is NOT fireable: frozen evidence with no corroboration, or a husk ripening on an evidence face (husk_face, bin/gap_husk.py), plans evidence-only, recorded as a named measure and delivered to the owning lane via post_evidence_only, with no fire. Warning: a venue-attended run's evidence clock freezes at launch (evidence advances only on runner-side poll, reconcile, or collection), so that basis alone convicts live driver-managed runs.
A fire requires corroboration: a husk ripening on a process face, or an attendant-absence face (registered attendant standing stale, bin/gap_attendant.py). A run whose attendant stands fresh, whose job matches a declared family exclusion (operator declarations in exclusions.json in the leg's state dir, handed in each pass; absent, unreadable, or malformed entries exclude nothing), or that is under a disposition of record (dispositions.json naming a "hold", "adopted-carrier", or "do-not-collect"; register C9, planned disposition-held, no fire, no ping) is never a candidate.
Re-placement is bounded: at most REPLACEMENT_MAX_ATTEMPTS fires per frozen run across its life, backoff doubling per attempt from the ephemeral write-off clock; attempts ride the leg's replacement state (legacy single-successor entry reads as one attempt). At the bound a candidate plans attempts-exhausted and is delivered evidence-only; inside backoff it fires when the backoff lapses. Another live run of the same job is no bar. Candidacy also requires a fresh stamped evidence face (register C1): a sample older than its venue clock (900 s ephemeral, 1800 s persistent) voids corroboration and plans evidence-only; a pre-contract entry with no stamp proceeds on its standing corroboration.
"""

import re
from datetime import timedelta
from pathlib import Path

# Parse intent's home is the workrecord lib's util, the seam bin/gap_husk and bin/gap-overview bind; never copied here.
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

# Write-off clock bounds by venue type: an evidence face older than its venue's clock is a frozen projection, not a current reading (one cadence ephemeral, two persistent).
FACE_CLOCK_S = {
    "ephemeral": 900,
    "colab": 900,
    "persistent": 1800,
    "local": 1800,
}
FACE_CLOCK_DEFAULT_S = 900

DISPOSITION_KINDS = ("hold", "adopted-carrier", "do-not-collect")

# Re-placement bound and backoff: at most this many fires price against one frozen run; the wait before attempt n+1 doubles per attempt from the ephemeral write-off clock (900 s).
REPLACEMENT_MAX_ATTEMPTS = 3
REPLACEMENT_BACKOFF_BASE_S = 900


def _parse_stamp(raw):
    """A datetime from an ISO stamp, or None — the
    workrecord util's parse, bound above."""
    if not isinstance(raw, str) or not raw:
        return None
    return parse_iso(raw)


def face_reading(run, now):
    """The run entry's stamped evidence face (evidence_sampled_at + evidence_leg, served by the records layer's evidence_face; sample_time + source_leg read as the same fields) priced against its venue type's clock.
    face_fresh is None when the entry carries no stamp (pre-contract, prices nothing), True inside the clock, False past it."""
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
    """Disposition of record naming this run, or None: an entry matches on run_id, on a "job" regex in exclusions form, and on caller when it names one.
    A non-mapping entry, one naming no kind in the disposition vocabulary (or outside `kinds` when given), or an uncompilable pattern matches nothing."""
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
    """Compiled job patterns of declared family exclusions: each entry names its family as a "job" regex matched from the job name's head. A non-mapping entry, or one naming no pattern or an uncompilable one, is skipped and excludes nothing."""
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
    """Recorded replacement attempts of one frozen run, oldest first: the state's attempts list where it stands; a legacy entry naming one successor reads as that one attempt, at its recorded stamp."""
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
    """Candidate runs of this overview (frozen on their evidence clock, or husk-ripened), each with basis, corroboration, and dedup against replacement state: a candidate whose recorded successor stands non-terminal in this overview is already re-placed and not re-fired.
    Fireable only on a corroborated basis (process-face husk ripening, or attendant-absence) on a fresh stamped evidence face; otherwise planned evidence-only. A fresh attendant or a declared family exclusion (consulted first, before any basis) excludes a run entirely; a disposition of record plans it disposition-held, no fire, no ping.
    Recorded attempts price against a candidate: at the bound it plans attempts-exhausted, inside backoff it plans with the lapse stamp. The record terminalizes on its own clock; this leg never reaps."""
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


def face_key(run, plan):
    """The run's current face, the identity an evidence-only
    disposition attaches to: state, verdict, the stamped
    evidence sample and its freshness, and corroboration.
    The face changes when evidence advances, a terminal
    state lands, the sample crosses its venue clock, or
    the corroboration state changes."""
    face = plan.get("face") or {}
    return {
        "state": run.get("state"),
        "verdict": run.get("verdict"),
        "sample_time": face.get("sample_time"),
        "face_fresh": face.get("face_fresh"),
        "corroboration": plan.get("corroboration"),
    }


def dispositioned_ping(outbox, run, plan):
    """The newest acked evidence-only ping for this run whose
    recorded face is the run's current face, or None. An ack
    is the owning lane's disposition act, so a dispositioned
    face bars a re-plant until the face changes; a ping
    planted before faces were recorded dispositions nothing."""
    if outbox is None or not hasattr(outbox, "acked_for"):
        return None
    key = face_key(run, plan)
    for ping in outbox.acked_for(
        f"gap-actuate-evidence-only-{run.get('run_id')}",
        kind="agent-due",
    ):
        detail = ping.get("detail") or {}
        if detail.get("face") == key:
            return ping
    return None


def post_evidence_only(outbox, run, plan, target_chat, now,
                       body_ref):
    """Evidence-only delivery: an agent-due ping in the scheduler outbox for the run's owning lane, in sampler-staleness form, coalesced per run while it stands (one standing item, never a stream). The detail carries the run's face, the identity a later ack dispositions. Returns the ping id."""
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
        "face": face_key(run, plan),
    }
    ping, _created = outbox.add_or_coalesce(
        f"gap-actuate-evidence-only-{run.get('run_id')}",
        now, "agent-due", body_ref=body_ref,
        detail=detail, now=now,
    )
    return ping.get("id")

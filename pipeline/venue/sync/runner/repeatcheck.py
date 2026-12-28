"""Repeat-failure refusal: the repeat-check semantics,
tracked.

A fire that executed and failed is evidence about the
code it ran. Re-firing the same code buys the same red
again — the run-record census behind this leaf counted
thousands of fires launched after two consecutive
failures of the same job, and streaks past forty, with
no natural stopping point in practice. This leaf is the
stopping point: at dispatch, before any upload or claim,
it derives a job's executed-failure history from the run
records the runner already keeps (no new database) and
answers:

  CLEAR      no conviction stands against this fire
  CONVICTED  the fire's fingerprint (or its failure
             signature, at the higher threshold) stands
             convicted — refuse, naming the prior runs,
             the signature, and the aggregate spend
  HALF_OPEN  a conviction stands, but material-change
             evidence stands with it — one probe fire is
             admitted and stamped as the probe

Identity is a fingerprint, not a job name: a hash over
the job name, the payload/tree hash the record carries,
the normalized argv, the input-manifest hash where one
is declared, and the interpreter/env declaration where
one is declared. Venue, caller, session, and timestamps
are excluded — a venue change is a condition change,
not a code change, and it is priced by the half-open
leg, never by minting a new identity.

Only executed failures convict. A record whose outcome
class is a never-ran class (launch, dispatch-blocked,
transport, manifest — outcome.py's separation) or that
carries no launch evidence at all counts toward the
venue/channel breaker, never against the code: this
leaf reads the stamped outcome_class where the record
carries one and derives the same separation from the
record's own evidence where it does not.

Conviction thresholds are config values (the
repeat_refusal block of the venue config), never
literals at the call site: consecutive same-signature
executed failures (default 2), total executed failures
for the fingerprint (default 3), or aggregate venue
wall-time on the fingerprint reaching a multiple of
its declared single-run duration (default 3x). The
in-fire re-proof on red is inside one fire and never
counts here — this leaf reads fires, not runs within
a fire.

Unlock is a circuit breaker's, not a ban's: a changed
fingerprint clears the exact conviction (the signature
tier still applies, at its higher threshold); a job
header naming an inter-fire change, a new session
generation, or a different venue admits one half-open
probe; where no change evidence exists, a one-hour
time fallback (config) admits the probe — never a
day. An explicit override with a reason admits one
fire, is granted as a record in the run-record store
through the records write layer (no separate log —
the store is the venue's existing database for this
class of fact), carries its expiry on the record, and
is consumed by the fire it admits.

The leaf's CLI (the unified argv contract, declared
in repeatcheck_cli as CLI_DECLARATION, reached
through this leaf's main) carries the full verb
surface for that store: verdict (one candidate fire),
history (a job's conviction history), grant (an
override, with reason and expiry), revoke and expire
(an outstanding override), and list (outstanding
overrides and standing convictions). The override
records themselves live in repeatcheck_store, split
along the store seam.
"""

import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import records_store
from .foundation import RUNS, epoch as _epoch
from .repeatcheck_store import (
    OVERRIDE_KIND,
    expire_overrides,
    find_override,
    grant_override,
    list_overrides,
    mark_consumed,
    revoke_override,
)

DEFAULT_CONFIG = {
    "consecutive_same_signature": 2,
    "total_failures": 3,
    "signature_total_failures": 4,
    "spend_multiple": 3.0,
    "half_open_fallback_s": 3600,
    "override_ttl_s": 3600,
}

NEVER_RAN_CLASSES = frozenset({"launch", "dispatch-blocked", "transport", "manifest"})
TERMINAL_STATES = ("complete", "failed", "orphaned")

_DIGITS = re.compile(r"\d+")
_RENEWAL_SUFFIX = re.compile(r"-r\d+$")


def config_from(source) -> dict:
    """The repeat-refusal config over a venue config
    dict: the repeat_refusal block's values over the
    defaults above. A non-dict source or block reads
    as all defaults."""
    cfg = dict(DEFAULT_CONFIG)
    if isinstance(source, dict):
        block = source.get("repeat_refusal")
        if isinstance(block, dict):
            for key in cfg:
                value = block.get(key)
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and value > 0
                ):
                    cfg[key] = value
    return cfg


def _norm_argv(argv) -> str:
    if isinstance(argv, (list, tuple)):
        return " ".join(str(a) for a in argv)
    return str(argv or "")


def _payload_hash(source: dict) -> str:
    """The payload/tree hash a job dict or a run record
    carries, by the fields the writers actually stamp:
    a branch transport's expected SHA, a declared
    payload hash, or a tree/payload stamp on the record.
    Empty when the source carries none — a legacy source
    with no hash fingerprints on its remaining fields,
    and convicts only on an exact match of those."""
    transport = source.get("transport")
    if isinstance(transport, dict):
        for key in ("sha", "tree_sha", "tree"):
            value = transport.get(key)
            if isinstance(value, str) and value:
                return value
    for key in ("payload_hash", "tree_sha", "payload_sha", "script_sha"):
        value = source.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _inputs_hash(source: dict) -> str:
    for key in ("input_manifest_hash", "inputs_hash"):
        value = source.get(key)
        if isinstance(value, str) and value:
            return value
    payload = source.get("payload")
    if isinstance(payload, dict) and isinstance(payload.get("manifest_hash"), str):
        return payload["manifest_hash"]
    return ""


def fingerprint_of(job_name: str, source: dict) -> str:
    """The run fingerprint for a job dict or a run
    record: hash of job name, payload hash, normalized
    argv, input-manifest hash, and interpreter/env
    declaration. Venue, caller, session, and timestamps
    never enter it."""
    parts = {
        "job": str(job_name or ""),
        "payload": _payload_hash(source),
        "argv": _norm_argv(source.get("extra_args") or source.get("args")),
        "inputs": _inputs_hash(source),
        "env": str(source.get("interpreter") or source.get("env_hash") or ""),
    }
    blob = json.dumps(parts, sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


def signature_of(rec: dict) -> str:
    """A failure's signature: its outcome class, its
    exit code, and its error text with every digit run
    masked — run ids, counts, and timings differ per
    fire; the failure's shape is what repeats."""
    error = str(rec.get("error") or "").splitlines()
    head = error[0].strip() if error else ""
    head = _DIGITS.sub("#", head)[:120]
    return (
        f"{rec.get('outcome_class') or 'unclassed'}|exit={rec.get('exit_code')}|{head}"
    )


def outcome_class_of(rec: dict) -> "str | None":
    """The record's outcome class: the stamped field
    where the record carries one; where it does not,
    the same separation derived from the record's own
    evidence (a non-zero exit code, or launch evidence
    under a failed state, is a ran verdict; a terminal
    record with neither never ran)."""
    stamped = rec.get("outcome_class")
    if isinstance(stamped, str) and stamped:
        return stamped
    state = rec.get("state")
    if state not in TERMINAL_STATES:
        return None
    if state == "complete":
        return "ran-green"
    exit_code = rec.get("exit_code")
    if isinstance(exit_code, int) and exit_code != 0:
        return "ran-red"
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return "ran-red" if state == "failed" else "launch"
    return "launch"


def is_executed_failure(rec: dict) -> bool:
    """True when the record is a terminal run that
    executed and failed: ran-red only. Never-ran
    classes and record states that never launched
    never convict. A stop act's terminalization is
    the channel's own kill, not the job's executed
    failure: a record carrying the operator_stop
    stamp never convicts, whatever exit the settle
    stamped (143 under its SIGTERM) and whatever
    outcome class the record carries — the kill is
    the machinery's act, and a refusal built on it
    would bar re-fires on a false history."""
    if rec.get("state") not in TERMINAL_STATES:
        return False
    if rec.get("operator_stop"):
        return False
    return outcome_class_of(rec) == "ran-red"


def is_green(rec: dict) -> bool:
    return rec.get("state") == "complete" or outcome_class_of(rec) == "ran-green"


def _duration_s(rec: dict) -> float:
    start, end = _epoch(rec.get("started_at")), _epoch(rec.get("finished_at"))
    if start is None or end is None or end < start:
        return 0.0
    return end - start


def load_history(runs_dir, job_name: str) -> list:
    """The job's run records, oldest first, read from
    the record store. An unreadable record is skipped,
    never fatal — the same discipline as every store
    pass in the runner."""
    if records_store.backend() == "db":
        records = records_store.default_store().for_jobs_newest_first(
            [job_name])
        records.reverse()
        return records
    records = []
    runs = Path(runs_dir)
    if not runs.exists():
        return records
    marker = f'"{job_name}"'
    for path in runs.glob("*.json"):
        try:
            text = path.read_text()
        except OSError:
            continue
        if marker not in text:
            continue
        try:
            rec = json.loads(text)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("job") == job_name:
            records.append(rec)
    records.sort(
        key=lambda r: (str(r.get("started_at") or ""), str(r.get("run_id") or ""))
    )
    return records


def _lineage(name) -> str:
    base = str(name or "")
    while _RENEWAL_SUFFIX.search(base):
        base = _RENEWAL_SUFFIX.sub("", base)
    return base


def _change_evidence(
    job: dict, candidate: dict, last: dict, now: float, cfg: dict
) -> "str | None":
    """The material-change evidence that admits a
    half-open probe against a convicted history, or
    None: a named inter-fire change on the job's face,
    a different venue, a new session generation, or
    the time fallback elapsed since the last failure."""
    change = job.get("inter_fire_change")
    if isinstance(change, str) and change.strip():
        return f"the job's face names an inter-fire change: {change.strip()[:80]}"
    venue = candidate.get("venue")
    if venue and last.get("venue") and venue != last.get("venue"):
        return f"the fire places on a different venue ({last.get('venue')} -> {venue})"
    session = candidate.get("session")
    if session and last.get("session"):
        if _lineage(session) != _lineage(last.get("session")) or session != last.get(
            "session"
        ):
            return f"the fire binds a new session generation ({last.get('session')} -> {session})"
    finished = _epoch(last.get("finished_at")) or _epoch(last.get("started_at"))
    if finished is not None and now - finished >= cfg["half_open_fallback_s"]:
        return f"the time fallback has elapsed ({int(now - finished)}s since the last failure, bound {int(cfg['half_open_fallback_s'])}s)"
    return None


def verdict_for(
    job_name: str,
    job: dict,
    *,
    runs_dir,
    now=None,
    config=None,
    target_venue=None,
    target_session=None,
) -> dict:
    """The repeat-check verdict for one candidate fire:
    {verdict, fingerprint, prior_run_ids, signature,
    aggregate_spend_s, basis, why}. The candidate fire
    is described by its job dict plus the placement it
    names (target_venue / target_session, the dispatch's
    own facts); its declared duration is the job's
    timeout where one is declared."""
    cfg = config_from({"repeat_refusal": config} if config is not None else None)
    now = time.time() if now is None else now
    fingerprint = fingerprint_of(job_name, job)
    history = load_history(runs_dir, job_name)
    # The conviction window opens after the job's last
    # green: a success is the code working, and failures
    # before it are a cured history, not a standing
    # conviction. Every count below reads the window.
    window = []
    for rec in history:
        if is_green(rec):
            window = []
        else:
            window.append(rec)
    failures = [r for r in window if is_executed_failure(r)]
    exact = [r for r in failures if fingerprint_of(job_name, r) == fingerprint]
    declared = job.get("timeout_s") or job.get("timeout")
    declared_s = (
        float(declared) if isinstance(declared, (int, float)) and declared > 0 else None
    )

    def conviction(recs, basis):
        if not recs:
            return None
        last = recs[-1]
        spend = sum(_duration_s(r) for r in recs)
        return {
            "fingerprint": fingerprint,
            "prior_run_ids": [str(r.get("run_id")) for r in recs],
            "signature": signature_of(last),
            "aggregate_spend_s": spend,
            "basis": basis,
            "last": last,
        }

    found = None
    if exact:
        latest_sig = signature_of(exact[-1])
        streak = 0
        for rec in reversed(exact):
            if signature_of(rec) != latest_sig:
                break
            streak += 1
        if streak >= cfg["consecutive_same_signature"]:
            found = conviction(
                exact[-streak:],
                f"{streak} consecutive executed failures with the same signature",
            )
        elif len(exact) >= cfg["total_failures"]:
            found = conviction(
                exact, f"{len(exact)} executed failures for this fingerprint"
            )
        elif (
            declared_s is not None
            and sum(_duration_s(r) for r in exact) >= cfg["spend_multiple"] * declared_s
        ):
            found = conviction(
                exact,
                f"aggregate spend reached {cfg['spend_multiple']}x the declared single-run duration",
            )
    if found is None and failures:
        latest_sig = signature_of(failures[-1])
        same_sig = [r for r in failures if signature_of(r) == latest_sig]
        if len(same_sig) >= cfg["signature_total_failures"]:
            found = conviction(
                same_sig,
                f"{len(same_sig)} executed failures with the same signature across changed fingerprints",
            )
    if found is None:
        return {
            "verdict": "CLEAR",
            "fingerprint": fingerprint,
            "prior_run_ids": [],
            "signature": None,
            "aggregate_spend_s": 0.0,
            "basis": None,
            "why": "no convicted executed-failure history for this fingerprint",
        }
    candidate = {"venue": target_venue, "session": target_session}
    evidence = _change_evidence(job, candidate, found["last"], now, cfg)
    base = {
        "fingerprint": fingerprint,
        "prior_run_ids": found["prior_run_ids"],
        "signature": found["signature"],
        "aggregate_spend_s": found["aggregate_spend_s"],
        "basis": found["basis"],
    }
    if evidence is not None:
        return {
            **base,
            "verdict": "HALF_OPEN",
            "why": f"convicted ({found['basis']}) but change evidence stands: {evidence}",
        }
    return {
        **base,
        "verdict": "CONVICTED",
        "why": f"convicted: {found['basis']}; aggregate spend {found['aggregate_spend_s']:.0f}s "
        f"over {len(found['prior_run_ids'])} prior run(s): {', '.join(found['prior_run_ids'])}",
    }


def refusal_for(
    job_name: str,
    job: dict,
    *,
    runs_dir,
    now=None,
    config=None,
    target_venue=None,
    target_session=None,
) -> "str | None":
    """The dispatch refusal line for a candidate fire,
    or None when the fire clears or stands half-open.
    The line names the fingerprint, the prior runs, the
    failure signature, and the aggregate spend, and
    states the diagnosis obligation: the signature is
    the code's defect to fix, not a re-fire to buy."""
    verdict = verdict_for(
        job_name,
        job,
        runs_dir=runs_dir,
        now=now,
        config=config,
        target_venue=target_venue,
        target_session=target_session,
    )
    if verdict["verdict"] != "CONVICTED":
        return None
    return refusal_line(job_name, verdict)


def refusal_line(job_name: str, verdict: dict) -> str:
    """The refusal line for a CONVICTED verdict dict —
    the one construction site, so a caller holding the
    verdict (the dispatch leg) prints the same line
    refusal_for composes."""
    return (
        f"repeat-failure refusal: job {job_name} fingerprint {verdict['fingerprint']} "
        f"stands convicted — {verdict['basis']}; failure signature {verdict['signature']}; "
        f"prior runs: {', '.join(verdict['prior_run_ids'])}; aggregate spend "
        f"{verdict['aggregate_spend_s']:.0f}s. The signature is the code's defect: "
        f"diagnose and cure it, or fire under changed conditions (a changed payload, "
        f"a named inter-fire change, a new session generation, a different venue), "
        f"or pass --repeat-override with a reason"
    )


def dispatch_gate(
    job_name: str,
    job: dict,
    *,
    runs_dir,
    config=None,
    target_venue=None,
    target_session=None,
    override_reason=None,
    now=None,
):
    """The dispatch leg composed, for the one call site
    that fires it: (verdict, override, refusal). A
    CONVICTED fire with an override — presented on the
    fire (granted consumed at grant) or granted
    unconsumed and unexpired on another surface
    (consumed here) — is admitted with its verdict
    rewritten to OVERRIDE and the override record as
    the second element. A CONVICTED fire with neither
    is refused: the third element is the refusal line.
    Any other verdict passes with both elements None."""
    verdict = verdict_for(
        job_name,
        job,
        runs_dir=runs_dir,
        config=config,
        now=now,
        target_venue=target_venue,
        target_session=target_session,
    )
    if verdict["verdict"] != "CONVICTED":
        return verdict, None, None
    if override_reason is not None:
        entry = grant_override(
            runs_dir,
            job_name=job_name,
            fingerprint=verdict["fingerprint"],
            reason=override_reason,
            config=config,
            now=now,
            consumed=True,
        )
        return (
            {
                **verdict,
                "verdict": "OVERRIDE",
                "why": f"admitted under a granted override: {override_reason}",
            },
            entry,
            None,
        )
    found = find_override(
        runs_dir, job_name=job_name, fingerprint=verdict["fingerprint"], now=now
    )
    if found is not None:
        mark_consumed(runs_dir, found)
        return (
            {
                **verdict,
                "verdict": "OVERRIDE",
                "why": f"admitted under a granted override: {found.get('reason')}",
            },
            found,
            None,
        )
    return verdict, None, refusal_line(job_name, verdict)


def history_for(job_name: str, *, runs_dir, config=None) -> dict:
    """A job's conviction history from the store: its
    runs in order, the executed failures standing in
    the current window (since its last green), its
    standing convictions by fingerprint, and its
    override grants."""
    history = load_history(runs_dir, job_name)
    window = []
    for rec in history:
        if is_green(rec):
            window = []
        else:
            window.append(rec)
    return {
        "job": job_name,
        "runs": [str(r.get("run_id")) for r in history],
        "window_failures": [
            str(r.get("run_id")) for r in window if is_executed_failure(r)
        ],
        "convictions": convictions_for(runs_dir, job_name=job_name, config=config),
        "overrides": [
            r for r in list_overrides(runs_dir) if r.get("job") == job_name
        ],
    }


def convictions_for(runs_dir, *, job_name=None, config=None) -> list:
    """The standing convictions derivable from the
    store, grouped by (job, fingerprint): the same
    thresholds verdict_for applies, read over the
    records themselves (each record's own fingerprint),
    windowed after each job's last green. A candidate
    fire's verdict additionally prices change evidence
    and the signature tier; this face names the exact-
    fingerprint convictions standing in the records."""
    cfg = config_from({"repeat_refusal": config} if config is not None else None)
    jobs = {r.get("job") for r in _all_records(runs_dir)} if job_name is None else {job_name}
    out = []
    for name in sorted(j for j in jobs if j):
        history = load_history(runs_dir, name)
        window = []
        for rec in history:
            if is_green(rec):
                window = []
            else:
                window.append(rec)
        failures = [r for r in window if is_executed_failure(r)]
        by_fp: dict = {}
        for rec in failures:
            by_fp.setdefault(fingerprint_of(name, rec), []).append(rec)
        for fp, recs in sorted(by_fp.items()):
            latest_sig = signature_of(recs[-1])
            streak = 0
            for rec in reversed(recs):
                if signature_of(rec) != latest_sig:
                    break
                streak += 1
            basis = None
            if streak >= cfg["consecutive_same_signature"]:
                basis = f"{streak} consecutive executed failures with the same signature"
            elif len(recs) >= cfg["total_failures"]:
                basis = f"{len(recs)} executed failures for this fingerprint"
            if basis is not None:
                out.append(
                    {
                        "job": name,
                        "fingerprint": fp,
                        "basis": basis,
                        "prior_run_ids": [str(r.get("run_id")) for r in recs],
                        "aggregate_spend_s": sum(_duration_s(r) for r in recs),
                    }
                )
    return out


def _all_records(runs_dir) -> list:
    if records_store.backend() == "db":
        return list(records_store.iter_records())
    records = []
    runs = Path(runs_dir)
    if not runs.exists():
        return records
    for path in runs.glob("*.json"):
        try:
            rec = json.loads(path.read_text())
        except (ValueError, OSError):
            continue
        if isinstance(rec, dict):
            records.append(rec)
    return records




def main(argv=None) -> int:
    """The CLI verb surface over the store, delegated
    to repeatcheck_cli (the split seam): verdict,
    history, grant, revoke, expire, list."""
    from .repeatcheck_cli import main as _cli_main

    return _cli_main(argv)


if __name__ == "__main__":
    sys.exit(main())

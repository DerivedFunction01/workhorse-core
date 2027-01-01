"""Repeat-failure refusal: the repeat-check semantics,
tracked.
A fire that executed and failed is evidence about the
code it ran. Re-firing the same code buys the same red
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
    """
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
    """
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
    seal = source.get("seal")
    if isinstance(seal, dict):
        value = seal.get("hash")
        if isinstance(value, str) and value:
            return value
    return ""


def seal_identity(seal_entry) -> str:
    """A seal entry's payload identity: the hash of its
    files' (name, sha256) set - the local form's payload
    fingerprint leg, so a re-sealed payload is a changed
    payload in the fingerprint and in change evidence."""
    files = (seal_entry or {}).get("files") or []
    pairs = sorted(
        (str(f.get("name")), str(f.get("sha256")))
        for f in files if isinstance(f, dict))
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()[:16]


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
    """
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
    """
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
    """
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
    """True when the record is a terminal run that executed
    and failed: ran-red only. Never-ran classes and
    record states that never launched
    """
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
    """
    records = records_store.default_store().for_jobs_newest_first(
        [job_name])
    records.reverse()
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
    """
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
    """
    cfg = config_from({"repeat_refusal": config} if config is not None else None)
    now = time.time() if now is None else now
    fingerprint = fingerprint_of(job_name, job)
    history = load_history(runs_dir, job_name)
    # The conviction window opens after the job's last
    # green: a success is the code working, and failures
    # before it are a cured history, not a standing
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
    """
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
    """
    return (
        f"repeat-failure refusal: job {job_name} fingerprint {verdict['fingerprint']} "
        f"stands convicted — {verdict['basis']}; failure signature {verdict['signature']}; "
        f"prior runs: {', '.join(verdict['prior_run_ids'])}; aggregate spend "
        f"{verdict['aggregate_spend_s']:.0f}s. The signature is the code's defect: "
        f"diagnose and cure it, or fire under changed conditions (a changed payload, "
        f"a named inter-fire change, a new session generation, a different venue), "
        f"or pass --repeat-override with a reason, or wait out the time "
        f"fallback (3600s since the last failure)"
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
    """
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
    """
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
    """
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
    return list(records_store.iter_records())




def main(argv=None) -> int:
    """The CLI verb surface over the store, delegated
    to repeatcheck_cli (the split seam): verdict,
    history, grant, revoke, expire, list."""
    from .repeatcheck_cli import main as _cli_main

    return _cli_main(argv)


if __name__ == "__main__":
    sys.exit(main())

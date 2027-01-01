import importlib.util as _tunables_ilu
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ..core import foundation, records, callers, run_store

import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

# --- Synchronous channel claims ----------------------------------------------
# Local why: a runtime admits exactly one SSH connection, and a
# synchronous colab-sh / colab-fs call holds it for the call's whole

CLAIM_KEY = "sync_claim"
# The non-terminal vocabularies live with the pruned-jobs
# projection (records): a registration and a claim agree on
# what "still running" means because both read the one place.
NONTERMINAL_RUN_STATES = records.RUN_NONTERMINAL_STATES
NONTERMINAL_DETACHED_STATES = records.DETACHED_LIVE_STATES
DEFAULT_MAX_SYNC_SECONDS = 300

# The journal evidence read is a bounded tail, not the whole file:
# evidence only ever names attaches inside the freshness window,
# and a journal line is ~150 bytes, so 256 KiB of tail is on the
JOURNAL_TAIL_BYTES = 256 * 1024

# Run-record activity evidence carries a freshness bound: a
# live run's record file is re-saved on every reconcile outcome
# (checkpoint read, poll failure, state change), so a record
# A free detached record (one not registered on a lease) stays
# evidence at most one session lifetime: nothing outlives the
# 12 h cap of the session it runs on.


def _parse(text) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        dt = foundation.parse_dt(text)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def sync_claim_policy(repo: Path) -> dict:
    """The sync_claim block of the lease config, resolved:
    {ttl_minutes, attach_window_minutes, max_sync_seconds}. A
    missing block or a non-positive/non-numeric value falls back
    """
    block = foundation.load_config(repo).get("sync_claim")
    if not isinstance(block, dict):
        block = {}
    out = {}
    for key, default in (("ttl_minutes", tunables.value("claim_ttl_minutes")), ("attach_window_minutes", tunables.value("claim_attach_window_minutes")), ("max_sync_seconds", DEFAULT_MAX_SYNC_SECONDS)):
        value = block.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            value = default
        out[key] = value
    return out


# --- Active-caller evidence ---------------------------------------------------


def _run_records(repo: Path) -> list:
    """Every runner record in repo's store with its freshness
    stamp, read tolerantly — the extend guard's activity
    precedent (sync/extend_guard.py reads the same store the
    """
    out = []
    for rec in run_store.records(repo):
        stamp = None
        for key in ("observed_at", "last_evidence_at", "started_at"):
            value = rec.get(key)
            if isinstance(value, str) and value:
                stamp = foundation.epoch(value)
                if stamp is not None:
                    break
        out.append((rec, stamp if stamp is not None else 0.0))
    return out


# --- Detached shell records -----------------------------------------------------
# colab-sh --detach launches register locally (E8): one record per
# launch at results/detached/<id>.json, in the run-record


def detached_record_path(repo: Path, did: str) -> Path:
    return repo / "results" / "detached" / f"{did}.json"


def write_detached_record(repo: Path, rec: dict) -> None:
    """Persist one detached record (the records discipline: a
    denied write leaves the standing record intact and surfaces
    instead). Through the unified writer since the S9/P4
    """
    p = detached_record_path(repo, rec["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    foundation.staged_write(p, json.dumps(rec, indent=2).encode())


def read_detached_record(repo: Path, did: str) -> dict | None:
    data = foundation.load_json(detached_record_path(repo, did), None)
    return data if isinstance(data, dict) else None


def _detached_records(repo: Path) -> list[dict]:
    """Every detached record on disk, read tolerantly — the
    _run_records discipline over results/detached/."""
    out = []
    detached = repo / "results" / "detached"
    if detached.is_dir():
        for path in sorted(detached.glob("*.json")):
            rec = foundation.load_json(path, None)
            if isinstance(rec, dict):
                out.append(rec)
    return out


def mark_detached_terminal(repo: Path, did: str, state: str, exit_code, now_dt: datetime | None = None) -> dict | None:
    """Mark a detached record terminal (state "complete"/"failed",
    with the job's exit code and finish stamp) as its poll
    observes the end. Returns the updated record, or None when no
    """
    rec = read_detached_record(repo, did)
    if rec is None:
        return None
    rec["state"] = state
    rec["exit_code"] = exit_code
    rec["finished_at"] = foundation.iso_utc(foundation.now_or(now_dt))
    write_detached_record(repo, rec)
    return rec


def _journal_tail_lines(path: Path) -> list[str]:
    """The caller-claims journal's tail lines: the last
    JOURNAL_TAIL_BYTES of the file, with the first (possibly
    partial) line dropped when the read started mid-file. See
    """
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > JOURNAL_TAIL_BYTES:
                fh.seek(size - JOURNAL_TAIL_BYTES)
            raw = fh.read()
    except OSError:
        return []
    lines = raw.decode("utf-8", errors="replace").splitlines()
    if size > JOURNAL_TAIL_BYTES and lines:
        lines = lines[1:]
    return lines


def active_callers(repo: Path, session: str, now_dt: datetime | None = None) -> dict:
    """The distinct callers with live evidence on one session:
    {caller: [evidence, ...]}. Evidence kinds — a job registered
    on the lease record whose backing the pruned projection
    """
    now = foundation.now_or(now_dt)
    window_s = sync_claim_policy(repo)["attach_window_minutes"] * 60
    evidence: dict[str, list[dict]] = {}

    def add(caller, item):
        if caller:
            evidence.setdefault(caller, []).append(item)

    runs = _run_records(repo)
    by_run = {r.get("run_id"): r for r, _mtime in runs if r.get("run_id")}
    detached = _detached_records(repo)
    by_detached = {d.get("id"): d for d in detached if d.get("id")}
    rec = records.load_record(repo, session)
    seen_detached: set = set()
    if rec is not None:
        for job_id in rec.get("jobs") or []:
            # Registrations resolve through the pruned
            # projection (records.job_entry — the one place
            # that decides what "still running" means): a
            entry = records.job_entry(repo, job_id, session=session)
            if entry is None:
                continue
            if entry["kind"] == "detached":
                det_id = job_id.split(":", 1)[1]
                det = by_detached.get(det_id) or {}
                add(det.get("caller") or rec.get("caller"), {"kind": "detached", "id": det_id})
                seen_detached.add(det_id)
            else:
                run = by_run.get(job_id) or {}
                add(run.get("caller") or rec.get("caller"), {"kind": "job", "run_id": job_id})
    for run, mtime in runs:
        # A non-terminal record is evidence only while it is
        # fresh: past RUN_EVIDENCE_STALE_S untouched, it is a
        # dead launcher's residue, not its caller's activity.
        if run.get("session") == session and run.get("state") in NONTERMINAL_RUN_STATES and now.timestamp() - mtime <= tunables.value("run_evidence_stale_s"):
            add(run.get("caller"), {"kind": "run", "run_id": run.get("run_id"), "state": run.get("state")})
    for det in detached:
        if det.get("id") in seen_detached:
            continue
        started = _parse(det.get("started_at"))
        if det.get("session") == session and det.get("state") in NONTERMINAL_DETACHED_STATES and started is not None and (now - started).total_seconds() <= tunables.value("detached_evidence_stale_s"):
            add(det.get("caller"), {"kind": "detached", "id": det.get("id")})
    # An unexpired long hold is its holder's live evidence until
    # its stated end (the decision-1 amendment): the holder makes
    # no attaches during a hold, so without this the claim would
    stored = _stored_claim(repo, session)
    if stored is not None:
        hold_until = _parse(stored.get("long_hold_until"))
        expires = _parse(stored.get("expires_at"))
        if hold_until is not None and now < hold_until and expires is not None and now < expires:
            add(stored.get("caller"), {"kind": "long-hold", "until": stored.get("long_hold_until")})
    # Channel attaches: the freshest attach per caller inside the
    # window is the evidence; older lines are history. The read is
    # the journal's bounded tail (E15) — the window it must cover
    freshest: dict[str, dict] = {}
    for line in _journal_tail_lines(callers.caller_claims_path(repo)):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict) or entry.get("session") != session or not entry.get("caller"):
            continue
        ts = _parse(entry.get("ts"))
        if ts is None or ts > now or (now - ts).total_seconds() > window_s:
            continue
        prev = freshest.get(entry["caller"])
        if prev is None or ts >= prev["_ts"]:
            freshest[entry["caller"]] = {"kind": "attach", "seam": entry.get("seam"), "ts": entry.get("ts"), "_ts": ts}
    for caller, item in freshest.items():
        item = {k: v for k, v in item.items() if k != "_ts"}
        add(caller, item)
    return evidence


# --- Claim storage --------------------------------------------------------------
# One claim per session, stored in exactly one place: on the lease
# record when a record exists (written with save_record's staged


def _claim_file(repo: Path, session: str) -> Path:
    return foundation.var_dir(repo) / f"sync-claim-{session}.json"


def _write_claim_file(repo: Path, session: str, claim: dict) -> None:
    p = _claim_file(repo, session)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Through the unified writer (S9/P4 closure, contract 15),
    # as the detached records above.
    foundation.staged_write(
        p, json.dumps({"session": session, **claim}, indent=2).encode())


_CLAIM_FIELDS = ("caller", "claimed_at", "expires_at", "last_attach_at", "long_hold_until")


def _stored_claim(repo: Path, session: str) -> dict | None:
    """The claim as stored (no lapse evaluation): the record's
    field wins when a record carries one; the standalone file is
    the record-less session's home."""
    rec = records.load_record(repo, session)
    if rec is not None and isinstance(rec.get(CLAIM_KEY), dict):
        return rec[CLAIM_KEY]
    data = foundation.load_json(_claim_file(repo, session), None)
    if isinstance(data, dict) and isinstance(data.get("caller"), str):
        return {k: data.get(k) for k in _CLAIM_FIELDS}
    return None


def _store_claim(repo: Path, session: str, claim: dict) -> None:
    rec = records.load_record(repo, session)
    if rec is not None:
        rec[CLAIM_KEY] = claim
        records.save_record(repo, rec)
        # The record is the claim's one home now; a standalone
        # file from the session's record-less days is superseded.
        _claim_file(repo, session).unlink(missing_ok=True)
    else:
        _write_claim_file(repo, session, claim)


def _clear_claim(repo: Path, session: str) -> None:
    rec = records.load_record(repo, session)
    if rec is not None and CLAIM_KEY in rec:
        rec.pop(CLAIM_KEY, None)
        records.save_record(repo, rec)
    _claim_file(repo, session).unlink(missing_ok=True)


def read_sync_claim(repo: Path, session: str, now_dt: datetime | None = None) -> dict | None:
    """The session's live claim, or None. A claim is live until
    its TTL expires AND while its holder is not quiet: a holder
    whose last attach is older than the freshness window and who
    """
    now = foundation.now_or(now_dt)
    claim = _stored_claim(repo, session)
    if claim is None:
        return None
    expires = _parse(claim.get("expires_at"))
    if expires is None or now >= expires:
        return None
    hold_until = _parse(claim.get("long_hold_until"))
    if hold_until is not None and now < hold_until:
        return {"session": session, **claim}
    last_attach = _parse(claim.get("last_attach_at"))
    window_s = sync_claim_policy(repo)["attach_window_minutes"] * 60
    fresh = last_attach is not None and (now - last_attach).total_seconds() <= window_s
    if not fresh and claim.get("caller") not in active_callers(repo, session, now):
        return None
    return {"session": session, **claim}


def _grant(repo: Path, session: str, caller: str, now: datetime) -> dict:
    policy = sync_claim_policy(repo)
    claim = {
        "caller": caller,
        "claimed_at": foundation.iso_utc(now),
        "expires_at": foundation.iso_utc(now + timedelta(minutes=policy["ttl_minutes"])),
        "last_attach_at": foundation.iso_utc(now),
        "long_hold_until": None,
    }
    _store_claim(repo, session, claim)
    # The grant is journaled in the caller-claims journal, the
    # codebase's attach-evidence record: a sync-claim line is the
    # holder's claim made visible to every other rider.
    callers.append_caller_claim(repo, session, caller, "sync-claim")
    return {"session": session, **claim}


def _refresh(repo: Path, session: str, claim: dict, now: datetime) -> dict:
    claim = {**claim, "last_attach_at": foundation.iso_utc(now)}
    stored = {k: claim.get(k) for k in _CLAIM_FIELDS}
    _store_claim(repo, session, stored)
    return {"session": session, **stored}


def note_long_hold(repo: Path, session: str, caller: str, bound_seconds: float, now_dt: datetime | None = None) -> dict:
    """Record a --long hold on the caller's own live claim (E3):
    the claim gains long_hold_until = now + the hold's bound, its
    expiry extends to the hold's end when that is later (the
    """
    now = foundation.now_or(now_dt)
    claim = read_sync_claim(repo, session, now)
    if claim is None or claim.get("caller") != caller:
        raise ValueError(f"no live sync claim by {caller!r} on session {session!r} to hold")
    hold_until = now + timedelta(seconds=float(bound_seconds))
    stored = {k: claim.get(k) for k in _CLAIM_FIELDS}
    stored["long_hold_until"] = foundation.iso_utc(hold_until)
    stored["last_attach_at"] = foundation.iso_utc(now)
    expires = _parse(stored.get("expires_at"))
    if expires is None or hold_until > expires:
        stored["expires_at"] = foundation.iso_utc(hold_until)
    _store_claim(repo, session, stored)
    callers.append_caller_claim(repo, session, caller, "sync-long-hold")
    return {"session": session, **stored}


# --- The gate -------------------------------------------------------------------


def sync_rights(repo: Path, session: str, caller: str | None, now_dt: datetime | None = None) -> dict:
    """May `caller` use the synchronous channel to `session` now?
    The verdict: {"allowed": True, "claim", "auto_claimed"} or
    {"allowed": False, "blocked_by": "claim"|"activity"|"active-caller", "holder",
    """
    now = foundation.now_or(now_dt)
    claim = read_sync_claim(repo, session, now)
    if caller is not None and callers.is_active_caller(repo, caller):
        return {
            "allowed": False,
            "action": "sync-refused-active-caller",
            "blocked_by": "active-caller",
            "holder": caller,
            "evidence": [{"kind": "active-caller", "caller": caller.partition(":")[0]}],
            "expires_at": None,
            "claim": claim,
        }
    active = active_callers(repo, session, now)
    others = {c: ev for c, ev in active.items() if c != caller}
    if claim is not None and claim.get("caller") != caller:
        return {
            "allowed": False,
            "action": "sync-refused-claim",
            "blocked_by": "claim",
            "holder": claim.get("caller"),
            "evidence": [{"kind": "claim", "claimed_at": claim.get("claimed_at"), "expires_at": claim.get("expires_at")}],
            "expires_at": claim.get("expires_at"),
            "claim": claim,
        }
    if others:
        holder = sorted(others)[0]
        return {
            "allowed": False,
            "action": "sync-refused-activity",
            "blocked_by": "activity",
            "holder": holder,
            "others": sorted(others),
            "evidence": others[holder],
            "expires_at": claim.get("expires_at") if claim else None,
            "claim": claim,
        }
    auto = False
    refresh_degraded = False
    if caller is not None and claim is None:
        claim = _grant(repo, session, caller, now)
        auto = True
    elif claim is not None:
        # A refresh is best-effort (E12, decision 8): the claim
        # already stands and was just read live; a failed refresh
        # write degrades to the stored claim and journals the
        try:
            claim = _refresh(repo, session, claim, now)
        except Exception:  # noqa: BLE001
            refresh_degraded = True
            try:
                callers.append_caller_claim(repo, session, caller, "sync-claim-refresh-degraded")
            except Exception:  # noqa: BLE001
                pass
    return {"allowed": True, "action": "sync-allowed", "claim": claim, "auto_claimed": auto, "refresh_degraded": refresh_degraded}


def claim_sync(repo: Path, session: str, caller: str | None, now_dt: datetime | None = None) -> dict:
    """The explicit claim (bin/venue-lease claim-sync): the gate's
    verdict as a lifecycle result — sync-claimed, or a refusal
    naming what blocks. Claiming is the gate run as an action:
    """
    if caller is None:
        return {"action": "sync-claim-unattributed", "session": session}
    verdict = sync_rights(repo, session, caller, now_dt)
    if verdict["allowed"]:
        return {"action": "sync-claimed", "session": session, "caller": caller, "claim": verdict["claim"], "auto_claimed": verdict["auto_claimed"]}
    return {"action": f"sync-claim-refused-{verdict['blocked_by']}", "session": session, "caller": caller, **{k: verdict[k] for k in ("blocked_by", "holder", "evidence", "expires_at")}}


def release_sync_claim(repo: Path, session: str, caller: str | None = None, now_dt: datetime | None = None) -> dict:
    """Release the session's claim. A presented caller who is not
    the holder is refused — a claim is its holder's to end. No
    presented caller is the operator's release (the panel's
    """
    stored = _stored_claim(repo, session)
    if stored is None:
        return {"action": "sync-no-claim", "session": session}
    holder = stored.get("caller")
    if caller is not None and caller != holder:
        return {"action": "sync-release-refused", "session": session, "holder": holder}
    _clear_claim(repo, session)
    callers.append_caller_claim(repo, session, holder, "sync-claim-release")
    return {"action": "sync-released", "session": session, "caller": holder}

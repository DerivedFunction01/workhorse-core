"""Session endings: the job bookkeeping and release verbs.

Extracted from lifecycle.py along the file's own seam —
everything that ends a lease's participation (job attach/
detach bookkeeping, release with its extension guard, and
ungrant) lives here; lifecycle.py re-exports the names so
every standing surface (the lease package's verb list, the
reaper, the standing duty) resolves them unchanged.
"""

from datetime import datetime, timezone
from pathlib import Path

from ..access import grants
from ..core import foundation, records, spend
from ..sessions import sessions


def _job_record(repo: Path, run_id: str | None = None) -> dict | None:
    """The record a job call belongs to: the one already tracking the
    run, else the most recently used lease (existing callers invoke
    this immediately after acquiring theirs, and acquire stamps
    last_used_at)."""
    recs = records.all_records(repo)
    if not recs:
        return None
    if run_id is not None:
        for rec in recs:
            if run_id in rec.get("jobs", []):
                return rec
    return max(recs, key=lambda r: r.get("last_used_at", ""))


def touch_job(repo: Path, run_id: str, now_dt: datetime | None = None, session: str | None = None) -> None:
    rec = records.load_record(repo, session) if session is not None else _job_record(repo, run_id)
    if not rec:
        return
    now_dt = now_dt or datetime.now(timezone.utc)
    if run_id not in rec.setdefault("jobs", []):
        rec["jobs"].append(run_id)
    rec["last_used_at"] = now_dt.isoformat()
    records.save_record(repo, rec)


def finish_job(repo: Path, run_id: str, now_dt: datetime | None = None, session: str | None = None) -> None:
    rec = records.load_record(repo, session) if session is not None else _job_record(repo, run_id)
    if not rec:
        return
    now_dt = now_dt or datetime.now(timezone.utc)
    rec["jobs"] = [j for j in rec.get("jobs", []) if j != run_id]
    rec["last_used_at"] = now_dt.isoformat()
    records.save_record(repo, rec)


def release(colab, repo: Path, reason: str = "manual", session: str | None = None, now_dt: datetime | None = None) -> dict:
    """Release one lease, by session. Without a session: the most
    recently used record — the historical single-lease behaviour
    in a world that usually holds one lease the operator means."""
    rec = records.load_record(repo, session)
    if not rec:
        return {"action": "no-lease"}
    # Release guard (lease-extension plan): re-read the record
    # immediately before stopping. An extension that landed after the
    # caller's read moves the on-disk deadline into the future, and
    # the extension wins — abort rather than stop a lease whose end
    # just moved.
    fresh = records.load_record(repo, rec["session"])
    if fresh is not None and fresh.get("deadline") and rec.get("deadline"):
        try:
            moved = foundation.parse_dt(fresh["deadline"]) > foundation.parse_dt(rec["deadline"])
        except ValueError:
            moved = False
        if moved:
            return {"action": "release-aborted", "reason": reason, "guard": "deadline-moved", "deadline": fresh["deadline"], "record": fresh}
    outcome = sessions.stop_session_safe(colab, rec["session"])
    if outcome == "stop-failed":
        # Keep the record: the session may still be billing, and the
        # reaper must keep seeing (and retrying) this lease rather than
        # forgetting a live assignment.
        return {"action": "release-failed", "reason": reason, "stop": outcome, "record_kept": True}
    spend.append_spend_segment(repo, rec, now_dt or datetime.now(timezone.utc))
    records.delete_record(repo, rec["session"])
    grants._note_envelope_lease_released(repo, fresh if fresh and fresh.get("envelope_id") else rec, reason)
    return {"action": "released", "reason": reason, "stop": outcome, "was": {k: rec.get(k) for k in ("session", "shape", "caller", "acquired_at", "deadline")}}


def ungrant(colab, repo: Path) -> dict:
    """Remove the grant and release the standing lease it sanctioned."""
    grants.clear_grant(repo)
    rec = grants.standing_record(repo)
    if rec is None:
        return {"action": "ungranted", "standing": {"action": "no-lease"}}
    rel = release(colab, repo, reason="ungrant", session=rec["session"])
    return {"action": "ungranted", "standing": rel}

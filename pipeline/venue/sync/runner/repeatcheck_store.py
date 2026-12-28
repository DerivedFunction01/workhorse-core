#!/usr/bin/env python3
"""Repeat-failure override grants: records in the
run-record store.

Split from repeatcheck along the store seam: an
override is a fact of the same class the record store
already carries, so it lives there — one record per
grant, written through records.write_record (the
store's one write layer), carrying kind
"repeat-override", the job, the fingerprint it admits,
the reason, granted_at, expires_at, and its standing
state — granted, then consumed, revoked, or expired
by a later write of the same record. No separate log
file exists for this surface. The full verb surface
over these records stands here: grant, find (the
standing grant a dispatch consumes), consume, revoke,
expire, and list.
"""

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from . import records_store
from .records import write_record


# --- override grants: records in the run-record store ---
#
# An override is a fact of the same class the record
# store already carries, so it lives there: one record
# per grant, written through records.write_record (the
# store's one write layer), carrying kind
# "repeat-override", the job, the fingerprint it
# admits, the reason, granted_at, expires_at, and its
# standing state — granted, then consumed, revoked, or
# expired by a later write of the same record. No
# separate log file exists for this surface.

OVERRIDE_KIND = "repeat-override"
OVERRIDE_STATES = ("granted", "consumed", "revoked", "expired")

_ID_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def _override_records(runs_dir) -> list:
    if records_store.backend() == "db":
        records = [rec for rec in records_store.iter_records()
                   if rec.get("kind") == OVERRIDE_KIND]
        records.sort(key=lambda r: (str(r.get("granted_at") or ""), str(r.get("run_id") or "")))
        return records
    records = []
    runs = Path(runs_dir)
    if not runs.exists():
        return records
    marker = f'"{OVERRIDE_KIND}"'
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
        if isinstance(rec, dict) and rec.get("kind") == OVERRIDE_KIND:
            records.append(rec)
    records.sort(key=lambda r: (str(r.get("granted_at") or ""), str(r.get("run_id") or "")))
    return records


def grant_override(
    runs_dir,
    *,
    job_name: str,
    fingerprint: str,
    reason: str,
    now=None,
    config=None,
    ttl_s=None,
    consumed=False,
) -> dict:
    """Grant one override as a record in the store:
    the job, the fingerprint it admits, the reason,
    and its expiry. A grant made by the admitting
    dispatch itself is born consumed (consumed=True)
    — the fire it admits is the one presenting it —
    and find_override never returns a consumed grant;
    a grant made on another surface (the CLI's grant
    verb) stands unconsumed until a dispatch consumes
    it, it is revoked, or it expires."""
    from .repeatcheck import config_from

    cfg = config_from({"repeat_refusal": config} if config is not None else None)
    now = time.time() if now is None else now
    granted = datetime.fromtimestamp(now, timezone.utc)
    ttl = ttl_s if isinstance(ttl_s, (int, float)) and ttl_s > 0 else cfg["override_ttl_s"]
    stamp = granted.strftime("%Y%m%dT%H%M%SZ")
    rec = {
        "run_id": f"repeat-override-{_ID_SAFE.sub('-', str(job_name))}-{stamp}-{os.getpid()}",
        "kind": OVERRIDE_KIND,
        "job": job_name,
        "fingerprint": fingerprint,
        "reason": reason,
        "granted_at": granted.isoformat(),
        "started_at": granted.isoformat(),
        "expires_at": now + ttl,
        "state": "consumed" if consumed else "granted",
    }
    if consumed:
        rec["consumed_at"] = granted.isoformat()
    write_record(rec, runs_dir)
    return rec


def find_override(
    runs_dir, *, job_name: str, fingerprint: str, now=None
) -> "dict | None":
    """An unexpired, unconsumed granted override for
    this job and fingerprint, or None — the latest
    such grant standing in the store."""
    now = time.time() if now is None else now
    found = None
    for rec in _override_records(runs_dir):
        if rec.get("state") != "granted":
            continue
        if rec.get("job") != job_name or rec.get("fingerprint") != fingerprint:
            continue
        if isinstance(rec.get("expires_at"), (int, float)) and rec["expires_at"] > now:
            found = rec
    return found


def _restamp(rec: dict, runs_dir, state: str, stamp_key: str, now: float) -> dict:
    rec["state"] = state
    rec[stamp_key] = datetime.fromtimestamp(now, timezone.utc).isoformat()
    write_record(rec, runs_dir)
    return rec


def mark_consumed(runs_dir, entry: dict, *, now=None) -> dict:
    """Consume a granted override: the same record,
    rewritten standing consumed, so the store holds
    the grant's whole life in one record."""
    now = time.time() if now is None else now
    return _restamp(entry, runs_dir, "consumed", "consumed_at", now)


def revoke_override(
    runs_dir, *, job_name=None, fingerprint=None, run_id=None, now=None
) -> "dict | None":
    """Revoke one outstanding (granted, unexpired)
    override, named by its record id or by job and
    fingerprint: the record rewritten standing
    revoked. None when no outstanding grant matches."""
    now = time.time() if now is None else now
    found = None
    for rec in _override_records(runs_dir):
        if rec.get("state") != "granted":
            continue
        if not (isinstance(rec.get("expires_at"), (int, float)) and rec["expires_at"] > now):
            continue
        if run_id is not None and rec.get("run_id") != run_id:
            continue
        if job_name is not None and rec.get("job") != job_name:
            continue
        if fingerprint is not None and rec.get("fingerprint") != fingerprint:
            continue
        found = rec
    if found is None:
        return None
    return _restamp(found, runs_dir, "revoked", "revoked_at", now)


def expire_overrides(runs_dir, *, now=None) -> list:
    """Expire every outstanding grant whose expiry has
    passed: each rewritten standing expired. Returns
    the records expired by this pass."""
    now = time.time() if now is None else now
    expired = []
    for rec in _override_records(runs_dir):
        if rec.get("state") != "granted":
            continue
        if isinstance(rec.get("expires_at"), (int, float)) and rec["expires_at"] <= now:
            expired.append(_restamp(rec, runs_dir, "expired", "expired_at", now))
    return expired


def list_overrides(runs_dir, *, now=None) -> list:
    """Every override grant in the store, oldest
    first, each with its effective status: a granted
    record past its expiry reads expired whether or
    not an expire pass has rewritten it yet."""
    now = time.time() if now is None else now
    out = []
    for rec in _override_records(runs_dir):
        status = rec.get("state")
        if (
            status == "granted"
            and isinstance(rec.get("expires_at"), (int, float))
            and rec["expires_at"] <= now
        ):
            status = "expired"
        out.append({**rec, "status": status})
    return out



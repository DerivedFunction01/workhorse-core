"""The gap overview's attention measures, split from
bin/gap-overview along the file's own seams; the bin
re-exports every name here.
"""

import json
import sqlite3
from .core import (parse_iso)


def _json_or_none(raw):
    try:
        return json.loads(raw) if raw else None
    except (TypeError, json.JSONDecodeError):
        return None


def _carried_ids(node, found):
    if isinstance(node, dict):
        for value in node.values():
            _carried_ids(value, found)
    elif isinstance(node, list):
        for value in node:
            _carried_ids(value, found)
    elif isinstance(node, str):
        found.add(node)


def _past_due_digest_items(items, digest, now):
    """Overview lines for open store items past their
    due_at that the digest assembly carries: the digest
    is the sweep's report-to-main surface, so a past-due
    item it does not carry earns no digest line."""
    carried = set()
    _carried_ids(digest, carried)
    lines = []
    for item in items:
        if item["archived"] or item["id"] not in carried:
            continue
        due = parse_iso(item["due_at"])
        if due is None or due >= now:
            continue
        record = item["record"] or {}
        lines.append(
            {
                "id": f"item:{item['id']}",
                "item": item["id"],
                "handle": record.get("handle"),
                "kind": record.get("kind"),
                "title": record.get("title"),
                "due_at": item["due_at"],
                "age_s": int((now - due).total_seconds()),
            }
        )
    return lines


def measure_attention(st, now):
    """The attention dataset in the workbench store as
    inputs of record: a direct read-only sqlite read of
    the minimal SCHEMA_V1 subset (items, handlers, kv,
    shapes — the shapes/kv forms of
    workrecord/lib/attention/constants.py), never the
    retired state file and with no JSON fallback. Waits
    and non-ok source health ride the kv table as flags;
    a missing or unreadable store is itself flagged,
    never a silent absence."""
    flagged = []
    try:
        conn = sqlite3.connect(
            f"file:{st['attention_db']}?mode=ro", uri=True
        )
        conn.row_factory = sqlite3.Row
        try:
            handlers = conn.execute(
                "SELECT COUNT(*) FROM handlers"
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT id, due_at, archived, record FROM items"
                " ORDER BY id"
            ).fetchall()
            kv = {
                row["key"]: _json_or_none(row["record"])
                for row in conn.execute("SELECT key, record FROM kv")
            }
            shape = conn.execute(
                "SELECT payload FROM shapes"
                " WHERE name = 'digest_assembly'"
            ).fetchone()
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        flagged.append(
            {
                "kind": "attention-store",
                "id": "attention:store-unreadable",
                "detail": {"path": str(st["attention_db"])},
            }
        )
        return {"present": False, "past_due_digest_items": 0}, flagged, []
    waits = kv.get("waits") or []
    if isinstance(waits, dict):
        waits = list(waits.values())
    for wait in waits:
        flagged.append(
            {
                "kind": "attention-wait",
                "id": f"wait:{wait.get('id') or wait.get('handle')}",
                "detail": wait,
            }
        )
    health = kv.get("source_health") or {}
    if isinstance(health, dict):
        for name, entry in health.items():
            status = (
                entry.get("status") if isinstance(entry, dict) else None
            )
            if status and status not in ("ok", "healthy", "live"):
                flagged.append(
                    {
                        "kind": "attention-source",
                        "id": f"source:{name}",
                        "detail": {"status": status},
                    }
                )
    items = [
        {
            "id": row["id"],
            "due_at": row["due_at"],
            "archived": bool(row["archived"]),
            "record": _json_or_none(row["record"]),
        }
        for row in rows
    ]
    digest = _json_or_none(bytes(shape["payload"])) if shape else None
    if isinstance(digest, dict) and isinstance(
        digest.get("payload"), dict
    ):
        digest = digest["payload"]
    past_due = (
        _past_due_digest_items(items, digest, now) if digest else []
    )
    summary = {
        "present": True,
        "handlers": handlers,
        "items_total": len(items),
        "items_open": sum(1 for i in items if not i["archived"]),
        "waits": len(waits),
        "past_due_digest_items": len(past_due),
    }
    return summary, flagged, past_due


REGISTER_READY_BOUND_S = 300  # one cadence: claimable, unclaimed past it
REGISTER_OPEN_STATES = ("ready", "claimed", "doing",
                        "blocked_verified", "deferred")


def measure_register(st, now):
    """The work register in the workbench store
    (register.db, read read-only; the schema subset of
    workrecord/lib/register/store.py): per-program
    counts and the two gap readings. A claimable row
    (state ready, every prereq done) unclaimed past one
    cadence flags register-ready-unclaimed — the gap
    the sweep actuates like IDLE; a claimed or doing
    row past its checkpoint due flags
    register-checkpoint-overdue for the stall path.
    The counts ride the coverage rows as
    register_open / register_ready / register_doing:
    open register rows are the doing-nothing
    denominator, so a program with open rows and no
    active worker scores idle instead of vanishing.
    A missing store is the register's boot state (the
    workbench service autoinits it on start): the
    summary reads absent and nothing flags. An existing
    but unreadable store is itself flagged, never a
    silent absence."""
    flagged = []
    if not st["register_db"].is_file():
        return {"present": False, "programmes": {}}, flagged, {}
    try:
        conn = sqlite3.connect(
            f"file:{st['register_db']}?mode=ro", uri=True
        )
        conn.row_factory = sqlite3.Row
        try:
            items = conn.execute(
                "SELECT id, programme, family, title, state,"
                " prereq_ids, claim_lane, checkpoint_due"
                " FROM items ORDER BY programme, id"
            ).fetchall()
            ready_since = {
                row["item_id"]: row["ts"]
                for row in conn.execute(
                    "SELECT item_id, MAX(ts) AS ts FROM events"
                    " WHERE kind IN ('created', 'ready')"
                    " GROUP BY item_id"
                )
            }
            slugs = [
                row["slug"]
                for row in conn.execute(
                    "SELECT slug FROM programmes ORDER BY slug"
                )
            ]
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        flagged.append(
            {
                "kind": "register-store",
                "id": "register:store-unreadable",
                "detail": {"path": str(st["register_db"])},
            }
        )
        return {"present": False, "programmes": {}}, flagged, {}
    done_ids = {row["id"] for row in items if row["state"] == "done"}
    counts = {}
    for slug in slugs:
        counts[slug] = {"open": 0, "ready": 0, "doing": 0,
                        "claimable": 0}
    for row in items:
        cov = counts.setdefault(
            row["programme"],
            {"open": 0, "ready": 0, "doing": 0, "claimable": 0},
        )
        state = row["state"]
        if state in REGISTER_OPEN_STATES:
            cov["open"] += 1
        if state == "ready":
            cov["ready"] += 1
            prereqs = json.loads(row["prereq_ids"] or "[]")
            if all(pid in done_ids for pid in prereqs):
                cov["claimable"] += 1
                since = parse_iso(ready_since.get(row["id"]))
                if since is not None:
                    age = int((now - since).total_seconds())
                    if age > REGISTER_READY_BOUND_S:
                        flagged.append(
                            {
                                "kind": "register-ready-unclaimed",
                                "id": f"register:{row['id']}",
                                "detail": {
                                    "programme": row["programme"],
                                    "family": row["family"],
                                    "title": row["title"],
                                    "age_s": age,
                                },
                            }
                        )
        if state in ("claimed", "doing"):
            cov["doing"] += 1
            due = parse_iso(row["checkpoint_due"])
            if due is not None and due < now:
                flagged.append(
                    {
                        "kind": "register-checkpoint-overdue",
                        "id": f"register:{row['id']}",
                        "detail": {
                            "programme": row["programme"],
                            "family": row["family"],
                            "title": row["title"],
                            "lane": row["claim_lane"],
                            "checkpoint_due": row["checkpoint_due"],
                            "age_s": int(
                                (now - due).total_seconds()),
                        },
                    }
                )
    coverage = {
        slug: {
            "register_open": cov["open"],
            "register_ready": cov["ready"],
            "register_doing": cov["doing"],
        }
        for slug, cov in counts.items()
    }
    summary = {"present": True, "programmes": counts}
    return summary, flagged, coverage



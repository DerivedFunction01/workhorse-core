"""Work-register writer and reads (work-register
plan §2.2/§2.3).

One mutation path: every write runs in one BEGIN
IMMEDIATE transaction through this module, validates
its transition against the state vocabulary, and
appends its audit event in the same transaction —
current state is the items row, never re-derived from
the events log.

States: ready, claimed, doing, blocked_verified, done,
deferred, dropped. `blocked_verified` requires a cited
owner message: the transition refuses without a
non-empty citation, mechanically.

Claim is an atomic compare-and-swap on state='ready'
with the prerequisite guard inside the same
transaction: two lanes claiming one row cannot both
win, and a row whose prereqs are not all `done` cannot
be claimed at all. Readiness is computed, not stored:
an item is `claimable` when its state is ready and
every prereq is done. Succession is the same
computation run at close time — when an item lands
`done`, each dependent that becomes claimable in that
moment gains a `ready` audit event in the same
transaction, so the flip is on the record without a
stored pre-ready state the vocabulary does not carry.
"""
import json
import uuid

from .store import RegisterError, _tx, connect, dump_detail, stamp

STATES = ("ready", "claimed", "doing", "blocked_verified",
          "done", "deferred", "dropped")
OPEN_STATES = ("ready", "claimed", "doing", "blocked_verified",
               "deferred")
TERMINAL_STATES = ("done", "dropped")

# The validated transition table. Claim and checkpoint
# have their own verbs (the CAS and the due-stamp ride
# them); every other move goes through transition().
TRANSITIONS = {
    "ready": {"deferred", "dropped"},
    "claimed": {"ready", "blocked_verified", "done", "dropped"},
    "doing": {"blocked_verified", "done", "dropped"},
    "blocked_verified": {"ready", "dropped"},
    "deferred": {"ready", "dropped"},
    "done": set(),
    "dropped": set(),
}


def _row_item(conn, item_id):
    row = conn.execute(
        "SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise RegisterError(404, f"no such register item: {item_id}")
    return row


def _prereq_states(conn, prereq_ids):
    states = {}
    for pid in prereq_ids:
        row = conn.execute(
            "SELECT state FROM items WHERE id = ?", (pid,)).fetchone()
        states[pid] = row["state"] if row else None
    return states


def _claimable(conn, row):
    if row["state"] != "ready":
        return False
    prereqs = json.loads(row["prereq_ids"])
    if not prereqs:
        return True
    states = _prereq_states(conn, prereqs)
    return all(states.get(pid) == "done" for pid in prereqs)


def _item_view(conn, row):
    item = dict(row)
    item["prereq_ids"] = json.loads(row["prereq_ids"])
    item["claimable"] = _claimable(conn, row)
    return item


def _event(conn, item_id, kind, actor, detail=None):
    conn.execute(
        "INSERT INTO events (item_id, ts, kind, actor, detail)"
        " VALUES (?, ?, ?, ?, ?)",
        (item_id, stamp(), kind, actor or "", dump_detail(detail)))


def ensure_programme(db_path, slug, actor=""):
    """A program's register space (plan §2.5): created
    on first discovery, idempotent — the space existing
    is a row in programs, and every write path ensures
    its own program before writing under it."""
    if not slug:
        raise RegisterError(400, "programme slug is required")
    conn = connect(db_path)
    try:
        with _tx(conn):
            conn.execute(
                "INSERT OR IGNORE INTO programmes (slug, discovered_at)"
                " VALUES (?, ?)", (slug, stamp()))
            row = conn.execute(
                "SELECT * FROM programmes WHERE slug = ?",
                (slug,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def create_item(db_path, payload, actor=""):
    """Create one item in `ready`. An explicit id is
    honoured (the seeding form, R-CORPUS-1 and kin) and
    refuses on collision; without one the writer mints
    reg-<uuid8>. Prereqs must name existing items."""
    programme = payload.get("programme")
    title = payload.get("title")
    if not programme:
        raise RegisterError(400, "programme is required")
    if not title:
        raise RegisterError(400, "title is required")
    prereq_ids = payload.get("prereq_ids") or []
    if not isinstance(prereq_ids, list) or \
            not all(isinstance(p, str) for p in prereq_ids):
        raise RegisterError(400, "prereq_ids must be a list of item ids")
    item_id = payload.get("id") or f"reg-{uuid.uuid4().hex[:8]}"
    conn = connect(db_path)
    try:
        with _tx(conn):
            conn.execute(
                "INSERT OR IGNORE INTO programmes (slug, discovered_at)"
                " VALUES (?, ?)", (programme, stamp()))
            states = _prereq_states(conn, prereq_ids)
            missing = [p for p in prereq_ids if states.get(p) is None]
            if missing:
                raise RegisterError(
                    400, f"prereq items do not exist: {', '.join(missing)}")
            exists = conn.execute(
                "SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone()
            if exists:
                raise RegisterError(409, f"register item exists: {item_id}")
            now = stamp()
            conn.execute(
                "INSERT INTO items (id, programme, family, title, state,"
                " prereq_ids, expected_output, evidence_ref, source_ref,"
                " created_at) VALUES (?, ?, ?, ?, 'ready', ?, ?, ?, ?, ?)",
                (item_id, programme, payload.get("family") or "", title,
                 json.dumps(prereq_ids),
                 payload.get("expected_output") or "",
                 payload.get("evidence_ref"),
                 payload.get("source_ref"), now))
            for pid in prereq_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO item_prereqs"
                    " (item_id, prereq_id) VALUES (?, ?)",
                    (item_id, pid))
            _event(conn, item_id, "created", actor, {
                "programme": programme,
                "prereq_ids": prereq_ids,
                "source_ref": payload.get("source_ref"),
            })
            return _item_view(conn, _row_item(conn, item_id))
    finally:
        conn.close()


def claim(db_path, item_id, lane, actor="", checkpoint_due=None):
    """The claim CAS: one winner per row. Refuses 409
    when the row is not ready or its prereqs are unmet —
    the loser of a race and the early lane read the same
    refusal."""
    if not lane:
        raise RegisterError(400, "claim requires a lane")
    conn = connect(db_path)
    try:
        with _tx(conn):
            row = _row_item(conn, item_id)
            if row["state"] != "ready":
                raise RegisterError(
                    409, f"item {item_id} is {row['state']}, not ready")
            if not _claimable(conn, row):
                raise RegisterError(
                    409, f"item {item_id} has unfinished prereqs")
            cur = conn.execute(
                "UPDATE items SET state = 'claimed', claim_lane = ?,"
                " claimed_at = ?, checkpoint_due = ?,"
                " version = version + 1"
                " WHERE id = ? AND state = 'ready'",
                (lane, stamp(), checkpoint_due, item_id))
            if cur.rowcount != 1:
                raise RegisterError(409, f"item {item_id} claim lost")
            _event(conn, item_id, "claimed", actor,
                   {"lane": lane, "checkpoint_due": checkpoint_due})
            return _item_view(conn, _row_item(conn, item_id))
    finally:
        conn.close()


def checkpoint(db_path, item_id, actor="", checkpoint_due=None,
               note=None):
    """A claimed lane's heartbeat: claimed -> doing, or
    a doing row's due refreshed. Only the claiming lane's
    rows move; a checkpoint on any other state refuses."""
    conn = connect(db_path)
    try:
        with _tx(conn):
            row = _row_item(conn, item_id)
            if row["state"] not in ("claimed", "doing"):
                raise RegisterError(
                    409, f"item {item_id} is {row['state']};"
                    " checkpoint needs claimed or doing")
            conn.execute(
                "UPDATE items SET state = 'doing', checkpoint_due = ?,"
                " version = version + 1 WHERE id = ?",
                (checkpoint_due, item_id))
            _event(conn, item_id, "checkpoint", actor,
                   {"checkpoint_due": checkpoint_due, "note": note})
            return _item_view(conn, _row_item(conn, item_id))
    finally:
        conn.close()


def transition(db_path, item_id, to_state, actor="", citation=None,
               evidence_ref=None, detail=None):
    """A validated lifecycle move (see TRANSITIONS).
    blocked_verified requires `citation` — the cited
    owner message, presence-checked here, carried on
    the audit event. done stamps closed_at and runs
    succession in the same transaction."""
    if to_state not in STATES:
        raise RegisterError(400, f"unknown state: {to_state}")
    if to_state == "blocked_verified" and not (citation or "").strip():
        raise RegisterError(
            400, "blocked_verified requires a cited owner message")
    conn = connect(db_path)
    try:
        with _tx(conn):
            row = _row_item(conn, item_id)
            if to_state not in TRANSITIONS[row["state"]]:
                raise RegisterError(
                    409, f"item {item_id}: {row['state']} -> {to_state}"
                    " is not a valid transition")
            closed_at = stamp() if to_state in TERMINAL_STATES else None
            conn.execute(
                "UPDATE items SET state = ?, closed_at = ?,"
                " evidence_ref = COALESCE(?, evidence_ref),"
                " version = version + 1 WHERE id = ?",
                (to_state, closed_at, evidence_ref, item_id))
            event_detail = dict(detail or {})
            if citation:
                event_detail["citation"] = citation
            if evidence_ref:
                event_detail["evidence_ref"] = evidence_ref
            _event(conn, item_id, to_state, actor, event_detail)
            if to_state == "done":
                _succession(conn, item_id, actor)
            return _item_view(conn, _row_item(conn, item_id))
    finally:
        conn.close()


def _succession(conn, done_id, actor):
    """Dependents of the just-closed item whose prereqs
    are now all done gain their `ready` audit event —
    the flip, recorded in the closing transaction."""
    rows = conn.execute(
        "SELECT i.* FROM items i"
        " JOIN item_prereqs p ON p.item_id = i.id"
        " WHERE p.prereq_id = ? AND i.state = 'ready'"
        " ORDER BY i.rowid", (done_id,))
    for row in rows:
        if _claimable(conn, row):
            _event(conn, row["id"], "ready", actor,
                   {"unchained_by": done_id})


def get_item(db_path, item_id):
    conn = connect(db_path)
    try:
        return _item_view(conn, _row_item(conn, item_id))
    finally:
        conn.close()


def list_items(db_path, programme=None, state=None, limit=None):
    if limit is not None and limit < 0:
        raise RegisterError(400, "limit must be non-negative")
    conn = connect(db_path)
    try:
        query = "SELECT * FROM items"
        clauses, args = [], []
        if programme:
            clauses.append("programme = ?")
            args.append(programme)
        if state:
            clauses.append("state = ?")
            args.append(state)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at, id"
        if limit is not None:
            query += " LIMIT ?"
            args.append(limit)
        return [_item_view(conn, row)
                for row in conn.execute(query, args)]
    finally:
        conn.close()


def list_events(db_path, item_id):
    conn = connect(db_path)
    try:
        _row_item(conn, item_id)
        rows = conn.execute(
            "SELECT * FROM events WHERE item_id = ? ORDER BY id",
            (item_id,)).fetchall()
        events = []
        for row in rows:
            event = dict(row)
            event["detail"] = json.loads(row["detail"])
            events.append(event)
        return events
    finally:
        conn.close()


def list_programmes(db_path):
    """Every discovered program with its register
    counts (open / ready / doing headline + the full
    state split) — the roll-up read S7 prints and the
    denominator source S3 measures against. A program
    with no rows yet counts zero; it does not vanish."""
    conn = connect(db_path)
    try:
        programmes = []
        for row in conn.execute(
                "SELECT * FROM programmes ORDER BY slug"):
            counts = {state: 0 for state in STATES}
            for crow in conn.execute(
                    "SELECT state, COUNT(*) AS n FROM items"
                    " WHERE programme = ? GROUP BY state",
                    (row["slug"],)):
                counts[crow["state"]] = crow["n"]
            programmes.append({
                "slug": row["slug"],
                "discovered_at": row["discovered_at"],
                "counts": counts,
                "open": sum(counts[s] for s in OPEN_STATES),
                "ready": counts["ready"],
                "doing": counts["claimed"] + counts["doing"],
            })
        return programmes
    finally:
        conn.close()

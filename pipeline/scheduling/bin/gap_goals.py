"""The goal face for bin/gap-overview: open work the
armed-todo measure cannot see, in its two forms.

The first form stands in the work record's own armed
rows. A row is written when a todo declares a progress
cadence, whatever its status; the overview's todo
measure counts every row as armed coverage and then
reads only the rows in status "doing" — so a todo that
was registered and never started (status "todo") reads
as staffed coverage on every pass while no cadence,
stall, or idle determination ever touches it. Its stop
line, if it declares one, is likewise intake only on a
doing row today. This face reads the non-doing rows:
a registered todo past one cadence interval since it
armed, with no stop line declared, is unarmed open
work — open, named, and standing under no lane. A row
whose todo file declares a stop is not unarmed: its
stop joins the pass's declared-stop intake here, in
the same entry shape the doing rows produce.

The second form stands in the goal-record store (the
work record's contract-11 store, state/goals.json):
a goal record whose latest post is not terminal
carries open work in its own record — the post's
ongoing list (named phases, steps, owed acts), a
standing owner_waiting declaration, or, before any
post, the contract itself. Nothing stands under that
work unless a row the record's own refs name is live:
an armed todo in status "doing", or a register row in
a claimed or doing state, under the goal's project.
A goal carrying open work with nothing standing under
it is unarmed open work in the overview's coverage,
flagged once its last activity ages past two missed
intervals at the record's own ping cadence — the
store's own stall derivation (lib/writes/goals.py's
goal-check bound). A goal whose latest post declares
a blocked or parked state stands visible in the face
with that state named and is not flagged: a declared
state is reported work, verdicted by its own class,
not invisible work. A missing store is the store's
boot state and reads as an honest absence; an existing
store that does not parse is itself flagged, never a
silent absence (the register leg's rule).

The face is a composition over the same stores the
pass already reads, plus the goal store: it re-reads
the armed directory and the register's item states
for the standing-under join, and reads the goal store
directly. It writes nothing.
"""

import json
import sqlite3
from pathlib import Path

TERMINAL_POST_CODES = ("DONE", "CLOSED")
DECLARED_POST_CODES = ("BLOCKED-OWNER", "BLOCKED-HARD", "PARKED")
STALL_MISSED_CHECKS = 2
REGISTER_LIVE_STATES = ("claimed", "doing")


def _item_name(item):
    """One ongoing entry's name: the string itself, or
    a mapping's first naming field."""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("name", "title", "handle", "id"):
            if item.get(key):
                return str(item[key])
    return None


def _ref_ids(record):
    """Every todo/register id the record's posts name
    in their contract-03 refs (a refs mapping's
    todo_ids, or a refs list's entries)."""
    ids = set()
    for post in record.get("posts") or []:
        refs = post.get("refs")
        if isinstance(refs, dict):
            for tid in refs.get("todo_ids") or []:
                ids.add(str(tid))
        elif isinstance(refs, list):
            for entry in refs:
                if isinstance(entry, str):
                    ids.add(entry)
                elif isinstance(entry, dict):
                    for key in ("todo_id", "todo", "id"):
                        if entry.get(key):
                            ids.add(str(entry[key]))
    return ids


def _owner_waiting(record):
    """The sticky owner_waiting declaration as it
    stands after the record's posts, in order: a post
    carrying the field replaces it, a terminal post
    clears it (the writer's rule, read back)."""
    waiting = None
    for post in record.get("posts") or []:
        if "owner_waiting" in post:
            waiting = post.get("owner_waiting")
        if post.get("status_code") in TERMINAL_POST_CODES:
            waiting = None
    return waiting


def _register_states(register_db):
    """Register item id -> state, read read-only; an
    absent or unreadable store names no rows (the
    register leg itself flags an unreadable store)."""
    states = {}
    if not register_db or not Path(register_db).is_file():
        return states
    try:
        conn = sqlite3.connect(
            f"file:{register_db}?mode=ro", uri=True
        )
        try:
            for item_id, state in conn.execute(
                "SELECT id, state FROM items"
            ):
                states[item_id] = state
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        return {}
    return states


def face(st, now, parse_iso, todo_measure, roots):
    """(summary, flagged, stops, coverage, entries).

    summary: the goal store's face {present, records,
    active, unarmed, declared, armed_not_started}.
    flagged: the unarmed determinations, in the pass's
    flagged-entry form. stops: declared-stop intake
    from non-doing armed rows, in measure_todos' entry
    shape. coverage: programme -> {unarmed_open,
    goals_active, goals_unarmed}. entries: every
    unarmed or declared open-work line, flagged or
    standing inside its first bound."""
    flagged = []
    stops = []
    entries = []
    coverage = {}

    def cov(programme):
        return coverage.setdefault(
            programme,
            {"unarmed_open": 0, "goals_active": 0,
             "goals_unarmed": 0},
        )

    # The armed rows, read once for both legs.
    rows = []
    armed_dir = st["armed"]
    if armed_dir.is_dir():
        for path in sorted(armed_dir.glob("*.json")):
            try:
                row = json.loads(
                    path.read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(row, dict):
                rows.append(row)
    doing_keys = {
        (row.get("project"), row.get("todo"))
        for row in rows
        if row.get("status") == "doing"
    }
    register_states = _register_states(st["register_db"])

    # Leg A: armed rows that never started.
    armed_not_started = 0
    for row in rows:
        status = row.get("status")
        if status in ("doing", "done", "complete",
                      "completed", "closed", "blocked"):
            continue
        programme = row.get("programme") or row.get("project") or "?"
        project = row.get("project")
        root = roots.get(project or "")
        todo_path = None
        if root:
            todo_path = (
                Path(root)
                / ".plans"
                / (row.get("bundle") or "")
                / "todos"
                / f"{row.get('todo')}.md"
            )
        _tstatus, _newest, stop = (
            todo_measure(todo_path)
            if todo_path
            else (None, None, None)
        )
        item_id = f"todo:{project}:{row.get('todo')}"
        if stop:
            parsed = None
            try:
                parsed = json.loads(stop)
            except json.JSONDecodeError:
                parsed = None
            stops.append(
                {
                    "id": item_id,
                    "programme": programme,
                    "stop": parsed,
                    "stop_raw_present": parsed is None,
                }
            )
            continue
        armed_not_started += 1
        cov(programme)["unarmed_open"] += 1
        armed_at = parse_iso(row.get("armed_at"))
        cadence_s = int(row.get("cadence_minutes") or 15) * 60
        age_s = (
            int((now - armed_at).total_seconds())
            if armed_at
            else None
        )
        entry = {
            "kind": "unarmed-open-work",
            "source": "armed-row",
            "id": item_id,
            "programme": programme,
            "project": project,
            "todo": row.get("todo"),
            "title": row.get("title"),
            "armed_at": row.get("armed_at"),
            "age_s": age_s,
            "bound_s": cadence_s,
            "flagged": age_s is not None and age_s > cadence_s,
        }
        entries.append(entry)
        if entry["flagged"]:
            flagged.append(entry)

    # Leg B: the goal-record store.
    summary = {
        "present": False,
        "records": 0,
        "active": 0,
        "unarmed": 0,
        "declared": 0,
        "armed_not_started": armed_not_started,
    }
    goals_path = st["goals"]
    if goals_path.is_file():
        records = None
        try:
            data = json.loads(
                goals_path.read_text(encoding="utf-8")
            )
            if isinstance(data, dict) and isinstance(
                data.get("goals"), list
            ):
                records = data["goals"]
        except (OSError, json.JSONDecodeError):
            records = None
        if records is None:
            flagged.append(
                {
                    "kind": "goal-store",
                    "id": "goal:store-unreadable",
                    "detail": {"path": str(goals_path)},
                }
            )
        else:
            summary["present"] = True
            summary["records"] = len(records)
            for record in records:
                if not isinstance(record, dict):
                    continue
                posts = record.get("posts") or []
                latest = posts[-1] if posts else None
                code = (
                    latest.get("status_code") if latest else None
                )
                if code in TERMINAL_POST_CODES:
                    continue
                programme = record.get("project") or "?"
                summary["active"] += 1
                cov(programme)["goals_active"] += 1
                open_items = []
                if latest:
                    for item in latest.get("ongoing") or []:
                        name = _item_name(item)
                        if name:
                            open_items.append(name)
                waiting = _owner_waiting(record)
                if waiting and waiting.get("label"):
                    open_items.append(waiting["label"])
                if not posts:
                    contract = record.get("contract") or {}
                    objective = contract.get("objective")
                    if objective:
                        open_items.append(objective)
                if code in DECLARED_POST_CODES:
                    summary["declared"] += 1
                    entries.append(
                        {
                            "kind": "goal-open-work",
                            "source": "goal-store",
                            "id": f"goal:{record.get('slug')}",
                            "programme": programme,
                            "title": record.get("title"),
                            "declared": code,
                            "open_items": open_items,
                            "flagged": False,
                        }
                    )
                    continue
                if not open_items:
                    continue
                refs = _ref_ids(record)
                standing = any(
                    (record.get("project"), tid) in doing_keys
                    or register_states.get(tid)
                    in REGISTER_LIVE_STATES
                    for tid in refs
                )
                if standing:
                    continue
                summary["unarmed"] += 1
                cov(programme)["unarmed_open"] += 1
                cov(programme)["goals_unarmed"] += 1
                activity = None
                if latest:
                    activity = parse_iso(latest.get("posted_at"))
                if activity is None:
                    activity = parse_iso(record.get("created_at"))
                ping = record.get("ping") or {}
                cadence_s = (
                    int(ping.get("cadence_minutes") or 15)
                    * 60
                )
                bound_s = cadence_s * STALL_MISSED_CHECKS
                age_s = (
                    int((now - activity).total_seconds())
                    if activity
                    else None
                )
                entry = {
                    "kind": "unarmed-open-work",
                    "source": "goal-store",
                    "id": f"goal:{record.get('slug')}",
                    "programme": programme,
                    "title": record.get("title"),
                    "open_items": open_items,
                    "owner_waiting": waiting,
                    "age_s": age_s,
                    "bound_s": bound_s,
                    "flagged": (
                        age_s is not None and age_s > bound_s
                    ),
                }
                entries.append(entry)
                if entry["flagged"]:
                    flagged.append(entry)
    entries.sort(key=lambda e: e["id"])
    return summary, flagged, stops, coverage, entries

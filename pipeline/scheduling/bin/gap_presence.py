"""The owner-presence face of the gap overview (the
presence-toggle plan, S7): the sweep prices the owner's
presence from the same state the UI shows — the
presence record in the attention store, evaluated by
the attention read model itself
(services/reads/labels.presence_view over the record
and its store stamp), never a second evaluation here.

The face is {mode, basis, until, window}. None when
the store is unreadable — measure_attention flags that
store in the same pass, so the absence is never
silent. A store with no presence row yet evaluates
the default record, as the serve's assembly does.
"""

import json
import sqlite3
import sys

_DEFAULT = {"mode": "active", "expires_at": None, "expectation": ""}


def _payload(row):
    if row is None:
        return None
    payload = row["payload"]
    if isinstance(payload, (bytes, bytearray)):
        payload = bytes(payload).decode("utf-8")
    parsed = json.loads(payload) if payload else None
    return parsed if isinstance(parsed, dict) else None


def _view(db_path, now, pipeline_root):
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT payload, stored_at FROM shapes WHERE name = 'presence'"
        ).fetchone()
        window_row = conn.execute(
            "SELECT payload, stored_at FROM shapes WHERE name = 'presence_window'"
        ).fetchone()
    finally:
        conn.close()
    record = dict(_DEFAULT)
    declared_at = None
    if row is not None:
        parsed = _payload(row)
        if parsed is not None:
            record.update(parsed)
        declared_at = row["stored_at"]
    if str(pipeline_root) not in sys.path:
        sys.path.insert(0, str(pipeline_root))
    from attention.services.reads import labels

    state = {"presence": record, "presence_declared_at": declared_at}
    window = _payload(window_row)
    if window is not None:
        state["presence_window"] = window
    return labels.presence_view(state, now)


def face(db_path, now, pipeline_root):
    try:
        view = _view(db_path, now, pipeline_root)
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        return None
    return {
        "mode": view["mode"],
        "basis": view["basis"],
        "until": view["until"],
        "window": view["window"],
    }


def expected_waiting(presence_face, past_due_count):
    """The past-due owner items that stand as
    expected-waiting: while the owner stands away or in
    focus (focus counts as away), approval cards are not
    expected to be answered — an unanswered card is the
    expected state, never a non-response, a stall, or an
    escalation basis, and the count rides the summary so
    the sweep's measures price it. While the owner
    stands active, or the face is unreadable, none do.
    Agent-clearable work is never priced here: the
    sweeper's verdicts on agent-clearable classes stand
    regardless of the owner's presence."""
    if not presence_face:
        return 0
    if presence_face.get("mode") in ("away", "focus"):
        return past_due_count
    return 0


def pending_session_demand(venue_var):
    """1 when a session demand stands unmet in the venue
    var (the lease-request record: a new Colab session
    awaiting the owner's approval), else 0. A session
    approval pending during an away window stands in
    the same expected-waiting class as an approval card
    (expected_waiting prices it); placement meanwhile
    rides the venues already up, and the away state
    never stops, pauses, or reaps a standing session."""
    try:
        data = json.loads(
            (venue_var / "lease-request.json").read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return 0
    return 1 if isinstance(data, dict) and data.get("requested_at") else 0

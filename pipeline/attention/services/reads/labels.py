"""Read-model labels: the label registries and the small
read helpers (handler maps, digest prefs, presence) —
split from model.py along the label seam;
attention.services.reads.model re-exports this surface.
"""

from __future__ import annotations

from datetime import datetime

from attention.domain import attention as dom
from attention.settings import Settings

CONTRACT = "api/1"

KIND_LABELS = {
    "decision": "Decision",
    "action": "Action",
    "defect": "Defect",
    "approval": "Approval",
    "fyi": "FYI",
}
TIER_LABELS = {
    "breakthrough": "Breakthrough",
    "due_today": "Due today",
    "digest": "Digest",
    "fyi": "FYI",
}
BAND_LABELS = {
    "breakthrough": "Breakthrough",
    "due_today": "Due today",
    "needs_decision": "Needs a decision",
    "waiting": "Waiting on agents",
    "fyi": "FYI",
}
DECISION_LABELS = {
    "auto_applied": "Auto-applied",
    "surface": "Surfaced",
    "pending": "Held pending",
    "held": "Held",
    "post": "Posted",
    "posted": "Posted",
    "fallthrough": "Fell through",
}
OUTCOME_LABELS = {
    "recorded": "Recorded",
    "deduped": "Held — facts unchanged",
    "cooldown": "Held — cooldown",
    "max_posts": "Held — max posts",
    "no_template": "Held — no template",
}
BAND_ORDER = ("breakthrough", "due_today", "needs_decision", "waiting", "fyi")
MODE_LABELS = {"active": "Active", "focus": "Focus", "away": "Away"}
PROVENANCE_LABELS = {
    "commission": "Owner commission",
    "offer": "Agent offer — awaiting your tap",
}
DIGEST_OWNER_LABELS = {
    "owner": "Waiting on you",
    "lane": "Back with the lane",
    "self": "Poster closeout",
}


def status_label(state: dict, code: str) -> str:
    """A status code's display label from the registry —
    every surface renders the label, never the raw code."""
    for entry in state.get("status_codes") or dom.default_status_codes():
        if entry["code"] == code:
            return entry["label"]
    return code


def freshness_verdict_label(state: dict, code: str) -> str:
    """A freshness verdict's display label from the
    registry — every surface renders the label, never
    the raw code."""
    for entry in dom.freshness_registry(state)["verdicts"]:
        if entry["code"] == code:
            return entry["label"]
    return code


def freshness_binding_label(state: dict, code: str) -> str:
    """A freshness binding state's display label, from
    the same registry."""
    for entry in dom.freshness_registry(state)["binding_states"]:
        if entry["code"] == code:
            return entry["label"]
    return code


def freshness_cause_label(state: dict, cause: str | None) -> str | None:
    """A retirement cause's display label: the fixed
    codes read from the registry; the parameterized
    superseded-by form composes its successor's handle
    onto the registry's prefix label."""
    if not cause:
        return None
    if cause.startswith(dom.FRESHNESS_CAUSE_PREFIX):
        successor = cause[len(dom.FRESHNESS_CAUSE_PREFIX) :].strip()
        for entry in dom.freshness_registry(state)["causes"]:
            if entry["code"] == "superseded-by":
                return f"{entry['label']} {successor}"
        return cause
    for entry in dom.freshness_registry(state)["causes"]:
        if entry["code"] == cause:
            return entry["label"]
    return cause


def class_label(name: str) -> str:
    """A wait class's display name (classes carry no label
    field; the name title-cased is the display form)."""
    text = name.replace("_", " ")
    return text[:1].upper() + text[1:]


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


def _kind_label(state: dict, kind: str) -> str:
    for entry in state.get("item_kinds", []):
        if entry["kind"] == kind:
            return entry["label"]
    return KIND_LABELS.get(kind, kind)


def handler_map(state: dict) -> dict:
    return {h["handle"]: h for h in state["handlers"]}


def digest_window_times(state: dict, settings: Settings) -> list:
    """The digest window times in force: the owner's own
    times from the digest prefs when they set them
    (set_digest_prefs' window_times), else the settings
    times. The times are wall times in digest_window_tz."""
    stored = (state.get("digest_prefs") or {}).get("window_times")
    if stored:
        return list(stored)
    return list(settings.digest_windows)


def digest_window_tz(state: dict):
    """The timezone the window times are wall times in:
    the owner's, stored with their times (window_tz);
    None when the owner never set times — the settings
    form then reads them in the server's frame, as
    before."""
    name = (state.get("digest_prefs") or {}).get("window_tz")
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - a stored bad name reads as unset
        return None


def digest_windows(state: dict, settings: Settings) -> list:
    """The digest windows in force (AC-8): the configured
    times minus any the owner switched off on state
    (digest_prefs — the digest page's and the shell
    Settings row's write). One home: the digest's next_at,
    the glance clock, and the snooze "next digest" time
    all read windows through here, so a disabled window
    disappears from every surface at once."""
    prefs = (state.get("digest_prefs") or {}).get("windows") or {}
    return [t for t in digest_window_times(state, settings) if prefs.get(t, True)]


def digest_include(state: dict) -> dict:
    """The digest include flags in force (AC-8): stored
    prefs over the all-on default."""
    stored = (state.get("digest_prefs") or {}).get("include") or {}
    return {key: stored.get(key, True) for key in ("decisions", "waiting", "fyi")}


def handler_presentation(handler: dict) -> dict:
    """A handler's presentation pair, defaulted at read
    (AC-12): registration writes color_slot/icon with the
    defaults below (writes.register_handler), but a record
    that reaches state without passing registration — a
    hand-edited or partially migrated store — must not
    KeyError the reads that serve it (item views, the
    glance dots, the registries list). This is the one
    home for the read-side defaults; they mirror the
    registration defaults exactly."""
    return {
        "color_slot": handler.get("color_slot", 1),
        "icon": handler.get("icon", "dot"),
    }


def handler_order(state: dict) -> dict:
    return {h["handle"]: i for i, h in enumerate(state["handlers"])}


def _presence_expiry(state: dict) -> datetime | None:
    expires = state["presence"].get("expires_at")
    if isinstance(expires, str):
        return datetime.fromisoformat(expires)
    return expires


def _declared_at(state: dict) -> datetime | None:
    """The declaration instant the serve seam carried in
    (the store's own stamp for the record); a state with
    no stamp declares nothing datable."""
    stamp = state.get("presence_declared_at")
    if isinstance(stamp, str):
        return datetime.fromisoformat(stamp)
    return stamp


def _presence_window(state: dict):
    """The presence window in force: the stored
    presence_window record (the owner's instance data —
    its wall times and zone) over the domain defaults."""
    return dom.resolve_window(state.get("presence_window"))


def _evaluation(state: dict, now: datetime):
    """(mode, basis, until, expires_at, expectation) —
    the one presence evaluation (domain.presence): a
    standing declaration wins; where none stands, the
    schedule decides, and no part of a lapsed
    declaration — its stale expiry, the expectation it
    carried — keeps serving."""
    presence = state["presence"]
    window = _presence_window(state)
    expiry = dom.declaration_expiry(
        presence["mode"], _presence_expiry(state), _declared_at(state), window
    )
    if expiry is not None and now < expiry:
        return (
            presence["mode"],
            "manual",
            expiry,
            expiry,
            presence.get("expectation", ""),
        )
    return (
        dom.schedule_mode(now, window),
        "schedule",
        dom.next_boundary(now, window),
        None,
        "",
    )


def effective_mode(state: dict, now: datetime) -> str:
    """The served presence mode: a standing declaration's
    mode, else the schedule's — away inside the standing
    window, active outside it."""
    return _evaluation(state, now)[0]


def presence_view(state: dict, now: datetime) -> dict:
    mode, basis, until, expires_at, expectation = _evaluation(state, now)
    return {
        "mode": mode,
        "mode_label": MODE_LABELS[mode],
        "basis": basis,
        "expires_at": _iso(expires_at) if expires_at else None,
        "until": _iso(until),
        "window": dom.window_view(_presence_window(state)),
        "expectation": expectation,
    }

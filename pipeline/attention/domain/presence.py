"""The presence schedule: the standing daily rhythm the
owner's active/away state follows when no manual
declaration stands, and the rule for how long a manual
declaration stands.

The schedule is a list of away windows a day — the
general form, never a single hardcoded pair. The
configured windows are 00:00 to 09:00 and 12:00 to
22:00: away through the night and through the midday
stretch, active 09:00 to 12:00 and 22:00 to midnight.
The frame the wall times read in is the owner's own
zone, and the zone's name is the owner's instance
data: it rides the serving state (the presence_window
record the store carries, provisioned with the
deployment), never this module. Absent a stored zone
the windows read in the evaluating instant's own
frame, the same fallback the digest windows use. The
schedule yields active and away only; focus is a
manual state and is never scheduled.

A manual declaration stands on its own terms:

- an explicit expiry stands until that instant, in
  either direction (an away declared until 09:00 stands
  through the morning; an active declared until 14:00
  stands through the midday window opening);
- a no-expiry focus or away declaration stands until
  the next schedule boundary after the instant it was
  declared (the store's stamp for the record, carried
  into the assembled state by the serving seam);
- a no-expiry active declaration is a return to the
  schedule, effective immediately: it never stands.

Evaluation is read-time and never writes: a declaration
that no longer stands is simply not served, exactly as
an expired one was before the schedule existed.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

# The configured away windows (the digest windows'
# form: a settings-class constant, one home, here).
DEFAULT_WINDOWS = ((time(0, 0), time(9, 0)), (time(12, 0), time(22, 0)))


def _parse_hhmm(text):
    """A stored "HH:MM" wall time; None on any bad shape."""
    try:
        hh, mm = str(text).split(":")
        return time(int(hh), int(mm))
    except (TypeError, ValueError):
        return None


def _parse_windows(spec) -> tuple:
    """The stored window list over the defaults: a
    "windows" list of {start, end} pairs (a lone
    {start, end} record reads as a one-window list);
    pairs with bad shapes or no positive span drop, and
    an empty result falls back to the defaults."""
    raw = (spec or {}).get("windows")
    if raw is None and (spec or {}).get("start") is not None:
        raw = [spec]
    out = []
    for entry in raw or []:
        if not isinstance(entry, dict):
            continue
        start = _parse_hhmm(entry.get("start"))
        end = _parse_hhmm(entry.get("end"))
        if start is not None and end is not None and start < end:
            out.append((start, end))
    out.sort()
    return tuple(out) if out else DEFAULT_WINDOWS


def resolve_window(spec) -> tuple[tuple, tzinfo | None]:
    """The schedule in force from the stored
    presence_window record ({windows, tz} — every field
    optional): the stored windows over this module's
    defaults, and the stored zone by name (a bad name
    reads as unset, the digest_window_tz discipline)."""
    spec = spec or {}
    tz = None
    name = spec.get("tz")
    if name:
        try:
            tz = ZoneInfo(str(name))
        except Exception:  # noqa: BLE001 - a stored bad name reads as unset
            tz = None
    return (_parse_windows(spec), tz)


def window_view(window) -> dict:
    """The served window face: the windows as stored
    wall-time pairs, and the zone's name when one is in
    force (None otherwise)."""
    windows, tz = window
    return {
        "windows": [
            {"start": start.strftime("%H:%M"), "end": end.strftime("%H:%M")}
            for start, end in windows
        ],
        "tz": getattr(tz, "key", None),
    }


def _frame(now: datetime, window) -> datetime:
    """The instant read in the window's frame."""
    tz = window[1]
    return now.astimezone(tz) if tz is not None else now


def in_window(now: datetime, window) -> bool:
    """True when the instant's wall time in the frame
    lies in any away window ([start, end) each)."""
    wall = _frame(now, window).time()
    return any(start <= wall < end for start, end in window[0])


def schedule_mode(now: datetime, window) -> str:
    """The schedule's mode at an instant: away inside
    any away window, active outside all of them."""
    return "away" if in_window(now, window) else "active"


def next_boundary(now: datetime, window) -> datetime:
    """The next instant strictly after now at which the
    schedule's mode changes: the nearest window edge
    (any window's start or end) in the frame, returned
    in that frame."""
    local = _frame(now, window)
    out = []
    for day_offset in (0, 1):
        day = (local + timedelta(days=day_offset)).date()
        for start, end in window[0]:
            for edge in (start, end):
                cand = datetime.combine(day, edge, tzinfo=local.tzinfo)
                if cand > local:
                    out.append(cand)
    return min(out)


def declaration_expiry(
    mode: str,
    expires_at: datetime | None,
    declared_at: datetime | None,
    window,
) -> datetime | None:
    """The instant a declaration stops standing, or None
    when it does not stand at all: an explicit expiry is
    its own instant; a no-expiry focus/away declaration
    runs to the next schedule boundary after it was
    declared; a no-expiry active declaration never
    stands. A declaration whose declaration instant is
    unknown does not stand (no stamp, no standing)."""
    if expires_at is not None:
        return expires_at
    if mode == "active":
        return None
    if declared_at is None:
        return None
    return next_boundary(declared_at, window)


def declaration_stands(
    mode: str,
    expires_at: datetime | None,
    declared_at: datetime | None,
    now: datetime,
    window,
) -> bool:
    """True when the declaration still stands at now."""
    expiry = declaration_expiry(mode, expires_at, declared_at, window)
    return expiry is not None and now < expiry

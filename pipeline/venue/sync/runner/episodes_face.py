"""The sampler face's episode reading: the open findings
on a liveness face, their standing ages, and the work
the face itself names in flight. One behavior, read by
every placement consumer.
"""

from datetime import datetime, timezone


def _open_episodes(liv):
    """Every open finding on the sampler face, as (kind,
    since, detail) in the face's own order."""
    if not isinstance(liv, dict):
        return []
    out = []
    for kind, body in (liv.get("open") or {}).items():
        since = body.get("since") if isinstance(body, dict) else None
        detail = body.get("detail") if isinstance(body, dict) else None
        out.append((kind, since, detail))
    return out


def _episode_age_s(since, now):
    """The standing age of an episode from its ISO stamp;
    None when the stamp does not parse."""
    if not since:
        return None
    try:
        when = datetime.fromisoformat(str(since).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0, int(now - when.timestamp()))


def _work_in_flight(liv):
    """The runs the sampler face itself names in flight on
    the session (its work block, written by the same
    checker pass that wrote the findings)."""
    if not isinstance(liv, dict):
        return []
    work = liv.get("work") or {}
    runs = work.get("runs_in_flight") if isinstance(work, dict) else None
    return runs if isinstance(runs, list) else []

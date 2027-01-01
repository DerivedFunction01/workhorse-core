"""The gap overview's watch measures, split from
bin/gap-overview along the file's own seams; the bin
re-exports every name here.
"""

import json
from .core import (LOCAL_TEST_EPISODE_BOUND_S, PING_ACK_BOUND_S, RECONCILE_BODY_REF, parse_iso, read_json)


def measure_watchers(st, now):
    """The watcher source the sweep lacked: local-test-
    watch dispositions. Open undispositioned episodes
    stand as named lines in watcher_episodes; a
    local-test episode surviving
    LOCAL_TEST_EPISODE_BOUND_S is flagged as a
    watcher-episode defect in the flagged-set form."""
    episodes = []
    flagged = []
    local_open = 0
    local_over = 0
    try:
        dispositions = (
            read_json(st["local_test_dispositions"]).get(
                "dispositions"
            )
            or {}
        )
    except (OSError, json.JSONDecodeError):
        dispositions = {}
    for sig, entry in sorted(dispositions.items()):
        if entry.get("status") != "open" or entry.get("disposition"):
            continue
        local_open += 1
        opened = entry.get("opened_at") or entry.get("last_raised_at")
        opened_dt = parse_iso(opened)
        age_s = (
            int((now - opened_dt).total_seconds()) if opened_dt else None
        )
        episodes.append(
            {
                "source": "local-test-watch",
                "id": f"local-test:{sig}",
                "signature": sig,
                "programme": entry.get("programme"),
                "opened_at": opened,
                "age_s": age_s,
                "finding": entry.get("finding"),
            }
        )
        if age_s is not None and age_s > LOCAL_TEST_EPISODE_BOUND_S:
            local_over += 1
            flagged.append(
                {
                    "kind": "watcher-episode",
                    "id": f"watcher:local-test:{sig}",
                    "detail": {
                        "source": "local-test-watch",
                        "signature": sig,
                        "age_s": age_s,
                        "bound_s": LOCAL_TEST_EPISODE_BOUND_S,
                        "opened_at": opened,
                    },
                }
            )
    summary = {
        "local_test_open": local_open,
        "local_test_over_bound": local_over,
        "episodes": len(episodes),
    }
    return summary, episodes, flagged


def measure_pings(st, now):
    """The scheduler outbox's agent-due restart-
    reconcile pings, aged against the ack bound.
    Planting and routing are the reconcile sweep's
    and the keeper's; the account that follows —
    the owner thread's posted disposition and its
    ack — is this measure's: a ping standing
    unacked past the bound flags
    reconcile-ping-overdue with its age, its
    target chat, and its item count, and the
    summary carries the whole unacked population
    so the pass record shows the measure even
    under the bound. A missing outbox is the
    scheduler's boot state (nothing planted yet):
    the summary reads absent and nothing flags.
    An existing but unreadable outbox is itself
    flagged, never a silent absence."""
    flagged = []
    if not st["outbox"].is_file():
        return {"present": False, "unacked": 0, "overdue": 0,
                "oldest_age_s": None, "bound_s": PING_ACK_BOUND_S}, flagged
    try:
        data = read_json(st["outbox"])
        pings = data.get("pings") or []
    except (OSError, json.JSONDecodeError):
        flagged.append(
            {
                "kind": "ping-store",
                "id": "ping:store-unreadable",
                "detail": {"path": str(st["outbox"])},
            }
        )
        return {"present": False, "unacked": 0, "overdue": 0,
                "oldest_age_s": None, "bound_s": PING_ACK_BOUND_S}, flagged
    unacked = 0
    overdue = 0
    oldest = None
    for ping in pings:
        if not isinstance(ping, dict):
            continue
        if ping.get("kind") != "agent-due" \
                or ping.get("body_ref") != RECONCILE_BODY_REF \
                or ping.get("state") == "acked":
            continue
        planted = parse_iso(ping.get("created") or ping.get("due"))
        if planted is None:
            continue
        age = int((now - planted).total_seconds())
        if age < 0:
            continue
        unacked += 1
        if oldest is None or age > oldest:
            oldest = age
        if age > PING_ACK_BOUND_S:
            overdue += 1
            detail = ping.get("detail") or {}
            if not isinstance(detail, dict):
                detail = {}
            items = detail.get("items") or []
            flagged.append(
                {
                    "kind": "ping",
                    "class": "reconcile-ping-overdue",
                    "id": f"ping:{ping.get('id')}",
                    "age_s": age,
                    "bound_s": PING_ACK_BOUND_S,
                    "planted_at": ping.get("created"),
                    "target_chat": detail.get("target_chat"),
                    "boot_id": detail.get("boot_id"),
                    "items": len(items)
                    + int(detail.get("more") or 0),
                    "source": str(st["outbox"]),
                }
            )
    summary = {
        "present": True,
        "unacked": unacked,
        "overdue": overdue,
        "oldest_age_s": oldest,
        "bound_s": PING_ACK_BOUND_S,
    }
    return summary, flagged


DECISION_DEFAULTED_OUTCOMES = ("actuated", "defaulted")



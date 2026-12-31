"""Waiting-work face for bin/gap-overview: work that could be placed on a venue now, wider than the runner's queue face. A held run record waits, a claimable register row (ready, prerequisites done, unclaimed) waits, and a programme's armed work with no live run of its own waits pending-unfired.
Composed from the same pass's measures, never a re-read: coverage rows, runs measure active counts and held entries, register claimable counts, and sessions live and tenant readings. Per programme it names its three components and their sum; globally the idle live sessions (live, zero tenants) and whether an idle venue stands beside waiting work, the sweep's idle-venue signal.
A programme's armed work counts as pending-unfired only while it carries no live run at all; with runs in flight its armed remainder is priced by the idle and stall measures, not this face.
"""


def face(coverage, active_by_programme, register_summary,
         run_entries, session_entries):
    programmes = {}

    def prog(slug):
        return programmes.setdefault(
            slug,
            {
                "held_runs": [],
                "register_claimable": 0,
                "armed_open": 0,
                "armed_unfired": 0,
                "active_runs": 0,
                "waiting": 0,
            },
        )

    for slug, cov in (coverage or {}).items():
        entry = prog(slug)
        entry["armed_open"] = int(cov.get("armed") or 0)
        entry["active_runs"] = int(
            (active_by_programme or {}).get(slug) or 0
        )
    for slug, counts in (
        (register_summary or {}).get("programmes") or {}
    ).items():
        prog(slug)["register_claimable"] = int(
            counts.get("claimable") or 0
        )
    for entry in run_entries or []:
        if entry.get("state") == "held":
            prog(entry.get("programme") or "?")[
                "held_runs"
            ].append(entry.get("run_id"))
    for entry in programmes.values():
        entry["held_runs"].sort()
        if entry["active_runs"] == 0:
            entry["armed_unfired"] = entry["armed_open"]
        entry["waiting"] = (
            len(entry["held_runs"])
            + entry["register_claimable"]
            + entry["armed_unfired"]
        )
    idle_sessions = sorted(
        entry["session"]
        for entry in session_entries or []
        if entry.get("live") and entry.get("tenants") == 0
    )
    total = sum(
        entry["waiting"] for entry in programmes.values()
    )
    return {
        "programmes": programmes,
        "total": total,
        "idle_sessions": idle_sessions,
        "idle_venue_waiting": bool(idle_sessions and total > 0),
    }

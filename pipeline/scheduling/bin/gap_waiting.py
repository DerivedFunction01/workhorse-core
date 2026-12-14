"""The waiting-work face for bin/gap-overview.

Waiting work is what could be placed on a venue now.
It is wider than the runner's queue face: a held run
record (queued, movable) waits, a claimable register
row (ready, every prerequisite done, unclaimed) waits,
and a programme's armed work standing with no live run
of its own waits pending-unfired — the fire owed from
the programme's own records, which no run record names
until it is placed. A measure that reads waiting work
off the queue alone reports no waiting work while
programmes stand pending, and an idle venue beside
that report discharges unplaced: the defect this face
cures (owner ruling, 2026-12-14: if venues are idle,
it is still a defect when work is still pending to
do — pending is read from the programmes' records,
not only the runner's queue face).

The face is a composition of the same pass's own
measures, never a re-read: the coverage rows (armed
counts per programme), the runs measure's active
counts and held entries, the register summary's
claimable counts, and the sessions measure's live /
tenant readings. Per programme it names its three
components and their sum; globally it names the idle
live sessions (live, zero tenants) and whether an
idle venue stands beside waiting work — the sweep's
idle-venue signal. A programme's armed work counts
as pending-unfired only while the programme carries
no live run at all: a programme with runs in flight
has its placement in hand, and its armed remainder
is its lanes' own checkpoint business, priced by
the idle and stall measures, not by this face.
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

"""The gap overview's decisions measures, split from
bin/gap-overview along the file's own seams; the bin
re-exports every name here.
"""

import json
from .core import (parse_iso, read_json)
from .watch import DECISION_DEFAULTED_OUTCOMES


def measure_decisions(st, now):
    """The decision-class machinery measured against
    its journal: the decision-actuate leg's journal
    (state/decision-actuate/journal.json) and the
    outbox's standing decision instances (agent-due
    pings whose detail carries a decision_class).
    Per class present in either source, four counts:
    pending (an instance standing inside its
    deadline), defaulted (a journal entry with an
    actuated or defaulted outcome), vetoed (a journal
    entry with a vetoed outcome, plus an instance
    retired before its deadline with no journal
    entry — the owner's veto act), and
    overdue-unactuated (an instance past its deadline
    with no journal entry — the defect face, named in
    the section's overdue list). A journal entry is
    matched to its instance on class, subject, and
    deadline, so a journaled instance is counted once,
    on the journal's word. Classes are read from the
    data, never a hardcoded list. A missing journal
    file is the leg's pre-first-run state: it reads
    as an empty journal, never an error; an unreadable
    journal or outbox likewise reads empty here — the
    counts are a measure, and the overdue face is
    where a standing gap surfaces."""
    journal = []
    journal_present = st["decision_journal"].is_file()
    if journal_present:
        try:
            data = read_json(st["decision_journal"])
            if isinstance(data, list):
                journal = data
            elif isinstance(data, dict):
                journal = data.get("entries") or []
        except (OSError, json.JSONDecodeError):
            journal = []
    journaled = {}
    counts = {}

    def counts_for(slug):
        return counts.setdefault(
            slug,
            {"pending": 0, "defaulted": 0, "vetoed": 0,
             "overdue_unactuated": 0},
        )

    for entry in journal:
        if not isinstance(entry, dict):
            continue
        slug = entry.get("class")
        if not slug:
            continue
        journaled[
            (slug, entry.get("subject"), entry.get("deadline"))
        ] = entry
        outcome = entry.get("outcome")
        if outcome in DECISION_DEFAULTED_OUTCOMES:
            counts_for(slug)["defaulted"] += 1
        elif outcome == "vetoed":
            counts_for(slug)["vetoed"] += 1
    instances_present = False
    overdue = []
    if st["outbox"].is_file():
        try:
            data = read_json(st["outbox"])
            pings = data.get("pings") or []
        except (OSError, json.JSONDecodeError):
            pings = []
        for ping in pings:
            if not isinstance(ping, dict):
                continue
            detail = ping.get("detail") or {}
            if not isinstance(detail, dict):
                continue
            slug = detail.get("decision_class")
            if not slug:
                continue
            instances_present = True
            subject = detail.get("subject")
            deadline_raw = detail.get("deadline")
            deadline = parse_iso(deadline_raw)
            if (slug, subject, deadline_raw) in journaled:
                continue
            entry_counts = counts_for(slug)
            if ping.get("state") == "pending":
                if deadline is not None and deadline <= now:
                    entry_counts["overdue_unactuated"] += 1
                    overdue.append(
                        {
                            "class": slug,
                            "subject": subject,
                            "deadline": deadline_raw,
                            "ping_id": ping.get("id"),
                        }
                    )
                else:
                    entry_counts["pending"] += 1
                continue
            retired = parse_iso(
                ping.get("acked_at") or ping.get("voided_at")
            )
            if deadline is not None and (
                (retired is not None and retired < deadline)
                or deadline > now
            ):
                # Retired inside its veto window with no
                # journal entry: the owner's veto act.
                entry_counts["vetoed"] += 1
            elif deadline is not None and deadline <= now:
                entry_counts["overdue_unactuated"] += 1
                overdue.append(
                    {
                        "class": slug,
                        "subject": subject,
                        "deadline": deadline_raw,
                        "ping_id": ping.get("id"),
                    }
                )
    overdue.sort(
        key=lambda e: (e["class"] or "", e["subject"] or "")
    )
    totals = {"pending": 0, "defaulted": 0, "vetoed": 0,
              "overdue_unactuated": 0}
    for slug in sorted(counts):
        for key in totals:
            totals[key] += counts[slug][key]
    section = {
        "present": bool(journal_present or instances_present),
        "classes": {slug: counts[slug] for slug in sorted(counts)},
        "overdue": overdue,
    }
    section.update(totals)
    return section



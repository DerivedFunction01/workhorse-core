#!/usr/bin/env python3
"""First-sighting handling for the local-test watch.

One new episode's reporting lives here: the explained line
(a reappearing signature with a closed disposition), the
ops-route line (the ledger consult in local_test_ledger.py
covers the sampled process — a scheduler-server child, not a
local run — so no defect item and no sends), and the defect
path (attention item, disposition entry, warning line).
Extracted from local_test_watch.py's
run() along its real seam — the watch owns sampling,
classification, and episode bookkeeping; this module owns
what a first sighting says.

The ledger consult is fail-safe: an unreadable ledger or an
uncovered finding falls through to the defect path exactly
as before.

Attention fold A4: the first sighting's outputs are the
defect item and the disposition entry — the bridge
chat_send copies (main copy, routed copy) are retired;
nothing here sends.
"""


def handle_first_sighting(ctx):
    """Returns (line, disp_dirty): the cycle line for this
    sighting (always exactly one) and whether the caller must
    persist the disposition record."""
    finding = ctx["finding"]
    sig = ctx["sig"]
    at = ctx["at"]
    defects = ctx["defects"]
    argv_text = " ".join(finding["argv"])
    derived_mark = " cwd-derived=argv" if finding.get("derived") else ""
    label = ctx["label"]
    if defects.is_explained(ctx["dispositions"], sig):
        # The same explained process, on the record:
        # no defect item, no sends — one line per
        # episode names the standing disposition.
        return (
            "LOCAL-EXEC EXPLAINED kind=%s runner=%s cwd=%s%s "
            "argv=%s load=%s sessions_live=%d thread=%s "
            "sig=%s disposition=closed-legitimate-tooling "
            "first-seen=%s"
            % (finding.get("kind", "test"), finding["runner"],
               finding["cwd"], derived_mark, argv_text, ctx["load"],
               ctx["live_count"], label, sig, at)), False
    citation = ctx["ledger_lookup"](finding, at)
    if citation is not None:
        # Covered by a scheduler op whose target runs the
        # automation surface (the consult's surface test is
        # the discriminator): recorded here, never warned.
        # An ad-hoc sched-exec command never reaches this
        # branch — it takes the defect path below.
        return (
            "LOCAL-EXEC OPS-ROUTE kind=%s runner=%s cwd=%s%s "
            "argv=%s load=%s sessions_live=%d thread=%s "
            "sig=%s op=%s caller=%s first-seen=%s"
            % (finding.get("kind", "test"), finding["runner"],
               finding["cwd"], derived_mark, argv_text, ctx["load"],
               ctx["live_count"], label, sig, citation["op_id"],
               citation["caller"], at)), False
    # The defect item: one per episode, deduped at the
    # surface by handle + source_ref.
    item_poster = ctx["item_poster"]
    if item_poster is None:
        item_outcome = "unconfigured"
    else:
        try:
            payload = defects.build_item_payload(
                sig, finding, ctx["programme"], label, ctx["mode"],
                ctx["live_count"], ctx["load"], at)
            item_outcome = "posted" if item_poster(payload, at) \
                else "failed"
        except Exception:
            item_outcome = "failed"
    outcomes = {"item": item_outcome}
    defects.open_entry(
        ctx["dispositions"], sig, finding, ctx["programme"], at, outcomes)
    if not ctx["strict"]:
        return (
            "LOCAL-TEST %s cwd=%s%s argv=%s load=%s sig=%s "
            "thread=%s item=%s first-seen=%s"
            % (finding["runner"], finding["cwd"], derived_mark,
               argv_text, ctx["load"], sig, label,
               item_outcome, at)), True
    return (
        "LOCAL-EXEC WARNING kind=%s runner=%s cwd=%s%s argv=%s "
        "load=%s sessions_live=%d thread=%s "
        "sig=%s item=%s first-seen=%s"
        % (finding["kind"], finding["runner"], finding["cwd"],
           derived_mark, argv_text, ctx["load"], ctx["live_count"],
           label, sig, item_outcome, at)), True

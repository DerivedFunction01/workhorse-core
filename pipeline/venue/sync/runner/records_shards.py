#!/usr/bin/env python3
"""Shard-set faces of a run record: the terminal-state
vocabulary, the shard env stamp reader, and the set's
derived state. Leafed out of records.py along the shard
seam; records re-exports every name here, so existing
importers of records.<name> are unchanged.
"""

TERMINAL_STATES = ("complete", "failed", "orphaned")

# The stamps enter a solo run through the dispatch
# environment — the VENUE_SHARD_* trio the shard-set leaf
# exports for each fire — read here so the entry, the
# leaf, and the tests share one reader. A shard's own
# script reads the same indices back as SHARD_PARENT /
# SHARD_INDEX / SHARD_COUNT in its launch environment
# (the launch wrapper stamps them from the record).
SHARD_ENV_KEYS = (
    "VENUE_SHARD_PARENT",
    "VENUE_SHARD_INDEX",
    "VENUE_SHARD_COUNT",
)


def shard_stamp_from_env(env) -> "dict | None":
    """The shard stamp a dispatch environment declares, or
    None when it declares none. A partial trio, an empty
    parent, a non-integer index or count, a count under 1,
    or an index outside the set is a defective declaration
    and raises ValueError naming the defect — a shard
    stamp is never half-applied."""
    present = {key: env.get(key) for key in SHARD_ENV_KEYS}
    if all(value is None for value in present.values()):
        return None
    missing = [key for key, value in present.items() if value is None]
    if missing:
        raise ValueError(
            f"shard env incomplete: missing {', '.join(missing)}")
    parent = present["VENUE_SHARD_PARENT"]
    if not parent:
        raise ValueError("shard env incomplete: VENUE_SHARD_PARENT is empty")
    try:
        index = int(present["VENUE_SHARD_INDEX"])
        count = int(present["VENUE_SHARD_COUNT"])
    except (TypeError, ValueError):
        raise ValueError(
            "shard env: VENUE_SHARD_INDEX and VENUE_SHARD_COUNT "
            "must be integers") from None
    if count < 1:
        raise ValueError(
            f"shard env: VENUE_SHARD_COUNT must be at least 1, got {count}")
    if not 0 <= index < count:
        raise ValueError(
            f"shard env: VENUE_SHARD_INDEX {index} is outside "
            f"a set of {count}")
    return {"shard_parent": parent, "shard_index": index,
            "shard_count": count}


def is_shard(rec: dict) -> bool:
    """A record is a shard when it carries its parent's id."""
    return bool(rec.get("shard_parent"))


def is_shard_parent(rec: dict) -> bool:
    """A record is a set's parent when it carries the
    shard run ids (in index order)."""
    return isinstance(rec.get("shard_run_ids"), list)


def stamp_parent(rec: dict, shard_run_ids) -> None:
    """Carry the set on the parent record: the shard run
    ids in index order, and the set's size."""
    rec["shard_run_ids"] = list(shard_run_ids)
    rec["shard_count"] = len(shard_run_ids)


def shard_set_state(shard_records) -> dict:
    """The set's derived state over its shard records in
    index order (None where a record does not load): the
    set is complete only when every shard is complete;
    failed when every shard has settled and at least one
    settled short of complete — the failed indices named,
    so a set's failure reads "shard k of M failed" from
    its own record set; running otherwise, with the
    counts a reader serves. A missing record never
    settles a set: it reads running with its index named
    in missing_indices, and re-fire is its cure."""
    complete = 0
    settled = 0
    running = 0
    failed_indices = []
    missing_indices = []
    for index, rec in enumerate(shard_records):
        if rec is None:
            missing_indices.append(index)
            continue
        state = rec.get("state")
        if state == "complete":
            complete += 1
            settled += 1
        elif state in TERMINAL_STATES:
            failed_indices.append(index)
            settled += 1
        else:
            running += 1
    if missing_indices or running:
        derived = "running"
    elif failed_indices:
        derived = "failed"
    else:
        derived = "complete"
    return {
        "state": derived,
        "count": len(shard_records),
        "complete": complete,
        "settled": settled,
        "running": running,
        "failed_indices": failed_indices,
        "missing_indices": missing_indices,
    }

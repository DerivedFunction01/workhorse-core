#!/usr/bin/env python3
"""The record store's co-tenancy reading: the workers
already committed on one venue binding, summed from
the standing records — births price their share
against it (venue_actuate.share_for's division).
"""

from . import records_store


def live_share_census(runs_dir, *, target=None, session=None, exclude_run_id=None) -> dict:
    """The co-tenancy census on one venue binding:
    {workers, stamped, unstamped, unreadable, tenants,
    claiming} over the store's live records there."""
    return records_store.default_store().share_census(
        target=target, session=session,
        exclude_run_id=exclude_run_id)


def live_share_workers(runs_dir, *, target=None, session=None, exclude_run_id=None) -> int:
    """The workers already committed on one venue binding:
    the census's summed share.workers (live_share_census,
    whose counts carry the reading's exactness)."""
    return live_share_census(
        runs_dir, target=target, session=session, exclude_run_id=exclude_run_id)["workers"]

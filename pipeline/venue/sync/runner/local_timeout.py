#!/usr/bin/env python3
"""The local timeout reap: the standing collector's leg
that executes a local run's declared timeout.

The defect this closes: a local run's declared
timeout_s was executed by nothing. The sweep's reconcile
settled a local record from its container's faces — an
exit file, a dead tree, an absent dir past the bound —
but a run whose tree stood alive and advancing past its
own declared timeout had no executioner: detached runs
completed at several times their timeout_s, or ran
unbounded, with no reap and no verdict. The venue
contract's rule is that a timeout reaps: grace, then
the whole tree is killed and the reaper issues the
verdict with the last progress counter attached — a
verdictless timeout is a runner defect. This leg is
that reaper, riding the sweep's local pass
(orphan_sweep): after the reconcile has had its read at
a non-terminal local record — an exit face read there
settles by the poll leg and never reaches this one —
a record standing past started_at + timeout_s + the
grace is stopped and settled here.

The bound is the job form's own declaration, and
progress does not spare a run past it: advancing
evidence is the write-off clock's concern (it prices
whether a run may be written off without a verdict),
not the declared timeout's — the timeout is the
duration the job asked to be bounded by, and the reap
is its execution. A record with no timeout_s or no
started_at is never priced by this leg.

The act rides the landed stop machinery: the tree
stop is local_venue.stop_run_tree through the attach
leaf's single-run stop, and the settle is the one stop
settle (local_attach.settle_stopped) under a reaper
provenance — the record carries "timeout_reap" (the
declared timeout, the grace, the last progress
counter), never an operator_stop: a machine act does
not carry an operator's name. A stop the venue does
not confirm settles nothing: the record stands exactly
as it stood for a later pass — a lost read is never a
verdict.

Scope: LOCAL records only. A Colab run's declared
timeout is executed by its own driver's bound (the
daemon's poll and heartbeat clocks), a machinery this
leg does not touch.
"""

import os
import sys
import time
from datetime import datetime
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
# The contract's grace, priced as one supervision
# interval: the reap fires when now stands past
# started_at + timeout_s + TIMEOUT_GRACE_S with no
# exit face read in the pass — the bound itself, plus
# the one interval of slack the grace clause names.
TIMEOUT_GRACE_S = 900


def timeout_due(rec: dict, at_epoch=None):
    """The declared timeout a local record stands past
    its grace on, or None: no timeout_s, no started_at,
    an unparseable stamp, or now still inside
    started_at + timeout_s + TIMEOUT_GRACE_S. The
    declared value is returned as carried, so the
    verdict names the job form's own number."""
    timeout_s = rec.get("timeout_s")
    started = rec.get("started_at")
    if not timeout_s or not started:
        return None
    try:
        started_epoch = datetime.fromisoformat(str(started)).timestamp()
        bound = float(timeout_s)
    except (TypeError, ValueError):
        return None
    now_epoch = time.time() if at_epoch is None else at_epoch
    if now_epoch > started_epoch + bound + TIMEOUT_GRACE_S:
        return timeout_s
    return None


def _attach_seams() -> dict:
    """The attach leaf's seams for the reap, bound from
    this package's machinery in the verbs binding's
    shape: the venue is the lease core's local_venue,
    the record machinery the records module's, the
    finalize the shared local finalize, the pull the
    local finalize's own leg. The lease close-out is
    not carried: the sweep's settles never run it (the
    reconcile's finalize does not), and the reap is
    the sweep's settle, not a foreground delivery.
    The fail verb is quiet and returns the attach
    form's code: an unresolvable target is this leg's
    no-verdict, read off the (code, None) return. The
    pull leg resolves its leaf at call time, as the
    verbs binding's does, so constructing the seams
    never carries the pull's imports."""
    from . import local_attach
    from .foundation import REPO, RUNS, lease, now
    from .records import (
        TERMINAL_STATES, finalize_local_record, load_run_record,
        mark_terminal, save_record, stamp_consumption, stamp_evidence)

    def finalize_pull(rec):
        from . import local_pull

        local_pull.finalize_pull(rec)

    seams = {
        "fail": lambda msg: 2,
        "repo": REPO,
        "venue": lease.local_venue,
        "runs": RUNS,
        "terminal_states": TERMINAL_STATES,
        "load_run_record": load_run_record,
        "finalize_local_record": finalize_local_record,
        "mark_terminal": mark_terminal,
        "now": now,
        "stamp_consumption": stamp_consumption,
        "stamp_evidence": stamp_evidence,
        "save_record": save_record,
        "caller": env.get("VENUE_CALLER"),
        "finalize_pull": finalize_pull,
    }
    seams["record_target"] = lambda rec: local_attach.record_target(rec, seams)
    seams["poll"] = lambda rec, target: local_attach.poll(rec, target, seams)
    seams["stop_run_tree"] = lambda rec, target: lease.local_venue.stop_run_tree(REPO, rec, target=target)
    return seams


def _reap_one(rec: dict, seams: dict, timeout_s, via_parent=None) -> dict | None:
    """Stop and settle one local record the timeout
    prices, through the attach leaf's single-run stop
    with the reaper provenance. Returns the sweep
    finding, or None when the stop is unconfirmed or
    the target does not resolve — the record then
    stands exactly as it stood, for a later pass to
    price again. via_parent names the shard parent
    whose declared timeout priced this shard's reap."""
    from . import local_attach
    from .records import progress_units

    units = progress_units(rec)
    if via_parent is None:
        reason = (f"the timeout reap (declared timeout_s {timeout_s} plus the "
                  f"{TIMEOUT_GRACE_S}s grace expired with no exit face read)")
    else:
        reason = (f"the timeout reap of shard parent {via_parent} (its declared "
                  f"timeout_s {timeout_s} plus the {TIMEOUT_GRACE_S}s grace expired)")
    provenance = ("timeout_reap", {
        "at": seams["now"](),
        "timeout_s": timeout_s,
        "grace_s": TIMEOUT_GRACE_S,
        "progress_units": units,
    })
    _rc, out = local_attach.stop_run_single(rec, reason, seams, provenance=provenance)
    if out is None or not out.get("stopped"):
        return None
    state = out["state"]
    if via_parent is None:
        action = (
            f"marked {state} (timeout reap): the run stood past its declared "
            f"timeout_s {timeout_s} plus the {TIMEOUT_GRACE_S}s grace with no "
            f"exit face read; its tree was stopped and the verdict carries "
            f"its last progress counter ({units})")
    else:
        action = (
            f"marked {state} (timeout reap): shard of {via_parent}, whose "
            f"declared timeout_s {timeout_s} plus the {TIMEOUT_GRACE_S}s "
            f"grace expired; the shard's tree was stopped and the verdict "
            f"carries its last progress counter ({units})")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": action}


def reap_record(rec: dict, seams: dict | None = None, at_epoch=None) -> list:
    """Price one non-terminal local record the reconcile
    has had its read at, and reap what its declared
    timeout convicts. Returns the pass's findings (the
    sweep's shape: run_id, job, action).

    A shard parent is priced on its own declared
    timeout, but the parent has no tree to stop and the
    sweep carries no derivation act: its non-terminal
    local shards are reaped under the parent's bound —
    each through the same leg, with the parent's
    timeout as the pricing declaration — and the
    parent's own verdict is left to the derivation the
    next poll pass serves. A Colab shard stands for its
    own kind's machinery, untouched here.

    The act is non-raising, on the sweep's per-record
    discipline: a machinery failure in the seam
    construction, the stop, or the settle leaves the
    record standing for a later pass and issues no
    finding — a reap that could not be executed is not
    a verdict either, and one bad record never stops
    the pass."""
    from .records import TERMINAL_STATES, is_shard_parent, load_run_record

    if rec.get("venue") != "local" or rec.get("state") in TERMINAL_STATES:
        return []
    timeout_s = timeout_due(rec, at_epoch)
    if timeout_s is None:
        return []
    if seams is None:
        try:
            seams = _attach_seams()
        except Exception:  # noqa: BLE001 — per-record isolation, above
            return []
    if is_shard_parent(rec):
        findings = []
        for run_id in rec.get("shard_run_ids") or []:
            shard = load_run_record(run_id) if run_id else None
            if shard is None or shard.get("venue") != "local":
                continue
            if shard.get("state") in TERMINAL_STATES:
                continue
            try:
                finding = _reap_one(shard, seams, timeout_s, via_parent=rec["run_id"])
            except Exception:  # noqa: BLE001 — one shard never stops the pass
                continue
            if finding is not None:
                findings.append(finding)
        return findings
    try:
        finding = _reap_one(rec, seams, timeout_s)
    except Exception:  # noqa: BLE001 — per-record isolation, above
        return []
    return [finding] if finding is not None else []

#!/usr/bin/env python3
"""The local timeout reap: the standing collector's leg
that executes a local run's declared timeout.
The defect this closes: a local run's declared
timeout_s was executed by nothing. The sweep's reconcile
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
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
# The contract's grace, priced as one supervision
# interval: the reap fires when now stands past
# started_at + timeout_s + TIMEOUT_GRACE_S with no


def timeout_due(rec: dict, at_epoch=None):
    """The declared timeout a local record stands past
    its grace on, or None: no timeout_s, no started_at,
    an unparseable stamp, or now still inside
    """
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
    if now_epoch > started_epoch + bound + tunables.value("local_timeout_grace_s"):
        return timeout_s
    return None


def _attach_seams() -> dict:
    """The attach leaf's seams for the reap, bound from
    this package's machinery in the verbs binding's
    shape: the venue is the lease core's local_venue,
    """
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
    """
    from . import local_attach
    from .records import progress_units

    units = progress_units(rec)
    if via_parent is None:
        reason = (f"the timeout reap (declared timeout_s {timeout_s} plus the "
                  f"{tunables.value("local_timeout_grace_s")}s grace expired with no exit face read)")
    else:
        reason = (f"the timeout reap of shard parent {via_parent} (its declared "
                  f"timeout_s {timeout_s} plus the {tunables.value("local_timeout_grace_s")}s grace expired)")
    provenance = ("timeout_reap", {
        "at": seams["now"](),
        "timeout_s": timeout_s,
        "grace_s": tunables.value("local_timeout_grace_s"),
        "progress_units": units,
    })
    _rc, out = local_attach.stop_run_single(rec, reason, seams, provenance=provenance)
    if out is None or not out.get("stopped"):
        return None
    state = out["state"]
    if via_parent is None:
        action = (
            f"marked {state} (timeout reap): the run stood past its declared "
            f"timeout_s {timeout_s} plus the {tunables.value("local_timeout_grace_s")}s grace with no "
            f"exit face read; its tree was stopped and the verdict carries "
            f"its last progress counter ({units})")
    else:
        action = (
            f"marked {state} (timeout reap): shard of {via_parent}, whose "
            f"declared timeout_s {timeout_s} plus the {tunables.value("local_timeout_grace_s")}s "
            f"grace expired; the shard's tree was stopped and the verdict "
            f"carries its last progress counter ({units})")
    return {"run_id": rec["run_id"], "job": rec.get("job"), "action": action}


def reap_record(rec: dict, seams: dict | None = None, at_epoch=None) -> list:
    """Price one non-terminal local record the reconcile
    has had its read at, and reap what its declared
    timeout convicts. Returns the pass's findings (the
    """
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

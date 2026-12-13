#!/usr/bin/env python3
"""The claim-to-advance expiry (consolidation C2): a
claim whose launch-confirmation deadline passes with
the claimant silent self-terminalizes, instead of
standing in a pre-launch state until a hand settle.

Leafed out of claims.py along the driver_face seam;
claims re-exports every name here. The deadline is
priced at the claim from the venue type's write-off
clock (records_face.venue_write_off_s, stamped on the
record as advance_deadline / advance_deadline_s by
claims.pre_claim and records.claim_first_save).
"""

import json
import time

from .foundation import RUNS, epoch
from .records import mark_terminal, venue_write_off_s


def claim_advance_expired(rec: dict, *, at_epoch: "float | None" = None) -> bool:
    """The claim-to-advance test: a non-terminal record
    in a pre-launch state whose launch-confirmation
    deadline has passed (a pre-cure claim reads on its
    claim_deadline plus the venue clock), whose launch
    never began or confirmed, whose claimant shows no
    advance inside the window (no launch-window
    heartbeat after the claim), and whose claimant is
    decidable as dead — its driver pid (daemon child,
    else birth pid) provably dead, or no claimant pid
    stamped at all (the stillborn claim: a claim frozen
    at claiming whose claimant never stamped a pid). A
    live claimant pid is an advance heartbeat in itself
    and never expires, at any age."""
    from .claims import pid_alive

    if rec.get("state") not in ("claiming", "starting"):
        return False
    if rec.get("launch_at") or rec.get("launch_confirmed_at"):
        return False
    if at_epoch is None:
        at_epoch = time.time()
    deadline = epoch(rec.get("advance_deadline"))
    if deadline is None:
        claimed = epoch(rec.get("claim_deadline")) or epoch(rec.get("started_at"))
        deadline = claimed + venue_write_off_s(rec.get("venue")) if claimed else None
    if deadline is None or at_epoch <= deadline:
        return False
    window = epoch(rec.get("launch_window_at"))
    if window is not None and window > deadline - venue_write_off_s(rec.get("venue")):
        return False
    pid = rec.get("daemon_child_pid")
    if pid is None:
        pid = rec.get("birth_pid")
    if pid is None:
        return True
    return not pid_alive(pid)


def settle_expired_claim(rec: dict, *, at_epoch: "float | None" = None,
                         mark=None) -> "dict | None":
    """The expired claim's self-settle: the record
    terminalizes failed — its outcome class derives
    dispatch-blocked (no launch evidence stands) — with
    the claimant death face named (the claimant pid, or
    its absence) and the deadline it missed. Returns
    the finding, or None when the claim has not
    expired. mark is injectable for the suites."""
    if not claim_advance_expired(rec, at_epoch=at_epoch):
        return None
    mark = mark if mark is not None else mark_terminal
    pid = rec.get("daemon_child_pid")
    if pid is None:
        pid = rec.get("birth_pid")
    face = f"claimant pid {pid} dead" if pid is not None else "no claimant pid ever stamped (stillborn claim)"
    mark(
        rec,
        "failed",
        launch_lost=True,
        error=(
            f"record still '{rec.get('state')}' past its launch-confirmation "
            f"deadline ({rec.get('advance_deadline') or rec.get('claim_deadline')}): "
            f"the claimant never advanced it — {face}; the claim self-terminalizes "
            f"as dispatch-blocked; relaunch with --resume {rec.get('run_id')} to retry"
        ),
    )
    return {"run_id": rec.get("run_id"), "job": rec.get("job"),
            "action": "marked failed (dispatch-blocked): claim-to-advance deadline passed with the claimant silent; relaunch with --resume RUN_ID"}


def settle_expired_claims() -> list:
    """The closing pass over the record store, the
    daemon-orphan pass's sibling: every pre-launch
    record its claim-to-advance deadline decides as
    expired terminalizes through settle_expired_claim.
    Stillborn claim sidecars — a claim that never became
    a record (the .claim-<pid> staging file frozen at
    claiming) — carry no record to settle: an expired
    one is named here and removed, so its id is free
    and the pass does not re-report it forever.
    Per-record non-raising, like every closing pass."""
    findings = []
    if not RUNS.exists():
        return findings
    for f in sorted(RUNS.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("state") not in ("claiming", "starting"):
            continue
        try:
            finding = settle_expired_claim(rec)
            if finding is not None:
                findings.append(finding)
        except Exception:  # noqa: BLE001 — per-record isolation
            continue
    for f in sorted(RUNS.glob(".*.json.claim-*")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if rec.get("state") == "claiming" and claim_advance_expired(rec):
            findings.append({"run_id": rec.get("run_id"), "job": rec.get("job"),
                             "action": "stillborn claim sidecar removed: claim-to-advance deadline passed with no claimant pid stamped"})
            f.unlink(missing_ok=True)
    return findings

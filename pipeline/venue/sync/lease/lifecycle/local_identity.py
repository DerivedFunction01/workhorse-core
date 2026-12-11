"""Runtime identity for local targets: which machine
actually sits behind a local lease, captured and re-checked
at acquire (census 5.7).

The Colab form (sessions/identity.py) keeps a per-session
boot-identity baseline in a side file, because lease records
there are whole-record last-writer-wins saves an identity
writer must not race. The local lease record has one writer
at a time — the acquire that creates or adopts it — so the
baseline rides the record itself: captured into the record
at its first acquire, re-read and compared at later
acquires, and a confirmed change stamps an identity_drift
fact on the record beside the re-stamped baseline. The
record is the consumer surface: the venue-state sampler
builds a local target's state from its SSH sample and the
run records, never from the lease record, so no sampler
seam carries the drift — the lease record stamp is the
surface a reader of the target's registration sees.

The fact set and the verdict rule are identity.py's, shared
not copied: the facts are {host, endpoint, boot_id,
boot_epoch} and the replacement verdict is identity._changed
(boot_id decisive, boot epoch behind its tolerance). The
probe is one SSH read of the target's boot_id and uptime —
the same two kernel files the Colab probe reads. An
unreadable probe is unknown, never a verdict: no comparison
runs on evidence that could not be read, and nothing
re-stamps on a guess.
"""

import subprocess
from datetime import datetime, timezone

from ..sessions import identity as _identity

# The probe's bound is the local channel's own (the SSH
# liveness probe's 45 s): a managed transport's tunnel can
# take tens of seconds to establish under load, and a probe
# that gives up early reads a live venue's identity as
# unreadable on every acquire.
PROBE_TIMEOUT_S = 45

_PROBE_COMMAND = "cat /proc/sys/kernel/random/boot_id; cat /proc/uptime"


def read_facts(target: dict, ssh_argv: list, now_dt: datetime | None = None) -> dict:
    """The target's current identity facts: {host, endpoint,
    boot_id, boot_epoch}, the boot half None where unreadable.
    ssh_argv is the caller's resolved SSH argv for the target
    (local_venue.ssh_args) — this leaf owns the probe's shape,
    not the channel's. Never raises."""
    host = target.get("host")
    endpoint = None
    if target.get("user") and host:
        endpoint = f"{target['user']}@{host}"
        if target.get("port"):
            endpoint = f"{endpoint}:{target['port']}"
    facts = {"host": host, "endpoint": endpoint, "boot_id": None, "boot_epoch": None}
    now_ts = (now_dt or datetime.now(timezone.utc)).timestamp()
    try:
        r = subprocess.run(
            ssh_argv + [_PROBE_COMMAND], capture_output=True, text=True, timeout=PROBE_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired):
        return facts
    if r.returncode != 0:
        return facts
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if facts["boot_id"] is None and len(line) == 36 and line.count("-") == 4:
            facts["boot_id"] = line
            continue
        if facts["boot_epoch"] is None:
            try:
                facts["boot_epoch"] = now_ts - float(line.split()[0])
            except (ValueError, IndexError):
                pass
    return facts


def capture(rec: dict, current: dict, at: str) -> str:
    """Capture a first-acquire baseline into the lease
    record. Returns identity.py's vocabulary: "captured",
    or "unreadable" when the reading carries no boot
    identity — no baseline is stamped on a guess, and the
    next acquire retries the capture."""
    if not _identity._boot_identity(current):
        return "unreadable"
    rec["identity"] = {**current, "captured_at": at, "source": "acquire"}
    return "captured"


def check(rec: dict, current: dict, at: str) -> str:
    """One later acquire's identity check against the
    record's baseline, identity.py's verdict vocabulary:

    - Unreadable reading: "unreadable", no verdict, no
      re-stamp.
    - No usable baseline yet (the record predates identity
      capture, or its capture read nothing): the fresh
      reading baselines — "baselined", a birth like
      identity.py's reconcile baseline.
    - Same machine: "ok".
    - Replaced machine: "replaced" — the baseline re-stamps
      with the new identity and the previous one preserved
      on it, and the record carries the identity_drift fact
      {previous, current, at} beside it."""
    if not _identity._boot_identity(current):
        return "unreadable"
    stamp = rec.get("identity")
    if not isinstance(stamp, dict) or not _identity._boot_identity(stamp):
        rec["identity"] = {**current, "captured_at": at, "source": "acquire"}
        return "baselined"
    changed = _identity._changed(stamp, current)
    if changed is None:
        return "unknown"
    if not changed:
        return "ok"
    previous = {key: stamp.get(key) for key in ("boot_id", "boot_epoch", "host", "captured_at")}
    rec["identity"] = {
        **current,
        "captured_at": at,
        "source": "acquire",
        "replaced_at": at,
        "previous": previous,
    }
    rec["identity_drift"] = {
        "previous": previous,
        "current": {key: current.get(key) for key in ("boot_id", "boot_epoch", "host")},
        "at": at,
    }
    return "replaced"

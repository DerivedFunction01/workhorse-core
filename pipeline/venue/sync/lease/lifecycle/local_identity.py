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

import base64
import hashlib
import subprocess
from datetime import datetime, timezone
from pathlib import Path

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


# --- Host-key reconciliation (C11) -------------------------
# A local venue's container rebuild rolls its SSH host key
# and can roll its tailnet address with it, so a presented
# key matching no pin is the expected face of a rebuild,
# not a finding (venue AGENTS.md, local host-key
# reconciliation). This is the one reconcile act for that
# face: detect the change against the pin, and — only
# where a rebuild basis stands (the owner's attestation or
# a setup/plant record, carried on the target as
# `rebuild_basis`; the attested fingerprint, when one was
# supplied, as `rebuild_fingerprint`) — re-pin from the
# live keyscan, refresh the forwarder pin, re-verify the
# plant, and stamp the reconciliation on the record. No
# determination cycle runs and nothing is reported per
# roll. A changed key with no basis stands unreconciled:
# the pin is never refreshed on an unattested key alone.
# The faces are injected so the act prices fixtures only;
# the defaults are the live faces (keyscan through the
# target's own transport endpoint, local_venue.refresh_pin
# — whose stocking rule already transforms a tailnet
# candidate onto the tailnet route port — and a boot
# identity read as the plant/login verification).


def key_fingerprint(key_line: str) -> str | None:
    """The SHA256 fingerprint of one host-key line, in the
    ssh-keygen form ("SHA256:<base64, unpadded>")."""
    fields = (key_line or "").split()
    if len(fields) < 3:
        return None
    try:
        blob = base64.b64decode(fields[2])
    except ValueError:
        return None
    digest = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    return f"SHA256:{digest}"


def _keyscan(target: dict) -> list[str]:
    """The live keyscan face: the keys the target's own
    transport endpoint presents, one line each. Empty on
    any failure — an unreadable scan is unknown, never a
    verdict."""
    host = target.get("host")
    if not host:
        return []
    argv = ["ssh-keyscan", "-T", "5"]
    if target.get("port"):
        argv += ["-p", str(target["port"])]
    argv.append(str(host))
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip() and not ln.startswith("#")]


def _pinned_lines(pin: Path) -> list[str]:
    try:
        return [ln.strip() for ln in pin.read_text().splitlines() if ln.strip()]
    except OSError:
        return []


def reconcile_host_key(rec: dict, target: dict, at: str, *, keyscan=None, pin_refresh=None, plant_verify=None) -> str:
    """One reconcile act over a local target's host key.

    Vocabulary: "unreadable" (the scan read nothing; no
    pin touched, no stamp), "ok" (the presented keys match
    the pin), "unattested" (the presented key or the
    endpoint changed and no rebuild basis stands, or the
    attested fingerprint does not match the scan; the pin
    is untouched), "unverified" (a basis stands but the
    plant re-verify failed; the pin is untouched), and
    "reconciled" (re-pinned from the scan, the forwarder
    pin refreshed, the plant verified, and the
    reconciliation stamped on the record)."""
    pin_path = target.get("host_key_pin")
    if not pin_path:
        return "unreadable"
    pin = Path(pin_path)
    scanned = list((keyscan or _keyscan)(target))
    if not scanned:
        return "unreadable"
    markers = {ln.split()[0] for ln in scanned if ln.split()}
    pinned = _pinned_lines(pin)
    pinned_for_marker = [ln for ln in pinned if ln.split() and ln.split()[0] in markers]
    def key_material(lines):
        return sorted(" ".join(ln.split()[1:]) for ln in lines if len(ln.split()) >= 3)
    endpoint = f"{target.get('host')}:{target.get('port')}" if target.get("port") else str(target.get("host"))
    stamp = rec.get("host_key") if isinstance(rec.get("host_key"), dict) else {}
    changed = key_material(scanned) != key_material(pinned_for_marker) or (
        bool(stamp) and stamp.get("endpoint") not in (None, endpoint)
    )
    if not changed:
        return "ok"
    basis = target.get("rebuild_basis")
    if not basis:
        return "unattested"
    current_fp = key_fingerprint(scanned[0])
    attested_fp = target.get("rebuild_fingerprint")
    if attested_fp and attested_fp != current_fp:
        return "unattested"
    if plant_verify is None:
        from . import local_venue  # lazy: local_venue imports this leaf

        def _default_plant_verify(t):
            return bool(_identity._boot_identity(read_facts(t, local_venue.ssh_args(Path("."), t))))

        plant_verify = _default_plant_verify

    if not plant_verify(target):
        return "unverified"
    kept = [ln for ln in pinned if not (ln.split() and ln.split()[0] in markers)]
    try:
        pin.parent.mkdir(parents=True, exist_ok=True)
        pin.write_text("\n".join(kept + scanned) + "\n")
    except OSError:
        return "unverified"
    if pin_refresh is None:
        from . import local_venue

        pin_refresh = local_venue.refresh_pin
    pin_refresh(target)
    previous_fp = key_fingerprint(pinned_for_marker[0]) if pinned_for_marker else None
    rec["host_key"] = {"endpoint": endpoint, "fingerprint": current_fp, "pinned_at": at}
    rec["host_key_reconcile"] = {
        "previous_fingerprint": previous_fp,
        "current_fingerprint": current_fp,
        "endpoint": endpoint,
        "basis": basis,
        "at": at,
    }
    return "reconciled"

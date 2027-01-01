"""Runtime identity for local targets: which machine
actually sits behind a local lease, captured and re-checked
at acquire (census 5.7).
The Colab form (sessions/identity.py) keeps a per-session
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
import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

_PROBE_COMMAND = "cat /proc/sys/kernel/random/boot_id; cat /proc/uptime"


def read_facts(target: dict, ssh_argv: list, now_dt: datetime | None = None) -> dict:
    """The target's current identity facts: {host, endpoint,
    boot_id, boot_epoch}, the boot half None where unreadable.
    ssh_argv is the caller's resolved SSH argv for the target
    """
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
            ssh_argv + [_PROBE_COMMAND], capture_output=True, text=True, timeout=tunables.value("local_identity_probe_timeout_s")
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
    """
    if not _identity._boot_identity(current):
        return "unreadable"
    rec["identity"] = {**current, "captured_at": at, "source": "acquire"}
    return "captured"


def check(rec: dict, current: dict, at: str) -> str:
    """One later acquire's identity check against the
    record's baseline, identity.py's verdict vocabulary:
    - Unreadable reading: "unreadable", no verdict, no
    """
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
    """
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
    """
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

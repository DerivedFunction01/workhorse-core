"""Host-key reconciliation (C11): one act, fixtures only.

The specimens: a local venue's rebuild rolls its SSH host
key (and can roll its endpoint with it). The reconcile act
in local_identity prices that face against injected faces
only — a fake keyscan, a recording pin refresh, a stub
plant verify — never a live host: a presented key matching
the pin is "ok"; a changed key with a rebuild basis stands
re-pins from the scan, refreshes the forwarder pin (whose
own stocking rule carries the tailnet route-port
transform), verifies the plant, and stamps the record; a
changed key with no basis, or whose fingerprint is not
the attested one, leaves the pin untouched.
"""

import base64
import subprocess
import sys
from pathlib import Path

from unit_harness import lease  # noqa: F401

li = sys.modules["lease.lifecycle.local_identity"]

MARKER = "[127.0.0.1]:2222"
OLD = f"{MARKER} ssh-ed25519 {base64.b64encode(b'A' * 32).decode()}"
NEW = f"{MARKER} ssh-ed25519 {base64.b64encode(b'B' * 32).decode()}"
OTHER = f"[127.0.0.1]:2223 ssh-ed25519 {base64.b64encode(b'C' * 32).decode()}"
AT = "2026-12-13T22:00:00Z"


def _target(pin, **over):
    target = {"host": "127.0.0.1", "port": 2222, "user": "agent", "host_key_pin": str(pin)}
    target.update(over)
    return target


def _faces(scanned, plant=True):
    calls = {"refresh": []}
    return calls, {
        "keyscan": lambda target: list(scanned),
        "pin_refresh": lambda target: calls["refresh"].append(target) or True,
        "plant_verify": lambda target: plant,
    }


def test_matching_key_is_ok_and_touches_nothing(tmp_path):
    pin = tmp_path / "known_hosts_machine"
    pin.write_text(OLD + "\n" + OTHER + "\n")
    calls, faces = _faces([OLD])
    rec = {}
    assert li.reconcile_host_key(rec, _target(pin), AT, **faces) == "ok"
    assert pin.read_text() == OLD + "\n" + OTHER + "\n"
    assert calls["refresh"] == [] and rec == {}


def test_rolled_key_with_basis_reconciles_in_one_act(tmp_path):
    pin = tmp_path / "known_hosts_machine"
    pin.write_text(OLD + "\n" + OTHER + "\n")
    calls, faces = _faces([NEW])
    target = _target(pin, rebuild_basis="owner attestation 2026-12-13", rebuild_fingerprint=li.key_fingerprint(NEW))
    rec = {}
    assert li.reconcile_host_key(rec, target, AT, **faces) == "reconciled"
    text = pin.read_text()
    assert NEW in text and OLD not in text and OTHER in text
    assert calls["refresh"] == [target]
    assert rec["host_key"]["fingerprint"] == li.key_fingerprint(NEW)
    assert rec["host_key_reconcile"]["previous_fingerprint"] == li.key_fingerprint(OLD)
    assert rec["host_key_reconcile"]["basis"] == "owner attestation 2026-12-13"


def test_rolled_key_without_basis_never_repins(tmp_path):
    pin = tmp_path / "known_hosts_machine"
    pin.write_text(OLD + "\n")
    calls, faces = _faces([NEW])
    assert li.reconcile_host_key({}, _target(pin), AT, **faces) == "unattested"
    assert pin.read_text() == OLD + "\n" and calls["refresh"] == []


def test_attested_fingerprint_mismatch_never_repins(tmp_path):
    pin = tmp_path / "known_hosts_machine"
    pin.write_text(OLD + "\n")
    calls, faces = _faces([NEW])
    target = _target(pin, rebuild_basis="setup record", rebuild_fingerprint=li.key_fingerprint(OLD))
    assert li.reconcile_host_key({}, target, AT, **faces) == "unattested"
    assert pin.read_text() == OLD + "\n" and calls["refresh"] == []


def test_failed_plant_verify_never_repins(tmp_path):
    pin = tmp_path / "known_hosts_machine"
    pin.write_text(OLD + "\n")
    calls, faces = _faces([NEW], plant=False)
    target = _target(pin, rebuild_basis="setup record")
    assert li.reconcile_host_key({}, target, AT, **faces) == "unverified"
    assert pin.read_text() == OLD + "\n" and calls["refresh"] == []


def test_unreadable_scan_is_no_verdict(tmp_path):
    pin = tmp_path / "known_hosts_machine"
    pin.write_text(OLD + "\n")
    calls, faces = _faces([])
    assert li.reconcile_host_key({}, _target(pin), AT, **faces) == "unreadable"
    assert pin.read_text() == OLD + "\n" and calls["refresh"] == []


def test_endpoint_roll_with_basis_reconciles(tmp_path):
    pin = tmp_path / "known_hosts_machine"
    pin.write_text(OLD + "\n")
    calls, faces = _faces([OLD])
    rec = {"host_key": {"endpoint": "127.0.0.1:2299", "fingerprint": li.key_fingerprint(OLD)}}
    target = _target(pin, rebuild_basis="setup record")
    assert li.reconcile_host_key(rec, target, AT, **faces) == "reconciled"
    assert rec["host_key"]["endpoint"] == "127.0.0.1:2222"
    assert calls["refresh"] == [target]


def test_setup_refuses_a_missing_key_plant(tmp_path):
    """Formation refusal (C5/C11): setup.sh with no standing
    id_venue and no --github-key-file refuses, naming the
    plant, instead of warning and shipping a plant-less
    instance. Fixture target + fixture HOME only."""
    setup = Path(__file__).resolve().parents[2] / "adapters" / "local" / "setup.sh"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    r = subprocess.run(
        ["bash", str(setup), "--target", str(tmp_path / "inst"), "--name", "fixture",
         "--oauth-client-id", "tskey-client-fixture",
         "--oauth-client-secret", "tskey-secret-fixture",
         "--tag", "tag:venue-fixture",
         "--authorized-key", "ssh-ed25519 AAAA fixture",
         "--skip-mount", "--skip-docker", "--yes"],
        check=False, capture_output=True, text=True, env=env, timeout=120,
    )
    assert r.returncode == 1
    assert "setup refused: id_venue plant does not stand" in r.stderr

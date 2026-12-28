"""The host-mesh separation read: classification over the
control plane's device shape, with the fetch injected."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sync"))

from lease.lifecycle import mesh_state  # noqa: E402

NOW = datetime(2026, 12, 28, 20, 0, tzinfo=timezone.utc)
IP = "100.116.210.126"


def _device(seen, ip=IP):
    return {"addresses": [ip], "lastSeen": seen}


def test_recently_seen_host_is_on_mesh():
    seen = (NOW - timedelta(minutes=3)).isoformat().replace("+00:00", "Z")
    face = mesh_state.classify([_device(seen)], IP, NOW)
    assert face["state"] == "on-mesh"
    assert face["last_seen"] is not None


def test_long_unseen_host_is_off_mesh():
    seen = (NOW - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    face = mesh_state.classify([_device(seen)], IP, NOW)
    assert face["state"] == "off-mesh"


def test_absent_device_is_unknown_never_a_verdict():
    face = mesh_state.classify([_device(NOW.isoformat(), ip="100.1.2.3")], IP, NOW)
    assert face == {"state": "unknown", "last_seen": None}


def test_unreadable_stamp_is_unknown():
    face = mesh_state.classify([_device("not-a-stamp")], IP, NOW)
    assert face["state"] == "unknown"


def test_failed_fetch_is_unknown():
    def boom(key):
        raise OSError("control plane unreachable")

    face = mesh_state.host_mesh(IP, NOW, api_key="k", fetch=boom)
    assert face["state"] == "unknown"


def test_absent_key_is_unknown_without_a_fetch():
    def forbidden(key):
        raise AssertionError("fetch must not run without a key")

    face = mesh_state.host_mesh(IP, NOW, api_key="", fetch=forbidden)
    assert face["state"] == "unknown"

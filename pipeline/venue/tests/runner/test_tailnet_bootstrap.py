"""tailnet_bootstrap specimens: the sidecar identity flow.

Against a fake API only: a live state with a connected
record resumes untouched, a dead record is deleted and
re-joined, and a connected peer is never deleted.
"""

import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "adapters" / "local" / "template" / "tailnet_bootstrap.py"


def load_mod():
    spec = importlib.util.spec_from_file_location(
        "tailnet_bootstrap_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Resp:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode()

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeApi:
    """Routes by method + URL tail; records every call."""

    def __init__(self, devices, mint_failures=0):
        self.devices = devices
        self.mint_failures = mint_failures
        self.calls = []

    def __call__(self, request, timeout=None):
        url = request.full_url
        method = request.get_method()
        self.calls.append((method, url))
        if url.endswith("/oauth/token"):
            return Resp({"access_token": "tok"})
        if url.endswith("/tailnet/-/devices"):
            return Resp({"devices": self.devices})
        if "/device/" in url and method == "DELETE":
            return Resp({})
        if url.endswith("/tailnet/-/keys"):
            if self.mint_failures:
                self.mint_failures -= 1
                raise urllib.error.HTTPError(
                    url, 401, "expired", {}, io.BytesIO(b"expired"))
            return Resp({"key": "tskey-minted"})
        raise AssertionError("unexpected call %s %s" % (method, url))

    def verbs(self):
        return [method for method, _ in self.calls]


def device(device_id, name, connected):
    return {"id": device_id, "name": name + ".tailnet.ts.net",
            "hostname": name, "connectedToControl": connected,
            "lastSeen": "2026-01-01T00:00:00Z"}


def env_for(tmp_path, with_state):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    if with_state:
        (state_dir / "tailscaled.state").write_bytes(b"state")
    return {"TS_OAUTH_CLIENT_ID": "cid",
            "TS_OAUTH_CLIENT_SECRET": "secret",
            "TS_HOSTNAME": "venue-a",
            "TS_TAG": "tag:venue-venue-a",
            "TS_STATE_DIR": str(state_dir)}


def test_live_state_resumes_untouched(tmp_path):
    mod = load_mod()
    api = FakeApi([device("1", "venue-a", True)])
    assert mod.bootstrap(api, env_for(tmp_path, True)) is None
    assert "DELETE" not in api.verbs()
    assert not any(url.endswith("/keys") for _, url in api.calls)


def test_dead_state_deletes_and_mints(tmp_path):
    mod = load_mod()
    api = FakeApi([device("1", "venue-a", False)])
    assert mod.bootstrap(api, env_for(tmp_path, True)) == "tskey-minted"
    assert "DELETE" in api.verbs()


def test_absent_state_deletes_stale_suffix_and_mints(tmp_path):
    mod = load_mod()
    api = FakeApi([device("1", "venue-a-1", False),
                   device("2", "venue-a2", False)])
    assert mod.bootstrap(api, env_for(tmp_path, False)) == "tskey-minted"
    deletes = [url for method, url in api.calls if method == "DELETE"]
    assert len(deletes) == 1 and deletes[0].endswith("/device/1")


def test_connected_peer_is_never_deleted(tmp_path, monkeypatch):
    mod = load_mod()
    monkeypatch.setattr(mod, "WAIT_TRIES", 2)
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    api = FakeApi([device("1", "venue-a", True)])
    with pytest.raises(mod.PeerConnected):
        mod.bootstrap(api, env_for(tmp_path, False))
    assert "DELETE" not in api.verbs()
    assert not any(url.endswith("/keys") for _, url in api.calls)


def test_expired_token_remints_once(tmp_path):
    mod = load_mod()
    api = FakeApi([], mint_failures=1)
    assert mod.bootstrap(api, env_for(tmp_path, False)) == "tskey-minted"
    mints = [1 for _, url in api.calls if url.endswith("/keys")]
    assert len(mints) == 2

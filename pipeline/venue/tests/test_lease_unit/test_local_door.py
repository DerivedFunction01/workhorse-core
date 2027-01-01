"""The local door binding: ssh coordinates, the transport
verdict, and the entry faces (local door adoption)."""

import json
import types
from pathlib import Path

import pytest

from unit_harness import lease, repo  # noqa: F401

def _door_target(tmp_path, entry=None, tgt=None):
    binding = {
        "target": tgt or {"address": "192.0.2.9", "port": 22,
                          "ssh_user": "agent", "key": "venue-key"},
        "entry": entry or {"kind": "http-connect-proxy",
                           "proxy_env": "DOOR_TEST_PROXY",
                           "proxy_port": 9999},
    }
    path = tmp_path / "door.json"
    path.write_text(json.dumps(binding))
    return {"host": "127.0.0.1", "port": 2223, "user": "agent",
            "door": {"binding": str(path)}}


def test_door_ssh_args_ride_the_binding_not_the_forwarder(tmp_path):
    lv = lease.local_venue
    args = lv.ssh_args(Path("/repo"), _door_target(tmp_path))
    joined = " ".join(args)
    assert "192.0.2.9" in joined and "127.0.0.1" not in joined
    assert "2223" not in args
    assert any(a.startswith("ProxyCommand=") and "door_connect.py" in a
               and str(tmp_path / "door.json") in a for a in args)
    assert args[-1] == "agent@192.0.2.9"


def test_door_ensure_transport_never_launches_or_restock_pins(
        tmp_path, monkeypatch):
    lv = lease.local_venue
    target = _door_target(tmp_path)
    target["start"] = ["/bin/false"]
    target["fwd_pin"] = str(tmp_path / "pin.env")

    def forbidden(*a, **k):
        raise AssertionError("the forwarder path ran for a door target")

    monkeypatch.setattr(lv, "_launch_start", forbidden)
    monkeypatch.setattr(lv, "refresh_pin", forbidden)
    monkeypatch.setattr(lv.local_door, "verdict", lambda t: False)
    assert lv.ensure_transport(target) is False
    monkeypatch.setattr(lv.local_door, "verdict", lambda t: True)
    assert lv.ensure_transport(target) is True
    monkeypatch.setattr(lv.local_door, "verdict", lambda t: None)
    assert lv.ensure_transport(target) is False


class _FakeSock:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.sent = b""
        self.closed = False

    def sendall(self, data):
        self.sent += data

    def recv(self, n):
        return self._chunks.pop(0) if self._chunks else b""

    def settimeout(self, s):
        pass

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _door_env(monkeypatch, ld, values):
    env = types.SimpleNamespace(
        get=lambda name, default=None: values.get(name, default))
    monkeypatch.setattr(
        ld, "foundation", types.SimpleNamespace(env=env))


def test_door_verdict_entry_unavailable_is_unverified(
        tmp_path, monkeypatch):
    ld = lease.local_venue.local_door
    _door_env(monkeypatch, ld, {})
    target = _door_target(tmp_path)
    assert ld.entry_available(target) is False
    assert ld.verdict(target) is None
    assert lease.local_venue.entry_available(target) is False


def test_door_verdict_established_on_banner_refused_on_407(
        tmp_path, monkeypatch):
    ld = lease.local_venue.local_door
    _door_env(monkeypatch, ld,
              {"DOOR_TEST_PROXY": "http://u:p@proxy.invalid:3128"})
    target = _door_target(tmp_path)
    assert ld.entry_available(target) is True
    ok_sock = _FakeSock(
        [b"HTTP/1.1 200 Connection Established\r\n\r\nSSH-2.0-test\r\n"])
    monkeypatch.setattr(ld.socket, "create_connection",
                        lambda dest, timeout=0: ok_sock)
    assert ld.verdict(target) is True
    assert ok_sock.sent.startswith(b"CONNECT 192.0.2.9:22 ")
    no_sock = _FakeSock(
        [b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n"])
    monkeypatch.setattr(ld.socket, "create_connection",
                        lambda dest, timeout=0: no_sock)
    assert ld.verdict(target) is False

    def unreachable(dest, timeout=0):
        raise OSError("no route")

    monkeypatch.setattr(ld.socket, "create_connection", unreachable)
    assert ld.verdict(target) is None


def test_door_probe_unverified_when_entry_unavailable(
        repo, tmp_path, monkeypatch):
    lv = lease.local_venue
    target = _door_target(tmp_path)
    monkeypatch.setattr(lv.local_door, "verdict", lambda t: None)
    monkeypatch.setattr(
        lv, "resolve_target", lambda r, s, t: ("door-t", target))
    assert lv.probe(repo, target_id="door-t") is None

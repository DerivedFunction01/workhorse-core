"""The surrogate bridge's contract pins: the manifest
declaration is allowlist-bound at preflight, the proxy
URL retargets at the bridged port with its userinfo
riding through, port claims exclude live bridges and
reclaim dead ones, and the local adapter's launch
environment carries the bridge's stamps exactly when
the record carries a surrogate block. The declaration
names a generic key only: the staging resolves it to
the deployment's registration in the untracked config,
verifies the registered wire name, and stages the
registration into the run dir — an unmapped key
refuses before anything starts.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402


def load_shape():
    return load_module(
        "manifest_shape_bridge_unit",
        REPO / "sync" / "runner" / "manifest_shape.py",
        register=True,
    )


def load_bridge():
    return load_module(
        "surrogate_bridge_unit",
        REPO / "sync" / "runner" / "surrogate_bridge.py",
        register=True,
    )


# The fictional broker profile the registry resolution
# returns in these tests (broker_profile is patched to
# it): every endpoint fact the bridge consumes — socket,
# proxy host and port, CA bundle, socket variable — is
# this row's data, never a constant in the bridge.
TEST_BROKER = {
    "id": "test-broker",
    "mode": "unix-socket-proxy",
    "authd_socket_vm": "/run/example/authd.sock",
    "egress_proxy_host": "egress-proxy.invalid",
    "egress_proxy_port": 3130,
    "ca_bundle_vm": "/run/example/ca.pem",
    "socket_env_var": "TEST_AUTHD_SOCK",
}


def _patch_broker(bridge, monkeypatch, profile=TEST_BROKER):
    monkeypatch.setattr(
        bridge, "broker_profile",
        lambda broker_id, store_path=None:
            profile if broker_id == profile["id"] else None,
    )


def test_surrogate_declaration_validates_against_the_allowlist():
    shape = load_shape()
    assert shape.manifest_shape_error({"surrogate": {"credential": "llm-provider"}}) is None
    # An unlisted credential refuses: it joins the bridge
    # by a runner change, not by declaration. A credential's
    # registered wire name is not a declaration either —
    # tracked manifests name the generic key, never the
    # registered name.
    err = shape.manifest_shape_error({"surrogate": {"credential": "custom.wire-name"}})
    assert err is not None and "custom.wire-name" in err
    # The form is exactly one key.
    for bad in ["llm-provider", {"credential": "llm-provider", "host": "x"}, {}, 42]:
        assert shape.manifest_shape_error({"surrogate": bad}) is not None, bad
    # Absent is the standing form: no bridge.
    assert shape.manifest_shape_error({}) is None


def load_staging():
    return load_module(
        "local_surrogate_unit",
        REPO / "sync" / "runner" / "local_surrogate.py",
        register=True,
    )


def _write_registrations(repo, registrations):
    config = repo / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "surrogate-credentials.json").write_text(json.dumps(registrations) + "\n")


def test_credential_registration_resolves_from_the_untracked_config(tmp_path, monkeypatch):
    bridge = load_bridge()
    _patch_broker(bridge, monkeypatch)
    repo = tmp_path / "venue"
    # No config standing: no registration, for any key.
    assert bridge.credential_registration(repo, "llm-provider") is None
    assert bridge.registered_name(repo, "llm-provider") is None
    _write_registrations(repo, {
        "llm-provider": {
            "name": "custom.test-provider",
            "probe_url": "https://example.invalid/api/v1/models",
            "broker": "test-broker",
        },
        "bare-key": "custom.bare-provider",
        "brokerless-key": {"name": "custom.brokerless-provider"},
        "ghost-broker-key": {
            "name": "custom.ghost-provider",
            "broker": "unregistered-broker",
        },
    })
    # The registration resolves its declared broker
    # through the registry: the profile's mode and socket
    # variable ride the registration the staging stages.
    assert bridge.credential_registration(repo, "llm-provider") == {
        "name": "custom.test-provider",
        "probe_url": "https://example.invalid/api/v1/models",
        "broker": "test-broker",
        "mode": "unix-socket-proxy",
        "socket_env_var": "TEST_AUTHD_SOCK",
    }
    assert bridge.registered_name(repo, "llm-provider") == "custom.test-provider"
    # Fail-closed on the broker leg: a bare-string entry
    # declares no broker, a dict entry without one names
    # none, and an unregistered broker id resolves to
    # nothing — no built-in profile stands behind any of
    # them.
    assert bridge.credential_registration(repo, "bare-key") is None
    assert bridge.credential_registration(repo, "brokerless-key") is None
    assert bridge.credential_registration(repo, "ghost-broker-key") is None
    # A key the config does not name resolves to nothing.
    assert bridge.credential_registration(repo, "unmapped-key") is None
    assert bridge.registered_name(repo, "unmapped-key") is None


def test_stage_bridge_refuses_an_unmapped_key(tmp_path):
    """An unmapped key refuses at staging, in the same
    refusal form as every staging failure: nothing starts,
    nothing is staged, no venue call is made."""
    bridge = load_bridge()
    staging = load_staging()
    repo = tmp_path / "venue"
    _write_registrations(repo, {"other-key": {"name": "custom.other-provider"}})
    calls = []

    def ssh(target, remote, input_bytes=None, timeout=90):
        calls.append(remote)
        raise AssertionError("an unmapped key must refuse before any venue call")

    uploads = []
    err = staging.stage_bridge(
        "runner-surrogate-smoke",
        {"surrogate": {"credential": "llm-provider"}},
        {"timeout_s": 600}, "run-x", set(), uploads, {},
        {"bridge": bridge, "repo": repo, "ssh": ssh, "venue": None},
    )
    assert err is not None and "llm-provider" in err, err
    assert "no credential registration" in err
    assert calls == [] and uploads == []


def test_stage_bridge_verifies_the_registered_name_and_stages_the_registration(
    tmp_path, monkeypatch
):
    """The full staging seam: the verify drive receives
    the registered wire name (never the generic key), the
    record's stamp names the declared key, and the
    registration rides the uploads into the run dir for
    the job itself."""
    bridge = load_bridge()
    staging = load_staging()
    _patch_broker(bridge, monkeypatch)
    repo = tmp_path / "venue"
    _write_registrations(repo, {
        "llm-provider": {
            "name": "custom.test-provider",
            "probe_url": "https://example.invalid/api/v1/models",
            "broker": "test-broker",
        },
    })
    ca = tmp_path / "ca-bundle.pem"
    ca.write_bytes(b"ca-bytes")
    monkeypatch.setattr(bridge, "CA_BUNDLE_VM", ca)
    monkeypatch.setattr(
        bridge, "start_bridge",
        lambda *a, **kw: {"port": 13200, "bridge_pid": 4242, "socket": bridge.SOCKET_NAME},
    )
    verified = {}

    def fake_verify(repo_, target, run_id, credential, ssh_run):
        verified["credential"] = credential
        return None

    monkeypatch.setattr(bridge, "verify_bridge", fake_verify)

    class R:
        returncode = 0
        stdout = b""
        stderr = b""

    def ssh(target, remote, input_bytes=None, timeout=90):
        return R()

    venue = SimpleNamespace(ssh_args=lambda repo_, target: ["ssh", "agent@127.0.0.1"])
    rec = {"timeout_s": 600}
    uploads = []
    err = staging.stage_bridge(
        "runner-surrogate-smoke",
        {"surrogate": {"credential": "llm-provider"}},
        rec, "run-x", set(), uploads, {},
        {"bridge": bridge, "repo": repo, "ssh": ssh, "venue": venue},
    )
    assert err is None, err
    assert verified["credential"] == "custom.test-provider"
    assert rec["surrogate"]["credential"] == "llm-provider"
    staged = dict(uploads)
    assert staged[bridge.CA_NAME] == b"ca-bytes"
    registration = json.loads(staged[bridge.REGISTRATION_NAME])
    # The staged registration carries the broker
    # resolution — id, mode, and the socket variable the
    # job reads its socket path through.
    assert registration == {
        "name": "custom.test-provider",
        "probe_url": "https://example.invalid/api/v1/models",
        "broker": "test-broker",
        "mode": "unix-socket-proxy",
        "socket_env_var": "TEST_AUTHD_SOCK",
    }


def test_proxy_url_retargets_and_preserves_userinfo():
    bridge = load_bridge()
    url = bridge.proxy_url(
        13207, environ={"HTTPS_PROXY": "http://user:pass@egress-proxy.invalid:3128"}
    )
    assert url == "http://user:pass@127.0.0.1:13207"
    # No source at all: no URL, and the adapter stamps no
    # proxy rather than a broken one.
    assert bridge.proxy_url(13207, environ={}, pin_files=[]) is None


def test_proxy_url_reads_pin_files(tmp_path):
    bridge = load_bridge()
    pin = tmp_path / ".local-fwd.env"
    pin.write_text("HTTPS_PROXY=http://u2:p2@egress-proxy.invalid:3130\n")
    url = bridge.proxy_url(13201, environ={}, pin_files=[pin])
    assert url == "http://u2:p2@127.0.0.1:13201"


def test_port_claims_exclude_live_and_reclaim_dead(tmp_path):
    bridge = load_bridge()
    repo = tmp_path / "venue"
    port = bridge.allocate_port(repo)
    assert port is not None
    # Stamp a live pid (this process): the port is held.
    claim = repo / "var" / "surrogate-bridges" / f"{port}.json"
    claim.write_text(json.dumps({"port": port, "bridge_pid": 1}) + "\n")  # pid 1 lives
    port2 = bridge.allocate_port(repo)
    assert port2 is not None and port2 != port
    # A dead pid's claim is reclaimed.
    claim.write_text(json.dumps({"port": port, "bridge_pid": 99999999}) + "\n")
    assert bridge.allocate_port(repo) == port


def test_stop_bridge_releases_the_claim(tmp_path):
    bridge = load_bridge()
    repo = tmp_path / "venue"
    port = bridge.allocate_port(repo)
    claim = repo / "var" / "surrogate-bridges" / f"{port}.json"
    assert claim.exists()
    bridge.stop_bridge(repo, {"surrogate": {"port": port}})
    assert not claim.exists()


def test_stop_bridge_reports_liveness(tmp_path):
    """The settle learns whether the bridge outlived its
    run: a live pid reports True (and is stopped), a
    dead one False, and a record with no bridge pid
    None — the stamp that names a mid-run bridge death
    on the record instead of leaving it silent."""
    import subprocess
    import time

    bridge = load_bridge()
    repo = tmp_path / "venue"
    proc = subprocess.Popen(["sleep", "30"])
    try:
        alive = bridge.stop_bridge(
            repo, {"surrogate": {"bridge_pid": proc.pid}})
        assert alive is True
        for _ in range(50):
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        assert proc.poll() is not None  # the stop landed
    finally:
        if proc.poll() is None:
            proc.kill()
    assert bridge.stop_bridge(
        repo, {"surrogate": {"bridge_pid": 99999999}}) is False
    assert bridge.stop_bridge(repo, {"surrogate": {}}) is None


def test_start_bridge_stamps_the_bridge_log(tmp_path, monkeypatch):
    """The bridge's stderr lands in a per-run log beside
    the run's daemon log, and the log's path rides the
    stamp: a bridge that dies mid-run names its own
    exit reason there."""
    bridge = load_bridge()
    repo = tmp_path / "venue"
    spawned = {}

    class FakeProc:
        pid = 4245

        def poll(self):
            return None

    def fake_popen(argv, **kw):
        spawned["kw"] = kw
        return FakeProc()

    monkeypatch.setattr(bridge.subprocess, "Popen", fake_popen)
    out = bridge.start_bridge(
        repo, {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=_venue_ssh_run(str(tmp_path / "venue-home")),
        broker=TEST_BROKER,
    )
    assert "error" not in out, out
    log = repo / "results" / "run-x.bridge.log"
    assert out["bridge_log"] == str(log)
    assert log.exists()
    err = spawned["kw"].get("stderr")
    assert err is not bridge.subprocess.DEVNULL
    assert hasattr(err, "write")  # a real file handle rode the spawn


def _venue_ssh_run(home, held_ports=()):
    """The venue channel's fake for bridge starts: the
    $HOME probe (the bridge resolves its socket path from
    the venue account's home, read venue-side) answers
    with the test's own tmp venue home — a runtime value,
    never a written home literal — and a bind probe
    answers held exactly for held_ports."""

    class R:
        def __init__(self, rc, stdout=b""):
            self.returncode = rc
            self.stdout = stdout
            self.stderr = b""

    def ssh_run(remote, input_bytes=None, timeout=30):
        if remote.startswith("printf"):
            return R(0, home.encode())
        import re

        port = int(re.search(r"127\.0\.0\.1\", (\d+)", remote).group(1))
        return R(1 if port in held_ports else 0)

    return ssh_run


def test_start_bridge_skips_a_port_held_venue_side(tmp_path, monkeypatch):
    bridge = load_bridge()
    repo = tmp_path / "venue"
    # The bind test fails for the first candidate port
    # (an orphaned listener holds it venue-side) and
    # passes for any other — the hold is a property of
    # the port, not of the call count.
    ssh_run = _venue_ssh_run(str(tmp_path / "venue-home"), held_ports={bridge.PORT_BASE})

    spawned = {}

    class FakeProc:
        pid = 4242

        def poll(self):
            return None  # alive at the bind-liveness window's end

    def fake_popen(argv, **kw):
        spawned["argv"] = argv
        return FakeProc()

    monkeypatch.setattr(bridge.subprocess, "Popen", fake_popen)
    out = bridge.start_bridge(
        repo, {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=ssh_run, broker=TEST_BROKER,
    )
    assert "error" not in out, out
    first = bridge.PORT_BASE
    assert out["port"] == first + 1  # the held candidate was skipped
    assert f"127.0.0.1:{first + 1}:" in " ".join(spawned["argv"])
    # The skipped candidate's claim was released.
    assert not (repo / "var" / "surrogate-bridges" / f"{first}.json").exists()


def test_start_bridge_retries_the_next_port_when_the_bind_dies(tmp_path, monkeypatch):
    bridge = load_bridge()
    repo = tmp_path / "venue"
    spawned = []

    class DeadProc:
        pid = 4243

        def poll(self):
            return 255  # ssh exited at bind under ExitOnForwardFailure

    class LiveProc:
        pid = 4244

        def poll(self):
            return None

    def fake_popen(argv, **kw):
        spawned.append(argv)
        # The first spawn dies at bind; the retry stands.
        return DeadProc() if len(spawned) == 1 else LiveProc()

    monkeypatch.setattr(bridge.subprocess, "Popen", fake_popen)
    out = bridge.start_bridge(
        repo, {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=_venue_ssh_run(str(tmp_path / "venue-home")),
        broker=TEST_BROKER,
    )
    assert "error" not in out, out
    assert len(spawned) == 2
    assert out["port"] == bridge.PORT_BASE + 1
    # The dead candidate's claim was released, the live one stands.
    claims = repo / "var" / "surrogate-bridges"
    assert not (claims / f"{bridge.PORT_BASE}.json").exists()
    assert (claims / f"{bridge.PORT_BASE + 1}.json").exists()


def test_start_bridge_refuses_without_a_venue_channel(tmp_path):
    """The bridge socket path is the venue account's own
    $HOME, resolved venue-side: with no channel to resolve
    it, the start refuses rather than constructing a home
    path locally from the target's user name."""
    bridge = load_bridge()
    out = bridge.start_bridge(
        tmp_path / "venue", {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=None, broker=TEST_BROKER,
    )
    assert "home does not resolve" in out["error"], out


def test_start_bridge_socket_path_is_the_venues_home(tmp_path, monkeypatch):
    """The -R forward's socket path is built from the
    home the venue itself answered, under runs/<run_id>
    — the run dir the dispatch created there."""
    bridge = load_bridge()
    repo = tmp_path / "venue"
    home = str(tmp_path / "venue-home")
    spawned = {}

    class FakeProc:
        pid = 4246

        def poll(self):
            return None

    def fake_popen(argv, **kw):
        spawned["argv"] = argv
        return FakeProc()

    monkeypatch.setattr(bridge.subprocess, "Popen", fake_popen)
    out = bridge.start_bridge(
        repo, {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=_venue_ssh_run(home), broker=TEST_BROKER,
    )
    assert "error" not in out, out
    joined = " ".join(spawned["argv"])
    # Both forwards name the broker profile's endpoints:
    # the socket forward targets its registered authd
    # socket, and the TCP forward its registered egress
    # proxy host and port.
    assert f"{home}/runs/run-x/{bridge.SOCKET_NAME}:{TEST_BROKER['authd_socket_vm']}" in joined
    assert f"127.0.0.1:{out['port']}:egress-proxy.invalid:3130" in joined
    # The stamp carries the broker resolution for the
    # adapter's launch environment.
    assert out["broker"] == "test-broker"
    assert out["mode"] == "unix-socket-proxy"
    assert out["socket_env_var"] == "TEST_AUTHD_SOCK"


def test_start_bridge_names_the_bind_when_every_candidate_dies(tmp_path, monkeypatch):
    bridge = load_bridge()
    repo = tmp_path / "venue"

    class DeadProc:
        pid = 4245

        def poll(self):
            return 255

    monkeypatch.setattr(bridge.subprocess, "Popen", lambda argv, **kw: DeadProc())
    out = bridge.start_bridge(
        repo, {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=_venue_ssh_run(str(tmp_path / "venue-home")),
        broker=TEST_BROKER,
    )
    assert "exited at bind" in out["error"], out


def test_start_bridge_refuses_without_a_resolved_broker(tmp_path, monkeypatch):
    """Fail-closed: with no broker argument and no
    staging resolution remembered, the start refuses —
    there is no built-in profile to fall back to."""
    bridge = load_bridge()
    monkeypatch.setattr(bridge, "_resolved_broker", None)
    out = bridge.start_bridge(
        tmp_path / "venue", {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=_venue_ssh_run(str(tmp_path / "venue-home")),
    )
    assert "no broker profile is resolved" in out["error"], out


def test_start_bridge_direct_mode_starts_nothing(tmp_path, monkeypatch):
    """A direct broker declares no socket proxy: the
    start spawns no bridge, claims no port, and stamps
    the mode alone — the job launches unbridged by the
    registration's own declaration, and there is no
    bridged socket for the verify drive to refuse on."""
    bridge = load_bridge()
    monkeypatch.setattr(
        bridge.subprocess, "Popen",
        lambda *a, **kw: (_ for _ in ()).throw(
            AssertionError("a direct broker spawns no bridge")),
    )
    direct = {"id": "direct-broker", "mode": "direct"}
    out = bridge.start_bridge(
        tmp_path / "venue", {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=None, broker=direct,
    )
    assert out == {"broker": "direct-broker", "mode": "direct",
                   "socket_env_var": None, "socket": None}, out
    monkeypatch.setattr(bridge, "_resolved_broker", direct)
    assert bridge.verify_bridge(
        tmp_path / "venue", {}, "run-x", "custom.test-provider", None) is None


def test_start_bridge_env_passthru_stamps_the_variable(tmp_path, monkeypatch):
    """An env-passthru broker starts no forwards: its
    socket rides the dispatch environment under its
    registered variable, the stamp names that variable
    for the adapter to pass through, and a dispatch
    environment that does not carry the variable
    refuses the start."""
    bridge = load_bridge()
    monkeypatch.setattr(
        bridge.subprocess, "Popen",
        lambda *a, **kw: (_ for _ in ()).throw(
            AssertionError("an env-passthru broker spawns no bridge")),
    )
    passthru = {"id": "env-broker", "mode": "env-passthru",
                "socket_env_var": "TEST_AUTHD_SOCK"}
    monkeypatch.delenv("TEST_AUTHD_SOCK", raising=False)
    out = bridge.start_bridge(
        tmp_path / "venue", {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=None, broker=passthru,
    )
    assert "does not carry" in out["error"], out
    monkeypatch.setenv("TEST_AUTHD_SOCK", "/run/example/authd.sock")
    out = bridge.start_bridge(
        tmp_path / "venue", {"user": "agent"}, "run-x", 600,
        lambda repo_, target: ["ssh", "agent@127.0.0.1"],
        ssh_run=None, broker=passthru,
    )
    assert out == {"broker": "env-broker", "mode": "env-passthru",
                   "socket_env_var": "TEST_AUTHD_SOCK",
                   "socket": None}, out
    # The adapter's passthru read: the dispatch
    # environment's value under the registered variable.
    assert bridge.passthru_socket_value(out) == "/run/example/authd.sock"

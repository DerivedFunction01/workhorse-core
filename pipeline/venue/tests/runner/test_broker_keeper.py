"""Broker keeper: the probe/mirror/restore pass over a fake
venue transport.

The keeper's ssh and scp are its only venue contact; the
specimens patch both with a stateful fake venue whose broker
answers the healthcheck only after a restore runs, and whose
staging digests are whatever the fake was seeded with. The
pass forms pinned: a healthy broker ships nothing and runs
nothing; a down broker mirrors exactly the stale files, runs
the restore once, and re-probes; a restore that does not
bring the broker back is a down verdict, never a success.
"""

import hashlib
import importlib.util
import json
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KEEPER = ROOT / "bin" / "broker-keeper"

_MOD = None


def load_keeper(fresh=False):
    """The keeper module, cached across the file's passes:
    _run_pass replaces the module's _ssh/_scp seams with
    the fake venue's, so a specimen whose subject is one
    of those seams itself loads fresh (fresh=True) and
    gets the keeper's own seam back."""
    global _MOD
    if _MOD is None or fresh:
        spec = importlib.util.spec_from_loader(
            "broker_keeper_under_test",
            SourceFileLoader("broker_keeper_under_test", str(KEEPER)))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not fresh:
            _MOD = mod
        return mod
    return _MOD


class FakeVenue:
    """healthy: the probe's answer. staging: {name: digest}
    the venue's broker-restore already carries."""

    probe_script = None

    def __init__(self, healthy, staging=None, restore_works=True):
        self.healthy = healthy
        self.staging = dict(staging or {})
        self.restore_works = restore_works
        self.ssh_scripts = []
        self.shipped = []

    def ssh(self, repo, target, script, timeout):
        self.ssh_scripts.append(script)
        if script == self.probe_script:
            if self.healthy:
                return 0, "BROKER-HEALTHY\n"
            return 0, "BROKER-DOWN socket-missing\n"
        if "sha256sum" in script:
            lines = [f"{digest}  {name}" for name, digest in self.staging.items()]
            return 0, "\n".join(lines) + ("\n" if lines else "")
        if "restore.sh" in script:
            if self.restore_works:
                self.healthy = True
                return 0, "broker-restore: socket stands, pid 42\n"
            return 1, "broker-restore: no socket after launch\n"
        raise AssertionError(f"unexpected ssh script: {script[:60]}")

    def scp(self, repo, target, local, remote_path):
        data = Path(local).read_bytes()
        name = remote_path.rsplit("/", 1)[-1]
        self.staging[name] = hashlib.sha256(data).hexdigest()
        self.shipped.append(name)
        return True


MANIFEST = {
    "files": ["broker_pkg.tar.gz", "pylibs.tar.gz", "run_broker.py"],
    "package_tarball": "broker_pkg.tar.gz",
    "probe_client_module": "broker_pkg.infra.broker.broker_client",
    "probe_client_class": "HostBrokerClient",
    "probe_broker_module": "broker_pkg.infra.broker.host_broker",
    "probe_url_attr": "HEALTHCHECK_URL",
    "server_module": "broker_pkg.infra.broker.broker_server",
    "server_class": "HostBroker",
    "http_client_module": "broker_pkg.infra.host_http.client",
    "http_client_class": "HostHttpClient",
}


def _bundle(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    for name in MANIFEST["files"]:
        (bundle / name).write_bytes(f"payload-{name}".encode())
    (bundle / "broker-bundle.json").write_text(json.dumps(MANIFEST))
    asset = tmp_path / "broker-restore.sh"
    asset.write_text("#!/usr/bin/env bash\n# restore\n")
    return bundle, asset


def _run_pass(mod, venue, bundle, asset):
    mod._ssh = venue.ssh
    mod._scp = venue.scp
    venue.probe_script = mod._probe_script(mod._load_manifest(bundle))
    return mod.keeper_pass(Path("/repo"), {"session": "local-fixture"}, bundle, asset)


def test_declaration_dummy_battery_matches():
    mod = load_keeper()
    cases = mod._argv.dummy(mod.DECLARATION)
    assert cases and all(c["matched"] for c in cases)


def test_healthy_broker_is_left_alone(tmp_path):
    mod = load_keeper()
    bundle, asset = _bundle(tmp_path)
    venue = FakeVenue(healthy=True)
    verdict = _run_pass(mod, venue, bundle, asset)
    assert verdict["broker"] == "healthy"
    assert venue.shipped == []
    assert mod.RESTORE_RUN not in venue.ssh_scripts


def test_down_broker_is_mirrored_restored_and_reprobed(tmp_path):
    mod = load_keeper()
    bundle, asset = _bundle(tmp_path)
    venue = FakeVenue(healthy=False)
    verdict = _run_pass(mod, venue, bundle, asset)
    assert verdict["broker"] == "restored"
    assert sorted(venue.shipped) == [
        "broker-bundle.json", "broker_pkg.tar.gz", "pylibs.tar.gz",
        "restore.sh", "run_broker.py"]
    assert venue.ssh_scripts.count(mod.RESTORE_RUN) == 1


def test_only_stale_files_are_shipped(tmp_path):
    mod = load_keeper()
    bundle, asset = _bundle(tmp_path)
    current = {
        name: hashlib.sha256((bundle / name).read_bytes()).hexdigest()
        for name in ("broker_pkg.tar.gz", "run_broker.py", "broker-bundle.json")
    }
    current["restore.sh"] = hashlib.sha256(asset.read_bytes()).hexdigest()
    venue = FakeVenue(healthy=False, staging=current)
    verdict = _run_pass(mod, venue, bundle, asset)
    assert verdict["broker"] == "restored"
    assert venue.shipped == ["pylibs.tar.gz"]


def test_failed_restore_is_a_down_verdict(tmp_path):
    mod = load_keeper()
    bundle, asset = _bundle(tmp_path)
    venue = FakeVenue(healthy=False, restore_works=False)
    verdict = _run_pass(mod, venue, bundle, asset)
    assert verdict["broker"] == "down"


class FlakyProbeVenue(FakeVenue):
    """The probe's first answer is transport garbage (a
    banner timeout's empty output); the second is the
    broker's real answer."""

    def __init__(self):
        super().__init__(healthy=True)
        self.probe_calls = 0

    def ssh(self, repo, target, script, timeout):
        if script == self.probe_script:
            self.probe_calls += 1
            if self.probe_calls == 1:
                self.ssh_scripts.append(script)
                return 255, "Connection timed out during banner exchange\n"
        return super().ssh(repo, target, script, timeout)


def test_unreadable_probe_retries_before_any_verdict(tmp_path):
    """Banner patience: a probe that produces
    no answer is retried once before it counts — a live
    broker behind a slow banner is healthy, not restored,
    and not reported down."""
    mod = load_keeper()
    bundle, asset = _bundle(tmp_path)
    venue = FlakyProbeVenue()
    verdict = _run_pass(mod, venue, bundle, asset)
    assert verdict["broker"] == "healthy"
    assert venue.probe_calls == 2
    assert venue.shipped == []
    assert mod.RESTORE_RUN not in venue.ssh_scripts


def test_scp_retries_once_on_failure(tmp_path, monkeypatch):
    """A ship that fails once (the banner window) and then
    lands returns True on the second attempt."""
    mod = load_keeper(fresh=True)
    calls = []

    class _Proc:
        def __init__(self, rc):
            self.returncode = rc

    def fake_run(args, **kwargs):
        calls.append(args)
        return _Proc(1 if len(calls) == 1 else 0)

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    local = tmp_path / "f.bin"
    local.write_bytes(b"x")
    target = {"port": 2222, "identity_file": "/k",
              "user": "agent", "host": "127.0.0.1"}
    assert mod._scp(Path("/repo"), target, local, "broker-restore/f.bin") is True
    assert len(calls) == 2


def test_keeper_ssh_args_carry_the_raised_connect_bound():
    """The keeper's argv replaces the shared 20s connect
    bound with its own patience, in place."""
    mod = load_keeper()
    target = {"port": 2222, "identity_file": "/k",
              "user": "agent", "host": "127.0.0.1"}
    argv = mod._keeper_ssh_args(Path("/repo"), target)
    assert f"ConnectTimeout={mod.CONNECT_TIMEOUT_S}" in argv
    assert "ConnectTimeout=20" not in argv

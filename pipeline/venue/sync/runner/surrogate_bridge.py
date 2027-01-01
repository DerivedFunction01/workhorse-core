#!/usr/bin/env python3
"""The surrogate bridge: surrogate reachability for a local
job, for one allowlisted credential, carried over the
standing venue SSH channel.
A decision driver resolves its credential in-process
"""

import importlib.util
import sys
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse, urlunparse
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

CA_NAME = "ca-bundle.pem"
SOCKET_NAME = ".auth.sock"
PORT_BASE = 13200
PORT_SLOTS = 100
CREDENTIALS_CONFIG_NAME = "surrogate-credentials.json"
REGISTRATION_NAME = "surrogate-registration.json"

# -- broker profile resolution (contract 01) ------------------------
# The bridge's endpoint facts live in the pipeline
# registry's brokers section, in the untracked live store

_paths_spec = importlib.util.spec_from_file_location(
    "venue_paths", Path(__file__).parent.parent.parent / "paths.py")
_paths = importlib.util.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

_REGISTRY_STORE = _paths.REGISTRY_STORE
_BINDINGS_PATH = _paths.REGISTRY_BINDINGS


def _load_bindings():
    spec = importlib.util.spec_from_file_location(
        "pipeline_registry_bindings", _BINDINGS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _BrokerView:
    """The one registry surface broker_for reads: the
    brokers rows of the live store, or none when the
    store does not stand or does not parse."""

    def __init__(self, rows):
        self._rows = rows

    def brokers(self):
        return self._rows


def broker_profile(broker_id, store_path=None) -> "dict | None":
    """The registered broker profile an id names, or None
    — an unregistered broker means the bridge does not
    run, never that it falls back to a built-in profile."""
    try:
        data = json.loads(Path(store_path or _REGISTRY_STORE).read_text())
        rows = data.get("brokers")
    except (OSError, ValueError, AttributeError):
        rows = None
    if not isinstance(rows, list):
        return None
    return _load_bindings().broker_for(_BrokerView(rows), broker_id)


# The broker profile the staging resolved for this
# dispatch, remembered for the module's other readers:
# the CA-bundle path the staging checks and stages
_resolved_broker: "dict | None" = None


def __getattr__(name):
    # CA_BUNDLE_VM is the resolved broker's ca_bundle_vm,
    # never a tracked constant: before a broker resolves
    # (or when its profile carries no bundle) it reads as
    if name == "CA_BUNDLE_VM":
        if _resolved_broker and _resolved_broker.get("ca_bundle_vm"):
            return Path(_resolved_broker["ca_bundle_vm"])
        return Path("/nonexistent/surrogate-ca-bundle.pem")
    raise AttributeError(name)


def ca_bundle_path(broker: dict) -> "Path | None":
    """The VM-side egress CA bundle a broker profile
    names, or None when the profile carries none."""
    raw = broker.get("ca_bundle_vm")
    return Path(raw) if isinstance(raw, str) and raw else None


def passthru_socket_value(broker_or_stamp, environ=None) -> "str | None":
    """An env-passthru broker's socket value: the dispatch
    environment's entry under the profile's registered
    socket variable, passed through to the launch
    """
    environ = env.mapping() if environ is None else environ
    var = broker_or_stamp.get("socket_env_var")
    if not isinstance(var, str) or not var:
        return None
    value = environ.get(var)
    return value if isinstance(value, str) and value else None


def credential_registration(repo: Path, key: str) -> "dict | None":
    """The deployment's registration for a manifest's
    generic credential key, read from the untracked
    config (config/surrogate-credentials.json, seeded
    """
    global _resolved_broker
    try:
        raw = json.loads((repo / "config" / CREDENTIALS_CONFIG_NAME).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    entry = raw.get(key)
    if not isinstance(entry, dict) \
            or not isinstance(entry.get("name"), str) or not entry["name"]:
        return None
    broker_id = entry.get("broker")
    if not isinstance(broker_id, str) or not broker_id:
        return None
    profile = broker_profile(broker_id)
    if profile is None:
        return None
    _resolved_broker = profile
    probe = entry.get("probe_url")
    return {
        "name": entry["name"],
        "probe_url": probe if isinstance(probe, str) and probe else None,
        "broker": broker_id,
        "mode": profile.get("mode"),
        "socket_env_var": profile.get("socket_env_var"),
    }


def registered_name(repo: Path, key: str) -> "str | None":
    """The registered wire name for a generic credential
    key, or None when the deployment config names none."""
    registration = credential_registration(repo, key)
    return registration["name"] if registration else None

# The venue-side verification drive: fetch the declared
# credential's surrogate over the bridged socket and
# report only its form. Stdlib only, like the payloads it
_VERIFY = r"""
import json, socket, sys
from http.client import HTTPResponse
name, sock = sys.argv[1], sys.argv[2]
body = json.dumps({"name": name}).encode()
req = (b"POST /v1/credentials/surrogate HTTP/1.1\r\nHost: localhost\r\n"
       b"Content-Type: application/json\r\nContent-Length: "
       + str(len(body)).encode() + b"\r\n\r\n" + body)
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(10)
s.connect(sock)
s.sendall(req)
resp = HTTPResponse(s)
resp.begin()
if resp.status != 200:
    print(f"auth-daemon status {resp.status}")
    raise SystemExit(1)
payload = json.loads(resp.read().decode())
ok = any(
    isinstance(e, dict) and str(e.get("surrogate", "")).startswith("hsurr:")
    for e in payload.get("credentials", [])
)
print("surrogate-ok" if ok else "no-surrogate-in-response")
raise SystemExit(0 if ok else 1)
"""


def proxy_url(port: int, environ=None, pin_files=()) -> "str | None":
    """The job's HTTPS_PROXY value: the host egress proxy
    URL with its host:port retargeted at the bridged
    container-local port. The source URL is the dispatch
    """
    environ = env.mapping() if environ is None else environ
    raw = (environ.get("HTTPS_PROXY") or "").strip()
    if not raw:
        for pin in pin_files:
            try:
                for line in Path(pin).read_text().splitlines():
                    if line.startswith("HTTPS_PROXY=") and line.split("=", 1)[1].strip():
                        raw = line.split("=", 1)[1].strip()
                        break
            except OSError:
                continue
            if raw:
                break
    if not raw:
        return None
    u = urlparse(raw)
    netloc = f"{u.username}:{u.password}@" if u.username else ""
    netloc += f"127.0.0.1:{port}"
    return urlunparse((u.scheme or "http", netloc, "", "", "", ""))


def bridge_log_path(repo: Path, run_id: str) -> Path:
    """The bridge ssh's stderr home for a run: beside
    the run's daemon log in the results tree. A bridge
    that dies mid-run names its exit reason there —
    """
    return repo / "results" / f"{run_id}.bridge.log"


def _claims_dir(repo: Path) -> Path:
    d = repo / "var" / "surrogate-bridges"
    d.mkdir(parents=True, exist_ok=True)
    return d


def allocate_port(repo: Path, exclude=()) -> "int | None":
    """Claim a bridge port under var/surrogate-bridges: one
    claim file per port, carrying the claiming run id and
    bridge pid once known; a claim whose pid is dead (or
    """
    claims = _claims_dir(repo)
    for slot in range(PORT_SLOTS):
        port = PORT_BASE + slot
        if port in exclude:
            continue
        claim = claims / f"{port}.json"
        try:
            held = json.loads(claim.read_text())
            pid = held.get("bridge_pid")
            if pid:
                try:
                    os.kill(int(pid), 0)
                    continue  # a live bridge holds this port
                except PermissionError:
                    continue  # alive, another user's: held
                except (OSError, ValueError):
                    pass  # dead bridge: reclaim
        except (OSError, json.JSONDecodeError):
            pass  # no claim: take it
        claim.write_text(json.dumps({"port": port}) + "\n")
        return port
    return None


def _release_port(repo: Path, port: int) -> None:
    try:
        (repo / "var" / "surrogate-bridges" / f"{port}.json").unlink()
    except OSError:
        pass


def _port_free_on_venue(port: int, ssh_run) -> bool:
    """A bind test inside the container: the VM-side claim
    registry cannot see a listener a dead bridge's sshd
    session left behind (the container session outlives
    """
    probe = (
        "python3 -c 'import socket, sys; s = socket.socket(); "
        f"s.bind((\"127.0.0.1\", {port})); s.close()'"
    )
    try:
        r = ssh_run(probe, input_bytes=None, timeout=30)
    except Exception:  # noqa: BLE001 — an unanswered probe is a held port
        return False
    return r.returncode == 0


def _venue_home(ssh_run) -> "str | None":
    """The venue account's home, resolved venue-side over
    the venue channel: the shell there expands $HOME, so
    the bridge socket path is the venue's own fact, never
    """
    if ssh_run is None:
        return None
    try:
        r = ssh_run('printf %s "$HOME"', input_bytes=None, timeout=30)
    except Exception:  # noqa: BLE001 — an unanswered probe resolves nothing
        return None
    if getattr(r, "returncode", 1) != 0:
        return None
    home = (getattr(r, "stdout", b"") or b"").decode(errors="replace").strip()
    return home if home.startswith("/") and "\n" not in home else None


def _remote_sock(run_id: str, ssh_run) -> "str | None":
    """The bridge socket's venue-side path, under the
    venue account's resolved home (the run dir the
    dispatch created there: $HOME/runs/<run_id>)."""
    home = _venue_home(ssh_run)
    if home is None:
        return None
    return f"{home}/runs/{run_id}/{SOCKET_NAME}"


def start_bridge(repo: Path, target: dict, run_id: str, timeout_s: int, ssh_args, ssh_run=None, broker: dict = None) -> dict:
    """Start the run's bridge and verify it venue-side.
    Returns {"port", "bridge_pid", "socket", "broker",
    "mode", "socket_env_var"} on success or {"error": ...}
    """
    if broker is None:
        broker = _resolved_broker
    if broker is None:
        return {"error": "surrogate bridge: no broker profile is resolved for this dispatch — the credential's registration declares no registered broker (pipeline registry, brokers section)"}
    mode = broker.get("mode")
    stamp = {"broker": broker.get("id"), "mode": mode,
             "socket_env_var": broker.get("socket_env_var")}
    if mode == "direct":
        return {**stamp, "socket": None}
    if mode == "env-passthru":
        if passthru_socket_value(broker) is None:
            return {"error": f"surrogate bridge: the env-passthru broker {broker.get('id')!r} names socket variable {broker.get('socket_env_var')!r}, which the dispatch environment does not carry"}
        return {**stamp, "socket": None}
    if mode != "unix-socket-proxy":
        return {"error": f"surrogate bridge: broker {broker.get('id')!r} carries unknown mode {mode!r}"}
    remote_sock = _remote_sock(run_id, ssh_run)
    if remote_sock is None:
        return {"error": "surrogate bridge: the venue account's home does not resolve over the venue channel — the bridge socket path is the venue's own $HOME, never a locally constructed home path"}
    # The self-expire bound: the bridge can outlive its run
    # by the margin and no longer, settle or no settle.
    expire_s = int(timeout_s) + tunables.value("surrogate_expire_margin_s")
    tried = set()
    bind_died = False
    for _attempt in range(6):
        candidate = allocate_port(repo, exclude=tried)
        if candidate is None:
            return {"error": "surrogate bridge: every bridge port is held by a live bridge"}
        if ssh_run is not None and not _port_free_on_venue(candidate, ssh_run):
            tried.add(candidate)
            _release_port(repo, candidate)
            continue
        argv = ssh_args(repo, target) + [
            "-N",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=3",
            "-R", f"{remote_sock}:{broker['socket_path_vm']}",
            "-R", f"127.0.0.1:{candidate}:{broker['egress_proxy_host']}:{broker['egress_proxy_port']}",
        ]
        log_path = bridge_log_path(repo, run_id)
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_fh = open(log_path, "ab")  # noqa: SIM115 — the child holds it
        except OSError:
            log_fh = None
        proc = subprocess.Popen(
            ["timeout", str(expire_s)] + argv,
            stdout=subprocess.DEVNULL,
            stderr=log_fh if log_fh is not None else subprocess.DEVNULL,
            start_new_session=True,
        )
        if log_fh is not None:
            log_fh.close()
        # The bind-liveness window: an ssh whose forward bind
        # collides (a concurrent build took the port after the
        # venue probe read it free, or an orphaned listener
        deadline = time.monotonic() + 1.0
        while proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        if proc.poll() is not None:
            bind_died = True
            tried.add(candidate)
            _release_port(repo, candidate)
            continue
        claim = _claims_dir(repo) / f"{candidate}.json"
        claim.write_text(json.dumps({"port": candidate, "run_id": run_id, "bridge_pid": proc.pid}) + "\n")
        return {**stamp, "port": candidate, "bridge_pid": proc.pid, "socket": SOCKET_NAME, "bridge_log": str(log_path), "_proc": proc}
    if bind_died:
        return {"error": "surrogate bridge: every candidate bridge ssh exited at bind (forward collision with a concurrent build or an orphaned listener)"}
    return {"error": "surrogate bridge: every candidate port is held venue-side (orphaned listeners from dead bridges)"}


def verify_bridge(repo: Path, target: dict, run_id: str, credential: str, ssh_run) -> "str | None":
    """Drive the surrogate fetch over the bridged socket
    from inside the container: None when an hsurr:*
    surrogate answers for the declared credential, else
    """
    if _resolved_broker is not None \
            and _resolved_broker.get("mode") != "unix-socket-proxy":
        return None
    sock = _remote_sock(run_id, ssh_run)
    if sock is None:
        return (f"surrogate bridge did not verify for {credential}: "
                "the venue account's home does not resolve over the venue channel")
    remote = f"python3 - {credential} {sock}"
    deadline = time.monotonic() + 45
    last = "bridge socket never answered"
    while time.monotonic() < deadline:
        r = ssh_run(remote, input_bytes=_VERIFY.encode(), timeout=30)
        out = (r.stdout or b"").decode(errors="replace").strip()
        if r.returncode == 0 and "surrogate-ok" in out:
            return None
        last = out or (r.stderr or b"").decode(errors="replace").strip()[-160:]
        time.sleep(3)
    return f"surrogate bridge did not verify for {credential}: {last}"


def stop_bridge(repo: Path, rec: dict) -> "bool | None":
    """The settle-path teardown: stop the record's bridge
    (best-effort — the self-expire bound is the backstop)
    and release its port claim. Returns whether the
    """
    block = rec.get("surrogate") or {}
    pid = block.get("bridge_pid")
    alive = None
    if pid:
        try:
            os.kill(int(pid), 0)
            alive = True
        except (OSError, ValueError):
            alive = False
    if pid:
        # The bridge was started in its own session, so its
        # pid is its process group's: the group kill takes
        # the timeout wrapper and the ssh together.
        try:
            os.killpg(int(pid), 15)
        except (OSError, ValueError):
            try:
                os.kill(int(pid), 15)
            except (OSError, ValueError):
                pass
    port = block.get("port")
    if port:
        _release_port(repo, int(port))
    return alive

#!/usr/bin/env python3
"""The surrogate bridge: surrogate reachability for a local
job, for one allowlisted credential, carried over the
standing venue SSH channel.

A decision driver resolves its credential in-process
(dynamic_credentials.add_surrogate_to_request): it POSTs
the credential's name to an auth-daemon unix socket and receives
an hsurr:* surrogate, which the host-side egress proxy
swaps for the real credential on the outbound request to
the credential's registered host. Both facilities are
VM-local — a venue job environment carries neither the
socket nor the proxy route (probed on the standing local target and on a
Colab session) — so a manifest that declares
`surrogate` gets them bridged at dispatch:

- one bridge ssh process per run, over the venue's own
  ssh argv, carrying two reverse forwards: the VM's auth-daemon
  socket to a socket inside the run dir, and a
  container-local TCP port to the egress proxy;
- the egress CA bundle staged into the run dir as an
  upload by the dispatch (the proxy terminates TLS, so
  the job's clients must trust its CA);
- the launch environment stamped by the local adapter
  from the record's surrogate block: the broker's
  registered socket environment variable (its name is
  the broker profile's `socket_env_var`, never a
  constant in tracked code), HTTPS_PROXY / https_proxy
  retargeted at the bridged port (the proxy's own
  credential rides the URL's userinfo, read from the
  dispatch process's environment or the venue pin files
  — it is never written to the record), and the CA
  variables at the staged bundle.

The bridge's endpoint facts — the VM-side auth-daemon socket,
the egress proxy host and port, the CA bundle path, and
the socket environment variable's name — are not
constants in this module: they are the broker profile
the credential's registration declares, resolved
fail-closed from the pipeline registry's `brokers`
section (contract 01; pipeline/registry/bindings.py
`broker_for`) in the untracked live store. A broker
whose mode is `env-passthru` carries its socket in the
dispatch environment under its registered variable and
needs no forwards; a `direct` broker needs no bridge at
all. An unregistered broker id, or a registration that
declares none, refuses at staging — there is no built-in
profile to fall back to.

The bridge's lifetime is the run's: it starts after the
record's claim and before the launch, its pid rides the
record, the settle path stops it, and a self-expire bound
(timeout_s + margin, enforced by the bridge's own timeout
wrapper) closes it even if no settle ever reads the
record. A bridge that does not verify — the surrogate
fetch driven over the bridged socket before the launch —
refuses the dispatch: a job that declared a credential
never launches unbridged.

The manifest names its credential by a generic key; the
registered wire name the auth daemon answers to is a provider
identity, so it lives only in the deployment's untracked
config (config/surrogate-credentials.json), and the
staging resolves key → registration before the bridge
starts: the verify drive posts the registered name,
exactly as the credential's own driver does in-process,
and the registration rides the run's uploads so the job
itself reads the same name and probe target. A key with
no configured registration refuses at staging.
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

CA_NAME = "ca-bundle.pem"
SOCKET_NAME = ".auth.sock"
PORT_BASE = 13200
PORT_SLOTS = 100
EXPIRE_MARGIN_S = 1800
CREDENTIALS_CONFIG_NAME = "surrogate-credentials.json"
REGISTRATION_NAME = "surrogate-registration.json"

# -- broker profile resolution (contract 01) ------------------------
# The bridge's endpoint facts live in the pipeline
# registry's brokers section, in the untracked live store
# beside this package (pipeline/registry/var/registry.json).
# The store and bindings paths are the venue paths spine's
# (paths.py at the package root — the ONE path home, loaded
# by path here in the venue's standing load form, as
# foundation.py loads it); this module derives no root of
# its own. The bindings module is loaded by path — the
# venue's standing load form — and the store is read with
# the registry's own fail-closed discipline: a missing or
# malformed store, or an unregistered id, resolves to no
# profile, and the bridge refuses.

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
# (exposed as CA_BUNDLE_VM below) and the bridge start's
# default profile. One bridge stands per dispatch, so
# the resolution is per-process state, set exactly once
# by credential_registration before anything starts.
_resolved_broker: "dict | None" = None


def __getattr__(name):
    # CA_BUNDLE_VM is the resolved broker's ca_bundle_vm,
    # never a tracked constant: before a broker resolves
    # (or when its profile carries no bundle) it reads as
    # a path that does not stand, so the staging's
    # existence check refuses cleanly.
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
    environment unchanged. None when the variable is
    unregistered or unset — the adapter stamps nothing."""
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
    from the tracked example of the same name):
    {"name": the registered wire name the auth daemon answers
    to, "probe_url": the credential's probe target, or
    None when the registration carries none, "broker":
    the id of the broker profile the bridge resolves for
    this credential, "mode": that profile's mode,
    "socket_env_var": that profile's socket environment
    variable, or None when the profile carries none}.
    The broker id is the manifest chain's declaration:
    the manifest names the credential key, and the key's
    registration names the broker — the profile itself
    (socket, proxy, CA bundle) is registry data, resolved
    here through broker_profile. A registration naming
    no broker, or a broker the registry does not carry,
    resolves to None — fail-closed, as a registration
    that does not stand at all. A bare-string entry is
    the name alone and so declares no broker: None."""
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
# precedes; the surrogate value itself is never printed.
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
    environment's HTTPS_PROXY, falling back to the venue
    pin files (the forwarder's own source, each holding an
    HTTPS_PROXY= line); its userinfo — the proxy credential
    — rides through unchanged and is never logged or
    recorded by this module's callers."""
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
    with the stream discarded, a dead bridge left no
    evidence at all (the shard-A window:
    five verified bridges died inside two minutes and
    nothing on either side recorded why)."""
    return repo / "results" / f"{run_id}.bridge.log"


def _claims_dir(repo: Path) -> Path:
    d = repo / "var" / "surrogate-bridges"
    d.mkdir(parents=True, exist_ok=True)
    return d


def allocate_port(repo: Path, exclude=()) -> "int | None":
    """Claim a bridge port under var/surrogate-bridges: one
    claim file per port, carrying the claiming run id and
    bridge pid once known; a claim whose pid is dead (or
    not yet stamped, older than a dispatch's span) is
    reclaimed. Ports in exclude are skipped without a
    claim — a caller that just released a claim (a
    candidate the venue reported held) must not be handed
    the same port back. Returns the port, or None when
    every slot is held by a live bridge."""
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
    its client across a transport drop), so port selection
    consults the venue itself. A probe that cannot answer
    reads as held — the next candidate is cheaper than a
    bridge that cannot bind."""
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
    a home path constructed locally from the target's user
    name (the portability guard's absolute-home-path shape
    is exactly that construction). None when no channel is
    given or the channel cannot answer — the callers
    refuse rather than guess a home."""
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
    — the caller refuses the dispatch on an error, having
    launched nothing. ssh_args is the venue channel's argv
    builder (local_venue.ssh_args), so the bridge rides
    the same transport as every venue exec; ssh_run, when
    given, is the dispatch's venue exec binding and port
    selection consults the container for each candidate (a
    listener orphaned by a dead bridge is invisible to the
    VM-side claims). The bridge socket's venue path
    resolves through ssh_run (the venue account's $HOME,
    read venue-side); with no channel to resolve it, the
    start refuses.

    The broker profile is the staging's resolution (the
    credential registration's declared broker, resolved
    through broker_profile and remembered at
    credential_registration); the broker argument names
    it explicitly where a caller holds it directly. No
    resolved profile is a refusal — there is no built-in
    profile. A `direct` broker starts nothing and stamps
    its mode alone: the job launches with no socket and
    no proxy, by the registration's own declaration. An
    `env-passthru` broker likewise starts no forwards —
    its socket rides the dispatch environment under its
    registered variable, which the stamp names for the
    adapter to pass through."""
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
    expire_s = int(timeout_s) + EXPIRE_MARGIN_S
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
        # reappeared) exits under ExitOnForwardFailure within
        # about a second, and a dead bridge otherwise presents
        # only at verify time — 45 s of retries against a
        # socket that will never exist, reported as the
        # socket's absence rather than the bind's failure.
        # A proc alive at the window's end stands; verify
        # remains the backstop for a merely slow bind.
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
    the refusal text. ssh_run(remote, input_bytes, timeout)
    is the dispatch's own venue exec binding. A broker
    whose mode is not unix-socket-proxy bridges no socket,
    so there is nothing to drive: the env-passthru socket
    is the dispatch environment's own, and a direct
    broker declares no credential channel — both verify
    by their registration alone."""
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
    bridge was still alive when the settle reached it
    (None when the record carries no bridge pid): a
    bridge that died mid-run is a fact the settle stamps
    on the record, not a silence the caller discovers
    as a stalled job."""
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

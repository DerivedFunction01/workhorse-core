"""The local venue's lease lifecycle (multi-venue plan, step 6).
The local venue is the operator's own machine: one workspace
container, always the same session, reached over SSH. Its
lease semantics are the generic ones, minus everything that
"""

import base64
import importlib.util as _ilu
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from ..core import foundation, records
from . import discovery, local_door, local_identity, mesh_state, route_pricing, run_state, transport_revival
from .run_state import read_run_state  # noqa: F401 — re-exported for standing callers
import importlib.util
_env_spec = importlib.util.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "env.py"))
env_home = importlib.util.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env_home
_env_spec.loader.exec_module(env_home)
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
# The paths spine (paths.py at the package root) owns the
# root derivation; bound by path — the bootstrap form, as
# the lease core binds it.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent.parent.parent / "paths.py"
)
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

from .local_targets import (  # noqa: F401 — re-exported for standing callers
    VENUE, default_session, default_target, local_targets,
    resolve_target, shape_target, venue_target)
from .local_acquire import acquire_local  # noqa: F401 — re-exported for standing callers
_PROBE_CACHE = "local-probe.json"


# Two connect bounds, by what the read carries. A quick read
# keeps the short bound: its failure degrades to an honest
# unknown. A verdict read — one whose answer is believed as


def ssh_args(repo: Path, target: dict, connect_timeout: int | None = None) -> list[str]:
    """The ssh argv for the venue target: key-only, batch mode
    (a prompt is a failure, never a hang), bounded connect."""
    if connect_timeout is None:
        connect_timeout = tunables.value("local_connect_timeout_s")
    args = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={connect_timeout}", "-o", "StrictHostKeyChecking=accept-new"]
    door = local_door.door_ssh(target)
    if door is not None:
        if door["proxy_command"]:
            args += ["-o", f"ProxyCommand={door['proxy_command']}"]
        if door["port"]:
            args += ["-p", str(door["port"])]
        if door["key"]:
            args += ["-i", door["key"]]
        args.append(f"{door['user'] or target.get('user', '')}@{door['address']}")
        return args
    if target.get("port"):
        args += ["-p", str(target["port"])]
    if target.get("identity_file"):
        args += ["-i", str(target["identity_file"])]
    args.append(f"{target['user']}@{target['host']}")
    return args


def _probe_cache_name(target_id: str | None) -> str:
    if not target_id or target_id == VENUE:
        return _PROBE_CACHE
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in target_id)
    return f"local-probe-{safe}.json"


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _port_answers(target: dict) -> bool:
    """Whether the target's SSH port accepts a TCP connection
    (a bare connect — reachability of the transport, not an
    SSH handshake)."""
    try:
        with socket.create_connection((target["host"], int(target.get("port") or 22)), timeout=3):
            return True
    except OSError:
        return False


def _compose_start(cmd: list, target: dict) -> list:
    """The start command with its dial tokens filled at launch: {name} is the target's
    node name, {address} the discovery resolver's current address for it (the name itself
    while unresolved — the forwarder dedupes an address leg equal to its name leg)."""
    if not any("{name}" in part or "{address}" in part for part in cmd):
        return cmd
    name = str(target.get("node_name") or "")
    dest = _dest_for(target)
    address = dest[0] if dest else name
    return [part.replace("{name}", name).replace("{address}", address) for part in cmd]


def _launch_start(target: dict) -> bool:
    """Launch the target's configured start command detached
    (its own session, no inherited stdio): the transport it
    brings up outlives this process. False when the target
    """
    cmd = target.get("start")
    if not (isinstance(cmd, list) and cmd and all(isinstance(part, str) and part for part in cmd)):
        return False
    cmd = _compose_start(cmd, target)
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


# The runtime proxy's tailnet route port: the forwarder's
# CONNECTs go here, and a candidate credential verifies here.
_PROXY_TAILNET_PORT = 3130
# The forwarder listener/kill cluster homes in the
# revival leaf; the names stay bound here for the
# module's existing callers and specimens.
_FORWARDER_MARK = transport_revival._FORWARDER_MARK
_listen_inodes = transport_revival._listen_inodes
_listener_pid = transport_revival._listener_pid
_proc_cmdline = transport_revival._proc_cmdline
_kill_forwarders = transport_revival._kill_forwarders


def _fwd_pin_path(target: dict) -> Path | None:
    pin = target.get("fwd_pin")
    return Path(pin) if isinstance(pin, str) and pin else None


def _dest_for(target: dict) -> tuple[str, int] | None:
    """The forwarder's CONNECT destination for a target:
    the discovery resolver's current address for the
    target's node (discovery.dest_for), or None."""
    return discovery.dest_for(target)


def _pin_value(pin: Path) -> str:
    try:
        for line in pin.read_text().splitlines():
            line = line.strip()
            if line.startswith("HTTPS_PROXY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _connect_verdict(proxy_url: str, dest: tuple[str, int], port: int | None = None) -> str:
    """The three-way verdict on one proxy credential CONNECTed
    to the forwarder's destination: "established" (a 200 from
    the proxy's tailnet route), "refused" (a 407 — the proxy
    """
    u = urllib.parse.urlparse(proxy_url or "")
    if not u.username or not u.hostname:
        return "inconclusive"
    cred = f"{u.username}:{u.password or ''}"
    try:
        remote = socket.create_connection((u.hostname, port or _PROXY_TAILNET_PORT), timeout=10)
    except OSError:
        return "inconclusive"
    try:
        auth = base64.b64encode(cred.encode()).decode()
        remote.sendall(
            f"CONNECT {dest[0]}:{dest[1]} HTTP/1.1\r\nHost: {dest[0]}:{dest[1]}\r\n"
            f"Proxy-Authorization: Basic {auth}\r\n\r\n".encode()
        )
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = remote.recv(4096)
            if not chunk:
                return "inconclusive"
            resp += chunk
        status = resp.split(b"\r\n")[0]
        if b" 200 " in status:
            return "established"
        if b" 407 " in status or status.endswith(b" 407"):
            return "refused"
        return "inconclusive"
    except OSError:
        return "inconclusive"
    finally:
        remote.close()


def _connect_verifies(proxy_url: str, dest: tuple[str, int]) -> bool:
    """Whether one proxy credential CONNECTs to the forwarder's
    destination right now: a 200 from the proxy's tailnet route,
    nothing less. The credential itself is never logged."""
    return _connect_verdict(proxy_url, dest) == "established"


def _route_candidate(candidate: str, dest: tuple[str, int], overlay_network: str | None = None) -> str:
    """The candidate rewritten onto the target's route. The
    credential is the caller's own, but the proxy port selects
    the route: for a destination on the target's overlay
    """
    u = urllib.parse.urlparse(candidate or "")
    if not u.hostname:
        return candidate
    try:
        overlay = ipaddress.ip_network(overlay_network) if overlay_network else None
        tailnet = overlay is not None and ipaddress.ip_address(dest[0]) in overlay
        port = u.port
    except ValueError:
        return candidate
    if not tailnet or port == _PROXY_TAILNET_PORT:
        return candidate
    auth = ""
    if u.username:
        auth = u.username
        if u.password:
            auth += f":{u.password}"
        auth += "@"
    return urllib.parse.urlunparse(u._replace(netloc=f"{auth}{u.hostname}:{_PROXY_TAILNET_PORT}"))


def _carries_credential(url: str | None) -> bool:
    """Whether a proxy URL carries a credential at all —
    userinfo in the netloc. A bare proxy URL is not a
    credential: shells whose environment names the proxy
    """
    return bool(urllib.parse.urlparse(url or "").username)


def refresh_pin(target: dict, env: dict | None = None, peer_dests: tuple = ()) -> bool:
    """Restock a forwarder target's pin from the calling
    process's own HTTPS_PROXY — the refresh-on-dispatch writer.
    The candidate is first rewritten onto the target's route
    """
    pin = _fwd_pin_path(target)
    dest = _dest_for(target)
    if pin is None or dest is None:
        return False
    offered = (env_home.mapping() if env is None else env).get("HTTPS_PROXY", "")
    if not offered:
        return False
    candidate = _route_candidate(offered, dest, target.get("overlay_network"))
    if not _carries_credential(candidate):
        return False
    if candidate == _pin_value(pin):
        return True
    verdict = _connect_verdict(candidate, dest)
    if verdict == "inconclusive":
        for peer in peer_dests:
            peer_verdict = _connect_verdict(candidate, tuple(peer))
            if peer_verdict == "refused":
                return False
            if peer_verdict == "established":
                verdict = "established"
                break
    if verdict == "inconclusive":
        # The tailnet leg itself may be the fault (every
        # tailnet destination closed at once): the public
        # control judges the credential on the general
        public = route_pricing.public_control_verdict(offered)
        if public == "refused":
            return False
        if public == "established":
            verdict = "established"
    if verdict == "refused":
        return False
    if verdict != "established" and _carries_credential(_pin_value(pin)):
        return False
    try:
        lines = [ln for ln in pin.read_text().splitlines() if not ln.strip().startswith("HTTPS_PROXY=")] if pin.exists() else []
    except OSError:
        lines = []
    lines.append(f"HTTPS_PROXY={candidate}")
    try:
        foundation.staged_write(pin, ("\n".join(lines) + "\n").encode(), mode=0o600)
    except Exception:
        return False
    return True


def _tunnel_banner_ok(target: dict) -> bool:
    """Whether the tunnel behind the target's port actually
    serves: an SSH banner read through it. A forwarder holding
    a dead credential accepts the TCP connection and then
    """
    try:
        with socket.create_connection((target["host"], int(target.get("port") or 22)), timeout=5) as s:
            s.settimeout(5)
            return s.recv(64).startswith(b"SSH-")
    except OSError:
        return False


def entry_available(target: dict) -> bool:
    """Whether this process can use the target's entry
    (the door module's read, re-exported for the sampler).
    """
    return local_door.entry_available(target)


ADOPT_ENSURE_PAUSE_S = 20


def ensure_transport_adopt(target: dict | None) -> bool:
    """ensure_transport under the adoption retry: an
    adoption (or a pinned launch) is refused on this
    verdict, and the route's establishment flaps at
    """
    for attempt in range(tunables.value("local_adopt_attempts")):
        if ensure_transport(target):
            return True
        if attempt + 1 < tunables.value("local_adopt_attempts"):
            time.sleep(ADOPT_ENSURE_PAUSE_S)
    return False


def ensure_transport(target: dict | None) -> bool:
    """Whether the target's transport answers, starting it
    first when it is down. Only a loopback target carrying a
    `start` command is managed: its port not answering runs
    """
    if not target:
        return False
    if local_door.parts(target) is not None:
        return local_door.verdict(target) is True
    fwd = _fwd_pin_path(target) is not None and _dest_for(target) is not None
    managed = target.get("host") in _LOOPBACK_HOSTS
    if fwd:
        # Restock first, from this process's own credential:
        # the refresh verifies directly against the proxy, so
        # it can heal the pin even while the tunnel is down —
        refresh_pin(target)
    if _port_answers(target):
        if not fwd:
            return True
        if _tunnel_banner_ok(target) or _tunnel_banner_ok(target):
            return True
        if not managed:
            return False
        return _revive(target)
    elif not managed:
        return False
    if not _launch_start(target):
        return False
    return _await_transport(target, fwd)


def _await_transport(target: dict, fwd: bool) -> bool:
    """Wait out a launched start command: the port, and for
    a forwarder target the banner behind it, within the
    start bound."""
    deadline = time.monotonic() + tunables.value("local_start_wait_s")
    while time.monotonic() < deadline:
        if _port_answers(target):
            if not fwd or _tunnel_banner_ok(target):
                return True
        time.sleep(0.5)
    return False


def _revive(target: dict) -> bool:
    """The serialized stale-forwarder judgment: under the
    per-target revival lock, re-read the banner (a revival
    another caller just completed may have healed it), then
    """
    pin = _fwd_pin_path(target)
    if pin is None:
        return False
    with transport_revival.revival_lock(pin) as held:
        if not held:
            return _tunnel_banner_ok(target)
        if _tunnel_banner_ok(target):
            return True
        state = transport_revival.read_state(pin)
        if not transport_revival.kill_licensed(state, datetime.now(timezone.utc)):
            return False
        _kill_forwarders(target)
        if not _launch_start(target):
            return False
        return _await_transport(target, True)


def _ssh_probe(repo: Path, target: dict) -> bool:
    # The probe is the fleet's verdict read: its False is
    # believed as the venue's state by the extend path and
    # the reap pulse, so it rides the verdict connect bound
    try:
        r = subprocess.run(ssh_args(repo, target, connect_timeout=tunables.value("local_verdict_connect_timeout_s")) + ["true"], capture_output=True, timeout=150)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def probe(repo: Path, now_dt: datetime | None = None, target_id: str | None = None, shape: dict | None = None) -> bool | None:
    """Whether one local target answers over SSH: True/False
    from a real probe, None when no target resolves (liveness
    unverified). Probes ride the dial cache, one cache per
    """
    tid, target = resolve_target(repo, shape, target_id)
    if target is None:
        return None
    now = now_dt or datetime.now(timezone.utc)
    cache = _probe_cache_name(tid)
    cached = foundation.dial_cache_read(repo, cache, now)
    if cached is not None:
        return bool(cached)
    if local_door.parts(target) is not None:
        door_verdict = local_door.verdict(target)
        if door_verdict is None:
            return None
        ok = _ssh_probe(repo, target) if door_verdict else False
        foundation.dial_cache_write(repo, cache, ok, now)
        return ok
    ok = _ssh_probe(repo, target)
    if not ok and ensure_transport(target):
        ok = _ssh_probe(repo, target)
    if not ok:
        try:
            host_mesh(repo, tid, now)
        except Exception:
            pass
    foundation.dial_cache_write(repo, cache, ok, now)
    return ok




def _mesh_api_key() -> str:
    """The control-plane key for the mesh separation read:
    the environment's value first, then the pin files in
    funnel_grant's resolution order, then this
    """
    key = env_home.get("TAILSCALE_API_KEY")
    if key:
        return key
    pins = []
    pin_env = env_home.get("TAILSCALE_API_PIN")
    if pin_env:
        pins.append(Path(pin_env))
    pins.append(Path.home() / ".tailscale-api.env")
    pins.append(Path.home() / "workspace" / ".keys" / "tailscale-api.env")
    for pin in pins:
        try:
            for line in pin.read_text().splitlines():
                if line.startswith("TAILSCALE_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


def _mesh_face(repo: Path, tid: str | None, target: dict, now: datetime) -> dict:
    """The mesh face's fresh read for one target: a
    migrated target's face is its device record's own
    state, through the resolver (fresh record on-mesh;
    """
    if target.get("node_name"):
        res = discovery.resolve(tid, target, now_dt=now, repo=repo)
        state = {"fresh": "on-mesh", "stale": "off-mesh",
                 "absent": "off-mesh"}.get(res["state"], "unknown")
        last_seen = None
        entry = discovery.cache_read(tid, repo=repo)
        if isinstance(entry, dict):
            last_seen = entry.get("last_seen")
        return {"state": state, "last_seen": last_seen}
    dest = _dest_for(target)
    tailnet_ip = dest[0] if dest else None
    if not tailnet_ip:
        host = target.get("host")
        try:
            if host and ipaddress.ip_address(host) in ipaddress.ip_network("100.64.0.0/10"):
                tailnet_ip = host
        except ValueError:
            tailnet_ip = None
    return mesh_state.host_mesh(tailnet_ip, now, api_key=_mesh_api_key())


def host_mesh(repo: Path, target_id: str | None = None, now_dt: datetime | None = None) -> dict:
    """The host-mesh separation face for one local target,
    cached in var/ on its own TTL: when the container
    does not answer, whether its host stands on the
    """
    tid, target = resolve_target(repo, None, target_id)
    if target is None:
        return {"state": "unknown", "last_seen": None}
    now = now_dt or datetime.now(timezone.utc)
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in (tid or "local"))
    face_path = foundation.var_dir(repo) / f"local-mesh-{safe}.json"
    face = foundation.load_json(face_path, None)
    if isinstance(face, dict) and face.get("fetched_at"):
        try:
            fetched = foundation.parse_dt(face["fetched_at"])
            if fetched.tzinfo is None:
                fetched = fetched.replace(tzinfo=timezone.utc)
            if 0 <= (now - fetched).total_seconds() <= tunables.value("local_mesh_ttl_s"):
                return {"state": face.get("state", "unknown"),
                        "last_seen": face.get("last_seen")}
        except (TypeError, ValueError):
            pass
    result = _mesh_face(repo, tid, target, now)
    try:
        foundation.staged_write(
            face_path,
            json.dumps({"fetched_at": now.isoformat(), **result}).encode())
    except Exception:
        pass
    return result


def probe_identity(repo: Path, target: dict, now_dt: datetime | None = None) -> dict:
    """The local target's current identity facts (identity.py's
    fact set — local_identity.read_facts): one SSH read of the
    target's boot identity. Never raises; an unreadable target
    """
    return local_identity.read_facts(target, ssh_args(repo, target), now_dt=now_dt)


def probe_for_record(repo: Path, rec: dict, now_dt: datetime | None = None) -> bool | None:
    """The probe for the machine a lease record belongs to:
    the record's own target when it carries one, else its
    shape's binding."""
    target_id = rec.get("target")
    if isinstance(target_id, str) and target_id:
        return probe(repo, now_dt=now_dt, target_id=target_id)
    _shape, tid, _target = shape_target(repo, rec.get("shape") or "")
    return probe(repo, now_dt=now_dt, target_id=tid)


def entry_available_for_record(repo: Path, rec: dict) -> bool:
    """Whether this process can present the entry of the
    target a lease record belongs to. A record whose
    target does not resolve reads available."""
    target_id = rec.get("target")
    if isinstance(target_id, str) and target_id:
        _tid, target = resolve_target(repo, None, target_id)
    else:
        _shape, _tid, target = shape_target(repo, rec.get("shape") or "")
    if target is None:
        return True
    return entry_available(target)


def session_name(repo: Path, shape: dict) -> str:
    """The session name for a shape's machine: its target's
    configured session, else the shape's, else the default."""
    _tid, target = resolve_target(repo, shape)
    return (target or {}).get("session") or shape.get("session") or default_session(repo)


_LOCAL_ADAPTER = None


def _local_adapter():
    """The runner's local adapter (sync/runner/
    local_adapter.py), loaded by path and cached: target
    resolution's one home is the adapter's resolve_target,
    """
    global _LOCAL_ADAPTER
    if _LOCAL_ADAPTER is None:
        import importlib.util

        path = _paths.RUNNER_DIR / "local_adapter.py"
        spec = importlib.util.spec_from_file_location("venue_local_adapter", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _LOCAL_ADAPTER = module
    return _LOCAL_ADAPTER


def run_target(repo: Path, rec: dict) -> dict | None:
    """The SSH target a run record belongs to. The rule's
    one home is the local adapter's resolve_target
    (sync/runner/local_adapter.py); this is the lease-side
    """
    return _local_adapter().resolve_target(repo, rec, venue=sys.modules[__name__])


def release_local(repo: Path, session: str | None = None) -> dict:
    """Release the local venue's lease record. The container
    itself is the venue and stays up; release ends the
    registration only."""
    name = session or default_session(repo)
    rec = records.load_record(repo, name)
    if not rec or (rec.get("venue") or foundation.VENUE) != VENUE:
        return {"action": "no-lease"}
    records.delete_record(repo, name)
    return {"action": "released", "session": name}


def stop_run_tree(repo: Path, rec: dict, target: dict | None = None) -> dict:
    """Stop one local run's process tree in its container
    (the operator stop's venue-side act, contract stop
    form "tree-term"): TERM the run's processes — every
    """
    run_id = rec.get("run_id")
    if not isinstance(run_id, str) or not run_state._RUN_ID_SAFE.match(run_id):
        return {"stopped": False, "pids": [], "reading": "unknown",
                "detail": "the run id is not path-safe; nothing was signalled"}
    if target is None:
        target = run_target(repo, rec)
    if target is None:
        return {"stopped": False, "pids": [], "reading": "unknown",
                "detail": "no local target resolves for the record"}
    listing = run_state.proc_listing(repo, target)
    if listing is None:
        return {"stopped": False, "pids": [], "reading": "unknown",
                "detail": "the container's process listing could not be read"}
    home, rows = listing
    run_dir = f"{home}/runs/{run_id}"
    pids = run_state.select_tree_pids(rows, run_dir, rec.get("root_pid"))
    if pids:
        pid_list = " ".join(str(pid) for pid in pids)
        remote = (
            f"kill -TERM {pid_list} 2>/dev/null; "
            "for i in 1 2 3 4 5 6 7 8 9 10; do "
            f"alive=0; for pid in {pid_list}; do "
            "kill -0 $pid 2>/dev/null && alive=1; done; "
            "[ $alive -eq 0 ] && break; sleep 1; done; "
            f"kill -KILL {pid_list} 2>/dev/null; "
            f"left=\"\"; for pid in {pid_list}; do "
            "kill -0 $pid 2>/dev/null && left=\"$left $pid\"; done; "
            "echo \"SURVIVORS=$left\""
        )
        try:
            r = subprocess.run(ssh_args(repo, target) + [remote], capture_output=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired):
            return {"stopped": False, "pids": pids, "reading": "unknown",
                    "detail": "the stop signal could not be delivered or read back"}
        if r.returncode != 0:
            return {"stopped": False, "pids": pids, "reading": "unknown",
                    "detail": "the stop signal could not be delivered or read back"}
        survivors = []
        for line in r.stdout.decode(errors="replace").splitlines():
            if line.startswith("SURVIVORS="):
                survivors = [int(tok) for tok in line[len("SURVIVORS="):].split() if tok.isdigit()]
        if survivors:
            state = read_run_state(repo, rec, target=target)
            return {"stopped": False, "pids": pids, "reading": state.get("reading", "unknown"),
                    "detail": f"pids still alive after TERM and KILL: {survivors}"}
    state = read_run_state(repo, rec, target=target)
    reading = state.get("reading", "unknown")
    if reading == "running":
        return {"stopped": False, "pids": pids, "reading": reading,
                "detail": "the run still reads running after the stop"}
    if reading == "unknown":
        return {"stopped": False, "pids": pids, "reading": reading,
                "detail": "the post-stop read could not be taken"}
    return {"stopped": True, "pids": pids, "reading": reading,
            "detail": f"stopped {len(pids)} process(es); the run reads {reading}"}

"""The local door: a target's declarative entry binding.
A door-bound target declares {binding: <path>} naming a
platform binding file (target and entry as data). Tracked
code carries the schema and the verdict only; the binding"""
import base64
import json
import socket
import sys
import urllib.parse
from pathlib import Path

from ..core import foundation

_SHIM = (Path(__file__).resolve().parent.parent.parent.parent
         / "adapters" / "local" / "door_connect.py")
import os
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)


def parts(target: dict) -> tuple[dict, dict, Path] | None:
    """The target's door binding split into its target and
    entry halves, with the binding path; None when the
    target declares no readable door."""
    door = target.get("door")
    if not isinstance(door, dict):
        return None
    raw = door.get("binding")
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(raw).expanduser()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    tgt = data.get("target")
    entry = data.get("entry")
    if not isinstance(tgt, dict) or not isinstance(entry, dict):
        return None
    return tgt, entry, path


def entry_available(target: dict) -> bool:
    """Whether this process can use the target's entry: a
    target with no door always; a direct entry always; a
    proxy entry only when its named env stands here."""
    got = parts(target)
    if got is None:
        return True
    _, entry, _ = got
    if entry.get("kind") == "direct":
        return True
    name = entry.get("proxy_env")
    return bool(name and foundation.env.get(name))


def door_ssh(target: dict) -> dict | None:
    """The ssh coordinates for a door-bound target: the
    binding's address, port, user, and key, plus the
    ProxyCommand that rides the door shim (none for a"""
    got = parts(target)
    if got is None:
        return None
    tgt, entry, path = got
    key = tgt.get("key")
    command = None
    if entry.get("kind") != "direct":
        command = f"{sys.executable} {_SHIM} {path} %h %p"
    return {
        "address": str(tgt.get("address") or ""),
        "port": int(tgt.get("port") or 22),
        "user": str(tgt.get("ssh_user") or ""),
        "key": str(Path(str(key)).expanduser()) if key else None,
        "proxy_command": command,
    }


def _banner(sock: socket.socket, rest: bytes) -> bool:
    """Whether the connected stream serves an SSH banner,
    counting bytes that arrived with the CONNECT answer."""
    if rest:
        return rest.startswith(b"SSH-")
    try:
        sock.settimeout(tunables.value("door_connect_timeout_s"))
        return sock.recv(64).startswith(b"SSH-")
    except OSError:
        return False


def _connect(entry: dict, proxy_url: str, dest: tuple[str, int]):
    """One CONNECT through the entry's proxy: (state, sock,
    rest) with state established | refused | unavailable —
    unavailable when the proxy itself cannot be reached,"""
    u = urllib.parse.urlparse(proxy_url)
    port = int(entry.get("proxy_port") or u.port or 0)
    if not u.hostname or not port:
        return "unavailable", None, b""
    try:
        sock = socket.create_connection((u.hostname, port),
                                        timeout=tunables.value("door_connect_timeout_s"))
    except OSError:
        return "unavailable", None, b""
    auth = ""
    if u.username:
        cred = f"{urllib.parse.unquote(u.username)}:" \
               f"{urllib.parse.unquote(u.password or '')}"
        token = base64.b64encode(cred.encode()).decode()
        auth = f"Proxy-Authorization: Basic {token}\r\n"
    try:
        sock.sendall(
            f"CONNECT {dest[0]}:{dest[1]} HTTP/1.1\r\n"
            f"Host: {dest[0]}:{dest[1]}\r\n{auth}\r\n".encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                return "refused", None, b""
            buf += chunk
    except OSError:
        sock.close()
        return "refused", None, b""
    if b" 200" not in buf.split(b"\r\n")[0]:
        sock.close()
        return "refused", None, b""
    return "established", sock, buf.split(b"\r\n\r\n", 1)[1]


def verdict(target: dict) -> bool | None:
    """The door verdict for one target: True on a CONNECT
    established with an SSH banner behind it, False on a
    refusal, None when the entry is unavailable in this"""
    got = parts(target)
    if got is None:
        return None
    tgt, entry, _ = got
    dest = (str(tgt.get("address") or ""), int(tgt.get("port") or 22))
    if not dest[0]:
        return None
    if entry.get("kind") == "direct":
        try:
            with socket.create_connection(dest,
                                          timeout=tunables.value("door_connect_timeout_s")) as s:
                return _banner(s, b"")
        except OSError:
            return False
    name = entry.get("proxy_env")
    proxy_url = foundation.env.get(name) if name else None
    if not proxy_url:
        return None
    state, sock, rest = _connect(entry, proxy_url, dest)
    if state == "unavailable":
        return None
    if state != "established":
        return False
    try:
        return _banner(sock, rest)
    finally:
        sock.close()

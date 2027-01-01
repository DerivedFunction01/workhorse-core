"""SSH ProxyCommand shim driven by a declarative door binding.
The binding file (JSON, named by the first argument, or by
VENUE_DOOR_CONFIG when the argument is "-") declares the
target and the entry kind with its parameters as data;"""
import base64
import importlib.util as _env_importlib
import json
import os
import socket
import sys
import threading
from pathlib import Path
from urllib.parse import unquote, urlparse

_env_spec = _env_importlib.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = _env_importlib.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)


def _load_binding() -> dict:
    """The door binding this invocation serves: the file
    the first argument names (or VENUE_DOOR_CONFIG when
    the argument is "-"), parsed."""
    raw = sys.argv[1]
    path = env.require("VENUE_DOOR_CONFIG") if raw == "-" else raw
    return json.loads(Path(path).read_text())


def _connect_proxy(entry: dict, target: str) -> socket.socket:
    """One CONNECT through the entry's proxy: the proxy URL
    is read from the environment variable the entry names,
    with the port replaced by the entry's declared port."""
    px = urlparse(env.require(entry["proxy_env"]))
    port = int(entry.get("proxy_port") or px.port)
    sock = socket.create_connection((px.hostname, port), timeout=30)
    auth = ""
    if px.username:
        cred = f"{unquote(px.username)}:{unquote(px.password or '')}"
        token = base64.b64encode(cred.encode()).decode()
        auth = f"Proxy-Authorization: Basic {token}\r\n"
    sock.sendall(
        f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n{auth}\r\n".encode()
    )
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            sys.exit("proxy closed during CONNECT")
        buf += chunk
    status = buf.split(b"\r\n")[0].decode(errors="replace")
    if " 200" not in status:
        sys.exit(f"CONNECT refused: {status}")
    rest = buf.split(b"\r\n\r\n", 1)[1]
    if rest:
        os.write(1, rest)
    return sock


def main() -> None:
    entry = _load_binding()["entry"]
    target = f"{sys.argv[2]}:{sys.argv[3]}"
    if entry["kind"] == "http-connect-proxy":
        sock = _connect_proxy(entry, target)
    elif entry["kind"] == "direct":
        host, _, port = target.rpartition(":")
        sock = socket.create_connection((host, int(port)), timeout=30)
    else:
        sys.exit(f"unknown entry kind: {entry['kind']}")

    def pump_in() -> None:
        try:
            while True:
                data = os.read(0, 65536)
                if not data:
                    break
                sock.sendall(data)
        except OSError:
            pass
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    threading.Thread(target=pump_in, daemon=True).start()
    try:
        while True:
            data = sock.recv(65536)
            if not data:
                break
            os.write(1, data)
    except OSError:
        pass
    os._exit(0)


if __name__ == "__main__":
    main()

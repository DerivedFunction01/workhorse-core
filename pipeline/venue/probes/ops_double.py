"""The /ops service double, as a tool: the genuine
endpoint (the scheduling server's ops.perform over the
platform writer) on a loopback port, for smokes that
exercise a real client or a CLI subprocess against it."""

import hashlib
import json
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent
SCHEDULING_ROOT = VENUE.parent / "scheduling"

CALLERS = {
    "venue": ["write-state"],
    "workhorse": ["write-state", "exec"],
}


class _OpsHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        try:
            req = json.loads(body.decode("utf-8"))
        except ValueError:
            req = {}
        auth = None
        presented = self.headers.get("Authorization") or ""
        if presented.startswith("Bearer "):
            digest = hashlib.sha256(presented[len("Bearer "):].encode("utf-8")).hexdigest()
            auth = self.server.token_auth.get(digest)
        code, payload = self.server.ops.perform(None, self.server.values, req, auth=auth)
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def stand(basetemp):
    """Stand the double rooted at basetemp; returns
    (server, env) — env pins the client's own resolution
    seams at the double. Caller shuts the server down."""
    sys.path.insert(0, str(SCHEDULING_ROOT))
    from server.serving import ops

    token_dir = Path(basetemp) / "ops-double-tokens"
    token_dir.mkdir(parents=True, exist_ok=True)
    token_auth = {}
    for caller, scopes in CALLERS.items():
        token = secrets.token_urlsafe(32)
        token_file = token_dir / f"{caller}.token"
        token_file.write_text(token + "\n", encoding="utf-8")
        token_file.chmod(0o600)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        token_auth[digest] = (caller, scopes)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _OpsHandler)
    server.ops = ops
    server.values = {"workspace_root": str(basetemp), "capture_cap_bytes": 65536}
    server.token_auth = token_auth
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {
        "SCHEDULER_HOST": "127.0.0.1",
        "SCHEDULER_PORT": str(server.server_address[1]),
        "SCHED_OPS_TOKEN_DIR": str(token_dir),
    }
    return server, env

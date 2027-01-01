"""The suite's in-process /ops client fake: the genuine
endpoint logic (the scheduling server's ops.perform over
the platform writer), performed in-process — no socket."""

import hashlib
import http.server
import importlib.util as _ilu
import json
import sys
import threading
from pathlib import Path

_WRITER_PATH = (
    Path(__file__).resolve().parent.parent.parent / "platform" / "writer.py"
)
_spec = _ilu.spec_from_file_location("venue_tests_ops_writer", _WRITER_PATH)
_writer = _ilu.module_from_spec(_spec)
sys.modules[_spec.name] = _writer
_spec.loader.exec_module(_writer)

WriterError = _writer.WriterError


class FakeOpsClient:
    """Stand-in for the platform ops client: staged_write
    / perform in the client's own forms, in-process."""

    WriterError = WriterError

    def __init__(self, ops, values, token_dir, token_auth):
        self._ops = ops
        self._values = values
        self._token_dir = Path(token_dir)
        self._token_auth = token_auth

    def _auth(self, caller):
        token_file = self._token_dir / f"{caller}.token"
        if not token_file.exists():
            return None
        digest = hashlib.sha256(
            token_file.read_text(encoding="utf-8").strip().encode("utf-8")
        ).hexdigest()
        return self._token_auth.get(digest)

    def perform(self, caller, req, http_timeout=30, env=None):
        """One op, performed in-process; failures raise
        WriterError under the endpoint's own error name."""
        req = {**req, "caller": caller}
        _code, payload = self._ops.perform(
            None, self._values, req, auth=self._auth(caller)
        )
        if not payload.get("ok"):
            raise WriterError(
                payload.get("error") or "io_error",
                payload.get("detail") or "ops request failed",
            )
        return payload

    def staged_write(self, caller, path, data, mode=None, http_timeout=30,
                     env=None):
        """The client's staged_write, byte for byte in
        form: UTF-8 gate, write, verified result."""
        if not isinstance(data, (bytes, bytearray)):
            raise WriterError("bad_request", "content must be bytes")
        data = bytes(data)
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WriterError(
                "bad_request",
                f"content is not UTF-8 text; the /ops write protocol "
                f"carries text: {exc}",
            ) from exc
        req = {"op": "write", "path": path, "content": content}
        if mode is not None:
            req["mode"] = mode
        payload = self.perform(caller, req, http_timeout, env)
        if (
            payload.get("bytes") != len(data)
            or payload.get("sha256") != hashlib.sha256(data).hexdigest()
        ):
            raise WriterError(
                "verify_failed",
                f"ops result does not match the bytes handed over for {path}",
            )
        return payload


class OpsFakeServer:
    """The serving form of the fake: the same ops.perform
    the in-process client wraps, spoken over HTTP on a
    loopback port. A subprocess the suite spawns (a
    venue-run drive against a fixture repo) cannot be
    reached by the conftest's in-process OPS_CLIENT swap;
    it speaks the real wire protocol — POST /ops, JSON
    body, bearer token — to this server instead, and the
    writes land in the same fake store."""

    def __init__(self, ops, values, token_dir, token_auth):
        self._ops = ops
        self._values = values
        self.token_dir = Path(token_dir)
        self._token_auth = token_auth
        self._server = None
        self.port = None

    def start(self):
        ops = self._ops
        values = self._values
        token_auth = self._token_auth

        class Handler(http.server.BaseHTTPRequestHandler):
            def _reply(self, code, payload):
                data = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                if self.path != "/ops":
                    self._reply(404, {"ok": False, "error": "not_found",
                                      "detail": "the fake serves /ops only"})
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                body = self.rfile.read(length) if length > 0 else b""
                if not body:
                    self._reply(400, {"ok": False, "error": "bad_request",
                                      "detail": "missing request body"})
                    return
                try:
                    req = json.loads(body.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    self._reply(400, {"ok": False, "error": "bad_request",
                                      "detail": "body is not JSON"})
                    return
                header = self.headers.get("Authorization") or ""
                token = (header[7:].strip()
                         if header.startswith("Bearer ") else "")
                auth = None
                if token:
                    digest = hashlib.sha256(
                        token.encode("utf-8")).hexdigest()
                    auth = token_auth.get(digest)
                code, payload = ops.perform(None, values, req, auth=auth)
                self._reply(code, payload)

            def log_message(self, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(
            target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

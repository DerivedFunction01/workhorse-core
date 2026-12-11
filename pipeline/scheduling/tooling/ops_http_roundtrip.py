"""Live check: POST /ops over a real socket.

The one genuinely live-requiring check in the scheduling
package: the production Listener (server/serving/http.py's
make_server) on a real TCP socket, driven by real urlopen
calls — the wire round-trip the gate suite's in-process
mount specimens (tests/test_ops.py, OpsHttpAuthTest) are
not. It stood in the gate suite until a
transport-level URLError under venue load could error it
before its assertions ran; a load-sensitive specimen is a
flake, and the socket proof belongs here, run on its own
terms.

Run from pipeline/scheduling:

    python3 tooling/ops_http_roundtrip.py

Exit 0 is the verdict: all four round-trips answered as
the auth semantics require (401 unauthenticated, a
write-state token writes, the same token refused exec at
403, an exec token execs). Anything else exits 1 with the
failing round-trip named.
"""

import hashlib
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TOKENS = {"writer": "tok-writer", "runner": "tok-runner"}


def main() -> int:
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        home = os.path.join(tmp, "home")
        ws = os.path.join(tmp, "ws")
        os.makedirs(ws)
        from tests.helpers import T0, Clock, make_home

        values, sources = make_home(home)
        values["workspace_root"] = ws
        callers = {
            "writer": {
                "token_sha256": hashlib.sha256(b"tok-writer").hexdigest(),
                "scopes": ["write-state"],
            },
            "runner": {
                "token_sha256": hashlib.sha256(b"tok-runner").hexdigest(),
                "scopes": ["exec"],
            },
        }
        with open(os.path.join(home, "config.json"), "w") as fh:
            json.dump({"connector": {"callers": callers}}, fh)
        from server.firing.engine import Engine
        from server.serving.http import make_server

        engine = Engine(values, now_fn=Clock(T0), inline=True)
        server = make_server(engine, values, sources, host="127.0.0.1", port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def post(req, token=None):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/ops",
                data=json.dumps(req).encode("utf-8"),
                method="POST",
                headers=headers,
            )
            try:
                with urllib.request.urlopen(request, timeout=10) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read())

        def check(name, condition):
            print(f"{'ok' if condition else 'FAIL'}: {name}")
            if not condition:
                failures.append(name)

        try:
            code, payload = post(
                {"caller": "writer", "op": "write", "path": "x.txt", "content": "y"})
            check("no token is 401 unauthenticated",
                  code == 401 and payload.get("error") == "unauthenticated"
                  and not os.path.exists(os.path.join(ws, "x.txt")))
            code, payload = post(
                {"caller": "writer", "op": "write", "path": "x.txt", "content": "y"},
                token=TOKENS["writer"])
            written = ""
            if os.path.exists(os.path.join(ws, "x.txt")):
                with open(os.path.join(ws, "x.txt")) as fh:
                    written = fh.read()
            check("write-state token writes",
                  code == 200 and payload.get("ok") and written == "y")
            code, payload = post(
                {"caller": "writer", "op": "exec",
                 "argv": [sys.executable, "-c", "pass"]},
                token=TOKENS["writer"])
            check("write-state token cannot exec (403 scope_refused)",
                  code == 403 and payload.get("error") == "scope_refused")
            code, payload = post(
                {"caller": "runner", "op": "exec",
                 "argv": [sys.executable, "-c", "print('oi2-http')"]},
                token=TOKENS["runner"])
            check("exec token execs",
                  code == 200 and "oi2-http" in payload.get("stdout_tail", ""))
        finally:
            server.shutdown()
    if failures:
        print(f"ops_http_roundtrip: {len(failures)} round-trip(s) failed")
        return 1
    print("ops_http_roundtrip: all round-trips ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Suite coverage for the example keeper poller's wake
half port (ops/server-care/keeper_poller.sh): the port
it dials for /pings/wakeable is the scheduler's own
resolved port (SCHEDULER_PORT override, then the live
config's port), never a standing literal, and an
unresolvable port refuses named before the watchdog
ladder is even delegated to.

The poller runs against a fixture root (its own copy,
paths.sh, the argv adapter, a stub watchdog that only
marks its invocation) and a stub HTTP server on a
fictional loopback port that records the request path
— the recorded path on the recorded port is the
assertion.
"""
import os
import shutil
import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import testsupport

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STUB_WATCHDOG = """#!/usr/bin/env bash
echo invoked >> "$KEEPER_STUB_WATCHDOG_LOG"
exit 0
"""


class _WakeHandler(BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        type(self).seen.append(self.path)
        body = b'{"pings": []}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the stub's logging
        pass


class KeeperPollerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = testsupport.scratch_dir('keeper-poller-test-')
        self.addCleanup(testsupport.release, self.tmp)
        self.root = os.path.join(self.tmp, "repo")
        care = os.path.join(self.root, "ops", "server-care")
        os.makedirs(care)
        shutil.copy(os.path.join(REPO, "ops", "server-care",
                                 "keeper_poller.sh"),
                    os.path.join(care, "keeper_poller.sh"))
        with open(os.path.join(care, "watchdog.sh"), "w") as fh:
            fh.write(STUB_WATCHDOG)
        shutil.copy(os.path.join(REPO, "ops", "paths.sh"),
                    os.path.join(self.root, "ops", "paths.sh"))
        os.makedirs(os.path.join(self.tmp, "platform"))
        shutil.copy(os.path.join(REPO, "..", "platform", "argv.sh"),
                    os.path.join(self.tmp, "platform", "argv.sh"))
        self.watchdog_log = os.path.join(self.tmp, "watchdog.log")
        saved = os.environ.pop("SCHEDULER_PORT", None)
        if saved is not None:
            self.addCleanup(
                lambda: os.environ.__setitem__("SCHEDULER_PORT", saved))
        _WakeHandler.seen = []
        self.servers = []
        self.addCleanup(self._stop_servers)

    def _stop_servers(self):
        for server in self.servers:
            server.shutdown()

    def serve(self, port):
        server = ThreadingHTTPServer(("127.0.0.1", port), _WakeHandler)
        thread = threading.Thread(target=server.serve_forever,
                                  daemon=True)
        thread.start()
        self.servers.append(server)

    def write_config(self, text):
        if text is None:
            return
        with open(os.path.join(self.root, "config.json"), "w") as fh:
            fh.write(text)

    def run_poller(self, extra_env=None):
        env = dict(os.environ)
        env["KEEPER_STUB_WATCHDOG_LOG"] = self.watchdog_log
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", os.path.join(self.root, "ops", "server-care",
                                  "keeper_poller.sh")],
            capture_output=True, text=True, env=env, timeout=60)

    def test_wake_half_dials_the_config_port(self):
        self.write_config('{"port": 8911}')
        self.serve(8911)
        result = self.run_poller()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(_WakeHandler.seen, ["/pings/wakeable"])
        self.assertIn("keeper: wakeable pings:", result.stdout)
        self.assertTrue(os.path.exists(self.watchdog_log))

    def test_wake_half_env_override_still_wins(self):
        self.write_config('{"port": 8911}')
        self.serve(8912)
        result = self.run_poller({"SCHEDULER_PORT": "8912"})
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(_WakeHandler.seen, ["/pings/wakeable"])

    def test_unresolvable_port_refuses_named_before_the_ladder(self):
        self.write_config(None)
        result = self.run_poller()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("unresolved", result.stderr)
        self.assertFalse(os.path.exists(self.watchdog_log))

    def test_no_stale_port_literal_stands_in_the_poller(self):
        with open(os.path.join(
                REPO, "ops", "server-care", "keeper_poller.sh")) as fh:
            self.assertNotIn("8906", fh.read())


if __name__ == "__main__":
    unittest.main()

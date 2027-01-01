"""Unit tests for the routed `sched ack` (cli/state_cmds.py).

The server leg is faked at the urlopen seam: no live server,
no real store. The direct-store fallback is proven by a
Ledger that must never be constructed on the served paths.
"""
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cli import state_cmds  # noqa: E402

VALUES = {"host": "127.0.0.1", "port": 8796, "home": "/nonexistent"}
PING = {"job_id": "some-job", "state": "acked"}


class _Resp:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class AckViaServerTests(unittest.TestCase):
    def test_200_returns_the_ping(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=_Resp({"ping": PING})):
            self.assertEqual(
                state_cmds._ack_via_server(VALUES, "p1"), PING)

    def test_404_is_the_servers_verdict(self):
        err = urllib.error.HTTPError(
            "http://x", 404, "not found", None, io.BytesIO(b"{}"))
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertEqual(
                state_cmds._ack_via_server(VALUES, "p1"), "no-such-ping")

    def test_unreachable_falls_back(self):
        err = urllib.error.URLError(ConnectionRefusedError())
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertIsNone(state_cmds._ack_via_server(VALUES, "p1"))


class CmdAckRoutingTests(unittest.TestCase):
    def test_served_ack_never_opens_the_store(self):
        with mock.patch.object(state_cmds, "_ack_via_server",
                               return_value=PING), \
                mock.patch.object(state_cmds, "Ledger",
                                  side_effect=AssertionError("store opened")):
            self.assertEqual(state_cmds.cmd_ack("p1"), 0)

    def test_served_404_never_opens_the_store(self):
        with mock.patch.object(state_cmds, "_ack_via_server",
                               return_value="no-such-ping"), \
                mock.patch.object(state_cmds, "Ledger",
                                  side_effect=AssertionError("store opened")):
            self.assertEqual(state_cmds.cmd_ack("p1"), 1)


if __name__ == "__main__":
    unittest.main()

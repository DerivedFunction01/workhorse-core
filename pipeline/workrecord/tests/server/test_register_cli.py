"""S2 gate tests: the lane CLI over the live endpoint. The register routes mount on the platform serving core in build_mount's reply/body form (the test_attention_api_mount shell), served by a real Listener on an ephemeral port, and the verbs run as the actual `reglane` script in subprocesses: the plan's S2 gate in its exact shape, two concurrent claims on one row with exactly one winner, and disjoint rows both winning.
Plus the CLI's own contract: caller attribution rides the audit, an unattributed call refuses, checkpoint/close move the row. Offline, isolated, temp-dir only.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from server import register_api, serving as shell
from server.common import MAX_BODY, ApiError

# The platform serving core, reached through the workbench shell's own import
# (a bare `platform` import names the stdlib module instead).
core = shell.serving

ROOT = Path(__file__).resolve().parents[2]
REGLANE = ROOT / "reglane"


def build_listener(db_path):
    register_api.REG_DB = db_path
    mount_holder = {}

    def not_found(request):
        err = ApiError(
            404, f"no route: {'/' + '/'.join(request.parts)}")
        return mount_holder["mount"].json_reply(
            err.status, err.payload,
            content_type="application/json; charset=utf-8")

    def error_mapper(exc):
        if isinstance(exc, ApiError):
            return mount_holder["mount"].json_reply(
                exc.status, exc.payload,
                content_type="application/json; charset=utf-8")
        return None

    mount = core.Mount("workbench", core.Router(),
                       dumps=shell._dumps,
                       error_mapper=error_mapper,
                       not_found=not_found)
    mount_holder["mount"] = mount

    def reply(status, payload):
        return mount.json_reply(
            status, payload,
            content_type="application/json; charset=utf-8")

    def body(request) -> dict:
        if len(request.body) > MAX_BODY:
            raise ApiError(413, "body too large")
        if not request.body:
            return {}
        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            raise ApiError(400, "body must be JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "body must be a JSON object")
        return data

    register_api.mount(mount.router, reply=reply, body=body)
    listener = core.Listener(mount, "127.0.0.1", 0)
    listener.start()
    return listener


class RegisterCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "register.db"
        self.listener = build_listener(self.db)
        port = self.listener.server_address[1]
        self.env = {**os.environ,
                    "REGISTER_URL": f"http://127.0.0.1:{port}",
                    "REGISTER_CALLER": "lane-test"}
        from lib import register as reg
        reg.create_item(self.db, {
            "id": "row-1", "programme": "prog-a", "title": "One"},
            actor="seed")
        reg.create_item(self.db, {
            "id": "row-2", "programme": "prog-a", "title": "Two"},
            actor="seed")

    def tearDown(self):
        self.listener.shutdown()
        self.listener.server_close()
        self.tmp.cleanup()

    def run_cli(self, *argv, env=None):
        return subprocess.run(
            [sys.executable, str(REGLANE), *argv],
            capture_output=True, text=True,
            env=env or self.env, timeout=30)

    def test_concurrent_claims_exactly_one_winner(self):
        procs = [
            subprocess.Popen(
                [sys.executable, str(REGLANE), "claim", "row-1",
                 "--lane", lane],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env={**self.env, "REGISTER_CALLER": lane})
            for lane in ("lane-a", "lane-b")]
        results = [p.communicate(timeout=30) for p in procs]
        codes = sorted(p.returncode for p in procs)
        self.assertEqual(codes, [0, 1])
        winner = next(
            json.loads(out) for (out, _), p in zip(results, procs)
            if p.returncode == 0)
        self.assertEqual(winner["item"]["state"], "claimed")
        self.assertIn(winner["item"]["claim_lane"],
                      ("lane-a", "lane-b"))

    def test_disjoint_claims_both_win(self):
        a = self.run_cli("claim", "row-1", "--lane", "lane-a")
        b = self.run_cli("claim", "row-2", "--lane", "lane-b")
        self.assertEqual((a.returncode, b.returncode), (0, 0))

    def test_checkpoint_and_close_over_cli(self):
        self.assertEqual(
            self.run_cli("claim", "row-1").returncode, 0)
        out = self.run_cli("checkpoint", "row-1", "--in-minutes", "30")
        self.assertEqual(out.returncode, 0)
        item = json.loads(out.stdout)["item"]
        self.assertEqual(item["state"], "doing")
        self.assertIsNotNone(item["checkpoint_due"])
        out = self.run_cli("close", "row-1", "--evidence", "run:7")
        item = json.loads(out.stdout)["item"]
        self.assertEqual(item["state"], "done")
        self.assertEqual(item["evidence_ref"], "run:7")

    def test_unattributed_call_refused(self):
        env = {k: v for k, v in self.env.items()
               if k != "REGISTER_CALLER"}
        out = self.run_cli("claim", "row-1", env=env)
        self.assertEqual(out.returncode, 1)
        self.assertIn("unattributed", out.stderr)

    def test_block_requires_citation_by_form(self):
        self.run_cli("claim", "row-1")
        out = self.run_cli("block", "row-1", "--citation",
                           "owner message 2026-12-02: hold")
        self.assertEqual(out.returncode, 0)
        item = json.loads(out.stdout)["item"]
        self.assertEqual(item["state"], "blocked_verified")


if __name__ == "__main__":
    unittest.main()

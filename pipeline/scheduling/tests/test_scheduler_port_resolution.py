"""The harness connector clients' service URL resolution
(bin/harness and ops/bridge/connector_client.py): the
scheduler port comes from the scheduling live config —
SCHEDULER_PORT override first, the client's own URL env
above all — never a standing literal. An unresolvable
port refuses named at call time instead of dialing a
guessed port; the shadow/ferry paths that never dial
the URL are unaffected.

Each client is loaded from a fixture copy in a scratch
scheduling tree whose config.json carries a fictional
port, so the URL a client computes can only have come
from that config or the env. No live server anywhere.
"""
import importlib.util
import json
import os
import shutil
import unittest
from importlib.machinery import SourceFileLoader

import testsupport

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ENV_NAMES = ("HARNESS_URL", "HARNESS_TRANSPORT", "SCHEDULER_PORT",
             "CONNECTOR_CLIENT_URL", "CONNECTOR_CLIENT_TOKEN")


def _load(name, path):
    spec = importlib.util.spec_from_loader(
        name, SourceFileLoader(name, path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _ClientCase(unittest.TestCase):
    """A scratch scheduling tree holding one client copy
    and a fixture live config."""

    CLIENT_REL = ()

    def setUp(self):
        self.tmp = testsupport.scratch_dir('port-resolution-')
        self.addCleanup(testsupport.release, self.tmp)
        self.saved_env = {}
        for name in ENV_NAMES:
            self.saved_env[name] = os.environ.pop(name, None)
        self.addCleanup(self._restore_env)
        self.root = os.path.join(self.tmp, "scheduling")
        dest = os.path.join(self.root, *self.CLIENT_REL)
        os.makedirs(os.path.dirname(dest))
        shutil.copy(os.path.join(REPO, *self.CLIENT_REL), dest)
        shutil.copy(os.path.join(REPO, "env.py"),
                    os.path.join(self.root, "env.py"))
        self.client_path = dest

    def _restore_env(self):
        for name, value in self.saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def write_config(self, port):
        if port is None:
            return
        with open(os.path.join(self.root, "config.json"), "w") as fh:
            json.dump({"host": "127.0.0.1", "port": port}, fh)

    def load(self, tag):
        return _load(f"fixture_client_{tag}", self.client_path)


class HarnessClientPortTests(_ClientCase):
    CLIENT_REL = ("bin", "harness")

    def test_url_comes_from_the_config(self):
        self.write_config(8911)
        module = self.load("cfg")
        self.assertEqual(module.URL, "http://127.0.0.1:8911")

    def test_env_port_override_still_wins(self):
        self.write_config(8911)
        os.environ["SCHEDULER_PORT"] = "8912"
        module = self.load("envport")
        self.assertEqual(module.URL, "http://127.0.0.1:8912")

    def test_harness_url_still_wins(self):
        self.write_config(8911)
        os.environ["SCHEDULER_PORT"] = "8912"
        os.environ["HARNESS_URL"] = "http://127.0.0.1:8913/"
        module = self.load("envurl")
        self.assertEqual(module.URL, "http://127.0.0.1:8913")

    def test_unresolvable_port_refuses_named(self):
        self.write_config(None)
        module = self.load("unresolved")
        self.assertEqual(module.URL, "")
        with self.assertRaises(SystemExit) as ctx:
            module.request("GET", "/tools")
        self.assertEqual(ctx.exception.code, 4)

    def test_no_stale_port_literal_stands_in_the_client(self):
        with open(os.path.join(REPO, "bin", "harness")) as fh:
            self.assertNotIn("8906", fh.read())


class ConnectorClientPortTests(_ClientCase):
    CLIENT_REL = ("ops", "bridge", "connector_client.py")

    def test_url_comes_from_the_config(self):
        self.write_config(8911)
        module = self.load("cfg")
        self.assertEqual(module.URL, "http://127.0.0.1:8911")

    def test_env_port_override_still_wins(self):
        self.write_config(8911)
        os.environ["SCHEDULER_PORT"] = "8912"
        module = self.load("envport")
        self.assertEqual(module.URL, "http://127.0.0.1:8912")

    def test_client_url_still_wins(self):
        self.write_config(8911)
        os.environ["CONNECTOR_CLIENT_URL"] = "http://127.0.0.1:8913/"
        module = self.load("envurl")
        self.assertEqual(module.URL, "http://127.0.0.1:8913")

    def test_unresolvable_port_refuses_named(self):
        self.write_config(None)
        module = self.load("unresolved")
        self.assertEqual(module.URL, "")
        client = module.Client(token="tok-fixture")
        with self.assertRaises(module.ConnectorError) as ctx:
            client.call("chat_list", {})
        self.assertIn("unresolved", ctx.exception.detail)

    def test_shadow_never_dials_an_unresolved_url(self):
        self.write_config(None)
        module = self.load("shadow")
        client = module.Client(token=None)
        outcome = client.call("chat_list", {})
        self.assertTrue(outcome["shadow"])

    def test_no_stale_port_literal_stands_in_the_client(self):
        with open(os.path.join(
                REPO, "ops", "bridge", "connector_client.py")) as fh:
            self.assertNotIn("8906", fh.read())


if __name__ == "__main__":
    unittest.main()

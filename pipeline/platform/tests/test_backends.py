"""The publish proof's direct backend reads
(ops/backends.py): the BACKENDS map's scheduler entry
resolves the scheduler port from the scheduling live
config — the health probe's resolution, reused — with
SCHEDULER_PORT as the override, and an unresolvable
port refuses named instead of probing a guessed port.

The module pair (backends.py + healthcheck.py) is
loaded from a fixture platform tree whose scheduling
config carries a fictional port, so the port the read
uses can only have come from that config; the read
transport is stubbed at the module's own http_json
seam. No live server, no timing.
"""

import importlib.util
import json
import os
import shutil
import unittest
from pathlib import Path

import testsupport

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"
PLATFORM_DIR = OPS_DIR.parent


def _build_fixture_tree(port):
    """A fixture platform tree: the real paths spine,
    argv module, env home, health probe, backends, with
    a fixture scheduling config carrying `port` (or no
    config file at all when port is None). Returns the
    tree root."""
    root = Path(testsupport.scratch_dir("backends-tree-"))
    (root / "platform" / "ops").mkdir(parents=True)
    (root / "scheduling").mkdir()
    for src, dst in (
        (PLATFORM_DIR / "paths.py", root / "platform" / "paths.py"),
        (PLATFORM_DIR / "argv.py", root / "platform" / "argv.py"),
        (PLATFORM_DIR / "env.py", root / "platform" / "env.py"),
        (OPS_DIR / "healthcheck.py",
         root / "platform" / "ops" / "healthcheck.py"),
        (OPS_DIR / "backends.py",
         root / "platform" / "ops" / "backends.py"),
    ):
        shutil.copy(src, dst)
    if port is not None:
        (root / "scheduling" / "config.json").write_text(
            json.dumps({"host": "127.0.0.1", "port": port}),
            encoding="utf-8")
    return root


def _load_backends(root):
    spec = importlib.util.spec_from_file_location(
        "fixture_backends", root / "platform" / "ops" / "backends.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SchedulerBackendResolutionTests(unittest.TestCase):
    def setUp(self):
        self._saved_port = os.environ.pop("SCHEDULER_PORT", None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._saved_port is not None:
            os.environ["SCHEDULER_PORT"] = self._saved_port

    def _load(self, port):
        root = _build_fixture_tree(port)
        self.addCleanup(testsupport.release, root)
        return _load_backends(root)

    def test_the_scheduler_port_comes_from_the_config(self):
        backends = self._load(8911)
        self.assertEqual(backends.BACKENDS["scheduler"],
                         "http://127.0.0.1:8911")
        seen = []
        backends.http_json = lambda url, timeout=30: seen.append(url) or {}
        backends.direct("scheduler", "/api/v1/jobs")
        self.assertEqual(seen, ["http://127.0.0.1:8911/api/v1/jobs"])

    def test_the_env_override_still_wins(self):
        os.environ["SCHEDULER_PORT"] = "8912"
        backends = self._load(8911)
        self.assertEqual(backends.BACKENDS["scheduler"],
                         "http://127.0.0.1:8912")

    def test_an_unresolvable_port_refuses_named(self):
        backends = self._load(None)
        self.assertIsNone(backends.BACKENDS["scheduler"])
        with self.assertRaises(ValueError) as ctx:
            backends.direct("scheduler", "/api/v1/jobs")
        self.assertIn("unresolved", str(ctx.exception))

    def test_no_stale_port_literal_stands_in_the_proof(self):
        for name in ("backends.py", "publish_proof.py"):
            source = (OPS_DIR / name).read_text(encoding="utf-8")
            self.assertNotIn("8906", source, name)


if __name__ == "__main__":
    unittest.main()

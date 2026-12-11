"""The settings seam's bridge URL resolution: the
scheduler surface's port comes from the scheduling
live config (SCHEDULER_PORT override first), never a
standing literal in this package. ATTENTION_BRIDGE_URL
still names the URL outright. An unresolvable port
leaves the URL None, and the bridge consumer refuses
named on it.

The config seam is stubbed at the settings module's
own SCHEDULER_PORT / SCHEDULING_CONFIG faces with a
fixture config carrying a fictional port, so the URL
the seam produces can only have come from there.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from attention import settings as settings_mod  # noqa: E402
from attention.infra import scheduler_client  # noqa: E402
from attention.settings import Settings  # noqa: E402

SETTINGS_SOURCE = Path(settings_mod.__file__)


def _fixture_config(port):
    fd, path = tempfile.mkstemp(prefix="attention-scheduling-config-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"host": "127.0.0.1", "port": port}, fh)
    return path


class BridgeUrlResolutionTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("ATTENTION_BRIDGE_URL", "SCHEDULER_PORT"):
            os.environ.pop(name, None)

    def _from_env(self, port):
        config = (
            _fixture_config(port)
            if port is not None
            else "/nonexistent/scheduling-config.json"
        )
        if port is not None:
            self.addCleanup(os.unlink, config)
        with mock.patch.object(settings_mod, "SCHEDULING_CONFIG", config):
            return Settings.from_env()

    def test_the_bridge_url_comes_from_the_config(self):
        settings = self._from_env(8911)
        self.assertEqual(settings.bridge_url, "http://127.0.0.1:8911")

    def test_the_env_port_override_still_wins(self):
        os.environ["SCHEDULER_PORT"] = "8912"
        settings = self._from_env(8911)
        self.assertEqual(settings.bridge_url, "http://127.0.0.1:8912")

    def test_the_bridge_url_override_still_wins(self):
        os.environ["ATTENTION_BRIDGE_URL"] = "http://127.0.0.1:8913"
        os.environ["SCHEDULER_PORT"] = "8912"
        settings = self._from_env(8911)
        self.assertEqual(settings.bridge_url, "http://127.0.0.1:8913")

    def test_an_unresolvable_port_leaves_the_url_unresolved(self):
        settings = self._from_env(None)
        self.assertIsNone(settings.bridge_url)
        with self.assertRaises(scheduler_client.SchedulerUnavailable) as ctx:
            scheduler_client.fetch_pending_pings(settings)
        self.assertIn("unresolved", str(ctx.exception))

    def test_no_stale_port_literal_stands_in_the_settings(self):
        source = SETTINGS_SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("8906", source)


if __name__ == "__main__":
    unittest.main()

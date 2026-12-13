"""The health probe's per-unit form (the survival
build): --unit probes only the surfaces the
named systemd unit serves, and its verdict carries the
unit name, so a per-unit watchdog ladder confirms
against its own unit's surfaces — never through another
unit's. The whole-fleet form (no argument) keeps the
original conjunctive verdict and shape.

The probe's transport is stubbed at the module's own
_get seam with fixture payloads in each surface's served
shape, so the pin is the mapping and the verdict form —
no live server, no timing.
"""

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

OPS_DIR = Path(__file__).resolve().parents[1] / "ops"


def _load_healthcheck():
    spec = importlib.util.spec_from_file_location(
        "workhorse_healthcheck", OPS_DIR / "healthcheck.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stub_scheduler_config(module, port):
    """Point the module's paths spine at a fixture
    scheduling config carrying `port` (or at a missing
    file when port is None), and clear the SCHEDULER_PORT
    override, so the port the probe uses can only have
    come from the config. Returns a cleanup callable."""
    saved_env = os.environ.pop("SCHEDULER_PORT", None)
    if port is None:
        config_path = "/nonexistent/scheduling-config.json"
    else:
        fd, config_path = tempfile.mkstemp(
            prefix="healthcheck-config-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"host": "127.0.0.1", "port": port}, fh)
    module._load_paths = lambda: SimpleNamespace(
        SCHEDULING_CONFIG=config_path)

    def cleanup():
        if saved_env is not None:
            os.environ["SCHEDULER_PORT"] = saved_env
        if port is not None:
            os.unlink(config_path)

    return cleanup


# Fixture payloads, one per surface, in the served
# shapes the probe's health predicates read.
FIXTURES = {
    "8906": (200, {"status": "ok", "state_error": None}),
    "8902": (200, {"ok": True}),
    "8903": (200, {"events": []}),
}


def _fixture_get(fixtures):
    def _get(url):
        for port, payload in fixtures.items():
            if f":{port}/" in url:
                return payload
        raise AssertionError(f"unfixtured url: {url}")
    return _get


def _run(module, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = module.main(argv)
    return code, json.loads(out.getvalue())


class PerUnitMappingTests(unittest.TestCase):
    def setUp(self):
        self.healthcheck = _load_healthcheck()
        self.addCleanup(
            _stub_scheduler_config(self.healthcheck, 8906))
        self.healthcheck._get = _fixture_get(FIXTURES)

    def test_workhorse_probes_only_scheduling(self):
        # The attention surface folded into the
        # workbench: the core unit serves the
        # scheduling surface alone, and no :8797 probe
        # stands in any form.
        code, verdict = _run(
            self.healthcheck, ["--unit", "core"])
        self.assertEqual(code, 0)
        self.assertEqual(verdict["unit"], "core")
        self.assertTrue(verdict["ok"])
        self.assertEqual(
            [v["surface"] for v in verdict["surfaces"]],
            ["scheduling"])

    def test_workbench_probes_only_the_workbench(self):
        code, verdict = _run(
            self.healthcheck, ["--unit", "workbench"])
        self.assertEqual(code, 0)
        self.assertEqual(verdict["unit"], "workbench")
        self.assertEqual(
            [v["surface"] for v in verdict["surfaces"]],
            ["workbench"])

    def test_venue_probes_only_the_lease_panel(self):
        code, verdict = _run(
            self.healthcheck, ["--unit", "venue"])
        self.assertEqual(code, 0)
        self.assertEqual(verdict["unit"], "venue")
        self.assertEqual(
            [v["surface"] for v in verdict["surfaces"]],
            ["lease-panel"])

    def test_wake_poller_probes_through_core(self):
        # The poller serves no surfaces of its own; its
        # descriptor declares core as its probe unit, so
        # the per-unit form answers for it under its own
        # name — never an unknown-unit refusal (the
        # wake-poller ladder's standing escalation).
        code, verdict = _run(
            self.healthcheck, ["--unit", "wake-poller"])
        self.assertEqual(code, 0)
        self.assertEqual(verdict["unit"], "wake-poller")
        self.assertTrue(verdict["ok"])
        self.assertEqual(
            [v["surface"] for v in verdict["surfaces"]],
            ["scheduling"])

    def test_whole_fleet_form_is_unchanged(self):
        code, verdict = _run(self.healthcheck, [])
        self.assertEqual(code, 0)
        self.assertNotIn("unit", verdict)
        self.assertEqual(
            [v["surface"] for v in verdict["surfaces"]],
            ["scheduling", "workbench", "lease-panel"])


class PerUnitVerdictTests(unittest.TestCase):
    def setUp(self):
        self.healthcheck = _load_healthcheck()
        self.addCleanup(
            _stub_scheduler_config(self.healthcheck, 8906))

    def test_a_unit_verdict_ignores_other_units(self):
        # Scheduling is down; the venue ladder's verdict
        # must not read through it.
        fixtures = dict(FIXTURES)
        fixtures["8906"] = (200, {"status": "down",
                                   "state_error": "boom"})
        self.healthcheck._get = _fixture_get(fixtures)
        code, verdict = _run(
            self.healthcheck, ["--unit", "venue"])
        self.assertEqual(code, 0)
        self.assertTrue(verdict["ok"])
        code, verdict = _run(
            self.healthcheck, ["--unit", "core"])
        self.assertEqual(code, 1)
        self.assertFalse(verdict["ok"])

    def test_unhealthy_payload_fails_its_unit(self):
        fixtures = dict(FIXTURES)
        fixtures["8902"] = (200, {"ok": False})
        self.healthcheck._get = _fixture_get(fixtures)
        code, verdict = _run(
            self.healthcheck, ["--unit", "workbench"])
        self.assertEqual(code, 1)
        self.assertFalse(verdict["surfaces"][0]["ok"])

    def test_a_refused_probe_names_the_surface(self):
        def _get(url):
            raise ConnectionError("refused")
        self.healthcheck._get = _get
        code, verdict = _run(
            self.healthcheck, ["--unit", "workbench"])
        self.assertEqual(code, 1)
        surface = verdict["surfaces"][0]
        self.assertEqual(surface["surface"], "workbench")
        self.assertFalse(surface["ok"])
        self.assertIn("ConnectionError", surface["error"])


class SchedulerPortResolutionTests(unittest.TestCase):
    """The scheduling port's one source of truth is the
    scheduling live config (the keeper defect: a stale
    8906 default probed a silent port while the serve
    answered on the config's 8796, and the ladder read a
    healthy serve as down)."""

    def setUp(self):
        self.healthcheck = _load_healthcheck()

    def test_the_probe_port_comes_from_the_config(self):
        self.addCleanup(
            _stub_scheduler_config(self.healthcheck, 8911))
        fixtures = {"8911": (200, {"status": "ok",
                                   "state_error": None})}
        self.healthcheck._get = _fixture_get(fixtures)
        code, verdict = _run(
            self.healthcheck, ["--unit", "core"])
        self.assertEqual(code, 0)
        self.assertTrue(verdict["ok"])
        self.assertIn(":8911/",
                      verdict["surfaces"][0]["url"])

    def test_the_env_override_still_wins(self):
        self.addCleanup(
            _stub_scheduler_config(self.healthcheck, 8911))
        os.environ["SCHEDULER_PORT"] = "8912"
        self.addCleanup(
            lambda: os.environ.pop("SCHEDULER_PORT", None))
        fixtures = {"8912": (200, {"status": "ok",
                                   "state_error": None})}
        self.healthcheck._get = _fixture_get(fixtures)
        code, verdict = _run(
            self.healthcheck, ["--unit", "core"])
        self.assertEqual(code, 0)
        self.assertIn(":8912/",
                      verdict["surfaces"][0]["url"])

    def test_an_unresolvable_port_is_a_down_verdict(self):
        # No override and no readable config: the surface
        # reads down naming the cause — never a probe of a
        # guessed port.
        self.addCleanup(
            _stub_scheduler_config(self.healthcheck, None))
        self.healthcheck._get = _fixture_get({})
        code, verdict = _run(
            self.healthcheck, ["--unit", "core"])
        self.assertEqual(code, 1)
        surface = verdict["surfaces"][0]
        self.assertFalse(surface["ok"])
        self.assertIsNone(surface["url"])
        self.assertIn("unresolved", surface["error"])

    def test_no_stale_port_literal_stands_in_the_probe(self):
        source = (OPS_DIR / "healthcheck.py").read_text(
            encoding="utf-8")
        self.assertNotIn("8906", source)


if __name__ == "__main__":
    unittest.main()

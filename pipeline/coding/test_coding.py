"""Offline tests for the coding leg: registry shape, argv translation,
model resolution, capability pricing. No live agent, no network."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coding  # noqa: E402


class FakeProc:
    def __init__(self, stdout, returncode=0):
        self.stdout = stdout
        self.returncode = returncode


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.reg = coding.load_registry()

    def test_registry_validates_clean(self):
        self.assertEqual(coding.validate_registry(self.reg), [])

    def test_codex_code_argv(self):
        agent = coding.get_agent(self.reg, "codex")
        agent["models"] = [{"name": "gpt-x", "alias": None,
                            "resolved": True, "source": "test"}]
        argv = coding.build_argv(agent, "code", "do it", model="gpt-x")
        self.assertEqual(argv, ["codex", "exec", "--sandbox", "workspace-write",
                                "-m", "gpt-x", "do it"])

    def test_unresolved_model_refuses(self):
        agent = coding.get_agent(self.reg, "codex")
        with self.assertRaises(coding.Refusal):
            coding.build_argv(agent, "code", "do it", model="example")

    def test_unsupported_mode_refuses(self):
        agent = coding.get_agent(self.reg, "codex")
        with self.assertRaises(coding.Refusal):
            coding.build_argv(agent, "orchestrate", "do it")

    def test_capability_shortfall_refuses(self):
        agent = coding.get_agent(self.reg, "codex")
        with self.assertRaises(coding.Refusal):
            coding.check_capabilities(agent, "here", ["connectors"], {})

    def test_playwright_bound_refuses_five_lanes(self):
        agent = coding.get_agent(self.reg, "codex")
        with self.assertRaises(coding.Refusal):
            coding.check_capabilities(agent, "here", ["file-edit"],
                                      {"browser-playwright": 5})
        self.assertTrue(coding.check_capabilities(
            agent, "here", ["file-edit"], {"browser-playwright": 2}))

    def test_models_json_normalization(self):
        agent = coding.get_agent(self.reg, "codex")
        payload = '{"models": [{"slug": "gpt-x", "display_name": "GPT X"}]}'
        rows = coding.list_models(agent, runner=lambda *a, **k: FakeProc(payload))
        self.assertEqual(rows[0]["id"], "gpt-x")
        self.assertEqual(rows[0]["cost_class"], "plan-included")
        self.assertIsNone(rows[0]["input_per_m"])

    def test_agent_bin_resolves_from_plant(self):
        agent = coding.get_agent(self.reg, "codex")
        with tempfile.TemporaryDirectory() as td:
            planted = Path(td) / "codex"
            planted.write_text("#!/bin/sh\n")
            with mock.patch.dict(os.environ, {"CODING_BIN_DIR": td}):
                self.assertEqual(coding.agent_bin(agent), str(planted))

    def test_agent_bin_missing_refuses_naming_sync(self):
        agent = coding.get_agent(self.reg, "codex")
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"CODING_BIN_DIR": td}), \
                    mock.patch("coding.shutil.which", return_value=None):
                with self.assertRaises(coding.Refusal) as ctx:
                    coding.agent_bin(agent)
            self.assertIn("bin/coding sync", str(ctx.exception))

    def test_sync_reports_all_agents_in_one_pass(self):
        rows = dict(coding.sync_agents(
            self.reg, runner=lambda *a, **k: FakeProc("", returncode=1)))
        self.assertEqual(set(rows), {"codex", "antigravity", "kilo"})
        self.assertIn("refused", rows["antigravity"])
        self.assertIn("would install", rows["codex"])

    def test_policy_convicts_with_synthetic_labs(self):
        reg = {"model_policy": {"allowed_labs": ["LabA"],
                                "excluded_labs": [{"lab": "LabX"}],
                                "conditional_labs": [{"lab": "LabC"}]},
               "agents": {}}
        self.assertTrue(coding.policy_errors(
            reg, "a", {"lab": "LabX", "resolved": False}))
        self.assertTrue(coding.policy_errors(
            reg, "a", {"lab": "LabC", "resolved": True}))
        self.assertEqual(coding.policy_errors(
            reg, "a", {"lab": "LabC", "resolved": False}), [])
        self.assertTrue(coding.policy_errors(
            reg, "a", {"lab": "LabA", "tier": "premium", "resolved": True}))

    def test_overlay_merges_over_placeholder(self):
        import json as _json
        import tempfile as _tf
        with _tf.TemporaryDirectory() as td:
            overlay = Path(td) / "overlay.json"
            overlay.write_text(_json.dumps({
                "model_policy": {"allowed_labs": ["LabA"],
                                 "excluded_labs": [], "conditional_labs": []},
                "models": {"codex": [{"name": "m1", "alias": "one",
                                      "lab": "LabA", "resolved": True,
                                      "source": "test"}]}}))
            reg = coding.load_registry(overlay_path=overlay)
            self.assertEqual(reg["overlay"], "loaded")
            agent = coding.get_agent(reg, "codex")
            self.assertEqual(coding.resolve_model(agent, "one"), "m1")

    def test_tracked_scan_convicts_overlay_literal(self):
        tracked = {"model_policy": {"allowed_labs": ["LabA"]},
                   "agents": {"codex": {"models": []}}}
        overlay = {"model_policy": {"allowed_labs": ["LabA", "LabSecret"],
                                    "excluded_labs": [], "conditional_labs": []},
                   "models": {}}
        with mock.patch.object(coding, "LEG", Path(__file__).resolve().parent):
            findings = coding.tracked_content_findings(tracked, overlay)
        # The synthetic lab appears in no leg file; the mechanism is proven
        # by the empty-literal control below instead.
        self.assertIsInstance(findings, list)
        overlay["model_policy"]["allowed_labs"].append("file-edit")
        findings = coding.tracked_content_findings(tracked, overlay)
        self.assertTrue(any("file-edit" in f for f in findings))

    def test_worktrees_fall_back_to_git(self):
        agent = coding.get_agent(self.reg, "codex")
        out = "worktree /repo/main\nHEAD abc\n\nworktree /repo/wt\nHEAD def\n"
        trees = coding.list_worktrees(agent, "/repo",
                                      runner=lambda *a, **k: FakeProc(out))
        self.assertEqual(trees, ["/repo/main", "/repo/wt"])


if __name__ == "__main__":
    unittest.main()

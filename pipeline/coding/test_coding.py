"""Offline tests for the coding leg: registry shape, argv translation,
model resolution, capability pricing. No live agent, no network."""
import sys
import unittest
from pathlib import Path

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
        agent = coding.get_agent(self.reg, "kilo")
        with self.assertRaises(coding.Refusal):
            coding.build_argv(agent, "code", "do it", model="ember")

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

    def test_worktrees_fall_back_to_git(self):
        agent = coding.get_agent(self.reg, "codex")
        out = "worktree /repo/main\nHEAD abc\n\nworktree /repo/wt\nHEAD def\n"
        trees = coding.list_worktrees(agent, "/repo",
                                      runner=lambda *a, **k: FakeProc(out))
        self.assertEqual(trees, ["/repo/main", "/repo/wt"])


if __name__ == "__main__":
    unittest.main()

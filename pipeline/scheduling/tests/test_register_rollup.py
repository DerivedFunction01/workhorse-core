"""S7 gate tests: the register roll-up print.

The script loads by path (the gap-overview harness
form); its pure print is pinned here — per-program
lines in slug order with the endpoint's open / ready /
doing headline, and the total line the completion
record reads. Offline, no endpoint touched.
"""
import importlib.util
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin" / "register-rollup"
SPEC = importlib.util.spec_from_loader(
    "register_rollup", loader=None)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    code = fh.read()
exec(compile(code, str(BIN), "exec"), MOD.__dict__)


class FormatRollupTests(unittest.TestCase):
    def test_lines_in_slug_order_with_total(self):
        programmes = [
            {"slug": "prog-b", "open": 2, "ready": 1, "doing": 1},
            {"slug": "prog-a", "open": 5, "ready": 3, "doing": 0},
        ]
        self.assertEqual(
            MOD.format_rollup(programmes),
            ["prog-a open=5 ready=3 doing=0",
             "prog-b open=2 ready=1 doing=1",
             "total open=7 ready=4 doing=1"],
        )

    def test_empty_register_prints_total_only(self):
        self.assertEqual(MOD.format_rollup([]),
                         ["total open=0 ready=0 doing=0"])

    def test_usage_refusal(self):
        self.assertEqual(MOD.main(["--once"]), 2)


if __name__ == "__main__":
    unittest.main()

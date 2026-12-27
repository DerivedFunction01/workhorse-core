"""The prose-length component: caps per prose kind,
the shrink-only register, and the runner wiring."""
import json
import os
import unittest
from pathlib import Path

from gate import proselength as pl
from gate import runner
import testsupport

OVER_MODULE = '"""one\ntwo\nthree\nfour\nfive\n"""\nX = 1\n'
AT_CAP_MODULE = '"""one\ntwo\nthree\nfour\n"""\nX = 1\n'
OVER_DEF = ('def f():\n    """one\n    two\n    three\n'
            '    four\n    """\n    return 1\n')
OVER_COMMENT = "# one\n# two\n# three\n# four\nX = 1\n"
TRAILING_COMMENT = "X = 1  # one\nY = 2  # two\nZ = 3  # three\n"
OVER_SCRIPT = "// one\n// two\n// three\n// four\n// five\nvar x;\n"


def _tree(case, files):
    root = testsupport.scratch_dir("gate-proselength-")
    case.addCleanup(testsupport.release, root)
    for relpath, text in files.items():
        full = os.path.join(root, relpath)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)
    return root


def _rules(rows):
    return sorted({rule for rule, _p, _l, _d in rows})


class CapTests(unittest.TestCase):
    def test_module_docstring_over_cap_fails(self):
        root = _tree(self, {"mod.py": OVER_MODULE})
        _rows, failures, _n = pl.scan(root, register={})
        self.assertEqual(_rules(failures),
                         ["prose-length/module"])

    def test_module_docstring_at_cap_passes(self):
        root = _tree(self, {"mod.py": AT_CAP_MODULE})
        _rows, failures, _n = pl.scan(root, register={})
        self.assertEqual(failures, [])

    def test_def_docstring_and_comment_block_fail(self):
        root = _tree(self, {"a.py": OVER_DEF, "b.py": OVER_COMMENT})
        _rows, failures, _n = pl.scan(root, register={})
        self.assertEqual(_rules(failures),
                         ["prose-length/comment",
                          "prose-length/def"])

    def test_trailing_comments_never_join_a_run(self):
        root = _tree(self, {"mod.py": TRAILING_COMMENT})
        _rows, failures, _n = pl.scan(root, register={})
        self.assertEqual(failures, [])

    def test_script_head_run_fails(self):
        root = _tree(self, {"app.ts": OVER_SCRIPT})
        _rows, failures, _n = pl.scan(root, register={})
        self.assertEqual(_rules(failures), ["prose-length/script-head"])

    def test_test_files_cap_tighter(self):
        root = _tree(self, {"tests/test_mod.py": AT_CAP_MODULE})
        _rows, failures, _n = pl.scan(root, register={})
        self.assertEqual(_rules(failures), ["prose-length/module"])


class RegisterTests(unittest.TestCase):
    def test_registered_face_passes(self):
        root = _tree(self, {"mod.py": OVER_MODULE})
        _rows, failures, _n = pl.scan(
            root, register={"mod.py": {"module": 5}})
        self.assertEqual(failures, [])

    def test_registered_growth_fails(self):
        root = _tree(self, {"mod.py": OVER_MODULE})
        _rows, failures, _n = pl.scan(
            root, register={"mod.py": {"module": 4}})
        self.assertEqual(_rules(failures), ["prose-length/module"])

    def test_registered_shrink_is_stale(self):
        root = _tree(self, {"mod.py": AT_CAP_MODULE})
        _rows, failures, _n = pl.scan(
            root, register={"mod.py": {"module": 5}})
        self.assertEqual(_rules(failures),
                         ["prose-length/stale-register"])

    def test_register_row_for_cured_file_is_stale(self):
        root = _tree(self, {"mod.py": AT_CAP_MODULE})
        _rows, failures, _n = pl.scan(
            root, register={"gone.py": {"module": 9}})
        self.assertEqual(_rules(failures),
                         ["prose-length/stale-register"])

    def test_register_file_round_trip(self):
        root = _tree(self, {"mod.py": OVER_MODULE})
        count = pl.emit_register(root)
        self.assertEqual(count, 1)
        data = json.loads(
            (Path(root) / pl.REGISTER_REL).read_text(encoding="utf-8"))
        self.assertEqual(data, {"mod.py": {"module": 5}})
        _rows, failures, _n = pl.scan(root)
        self.assertEqual(failures, [])


class WiringTests(unittest.TestCase):
    def test_leg_kind_is_a_scanner_kind(self):
        self.assertIn("proselength", runner.SCANNER_LEG_KINDS)

    def test_leg_declared_once_in_gate_declaration(self):
        decl = json.loads((Path(__file__).resolve().parents[1]
                           / "gate.json").read_text(encoding="utf-8"))
        legs = [leg for leg in decl["legs"]
                if leg.get("leg") == "proselength"]
        self.assertEqual(len(legs), 1)
        self.assertEqual(legs[0]["register"], pl.REGISTER_REL)


if __name__ == "__main__":
    unittest.main()

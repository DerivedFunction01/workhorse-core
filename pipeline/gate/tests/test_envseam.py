"""The env-seam component: access shapes, the home
exemption, exceptions, and the runner wiring."""
import json
import os
import unittest
from pathlib import Path

from gate import envseam
from gate import runner
import testsupport

GET = 'import os\nX = os.environ.get("A")\n'
SUBSCRIPT = 'import os\nX = os.environ["A"]\n'
MEMBERSHIP = 'import os\nX = "A" in os.environ\n'
BARE_IMPORT = "from os import environ\nX = environ.get('A')\n"
GETENV = 'import os\nX = os.getenv("A")\n'
MAPPING = 'import os\nX = dict(os.environ)\n'
CLEAN = "import os\nX = os.pathsep\n"
TEST_FILE = 'import os\nX = os.environ.get("A")\n'
HOME = 'import os\nX = os.environ.get("A")\n'


def _tree(case, files):
    root = testsupport.scratch_dir("gate-envseam-")
    case.addCleanup(testsupport.release, root)
    for relpath, text in files.items():
        full = os.path.join(root, relpath)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)
    return root


class AccessTests(unittest.TestCase):
    def test_each_access_shape_fails_outside_a_home(self):
        root = _tree(self, {
            "a.py": GET, "b.py": SUBSCRIPT, "c.py": MEMBERSHIP,
            "d.py": BARE_IMPORT, "e.py": GETENV, "f.py": MAPPING})
        _rows, failures, scanned = envseam.scan(root)
        self.assertEqual(scanned, 6)
        self.assertEqual(len(failures), 6)

    def test_no_access_passes(self):
        root = _tree(self, {"a.py": CLEAN})
        _rows, failures, _n = envseam.scan(root)
        self.assertEqual(failures, [])

    def test_home_file_is_exempt(self):
        root = _tree(self, {"pkg/env.py": HOME, "pkg/a.py": GET})
        _rows, failures, _n = envseam.scan(root, homes=["pkg/env.py"])
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][1], "pkg/a.py")

    def test_test_files_are_out_of_population(self):
        root = _tree(self, {"tests/test_a.py": TEST_FILE,
                            "test_b.py": TEST_FILE})
        _rows, failures, scanned = envseam.scan(root)
        self.assertEqual((failures, scanned), ([], 0))

    def test_exception_glob_covers_a_payload_tree(self):
        root = _tree(self, {"payload/snippets/x.py": GET})
        exc = [{"kind": "remote payload", "path": "payload/**"}]
        _rows, failures, _n = envseam.scan(root, exceptions=exc)
        self.assertEqual(failures, [])


class WiringTests(unittest.TestCase):
    def test_leg_kind_is_a_scanner_kind(self):
        self.assertIn("envseam", runner.SCANNER_LEG_KINDS)

    def test_declaration_records_existing_homes(self):
        decl = json.loads((Path(__file__).resolve().parents[1]
                           / "gate.json").read_text(encoding="utf-8"))
        legs = [leg for leg in decl["legs"]
                if leg.get("leg") == "envseam"]
        self.assertEqual(len(legs), 1)
        repo = Path(__file__).resolve().parents[3]
        for home in legs[0]["homes"]:
            self.assertTrue((repo / home).is_file(), home)


if __name__ == "__main__":
    unittest.main()

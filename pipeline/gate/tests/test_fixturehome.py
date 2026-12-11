"""The fixture-home scanner: mkdtemp and git-init in a
test source are findings; the unified home's forms are
clean; non-test sources are out of the population;
declared exceptions note, and stale ones fail."""

import unittest

from gate import fixturehome

TEST_PATH = "pipeline/gate/tests/test_specimen.py"


def _evaluate(source, path=TEST_PATH, exceptions=()):
    return fixturehome.evaluate({path: source}, list(exceptions))


class ScanSourceTests(unittest.TestCase):
    def test_mkdtemp_attribute_call_is_flagged(self):
        rows, failures = _evaluate(
            "import tempfile\n"
            "root = tempfile.mkdtemp(prefix='x-')\n")
        self.assertEqual(
            [(row[1], row[2]) for row in failures],
            [(2, "mkdtemp")])

    def test_mkdtemp_bare_name_is_flagged(self):
        rows, failures = _evaluate(
            "from tempfile import mkdtemp\n"
            "root = mkdtemp()\n")
        self.assertEqual([row[2] for row in failures], ["mkdtemp"])

    def test_git_init_list_is_flagged(self):
        rows, failures = _evaluate(
            "import subprocess\n"
            "subprocess.run(['git', 'init', '-q'], cwd=root)\n")
        self.assertEqual([row[2] for row in failures], ["git-init"])

    def test_git_init_with_dash_c_is_flagged(self):
        rows, failures = _evaluate(
            "import subprocess\n"
            "subprocess.run(['git', '-C', str(root), 'init'])\n")
        self.assertEqual([row[2] for row in failures], ["git-init"])

    def test_git_init_command_string_is_flagged(self):
        rows, failures = _evaluate(
            "import os\n"
            "os.system('git init -q')\n")
        self.assertEqual([row[2] for row in failures], ["git-init"])

    def test_commit_message_named_init_is_clean(self):
        rows, failures = _evaluate(
            "import subprocess\n"
            "subprocess.run(['git', '-c', 'user.name=T',\n"
            "                'commit', '-qm', 'init'], cwd=repo)\n")
        self.assertEqual(failures, [])

    def test_other_git_verbs_are_clean(self):
        rows, failures = _evaluate(
            "import subprocess\n"
            "subprocess.run(['git', 'add', '-A'], cwd=repo)\n"
            "subprocess.run(['git', 'worktree', 'list'], cwd=repo)\n")
        self.assertEqual(failures, [])

    def test_the_homes_forms_are_clean(self):
        rows, failures = _evaluate(
            "import testsupport\n"
            "tmp = testsupport.scratch_dir('wb-')\n"
            "repo = testsupport.synthetic_repo('wb-')\n")
        self.assertEqual(failures, [])

    def test_specimen_strings_are_not_findings(self):
        rows, failures = _evaluate(
            "SOURCE = \"tempfile.mkdtemp(prefix='x-')\"\n")
        self.assertEqual(failures, [])

    def test_non_test_sources_are_out_of_population(self):
        rows, failures = _evaluate(
            "import tempfile\n"
            "root = tempfile.mkdtemp(prefix='x-')\n",
            path="pipeline/gate/fixturehome.py")
        self.assertEqual(rows, [])
        self.assertEqual(failures, [])


class ExceptionTests(unittest.TestCase):
    DECL = [{"path": TEST_PATH, "kind": "harness specimen"}]

    def test_declared_finding_is_a_note_not_a_failure(self):
        rows, failures = _evaluate(
            "import tempfile\n"
            "root = tempfile.mkdtemp(prefix='x-')\n",
            exceptions=self.DECL)
        self.assertEqual(failures, [])
        self.assertEqual(rows[0][3], "harness specimen")

    def test_stale_exception_fails(self):
        rows, failures = _evaluate(
            "import testsupport\n"
            "tmp = testsupport.scratch_dir('wb-')\n",
            exceptions=self.DECL)
        self.assertEqual([row[2] for row in failures],
                         ["stale-exception"])


if __name__ == "__main__":
    unittest.main()

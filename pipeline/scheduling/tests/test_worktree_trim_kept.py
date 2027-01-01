"""Kept-tree specimens for the worktree trim: the auto-commit
serves the cut alone.

A tree the cut does not take is never committed by the
trim — a lane's standing work is not captured mid-flight
by a pass that leaves the tree up (the 2026-12-31 specimen
class: lane trees auto-committed under the trim's subject
while their lanes were still working in them). A tree the
cut does take is committed before its archive act, exactly
as before the selection-first form.
"""

import unittest

from tests.test_worktree_trim import (NOW, Fixture, _git,
                                      _touch_tree)


class TestKeptTreesUntouched(Fixture):
    def test_kept_dirty_tree_is_never_committed(self):
        older = self.add_tree("repo-a-old-wt", "feat/old",
                              [("o.txt", "o\n")], NOW - 4000)
        kept = self.add_tree("repo-a-kept-wt", "feat/kept",
                             [("k.txt", "committed\n")], NOW - 1000)
        (kept / "k.txt").write_text("lane work in flight\n")
        _touch_tree(kept, NOW - 1000)
        tip_before = _git(self.main, "rev-parse", "feat/kept",
                          env=self.env).stdout.strip()
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertFalse(older.exists())
        self.assertTrue(kept.is_dir())
        self.assertNotIn("AUTOCOMMIT repo=repo-a tree=repo-a-kept-wt",
                         out.stdout)
        self.assertEqual(
            _git(self.main, "rev-parse", "feat/kept",
                 env=self.env).stdout.strip(), tip_before)
        self.assertEqual((kept / "k.txt").read_text(),
                         "lane work in flight\n")

    def test_cut_dirty_tree_is_committed_before_archive(self):
        self.add_tree("repo-a-new-wt", "feat/new",
                      [("n.txt", "n\n")], NOW - 1000)
        cut = self.add_tree("repo-a-cut-wt", "feat/cut",
                            [("c.txt", "committed\n")], NOW - 4000)
        (cut / "c.txt").write_text("selected work\n")
        _touch_tree(cut, NOW - 4000)
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("AUTOCOMMIT repo=repo-a tree=repo-a-cut-wt "
                      "branch=feat/cut", out.stdout)
        self.assertFalse(cut.exists())
        self.assertEqual(
            _git(self.main, "show", "feat/cut:c.txt",
                 env=self.env).stdout, "selected work\n")


if __name__ == "__main__":
    unittest.main()

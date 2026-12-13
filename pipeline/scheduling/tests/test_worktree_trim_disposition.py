"""Checkout-disposition specimens for the worktree trim
(owner ruling), sharing the fixture harness
in test_worktree_trim.py.

Two standing refusals are dispositions under the ruling:

- Foreign staged state on a non-principal tree: never
  committed over, but no longer a permanent refusal —
  the tree enters the cut in the same pass and its
  staged diff rides the archive as a patch record
  (staged.patch in the archive package, named in the
  manifest and the ARCHIVED line). On the principal
  tree the refusal stands by name: principals never cut.
- An over-cap local branch copy blocked only by its
  checkout: freed by archiving the holding tree in the
  same pass (the branch-cap specimen lives in
  test_worktree_trim_sweep). Copies that do survive an
  over-cap side — principal refs, origin copies behind
  a checkout mark, and (since the 2026-12-12
  verified-landing rule) copies whose landing is
  unverified — are named on BRANCH-CAP-KEPT lines with
  the disposition that holds each.
"""

import unittest

from tests.test_worktree_trim import (NOW, Fixture, _git,
                                      _touch_tree)


def _stage(tree, fname, content, env):
    (tree / fname).write_text(content)
    _git(tree, "add", fname, env=env)


class TestStagedDisposition(Fixture):
    def test_staged_tree_is_archived_with_patch_record(self):
        tree = self.add_tree("repo-a-staged-wt", "feat/staged",
                             [("base.txt", "b\n")], NOW - 5000)
        _stage(tree, "staged.txt", "staged work\n", self.env)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        # the refusal line is replaced by the archive act
        self.assertNotIn("AUTOCOMMIT-FAILED", out.stdout)
        self.assertFalse(tree.is_dir())
        self.assertIn("ARCHIVED repo=repo-a tree=repo-a-staged-wt "
                      "branch=feat/staged", out.stdout)
        self.assertIn("staged_patch=", out.stdout)
        arch = [m.parent for m in self.archives()
                if m.parent.name.endswith("repo-a-staged-wt")]
        self.assertEqual(len(arch), 1)
        patch = arch[0] / "staged.patch"
        self.assertTrue(patch.is_file())
        body = patch.read_text()
        self.assertIn("staged.txt", body)
        self.assertIn("+staged work", body)
        manifest = (arch[0] / "manifest.txt").read_text()
        self.assertIn(f"staged_patch={patch}", manifest)
        # the staged file itself rides the archived tree
        self.assertEqual(
            (arch[0] / "tree" / "staged.txt").read_text(),
            "staged work\n")

    def test_staged_tree_taken_with_patch_when_over_cap(self):
        # tree cap 1: the principal plus one tree stand;
        # the staged tree is dispositioned into the cut
        # and its archive carries the patch record.
        keep = self.add_tree("repo-a-keep-wt", "feat/keep",
                             [("k.txt", "k\n")], NOW - 4000)
        tree = self.add_tree("repo-a-staged-wt", "feat/staged",
                             [("base.txt", "b\n")], NOW - 5000)
        _stage(tree, "staged.txt", "staged work\n", self.env)
        _touch_tree(tree, NOW - 5000)
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("AUTOCOMMIT-FAILED", out.stdout)
        self.assertTrue(keep.is_dir())
        self.assertFalse(tree.is_dir())
        arch = [m.parent for m in self.archives()
                if m.parent.name.endswith("repo-a-staged-wt")]
        self.assertEqual(len(arch), 1)
        self.assertIn("staged.txt",
                      (arch[0] / "staged.patch").read_text())

    def test_staged_principal_is_outside_the_population(self):
        # the principal is never a census row, so its
        # staged state is never the trim's to commit,
        # refuse, or disposition: the pass leaves it
        # exactly as it stands and reports nothing for it.
        _stage(self.main, "staged.txt", "principal work\n",
               self.env)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("AUTOCOMMIT-FAILED", out.stdout)
        self.assertNotIn("ARCHIVED", out.stdout)
        self.assertTrue((self.main / "staged.txt").is_file())
        self.assertEqual(self.archives(), [])


class TestKeptNaming(Fixture):
    def add_orphan(self, branch, epoch):
        path = self.add_tree(
            f"repo-a-{branch.replace('/', '-')}-wt", branch,
            [(f"{branch.replace('/', '-')}.txt", "x\n")], epoch)
        _git(self.main, "worktree", "remove", str(path),
             env=self.env)
        return path

    def local_branches(self):
        out = _git(self.main, "for-each-ref",
                   "--format=%(refname:short)", "refs/heads",
                   env=self.env).stdout
        return set(out.split())

    def test_origin_survivors_are_named_with_dispositions(self):
        # Origin population: main (principal), feat/held
        # (blocked on the origin side by its checkout
        # mark), feat/o0 (selectable). Cap 1: the orphan
        # is taken and the origin side still ends over
        # cap — each surviving copy is named with the
        # disposition that holds it. Locally the same
        # pass dispositions feat/held's tree and drops
        # the local copy, and takes both orphans: the
        # local side reaches its cap. Every candidate is
        # landing-verified (the 2026-12-12 rule): feat/held
        # is fast-forward landed with its tree standing,
        # and the two orphan copies stand at main's tip.
        self.add_origin()
        self.add_tree("repo-a-held-wt", "feat/held",
                      [("held.txt", "h\n")], NOW - 130000)
        self.land("feat/held")
        for name in ("feat/o0", "feat/o1"):
            _git(self.main, "branch", name, "main", env=self.env)
        _git(self.main, "push", "origin", "main", "feat/held",
             "feat/o0", env=self.env)
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertEqual(self.local_branches(), {"main"})
        self.assertIn("via=branch-disposition", out.stdout)
        remote = self.remote_branches()
        self.assertIn("feat/held", remote)
        self.assertNotIn("feat/o0", remote)
        self.assertIn("BRANCH-CAP-OVER repo=repo-a side=origin "
                      "live=3 cap=1 over=1", out.stdout)
        self.assertIn("BRANCH-CAP-KEPT repo=repo-a side=origin "
                      "branch=feat/held reason=checked-out",
                      out.stdout)
        self.assertIn("BRANCH-CAP-KEPT repo=repo-a side=origin "
                      "branch=main reason=principal", out.stdout)
        self.assertNotIn("BRANCH-CAP-OVER repo=repo-a side=local",
                         out.stdout)


if __name__ == "__main__":
    unittest.main()

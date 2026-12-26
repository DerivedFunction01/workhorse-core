"""Discovery trim pins, split from
test_worktree_trim_discovery.py at the line cap: the
archive-set adoption forms and the path-origin
population, over the same DiscoveryFixture."""

import unittest
from datetime import datetime
from pathlib import Path

from tests.test_worktree_trim import NOW, _git
from tests.test_worktree_trim_discovery import (
    DiscoveryFixture, _delete_object)


class TestArchiveSetForm(DiscoveryFixture):
    def cap_rows(self, capdir):
        return [ln.split("\t") for ln in
                (capdir / "manifest.tsv").read_text().splitlines()
                if ln and not ln.startswith("#")
                and not ln.startswith("branch\t")]

    def capdir_path(self):
        today = datetime.fromtimestamp(NOW).strftime("%Y-%m-%d")
        return (self.ws / "worktree-archive" / today
                / "repo-a-branch-cap")

    def run_cap_pass(self):
        return self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})

    def test_two_passes_row_their_own_bundle_files(self):
        # The standing archive is a set of per-pass
        # bundle files, never a re-packed union: a
        # second pass rows its branch against its own
        # new file, the first pass's file stands
        # byte-identical, and each tip restores from
        # the file its row names. Each pass's subject is
        # a landing-verified branch (a landed tree's
        # branch, taken through its disposition) — the
        # pre-cure fixture's unlanded singles are no
        # longer cap material.
        self.add_landed_tree("repo-a-bone-wt", "b-one",
                             [("one.txt", "1\n")], NOW - 9000)
        tip1 = _git(self.main, "rev-parse", "b-one",
                    env=self.env).stdout.strip()
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertIn("POPULATION repo=repo-a", out.stdout)
        self.assertFalse(self.branch_exists("b-one"))
        capdirs = sorted((self.ws / "worktree-archive").glob(
            "*/repo-a-branch-cap*"))
        self.assertEqual(len(capdirs), 1, out.stdout)
        capdir = capdirs[0]
        rows = self.cap_rows(capdir)
        self.assertEqual(len(rows), 1, rows)
        first_file = capdir / rows[0][4]
        self.assertTrue(first_file.exists())
        first_bytes = first_file.read_bytes()
        self.add_landed_tree("repo-a-btwo-wt", "b-two",
                             [("two.txt", "2\n")], NOW - 8000)
        tip2 = _git(self.main, "rev-parse", "b-two",
                    env=self.env).stdout.strip()
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertIn("POPULATION repo=repo-a", out.stdout)
        self.assertFalse(self.branch_exists("b-two"))
        rows = self.cap_rows(capdir)
        self.assertEqual(len(rows), 2, rows)
        by_branch = {r[0]: r for r in rows}
        self.assertEqual(by_branch["b-one"][4], first_file.name)
        self.assertNotEqual(by_branch["b-two"][4], first_file.name)
        self.assertEqual(first_file.read_bytes(), first_bytes)
        for branch, tip in (("b-one", tip1), ("b-two", tip2)):
            named = capdir / by_branch[branch][4]
            _git(self.main, "fetch", str(named), tip, env=self.env)
            self.assertEqual(
                _git(self.main, "rev-parse", "FETCH_HEAD",
                     env=self.env).stdout.strip(), tip)

    def test_failed_union_residue_is_adopted(self):
        # Residue of the earlier union form: a ref
        # standing in refs/archive-cap whose branch is
        # long deleted, covered by a leftover staged
        # bundle no manifest rows. The next pass rows it
        # against the renamed bundle file, clears the
        # namespace ref, and the tip restores from the
        # adopted file.
        self.add_branch(self.main, "b-legacy", NOW - 9000)
        tip = _git(self.main, "rev-parse", "b-legacy",
                   env=self.env).stdout.strip()
        _git(self.main, "update-ref",
             "refs/archive-cap/b-legacy", tip, env=self.env)
        _git(self.main, "update-ref",
             "refs/archive-cap-stage-99999/b-legacy", tip,
             env=self.env)
        _git(self.main, "branch", "-D", "b-legacy",
             env=self.env)
        today = datetime.fromtimestamp(NOW).strftime("%Y-%m-%d")
        capdir = (self.ws / "worktree-archive" / today
                  / "repo-a-branch-cap")
        capdir.mkdir(parents=True)
        _git(self.main, "bundle", "create",
             str(capdir / "branches.bundle.staged-99999"),
             "refs/archive-cap-stage-99999/b-legacy",
             env=self.env)
        _git(self.main, "update-ref", "-d",
             "refs/archive-cap-stage-99999/b-legacy",
             env=self.env)
        self.add_branch(self.main, "b-new", NOW - 8000)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertIn("BRANCH-CAP-ADOPTED repo=repo-a "
                      "branch=b-legacy", out.stdout)
        by_branch = {r[0]: r for r in self.cap_rows(capdir)}
        self.assertIn("b-legacy", by_branch)
        self.assertEqual(by_branch["b-legacy"][4],
                         "branches-adopt-99999.bundle")
        self.assertTrue(
            (capdir / "branches-adopt-99999.bundle").exists())
        self.assertFalse(
            (capdir / "branches.bundle.staged-99999").exists())
        refs = _git(self.main, "for-each-ref",
                    "refs/archive-cap", env=self.env).stdout
        self.assertNotIn("b-legacy", refs)
        _git(self.main, "fetch",
             str(capdir / "branches-adopt-99999.bundle"),
             tip, env=self.env)
        self.assertEqual(
            _git(self.main, "rev-parse", "FETCH_HEAD",
                 env=self.env).stdout.strip(), tip)

    def test_uncovered_namespace_ref_adopted_per_ref(self):
        # A namespace ref no file covers is adopted
        # into a bundle built for it alone: rowed
        # against that file, the ref deleted, and the
        # tip restorable from the named file. There is
        # no namespace disposition to fall back to.
        self.add_branch(self.main, "b-solo", NOW - 9000)
        tip = _git(self.main, "rev-parse", "b-solo",
                   env=self.env).stdout.strip()
        _git(self.main, "update-ref",
             "refs/archive-cap/b-solo", tip, env=self.env)
        _git(self.main, "branch", "-D", "b-solo",
             env=self.env)
        self.add_branch(self.main, "b-new", NOW - 8000)
        out = self.run_cap_pass()
        self.assertIn("BRANCH-CAP-ADOPTED repo=repo-a "
                      "branch=b-solo", out.stdout)
        capdir = self.capdir_path()
        by_branch = {r[0]: r for r in self.cap_rows(capdir)}
        self.assertIn("b-solo", by_branch)
        named = by_branch["b-solo"][4]
        self.assertIn("b-solo", named)
        self.assertNotEqual(named, "namespace")
        self.assertTrue((capdir / named).exists())
        refs = _git(self.main, "for-each-ref",
                    "refs/archive-cap", env=self.env).stdout
        self.assertNotIn("b-solo", refs)
        _git(self.main, "fetch", str(capdir / named), tip,
             env=self.env)
        self.assertEqual(
            _git(self.main, "rev-parse", "FETCH_HEAD",
                 env=self.env).stdout.strip(), tip)

    def test_stage_namespace_ref_is_adopted(self):
        # A ref standing in the staging namespace —
        # a staged pass whose cleanup never ran — is
        # adopted under its branch name and cleared,
        # in the same cure as the archive namespace.
        self.add_branch(self.main, "b-stage", NOW - 9000)
        tip = _git(self.main, "rev-parse", "b-stage",
                   env=self.env).stdout.strip()
        _git(self.main, "update-ref",
             "refs/archive-cap-stage-424242/b-stage", tip,
             env=self.env)
        _git(self.main, "branch", "-D", "b-stage",
             env=self.env)
        self.add_branch(self.main, "b-new", NOW - 8000)
        out = self.run_cap_pass()
        self.assertIn("BRANCH-CAP-ADOPTED repo=repo-a "
                      "branch=b-stage", out.stdout)
        refs = _git(self.main, "for-each-ref",
                    "refs/archive-cap-stage-424242",
                    env=self.env).stdout
        self.assertNotIn("b-stage", refs)
        capdir = self.capdir_path()
        by_branch = {r[0]: r for r in self.cap_rows(capdir)}
        self.assertIn("b-stage", by_branch)
        named = capdir / by_branch["b-stage"][4]
        self.assertTrue(named.exists())
        _git(self.main, "fetch", str(named), tip,
             env=self.env)
        self.assertEqual(
            _git(self.main, "rev-parse", "FETCH_HEAD",
                 env=self.env).stdout.strip(), tip)

    def test_namespace_row_is_replaced_by_a_file_row(self):
        # A standing manifest row that names no file
        # (the struck namespace disposition) is
        # superseded by the adoption row in the same
        # rewrite: exactly one row for the branch,
        # naming a bundle file that stands.
        self.add_branch(self.main, "b-row", NOW - 9000)
        tip = _git(self.main, "rev-parse", "b-row",
                   env=self.env).stdout.strip()
        _git(self.main, "update-ref",
             "refs/archive-cap/b-row", tip, env=self.env)
        _git(self.main, "branch", "-D", "b-row",
             env=self.env)
        capdir = self.capdir_path()
        capdir.mkdir(parents=True)
        (capdir / "manifest.tsv").write_text(
            "# branch-cap archive repo=repo-a epoch=1\n"
            "branch\ttip_sha\ttip_date\tsides\tbundle\n"
            f"b-row\t{tip}\t2026-11-18T00:00:00Z\tprior\t"
            "namespace\n")
        self.add_branch(self.main, "b-new", NOW - 8000)
        out = self.run_cap_pass()
        self.assertIn("BRANCH-CAP-ADOPTED repo=repo-a "
                      "branch=b-row", out.stdout)
        rows = [r for r in self.cap_rows(capdir)
                if r[0] == "b-row"]
        self.assertEqual(len(rows), 1, rows)
        self.assertNotEqual(rows[0][4], "namespace")
        self.assertTrue((capdir / rows[0][4]).exists())

    def test_at_cap_residue_is_adopted(self):
        # Residue is a pass trigger in its own right:
        # a repo AT cap (no excess, no other act)
        # still runs the adoption for the store that
        # carries namespace residue — refs in both
        # namespaces are rowed against built bundles
        # and cleared in the same pass.
        self.add_branch(self.main, "b-keep", NOW - 9000)
        self.add_branch(self.main, "b-res", NOW - 9000)
        tip = _git(self.main, "rev-parse", "b-res",
                   env=self.env).stdout.strip()
        _git(self.main, "update-ref",
             "refs/archive-cap/b-res", tip, env=self.env)
        _git(self.main, "update-ref",
             "refs/archive-cap-stage-777/b-res", tip,
             env=self.env)
        _git(self.main, "branch", "-D", "b-res",
             env=self.env)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("BRANCH-CAP-ADOPTED repo=repo-a "
                      "branch=b-res", out.stdout)
        self.assertIn("POPULATION repo=repo-a",
                      out.stdout)
        self.assertIn("branches_local=2/2", out.stdout)
        refs = _git(self.main, "for-each-ref",
                    env=self.env).stdout
        self.assertNotIn("refs/archive-cap", refs)
        capdir = self.capdir_path()
        by_branch = {r[0]: r for r in self.cap_rows(capdir)}
        self.assertIn("b-res", by_branch)
        self.assertNotEqual(by_branch["b-res"][4],
                            "namespace")

    def test_at_cap_unbuildable_residue_is_repaired_away(self):
        # An at-cap repo whose residue cannot be
        # built because the object store itself lost
        # the closure is repaired in-pass: the
        # residue records BRANCH-CAP-UNBUILDABLE,
        # its ref is cleared, and the pass verifies
        # ok — there is no failure verdict for the
        # trimmer to carry.
        _git(self.main, "checkout", "-b", "b-ruin",
             env=self.env)
        (self.main / "ruin.txt").write_text(
            "ruin-unique-content\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "work on b-ruin",
             epoch=NOW - 9000, env=self.env)
        _git(self.main, "checkout", "main", env=self.env)
        tip = _git(self.main, "rev-parse", "b-ruin",
                   env=self.env).stdout.strip()
        blob = _git(self.main, "rev-parse",
                    "b-ruin:ruin.txt",
                    env=self.env).stdout.strip()
        _git(self.main, "update-ref",
             "refs/archive-cap/b-ruin", tip, env=self.env)
        _git(self.main, "branch", "-D", "b-ruin",
             env=self.env)
        _delete_object(self.main, blob)
        self.add_branch(self.main, "b-keep", NOW - 8000)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("BRANCH-CAP-UNBUILDABLE repo=repo-a "
                      "branch=b-ruin", out.stdout)
        self.assertNotIn("BRANCH-CAP-FAIL", out.stdout)
        self.assertIn("TRIM-VERIFY repo=repo-a verdict=ok",
                      out.stdout)
        refs = _git(self.main, "for-each-ref",
                    "refs/archive-cap", env=self.env).stdout
        self.assertNotIn("b-ruin", refs)

    def test_adoption_of_damaged_residue_is_repaired_away(self):
        # An adoption bundle that cannot be built
        # because the ref's delta object is damaged
        # is repaired in-pass, never a pass failure:
        # BRANCH-CAP-UNBUILDABLE names the residue,
        # its ref is cleared and no manifest row
        # names it, and the pass's own excess branch
        # is not deleted. The group still ends over
        # its branch cap (the unlanded survivor
        # against a cap of 1), which the owner's
        # over-cap ruling reads as an over-cap verdict, not
        # an ok: the adoption is the repair, the
        # overage is the standing defect.
        # b-doomed's file content is unique to its
        # commit: the fixture's shared "x\n" blob also
        # stands in origin's history, and the pass's
        # origin fetch would heal its deletion.
        _git(self.main, "checkout", "-b", "b-doomed",
             env=self.env)
        (self.main / "doomed.txt").write_text(
            "doomed-unique-content\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "work on b-doomed",
             epoch=NOW - 9000, env=self.env)
        _git(self.main, "checkout", "main", env=self.env)
        tip = _git(self.main, "rev-parse", "b-doomed",
                   env=self.env).stdout.strip()
        blob = _git(self.main, "rev-parse",
                    "b-doomed:doomed.txt",
                    env=self.env).stdout.strip()
        _git(self.main, "update-ref",
             "refs/archive-cap/b-doomed", tip, env=self.env)
        _git(self.main, "branch", "-D", "b-doomed",
             env=self.env)
        _delete_object(self.main, blob)
        self.add_branch(self.main, "b-new", NOW - 8000)
        out = self.run_cap_pass()
        self.assertIn("BRANCH-CAP-UNBUILDABLE repo=repo-a "
                      "branch=b-doomed", out.stdout)
        self.assertNotIn("BRANCH-CAP-FAIL", out.stdout)
        self.assertIn("TRIM-VERIFY repo=repo-a verdict=over-cap",
                      out.stdout)
        self.assertTrue(self.branch_exists("b-new"))
        refs = _git(self.main, "for-each-ref",
                    "refs/archive-cap", env=self.env).stdout
        self.assertNotIn("b-doomed", refs)
        capdir = self.capdir_path()
        manifest = capdir / "manifest.tsv"
        if manifest.exists():
            self.assertNotIn("b-doomed",
                             manifest.read_text())


class TestPathOriginPopulation(DiscoveryFixture):
    def test_nonbare_path_origin_counts_tracking_refs_only(self):
        # A clone whose origin is a non-bare working repo:
        # the source's heads are the source's own local
        # population, counted in its group. The clone's
        # group counts its tracking refs as its origin
        # population, the origin scope does not run
        # through the path, and no act reaches the source.
        src = self.ws / "src-repo"
        _git(self.ws, "init", "-b", "main", "src-repo",
             env=self.env)
        (src / "s.txt").write_text("s\n")
        _git(src, "add", ".", env=self.env)
        _git(src, "commit", "-m", "source base",
             epoch=NOW - 9000, env=self.env)
        for i in range(11):
            self.add_branch(src, f"b{i:02d}", NOW - 8000)
        _git(self.ws, "clone", "--single-branch", "--branch",
             "main", str(src), str(self.ws / "path-clone"),
             env=self.env)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_SRC_REPO": "20"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(
            "POPULATION repo=path-clone worktrees=0/10 "
            "branches_local=1/10 branches_origin=1/10 "
            "tier=soft", out.stdout)
        self.assertIn(
            "BRANCH-REMOTE-SKIP repo=path-clone "
            "scope=origin reason=path-origin", out.stdout)
        self.assertNotIn("BRANCH-CAP-OVER repo=path-clone",
                         out.stdout)
        self.assertIn(
            "POPULATION repo=src-repo worktrees=0/10 "
            "branches_local=12/20 branches_origin=na/20 "
            "tier=soft", out.stdout)
        heads = _git(src, "for-each-ref", "refs/heads",
                     env=self.env).stdout.splitlines()
        self.assertEqual(len(heads), 12, heads)


if __name__ == "__main__":
    unittest.main()

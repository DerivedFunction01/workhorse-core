"""Self-verification tests for the worktree trim job.

The pass verifies its own postconditions, repairs a
failure inside the same pass, and records the verdict
as act=verify in the ledger (ops/trim/trim_verify.sh).
"""

import unittest
from datetime import datetime

from tests.test_worktree_trim import NOW, _git
from tests.test_worktree_trim_discovery import (
    DiscoveryFixture, _delete_object)


class TestSelfVerification(DiscoveryFixture):
    """The pass verifies its own postconditions,
    repairs a failure inside the same pass, and
    records the verdict as act=verify in the
    ledger — the record the sweep's class-10
    measure consumes. A hard failure is the one
    agent-visible surface."""

    def ledger(self):
        return (self.ws / "state" / "ledger.jsonl").read_text()

    def test_clean_pass_verifies_ok(self):
        self.add_branch(self.main, "b-keep", NOW - 50)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("TRIM-VERIFY repo=repo-a verdict=ok",
                      out.stdout)
        self.assertIn("act=verify repo=repo-a verdict=ok",
                      self.ledger())

    def test_unbuildable_residue_records_hard_fail(self):
        _git(self.main, "checkout", "-b", "b-ruin", env=self.env)
        (self.main / "ruin.txt").write_text("ruin-unique-content\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "doomed", epoch=NOW - 9000,
             env=self.env)
        ruin_tip = _git(self.main, "rev-parse", "b-ruin",
                        env=self.env).stdout.strip()
        blob = _git(self.main, "rev-parse", "b-ruin:ruin.txt",
                    env=self.env).stdout.strip()
        _git(self.main, "checkout", "main", env=self.env)
        _git(self.main, "branch", "-D", "b-ruin", env=self.env)
        _git(self.main, "update-ref", "refs/archive-cap/b-ruin",
             ruin_tip, env=self.env)
        _delete_object(self.main, blob)
        self.add_branch(self.main, "b-keep", NOW - 50)
        today = datetime.fromtimestamp(NOW).strftime("%Y-%m-%d")
        cap_dir = (self.ws / "worktree-archive" / today
                   / "repo-a-branch-cap")
        cap_dir.mkdir(parents=True)
        (cap_dir / "manifest.tsv").write_text(
            "b-ruin\t%s\t2026-01-01T00:00:00Z\tprior\tnamespace\n"
            % ruin_tip)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 3, out.stdout)
        self.assertIn("TRIM-HARD-FAIL repo=repo-a "
                      "causes=namespaces manifest", out.stdout)
        ledger = self.ledger()
        self.assertIn("act=verify repo=repo-a verdict=hard-fail",
                      ledger)
        self.assertIn("act=verify-fail repo=repo-a "
                      "causes=namespaces,manifest", ledger)
        self.assertTrue(_git(
            self.main, "show-ref", "--verify", "--quiet",
            "refs/archive-cap/b-ruin", env=self.env,
            check=False).returncode == 0)

    def test_skipped_store_residue_is_repaired_in_pass(self):
        # The principal's damaged excess fails its
        # execution, so the sibling clone's residue
        # execution is skipped behind the git-failure
        # flag; the pass's own verification finds the
        # residue standing and repairs it in-pass.
        _git(self.main, "checkout", "-b", "b-dmg", env=self.env)
        (self.main / "dmg.txt").write_text("dmg-unique-content\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "damaged", epoch=NOW - 9000,
             env=self.env)
        blob = _git(self.main, "rev-parse", "b-dmg:dmg.txt",
                    env=self.env).stdout.strip()
        _git(self.main, "checkout", "main", env=self.env)
        _delete_object(self.main, blob)
        self.add_branch(self.main, "b-keep", NOW - 50)
        clone = self.ws / "clone-a"
        _git(self.ws, "clone", str(self.origin), str(clone),
             env=self.env)
        _git(clone, "checkout", "-b", "b-res", env=self.env)
        (clone / "res.txt").write_text("res\n")
        _git(clone, "add", ".", env=self.env)
        _git(clone, "commit", "-m", "residue", epoch=NOW - 9000,
             env=self.env)
        res_tip = _git(clone, "rev-parse", "b-res",
                       env=self.env).stdout.strip()
        _git(clone, "checkout", "main", env=self.env)
        _git(clone, "branch", "-D", "b-res", env=self.env)
        _git(clone, "update-ref", "refs/archive-cap/b-res",
             res_tip, env=self.env)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 3, out.stdout)
        self.assertIn("BRANCH-CAP-SKIP repo=repo-a store=clone-a "
                      "reason=store-git-failed", out.stdout)
        self.assertIn("BRANCH-CAP-ADOPTED repo=repo-a branch=b-res",
                      out.stdout)
        self.assertIn("act=verify repo=repo-a verdict=repaired",
                      self.ledger())
        refs = _git(clone, "for-each-ref", env=self.env).stdout
        self.assertNotIn("refs/archive-cap", refs)

    def test_reminted_tip_is_not_a_manifest_inconsistency(self):
        # A branch archived in one pass and re-minted
        # at the same tip before the next (a live
        # programme recreating its lane branch) leaves
        # the archive row true: the verify's manifest
        # check must not read the standing head as an
        # inconsistency.
        self.add_branch(self.main, "b-x", NOW - 9000)
        tip = _git(self.main, "rev-parse", "b-x",
                   env=self.env).stdout.strip()
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 0, out.stdout)
        _git(self.main, "branch", "b-x", tip, env=self.env)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("TRIM-VERIFY repo=repo-a verdict=ok",
                      out.stdout)
        self.assertNotIn("TRIM-HARD-FAIL", out.stdout)

    def test_row_whose_file_lacks_its_tip_is_rebuilt(self):
        # A manifest row naming a standing file whose
        # heads do not carry the row's tip is not
        # preserved state: the pass treats the row as
        # file-less, rebuilds the unit's bundle from
        # its tip, and rows it against the true file.
        _git(self.main, "checkout", "-b", "b-gone", env=self.env)
        (self.main / "gone.txt").write_text("gone\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "gone", epoch=NOW - 9000,
             env=self.env)
        gone_tip = _git(self.main, "rev-parse", "b-gone",
                        env=self.env).stdout.strip()
        _git(self.main, "checkout", "main", env=self.env)
        (self.main / "later.txt").write_text("later\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "later", epoch=NOW - 8000,
             env=self.env)
        _git(self.main, "branch", "-D", "b-gone", env=self.env)
        today = datetime.fromtimestamp(NOW).strftime("%Y-%m-%d")
        cap_dir = (self.ws / "worktree-archive" / today
                   / "repo-a-branch-cap")
        cap_dir.mkdir(parents=True)
        _git(self.main, "bundle", "create",
             str(cap_dir / "branches-decoy.bundle"),
             "refs/heads/main", env=self.env)
        (cap_dir / "manifest.tsv").write_text(
            "b-gone\t%s\t2026-01-01T00:00:00Z\tprior\t"
            "branches-decoy.bundle\n" % gone_tip)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "10"})
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("act=verify repo=repo-a verdict=repaired",
                      self.ledger())
        rows = [ln.split("\t") for ln in
                (cap_dir / "manifest.tsv").read_text().splitlines()
                if ln and not ln.startswith("#")
                and not ln.startswith("branch\t")]
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0][0], "b-gone")
        self.assertNotEqual(rows[0][4], "branches-decoy.bundle")
        heads = _git(self.main, "bundle", "list-heads",
                     str(cap_dir / rows[0][4]),
                     env=self.env).stdout
        self.assertIn(gone_tip, heads)


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

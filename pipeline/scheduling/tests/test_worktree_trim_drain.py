"""Drain re-verification and cap landing-rule
specimens for the worktree trim, sharing the fixture
harness in test_worktree_trim.py.

Split from test_worktree_trim_sweep.py under the line
cap: the branch-sweep and cap-ranking specimens stay
there; the drain's guarded-queue re-verification and
the cap's verified-landing candidacy rule live here.
"""

import subprocess
import unittest
from pathlib import Path

from tests.test_worktree_trim import (
    HOUR, NOW, Fixture, _advance_main, _git)

BRANCHCAP = (Path(__file__).resolve().parents[1]
             / "ops" / "trim" / "trim_branchcap.sh")


class TestDrainReverify(Fixture):
    """Drain re-verification: a guarded queue
    charge carries the tip its containment verdict was
    computed against; at discharge the LIVE tip governs.
    A branch that advanced to unlanded work after its
    verdict survives with a BRANCH-DRAIN-SKIP naming both
    tips; one that advanced within main is deleted, and
    the record carries the tip actually deleted."""

    def seed_queue(self, *lines):
        state = self.ws / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / f"remote-pending-{self.slug}.txt").write_text(
            "\n".join(lines) + "\n")

    def add_contained(self, branch, fname):
        """A landed branch main has since advanced past:
        strictly contained in both scopes, no worktree."""
        path = self.add_landed_tree(
            f"repo-a-{branch.replace('/', '-')}-wt", branch,
            [(fname, "x\n")], NOW - 4000)
        _git(self.main, "worktree", "remove", str(path),
             env=self.env)
        _advance_main(self)
        _git(self.main, "push", "origin", "main", branch,
             env=self.env)
        return _git(self.main, "rev-parse", branch,
                    env=self.env).stdout.strip()

    def grow_tip(self, branch, fname, push):
        """Advance a branch by one unlanded commit grown
        in a scratch tree (removed after); returns the
        new tip."""
        tree = self.ws / f"repo-a-{branch.replace('/', '-')}-move"
        _git(self.main, "worktree", "add", str(tree), branch,
             env=self.env)
        (tree / fname).write_text("more\n")
        _git(tree, "add", ".", env=self.env)
        _git(tree, "commit", "-m", "more work",
             epoch=NOW - 2000, env=self.env)
        tip = _git(tree, "rev-parse", "HEAD",
                   env=self.env).stdout.strip()
        if push:
            _git(self.main, "push", "origin", branch,
                 env=self.env)
        _git(self.main, "worktree", "remove", str(tree),
             env=self.env)
        return tip

    def write_sibling_manifest(self, branch, path, head):
        """A dead archive's sibling manifest: the crash
        window the seed phase charges, carrying the
        head the branch trim is evaluated against."""
        cap = self.ws / "worktree-archive" / "2026-01-01"
        cap.mkdir(parents=True, exist_ok=True)
        (cap / f"{self.slug}__gone.manifest.txt").write_text(
            f"repo={self.slug}\ntree=gone\nbranch={branch}\n"
            f"path={path}\nhead={head}\n"
            f"expiry_epoch={NOW + HOUR}\n")

    def test_origin_tip_moved_uncontained_survives(self):
        # (a) the charge was enqueued against the old,
        # contained tip; the branch then advanced to
        # unlanded work. The drain re-evaluates the live
        # tip, keeps the branch, and drops the charge.
        self.add_origin()
        evaluated = self.add_contained("feat/mv", "mv.txt")
        self.seed_queue(f"feat/mv\t{evaluated}\tsweep")
        live = self.grow_tip("feat/mv", "more.txt", push=True)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            "BRANCH-DRAIN-SKIP repo=repo-a branch=feat/mv "
            "scope=origin reason=tip-moved-not-contained "
            f"evaluated={evaluated} live={live}", out.stdout)
        self.assertNotIn("BRANCH-TRIMMED repo=repo-a "
                         "branch=feat/mv", out.stdout)
        self.assertIn("feat/mv", self.remote_branches())
        self.assertTrue(self.branch_exists("feat/mv"))
        self.assertEqual(self.queue(), [])

    def test_origin_tip_moved_contained_trims_at_live_sha(self):
        # (b) the branch advanced — to the base's own tip,
        # still contained. (At census the sweep spares it
        # as tip-equal; the standing queue charge still
        # governs the drain.) The drain re-verifies the
        # live tip, deletes, and records the LIVE sha.
        self.add_origin()
        evaluated = self.add_contained("feat/mv2", "mv2.txt")
        self.seed_queue(f"feat/mv2\t{evaluated}\tsweep")
        live = _git(self.main, "rev-parse", "main",
                    env=self.env).stdout.strip()
        _git(self.main, "push", "origin",
             "main:refs/heads/feat/mv2", env=self.env)
        _git(self.main, "branch", "-D", "feat/mv2",
             env=self.env)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("BRANCH-CONTAINED-SKIP-EQUAL repo=repo-a "
                      "branch=feat/mv2", out.stdout)
        self.assertIn(
            "BRANCH-TRIMMED repo=repo-a branch=feat/mv2 "
            f"scope=origin sha={live}", out.stdout)
        self.assertNotIn("feat/mv2", self.remote_branches())
        self.assertEqual(self.queue(), [])

    def test_origin_tip_unchanged_trims_at_evaluated_sha(self):
        # (c) no movement: the drain deletes as before,
        # and both the result line and the ledger carry
        # the evaluated tip — the pass record now states
        # what it evaluated.
        self.add_origin()
        evaluated = self.add_contained("feat/still", "still.txt")
        self.seed_queue(f"feat/still\t{evaluated}\tsweep")
        _git(self.main, "branch", "-D", "feat/still",
             env=self.env)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            "BRANCH-TRIMMED repo=repo-a branch=feat/still "
            f"scope=origin sha={evaluated}", out.stdout)
        self.assertNotIn("feat/still", self.remote_branches())
        self.assertEqual(self.queue(), [])
        ledger = (self.ws / "state" / "ledger.jsonl").read_text()
        self.assertIn(
            "act=branch-trim repo=repo-a branch=feat/still "
            f"scope=origin sha={evaluated}", ledger)

    def test_local_seed_tip_moved_uncontained_survives(self):
        # (d) the local path, reached through the seed: a
        # dead archive's manifest charges the branch trim
        # against its recorded head; the branch has since
        # moved to unlanded work, so the local delete
        # re-evaluates and keeps it.
        path = self.add_landed_tree(
            "repo-a-sd-wt", "feat/sd", [("sd.txt", "x\n")],
            NOW - 4000)
        evaluated = _git(self.main, "rev-parse", "feat/sd",
                         env=self.env).stdout.strip()
        _git(self.main, "worktree", "remove", str(path),
             env=self.env)
        live = self.grow_tip("feat/sd", "more.txt", push=False)
        self.write_sibling_manifest("feat/sd", str(path),
                                    evaluated)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            "BRANCH-DRAIN-SKIP repo=repo-a branch=feat/sd "
            "scope=local reason=tip-moved-not-contained "
            f"evaluated={evaluated} live={live}", out.stdout)
        self.assertTrue(self.branch_exists("feat/sd"))

    def test_local_seed_tip_moved_contained_trims_at_live_sha(self):
        # (d2) the seed charge, the branch moved within
        # main (re-pointed at the base's advanced tip):
        # re-evaluation finds the live tip contained, the
        # delete proceeds, and the record carries the
        # live sha — not the manifest's stale head.
        path = self.add_landed_tree(
            "repo-a-sc-wt", "feat/sc", [("sc.txt", "x\n")],
            NOW - 4000)
        evaluated = _git(self.main, "rev-parse", "feat/sc",
                         env=self.env).stdout.strip()
        _git(self.main, "worktree", "remove", str(path),
             env=self.env)
        _advance_main(self)
        live = _git(self.main, "rev-parse", "main",
                    env=self.env).stdout.strip()
        _git(self.main, "branch", "-f", "feat/sc", "main",
             env=self.env)
        self.write_sibling_manifest("feat/sc", str(path),
                                    evaluated)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            "BRANCH-TRIMMED repo=repo-a branch=feat/sc "
            f"scope=local sha={live}", out.stdout)
        self.assertFalse(self.branch_exists("feat/sc"))


class TestBranchCapLandingRule(Fixture):
    """The verified-landing rule for the cap phase:
    cap selection may take only a
    branch whose landing is verified — its tip contained
    in the side's base, the same containment the sweep
    computes. An unlanded branch is never cap-selected,
    never dispositioned, never charged for origin
    deletion, however old its tip or however far the
    population stands over the cap; when the unlanded
    population alone exceeds the cap, the side reports
    BRANCH-CAP-OVER and names the unlanded survivors
    (BRANCH-CAP-KEPT reason=unlanded), and the pass ends
    partial. The pre-cure phase ranked the whole
    surviving population by tip activity alone and cut
    in-flight branches at their live tips (the
    step11-decision-classes class of loss)."""

    def add_orphan(self, branch, epoch):
        """An unlanded branch with no standing worktree."""
        path = self.add_tree(
            f"repo-a-{branch.replace('/', '-')}-wt", branch,
            [(f"{branch.replace('/', '-')}.txt", "x\n")], epoch)
        _git(self.main, "worktree", "remove", str(path),
             env=self.env)
        return path

    def add_tip_equal(self, branch):
        """A branch standing at main's tip exactly:
        landing verified by position (its tip IS the
        base's tip), so the sweep spares it as tip-equal
        and the cap phase may still take it — the
        verified excess these specimens bind the
        population with."""
        _git(self.main, "branch", branch, "main", env=self.env)

    def local_branches(self):
        out = _git(self.main, "for-each-ref",
                   "--format=%(refname:short)", "refs/heads",
                   env=self.env).stdout
        return set(out.split())

    def test_in_flight_branch_survives_cap_pass(self):
        # (1) the in-flight branch: unlanded work, its
        # worktree standing, the OLDEST tip in the
        # population — the pre-cure phase took it first,
        # through its tree's disposition, and archived
        # and deleted it at its live tip. Under the rule
        # it is not cap material: branch and tree stand,
        # no line names it, and nothing is charged for
        # it — while the pass still binds the population
        # with the landing-verified excess (two tip-equal
        # branches) on both sides.
        self.add_origin()
        tree = self.add_tree("repo-a-flight-wt", "feat/flight",
                             [("flight.txt", "f\n")], NOW - 130000)
        self.add_tip_equal("feat/eq1")
        self.add_tip_equal("feat/eq2")
        _git(self.main, "push", "origin", "main", "feat/flight",
             "feat/eq1", "feat/eq2", env=self.env)
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue(self.branch_exists("feat/flight"))
        self.assertTrue(tree.is_dir())
        self.assertIn("feat/flight", self.remote_branches())
        self.assertNotIn("branch=feat/flight", out.stdout)
        self.assertFalse(self.branch_exists("feat/eq1"))
        self.assertFalse(self.branch_exists("feat/eq2"))
        remote = self.remote_branches()
        self.assertNotIn("feat/eq1", remote)
        self.assertNotIn("feat/eq2", remote)
        self.assertIn("BRANCH-CAP repo=repo-a side=local live=4 "
                      "cap=2 archived=2", out.stdout)
        self.assertIn("BRANCH-CAP repo=repo-a side=origin live=4 "
                      "cap=2 archived=2", out.stdout)
        self.assertNotIn("BRANCH-CAP-OVER", out.stdout)
        self.assertEqual(self.queue(), [])

    def test_unlanded_results_branch_survives_cap_pass(self):
        # (2) a results/* branch — the venue runner's
        # results transport — standing unlanded over the
        # cap beside another unlanded lane branch:
        # neither is cap material. The verified excess
        # (two tip-equal branches) is still taken; the
        # unlanded population alone then exceeds the cap,
        # so each side reports BRANCH-CAP-OVER and names
        # the results branch among its kept survivors
        # (reason=unlanded); no origin charge names it;
        # the pass ends partial.
        self.add_origin()
        self.add_orphan("results/run-1", NOW - 130000)
        self.add_orphan("feat/open", NOW - 120000)
        self.add_tip_equal("feat/eq1")
        self.add_tip_equal("feat/eq2")
        _git(self.main, "push", "origin", "main", "results/run-1",
             "feat/open", "feat/eq1", "feat/eq2", env=self.env)
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertTrue(self.branch_exists("results/run-1"))
        self.assertTrue(self.branch_exists("feat/open"))
        remote = self.remote_branches()
        self.assertIn("results/run-1", remote)
        self.assertIn("feat/open", remote)
        self.assertFalse(self.branch_exists("feat/eq1"))
        self.assertFalse(self.branch_exists("feat/eq2"))
        self.assertNotIn("feat/eq1", remote)
        self.assertNotIn("feat/eq2", remote)
        self.assertIn("BRANCH-CAP repo=repo-a side=local live=5 "
                      "cap=2 archived=2", out.stdout)
        self.assertIn("BRANCH-CAP repo=repo-a side=origin live=5 "
                      "cap=2 archived=2", out.stdout)
        self.assertIn("BRANCH-CAP-OVER repo=repo-a side=local "
                      "live=5 cap=2 over=1", out.stdout)
        self.assertIn("BRANCH-CAP-OVER repo=repo-a side=origin "
                      "live=5 cap=2 over=1", out.stdout)
        self.assertIn("BRANCH-CAP-KEPT repo=repo-a side=local "
                      f"branch=results/run-1 store={self.main} "
                      "reason=unlanded", out.stdout)
        self.assertIn("BRANCH-CAP-KEPT repo=repo-a side=origin "
                      "branch=results/run-1 reason=unlanded",
                      out.stdout)
        self.assertEqual(self.queue(), [])

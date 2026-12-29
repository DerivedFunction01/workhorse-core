"""Self-verification tests for the worktree trim job.

The pass verifies its own postconditions, repairs a
failure inside the same pass, and records the verdict
as act=verify in the ledger (ops/trim/trim_verify.sh).
"""

import os
import signal
import subprocess
import time
import unittest
from datetime import datetime

from tests.test_worktree_trim import NOW, TRIM, _env, _git
from tests.test_worktree_trim_discovery import (
    DiscoveryFixture, _delete_object)


class TestSelfVerification(DiscoveryFixture):
    """The pass verifies its own postconditions,
    repairs a failure inside the same pass, and
    records the verdict as act=verify in the
    ledger — the record the sweep's class-10
    measure consumes. The verdict is computed
    from the final measured counts: ok, repaired,
    or over-cap — a group still over its branch
    cap at pass end is a failed pass on that
    group, and its record carries the failure
    until a later pass's counts read at cap."""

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
        self.assertIn("pruned_branches=- pruned_worktrees=-",
                      self.ledger())

    def test_over_cap_at_pass_end_verdicts_over_cap(self):
        # Branches the cap phase cannot cut (here
        # unlanded) leave the group over cap at pass
        # end: the OVER line names them, and the
        # verdict is over-cap — naming the overage
        # reports it, it does not excuse it into ok
        # or repaired.
        self.add_branch(self.main, "b-one", NOW - 50)
        self.add_branch(self.main, "b-two", NOW - 40)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertIn("BRANCH-CAP-OVER repo=repo-a",
                      out.stdout)
        self.assertIn("TRIM-VERIFY repo=repo-a verdict=over-cap",
                      out.stdout)
        self.assertIn("act=verify repo=repo-a verdict=over-cap",
                      self.ledger())
        self.assertIn("branches_local=3/1", self.ledger())

    def seed_ledger(self, text):
        state = self.ws / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / "ledger.jsonl").write_text(text)

    def test_pass_pairs_its_start_and_complete(self):
        # The pairing form: a fired pass is on its
        # own record from its first seconds and at
        # its end, at its own epoch — the pair the
        # next pass checks.
        self.add_branch(self.main, "b-keep", NOW - 50)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout)
        ledger = self.ledger()
        self.assertIn(f"act=pass-start epoch={NOW} tier=soft",
                      ledger)
        self.assertIn(f"act=pass-complete epoch={NOW} ", ledger)
        self.assertNotIn("TRIM-HARD-FAIL", out.stdout)

    def test_unpaired_prior_pass_is_superseded_silently(self):
        # A predecessor that started and never
        # completed (killed with its serve) is not
        # named as a failure by the next pass: the
        # live pass verifies and repairs every group
        # itself, which is the whole remedy, and the
        # record carries no failure form for it.
        dead = NOW - 3600
        self.seed_ledger(f"act=pass-start epoch={dead} "
                         "tier=soft\n")
        self.add_branch(self.main, "b-keep", NOW - 50)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertNotIn("TRIM-HARD-FAIL", out.stdout)
        ledger = self.ledger()
        self.assertNotIn("act=verify-fail", ledger)
        self.assertIn("act=verify repo=repo-a verdict=ok",
                      ledger)
        out2 = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out2.returncode, 0, out2.stdout)
        self.assertNotIn("TRIM-HARD-FAIL", out2.stdout)
        self.assertNotIn("act=verify-fail", self.ledger())

    def test_paired_prior_pass_is_silent(self):
        dead = NOW - 3600
        self.seed_ledger(
            f"act=pass-start epoch={dead} tier=soft\n"
            f"act=pass-complete epoch={dead} groups=1 "
            "partial=0\n")
        self.add_branch(self.main, "b-keep", NOW - 50)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertNotIn("TRIM-HARD-FAIL", out.stdout)

    def test_unbuildable_residue_is_repaired_away(self):
        # A residue unit whose closure the object
        # store itself has lost (a blob deleted under
        # its archive ref) can never be bundled — no
        # archive form preserves what the store no
        # longer holds. The repair records the unit
        # unbuildable by name, drops its manifest row,
        # and clears its namespace ref, so the
        # postconditions converge in-pass and the
        # verdict is repaired — never a failure.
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
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertNotIn("TRIM-HARD-FAIL", out.stdout)
        ledger = self.ledger()
        self.assertIn("act=branch-cap-unbuildable repo=repo-a "
                      "branch=b-ruin", ledger)
        # The branch phase's adoption repairs the
        # residue before the verify measures, so the
        # verdict is ok with the loss named on the
        # record (unbuildable=1) and the
        # postconditions clean.
        self.assertIn("act=verify repo=repo-a verdict=ok",
                      ledger)
        self.assertIn("ns=0 manifest_bad=0", ledger)
        self.assertIn("unbuildable=1", ledger)
        self.assertNotIn("act=verify-fail", ledger)
        self.assertFalse(_git(
            self.main, "show-ref", "--verify", "--quiet",
            "refs/archive-cap/b-ruin", env=self.env,
            check=False).returncode == 0)

    def test_skipped_store_residue_is_repaired_in_pass(self):
        # The principal's damaged excess fails its
        # execution, so the sibling clone's residue
        # execution is skipped behind the git-failure
        # flag; the pass's own verification finds the
        # residue standing and repairs it in-pass. The
        # excess is landing-verified (branches at main's
        # tip) over a store whose base history is damaged
        # (the base blob deleted), so the execution's
        # bundle meets the damage head-on — the pre-cure
        # fixture's unlanded damaged branch is no longer
        # cap material.
        blob = _git(self.main, "rev-parse", "HEAD:base.txt",
                    env=self.env).stdout.strip()
        _git(self.main, "branch", "b-dmg", "main", env=self.env)
        _git(self.main, "branch", "b-keep", "main", env=self.env)
        _delete_object(self.main, blob)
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
        # inconsistency. The archived branch is
        # landing-verified (at main's tip) — the
        # pre-cure fixture's unlanded branch is no
        # longer cap material.
        _git(self.main, "branch", "b-x", "main", env=self.env)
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

    def test_killed_pass_leaves_completed_group_verdicts(self):
        # The verify-durability specimen: a pass
        # killed mid-flight leaves every completed
        # group's verdict on the standing ledger.
        # repo-a's worker is parked on an
        # ext-transport origin whose ls-remote
        # sleeps, and the parent waits on repo-a
        # first — so repo-b's finished verdict can
        # reach the record only if its worker wrote
        # it direct. Pre-cure the verdict sat in
        # repo-b's per-group tmpdir file, unmerged,
        # and died with the parent.
        _git(self.main, "remote", "set-url", "origin",
             "ext::sleep 120", env=self.env)
        repo_b = self.ws / "repo-b"
        repo_b.mkdir()
        _git(self.ws, "init", "-b", "main", "repo-b",
             env=self.env)
        (repo_b / "base.txt").write_text("base\n")
        _git(repo_b, "add", ".", env=self.env)
        _git(repo_b, "commit", "-m", "base",
             epoch=NOW - 100000, env=self.env)
        env = _env(self.ws, {
            "WORKTREE_TRIM_REPOS": "repo-a repo-b",
            "GIT_ALLOW_PROTOCOL": "ext"})
        proc = subprocess.Popen(
            ["bash", str(TRIM), "--tier", "soft"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True, env=env, start_new_session=True)
        try:
            deadline = time.time() + 90
            seen = ""
            while time.time() < deadline:
                ledger_path = self.ws / "state" / "ledger.jsonl"
                if ledger_path.exists():
                    seen = ledger_path.read_text()
                    if "act=verify repo=repo-b verdict=ok" in seen:
                        break
                if proc.poll() is not None:
                    break
                time.sleep(0.5)
            self.assertIn("act=verify repo=repo-b verdict=ok",
                          seen)
            self.assertIsNone(proc.poll())
        finally:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        ledger = self.ledger()
        self.assertIn("act=verify repo=repo-b verdict=ok",
                      ledger)
        self.assertNotIn("act=pass-complete", ledger)

    def test_dry_run_writes_nothing_to_the_standing_ledger(self):
        # The cure's dry-run half: a read-only census
        # keeps the per-group ledger files, discarded
        # unmerged — the standing record carries
        # nothing from a dry-run pass.
        self.add_branch(self.main, "b-keep", NOW - 50)
        out = self.run_discovery_trim(
            "--tier", "soft", "--dry-run",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stdout)
        ledger_path = self.ws / "state" / "ledger.jsonl"
        text = (ledger_path.read_text()
                if ledger_path.exists() else "")
        self.assertNotIn("repo=repo-a", text)
        self.assertNotIn("act=pass-start", text)

    def test_bundle_census_timeout_skips_root_and_completes(self):
        # The pass's tail is bounded: a bundle root
        # whose walk exceeds the census bound is
        # skipped whole — its stale bundle stands
        # uncut for the next pass — the skip lands
        # in the ledger as a hard item, and the pass
        # still completes, pass-complete included,
        # closing partial. (The returncode
        # expectation is the hard-item form: this
        # pin's original clean close predated the
        # silent-skip cure and contradicted it.)
        scratch = self.ws / "bundle-scratch"
        scratch.mkdir()
        for i in range(200):
            branch_dir = scratch / f"b{i:03d}"
            branch_dir.mkdir()
            for j in range(200):
                (branch_dir / f"s{j:03d}").mkdir()
        old = scratch / "lane-old.bundle"
        old.write_bytes(b"bundle\n")
        os.utime(old, (NOW - 90000, NOW - 90000))
        out = self.run_trim(
            "--tier", "soft",
            extra_env={
                "WORKTREE_TRIM_BUNDLE_ROOTS": str(scratch),
                "WORKTREE_TRIM_BUNDLE_CENSUS_TIMEOUT_SECS": "0.5"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn("BUNDLE-CENSUS-SKIP root=" + str(scratch)
                      + " reason=walk-timeout bound=0.5s",
                      out.stdout)
        self.assertTrue(old.exists())
        ledger = self.ledger()
        self.assertIn("act=bundle-census-skip root=" + str(scratch)
                      + " reason=walk-timeout", ledger)
        self.assertIn(f"act=pass-complete epoch={NOW} ",
                      ledger)
        complete = [ln for ln in ledger.splitlines()
                    if "act=pass-complete" in ln][-1]
        self.assertIn("partial=3", complete)

    def test_bundle_census_runs_after_worker_tmpdir_removed(self):
        # The defect form this convicts: the pass
        # removes its worker tmpdir before the census
        # leg, and a census list written into that
        # removed dir failed every pass — every root
        # read BUNDLE-CENSUS-SKIP walk-incomplete and
        # no bundle was ever cut. The census carries
        # its own scratch dir now: a stale bundle is
        # listed and cut, no root is skipped, and the
        # pass completes.
        scratch = self.ws / "bundle-scratch"
        scratch.mkdir()
        old = scratch / "lane-old.bundle"
        old.write_bytes(b"bundle\n")
        os.utime(old, (NOW - 90000, NOW - 90000))
        young = scratch / "lane-young.bundle"
        young.write_bytes(b"bundle\n")
        os.utime(young, (NOW - 60, NOW - 60))
        out = self.run_trim(
            "--tier", "soft",
            extra_env={
                "WORKTREE_TRIM_BUNDLE_ROOTS": str(scratch)})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"BUNDLE-CUT path={old}", out.stdout)
        self.assertFalse(old.exists())
        self.assertTrue(young.exists())
        self.assertNotIn("BUNDLE-CENSUS-SKIP", out.stdout)
        self.assertIn(f"act=pass-complete epoch={NOW} ",
                      self.ledger())

    def test_bundle_census_scratch_is_disk_backed(self):
        # The defect form this convicts: the pass's
        # scratch rooted in /tmp (mktemp's default),
        # and /tmp is the tmpfs that wipes without
        # warning — a pass whose scratch vanished
        # mid-run exited on a census list file it
        # could not create, and no bundle disposition
        # landed that pass. Two legs pin the cure.
        # The behavioral leg: TMPDIR names a directory
        # that does not exist, so a default-rooted
        # mktemp fails outright, while the cured
        # script roots its scratch under the
        # workspace's disk-backed tmp-gate form and
        # never consults TMPDIR — the census lists
        # and cuts, and the pass completes. The face
        # leg: the wipe window between a scratch
        # dir's creation and its use cannot be
        # reproduced inside one fixture pass, so
        # every mktemp in the script is pinned on
        # its face to carry the scratch root — a
        # bare mktemp anywhere in the script is the
        # defect form, whatever the runner's /tmp
        # happens to do that day.
        scratch = self.ws / "bundle-scratch"
        scratch.mkdir()
        old = scratch / "lane-old.bundle"
        old.write_bytes(b"bundle\n")
        os.utime(old, (NOW - 90000, NOW - 90000))
        out = self.run_trim(
            "--tier", "soft",
            extra_env={
                "WORKTREE_TRIM_BUNDLE_ROOTS": str(scratch),
                "TMPDIR": str(self.ws / "no-such-tmp")})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"BUNDLE-CUT path={old}", out.stdout)
        self.assertFalse(old.exists())
        self.assertNotIn("BUNDLE-CENSUS-SKIP", out.stdout)
        self.assertIn(f"act=pass-complete epoch={NOW} ",
                      self.ledger())
        source = TRIM.read_text()
        mktemp_lines = [
            ln for ln in source.splitlines()
            if "mktemp" in ln and not ln.lstrip().startswith("#")]
        self.assertTrue(mktemp_lines)
        for ln in mktemp_lines:
            self.assertIn("scratch_root", ln, ln)

    def test_bundle_census_failed_walk_names_its_rc(self):
        # A walk that never runs (here the bound
        # itself is unusable, so the bounded find
        # never starts and timeout exits 125)
        # produced no list at all, so it is skipped
        # with its rc named — not folded into a
        # blanket reason — its bundle stands, the
        # skip lands in the ledger as a hard item,
        # and the pass completes partial. (The
        # returncode expectation is the hard-item
        # form: this pin's original clean close
        # predated the silent-skip cure and
        # contradicted it.) A walk that merely
        # returns non-zero after running — find's
        # partial-error 1 — is a different class
        # and dispositions from its list; that form
        # is pinned in the second-repo specimens.
        scratch = self.ws / "bundle-scratch"
        scratch.mkdir()
        old = scratch / "lane-old.bundle"
        old.write_bytes(b"bundle\n")
        os.utime(old, (NOW - 90000, NOW - 90000))
        out = self.run_trim(
            "--tier", "soft",
            extra_env={
                "WORKTREE_TRIM_BUNDLE_ROOTS": str(scratch),
                "WORKTREE_TRIM_BUNDLE_CENSUS_TIMEOUT_SECS": "bogus"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn("BUNDLE-CENSUS-SKIP root=" + str(scratch)
                      + " reason=walk-failed rc=125",
                      out.stdout)
        self.assertTrue(old.exists())
        ledger = self.ledger()
        self.assertIn("act=bundle-census-skip root=" + str(scratch)
                      + " reason=walk-failed", ledger)
        self.assertIn(f"act=pass-complete epoch={NOW} ",
                      ledger)
        complete = [ln for ln in ledger.splitlines()
                    if "act=pass-complete" in ln][-1]
        self.assertIn("partial=3", complete)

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

"""Second-repo specimens for the worktree trim: the
population's second repo stands under the same rules as
the first — no carve-out by branch name in either scope,
and the bundle census over its scratch roots, whose
walk timeout is a hard item in the pass's accounting,
never a silent close. Shares the fixture harness in
test_worktree_trim.py.
"""

import os
import unittest

from tests.test_worktree_trim import (
    HOUR, NOW, Fixture, _git, _touch_tree)


class TestTrimSecondRepo(Fixture):
    slug = "repo-b"

    def test_union_branch_trimmed_like_any_other(self):
        # owner's ruling: no carve-out by name — a
        # form/union-* branch is treated exactly like any
        # other: archived at the cut, branch trimmed at the
        # purge, in both scopes
        self.add_origin()
        self.add_landed_tree("repo-b-u-wt", "form/union-x",
                             [("u.txt", "u\n")], NOW - 4000)
        _git(self.main, "push", "origin", "form/union-x",
             env=self.env)
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_B": "0"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("ARCHIVED repo=repo-b", out.stdout)
        self.assertNotIn("BRANCH-EXEMPT", out.stdout)
        self.assertTrue(self.branch_exists("form/union-x"))
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WORKTREE_TRIM_NOW": str(NOW + HOUR + 1),
                       "WORKTREE_TRIM_REPOS": "repo-b"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("branch_local=trimmed", out.stdout)
        self.assertIn("BRANCH-TRIMMED repo=repo-b "
                      "branch=form/union-x scope=origin", out.stdout)
        self.assertFalse(self.branch_exists("form/union-x"))
        self.assertNotIn("form/union-x", self.remote_branches())
        self.assertEqual(self.queue(), [])

    def test_stale_transport_bundles_are_cut_young_stand(self):
        # Bundles are inside the trim regime (owner
        # ruling): a transport bundle is a
        # copy, never a preservation claim. The parent
        # pass censuses the scratch roots and cuts every
        # bundle older than the grace, by name; a bundle
        # still inside its transport life stands.
        scratch = self.ws / "scratch"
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
        self.assertNotIn(f"BUNDLE-CUT path={young}", out.stdout)

    def test_bundle_census_walk_timeout_is_a_hard_item(self):
        # A skipped census root is a hard item, never a
        # silent close (the 2026-12-28 live specimen: a
        # walk-timeout skip on the workspace root while
        # every repo verdict read ok, and nothing in the
        # pass's accounting carried it). The seam prices
        # the walk bound at a fraction of a second over a
        # root too wide to enumerate inside it; the root
        # is skipped whole — its stale bundle stands,
        # undispositioned from a partial list — the skip
        # lands in the ledger by root and reason, and
        # the pass closes partial.
        scratch = self.ws / "scratch"
        scratch.mkdir()
        old = scratch / "lane-old.bundle"
        old.write_bytes(b"bundle\n")
        os.utime(old, (NOW - 90000, NOW - 90000))
        for i in range(120000):
            (scratch / f"f{i:06d}.txt").touch()
        out = self.run_trim(
            "--tier", "soft",
            extra_env={
                "WORKTREE_TRIM_BUNDLE_ROOTS": str(scratch),
                "WORKTREE_TRIM_BUNDLE_CENSUS_TIMEOUT_SECS": "0.05"})
        self.assertIn(
            f"BUNDLE-CENSUS-SKIP root={scratch} "
            "reason=walk-timeout", out.stdout)
        self.assertTrue(old.exists())
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        ledger = (self.ws / "state" / "ledger.jsonl").read_text()
        self.assertIn(
            f"act=bundle-census-skip root={scratch} "
            "reason=walk-timeout", ledger)
        self.assertIn("act=pass-complete", ledger)
        complete = [ln for ln in ledger.splitlines()
                    if "act=pass-complete" in ln][-1]
        self.assertIn("partial=3", complete)

    def test_bundle_census_partial_error_walk_dispositions(self):
        # A census walk that runs to completion with
        # a non-zero return — find exits 1 when an
        # entry vanishes mid-descent, and the pass
        # and its neighbours mutate the estate under
        # the walk — still printed every bundle it
        # read, so disposition proceeds from its
        # list: the stale bundle is cut, no skip is
        # recorded, and the pass closes clean (the
        # 2026-12-28 live specimen: the cured census
        # recorded walk-failed on the workspace root
        # over exactly such a return, while the same
        # walk standalone completed clean). The
        # specimen runs an inner estate whose home
        # dir leads the trim's PATH anchor, so the
        # find stub planted there (the family's stub
        # form) delegates to the real find and exits
        # 1 on the bundle census walk only.
        estate = self.ws / "estate"
        home = estate / "home"
        wsroot = home / "ws"
        main = wsroot / self.slug
        main.mkdir(parents=True)
        _git(wsroot, "init", "-b", "main", self.slug,
             env=self.env)
        (main / "base.txt").write_text("base\n")
        _git(main, "add", ".", env=self.env)
        _git(main, "commit", "-m", "base",
             epoch=NOW - 100000, env=self.env)
        _touch_tree(main, NOW - 100000)
        stub = home / ".local" / "bin"
        stub.mkdir(parents=True)
        find = stub / "find"
        find.write_text(
            "#!/bin/bash\n"
            "for a in \"$@\"; do\n"
            "  if [ \"$a\" = '*.bundle' ]; then\n"
            "    /usr/bin/find \"$@\"\n"
            "    exit 1\n"
            "  fi\n"
            "done\n"
            "exec /usr/bin/find \"$@\"\n")
        find.chmod(0o755)
        scratch = estate / "scratch"
        scratch.mkdir()
        old = scratch / "lane-old.bundle"
        old.write_bytes(b"bundle\n")
        os.utime(old, (NOW - 90000, NOW - 90000))
        out = self.run_trim(
            "--tier", "soft",
            extra_env={
                "SCHEDULER_WORKSPACE": str(wsroot),
                "WORKTREE_TRIM_STATE_DIR": str(estate / "state"),
                "WORKTREE_ARCHIVE_ROOT":
                    str(estate / "worktree-archive"),
                "WORKTREE_TRIM_BUNDLE_ROOTS": str(scratch)})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"BUNDLE-CUT path={old}", out.stdout)
        self.assertFalse(old.exists())
        self.assertNotIn("BUNDLE-CENSUS-SKIP", out.stdout)
        ledger = (estate / "state" / "ledger.jsonl").read_text()
        self.assertIn("act=pass-complete", ledger)
        self.assertNotIn("act=bundle-census-skip", ledger)


if __name__ == "__main__":
    unittest.main()

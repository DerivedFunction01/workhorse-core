"""Discovery-population tests for the worktree trim job.

The pass population is derived from the workspace
itself (ops/trim/trim_discovery.sh): every checkout,
with standalone clones grouped by origin alongside
their principal. These fixtures build a principal and
clones of one shared origin, a nested clone, and a
no-origin repo, and run the trim with WORKTREE_TRIM_REPOS
unset so discovery — not the configured set — enumerates
the population.
"""

import os
import subprocess
import unittest
from datetime import datetime
from pathlib import Path

from tests.test_worktree_trim import (
    Fixture, NOW, _env, _git, _touch_tree)

RESTORE = Path(__file__).resolve().parent.parent / "ops" / "worktree_restore.sh"
CLEAN = Path(__file__).resolve().parent.parent / "ops" / "worktree_archive_clean.sh"


class DiscoveryFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.origin = self.add_origin()
        _git(self.main, "push", "origin", "main", env=self.env)

    def run_discovery_trim(self, *args, extra_env=None):
        extra = {"WORKTREE_TRIM_REPOS": None}
        extra.update(extra_env or {})
        env = _env(self.ws, extra)
        trim = Path(__file__).resolve().parent.parent / "ops" / "worktree_trim.sh"
        return subprocess.run(
            ["bash", str(trim), *args],
            capture_output=True, text=True, env=env)

    def add_clone(self, relpath, branch, files, activity):
        path = self.ws / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        _git(self.ws, "clone", str(self.origin), str(path), env=self.env)
        _git(path, "checkout", "-b", branch, env=self.env)
        for fname, content in files:
            (path / fname).write_text(content)
        _git(path, "add", ".", env=self.env)
        _git(path, "commit", "-m", f"work on {branch}", epoch=activity,
             env=self.env)
        _touch_tree(path, activity)
        return path

    def add_branch(self, repo, branch, activity):
        _git(repo, "checkout", "-b", branch, env=self.env)
        (repo / f"{branch.replace('/', '-')}.txt").write_text("x\n")
        _git(repo, "add", ".", env=self.env)
        _git(repo, "commit", "-m", f"work on {branch}", epoch=activity,
             env=self.env)
        _git(repo, "checkout", "main", env=self.env)


class TestDiscoveryCensus(DiscoveryFixture):
    def test_clones_census_with_principal_group(self):
        self.add_clone("clone-old", "feat/old",
                       [("o.txt", "o\n")], NOW - 9000)
        self.add_clone("nested/clone-mid", "feat/mid",
                       [("m.txt", "m\n")], NOW - 8000)
        solo = self.ws / "solo"
        _git(self.ws, "init", "-b", "main", "solo", env=self.env)
        (solo / "s.txt").write_text("s\n")
        _git(solo, "add", ".", env=self.env)
        _git(solo, "commit", "-m", "solo base", epoch=NOW - 7000,
             env=self.env)
        out = self.run_discovery_trim("--dry-run", "--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stderr)
        census = [ln for ln in out.stdout.splitlines()
                  if ln.startswith("CENSUS")]
        clones = [ln for ln in census if "kind=clone" in ln]
        self.assertEqual(len(clones), 2, census)
        self.assertTrue(all("repo=repo-a" in ln for ln in clones))
        self.assertTrue(any("tree=clone-old" in ln for ln in clones))
        self.assertTrue(any("tree=clone-mid" in ln for ln in clones))
        # the no-origin repo is its own group, never folded
        # into repo-a's census
        self.assertFalse(any("repo=solo" in ln for ln in census))


class TestWalkExclusions(DiscoveryFixture):
    # The walk-exclusion set (owner ruling,
    # 2026-12-25): the census activity read never
    # descends into generated content, so a touch
    # inside it does not rank a tree — and the
    # untracked register adds instance names to the
    # same read. The exclusion prunes reads only:
    # both trees are discovered, censused, and cut
    # on their real activity.

    def _two_trees(self, recent_dir):
        a = self.add_tree("repo-a-a-wt", "feat/a",
                          [("a.txt", "a\n")], NOW - 8000)
        b = self.add_tree("repo-a-b-wt", "feat/b",
                          [("b.txt", "b\n")], NOW - 9000)
        gen = b / recent_dir / "gen.js"
        gen.parent.mkdir(parents=True, exist_ok=True)
        gen.write_text("generated\n")
        os.utime(gen, (NOW - 10, NOW - 10))
        return a, b

    def test_generated_touch_does_not_rank_a_tree(self):
        a, b = self._two_trees("dist")
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue(a.exists())
        self.assertFalse(b.exists())

    def test_deep_touch_still_ranks_a_tree(self):
        # The batched read still finds a touch deep in
        # one top-level directory: batching bounds the
        # read's cost, not its reach.
        a = self.add_tree("repo-a-a-wt", "feat/a",
                          [("a.txt", "a\n")], NOW - 8000)
        b = self.add_tree("repo-a-b-wt", "feat/b",
                          [("b.txt", "b\n")], NOW - 9000)
        deep = b / "src" / "deep" / "deep.txt"
        deep.parent.mkdir(parents=True, exist_ok=True)
        deep.write_text("deep\n")
        os.utime(deep, (NOW - 10, NOW - 10))
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue(b.exists())
        self.assertFalse(a.exists())

    def test_unreadable_batch_never_aborts_the_census(self):
        # One unreadable directory batch contributes
        # nothing and the census completes on the
        # readable batches: the tree ranks by its
        # readable activity and is cut behind its
        # rival, and the pass ends whole.
        a = self.add_tree("repo-a-a-wt", "feat/a",
                          [("a.txt", "a\n")], NOW - 8000)
        b = self.add_tree("repo-a-b-wt", "feat/b",
                          [("b.txt", "b\n")], NOW - 9000)
        locked = b / "locked"
        locked.mkdir()
        (locked / "new.txt").write_text("new\n")
        os.utime(locked / "new.txt", (NOW - 10, NOW - 10))
        os.chmod(locked, 0)
        try:
            out = self.run_discovery_trim(
                "--tier", "soft",
                extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        finally:
            if locked.exists():
                os.chmod(locked, 0o755)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue(a.exists())
        self.assertFalse(b.exists())

    def test_walk_excludes_register_is_honored(self):
        state = self.ws / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / "walk-excludes.txt").write_text("vendor-cache\n")
        a, b = self._two_trees("vendor-cache")
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue(a.exists())
        self.assertFalse(b.exists())


class TestDiscoveryTreeCut(DiscoveryFixture):
    def test_group_cap_archives_oldest_clone_whole(self):
        old = self.add_clone("clone-old", "feat/old",
                             [("o.txt", "o\n")], NOW - 9000)
        self.add_clone("clone-new", "feat/new",
                       [("n.txt", "n\n")], NOW - 1000)
        out = self.run_discovery_trim(
            "--tier", "soft", extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 0, out.stderr)
        archived = [ln for ln in out.stdout.splitlines()
                    if ln.startswith("ARCHIVED")]
        self.assertEqual(len(archived), 1, out.stdout)
        self.assertIn("tree=clone-old", archived[0])
        self.assertIn("kind=clone", archived[0])
        self.assertFalse(old.exists())
        manifests = self.archives()
        self.assertEqual(len(manifests), 1)
        text = manifests[0].read_text()
        self.assertIn("kind=clone", text)
        adir = manifests[0].parent
        self.assertTrue((adir / "branches.bundle").exists())
        verify = _git(self.main, "bundle", "verify",
                      str(adir / "branches.bundle"), env=self.env,
                      check=False)
        self.assertEqual(verify.returncode, 0, verify.stderr)
        # restore is mechanical and verifies the head
        out2 = subprocess.run(
            ["bash", str(RESTORE), str(adir)],
            capture_output=True, text=True, env=self.env)
        self.assertEqual(out2.returncode, 0, out2.stderr)
        self.assertIn("RESTORED", out2.stdout)
        self.assertIn("kind=clone", out2.stdout)
        self.assertTrue(old.exists())

    def test_clone_with_standing_worktree_is_skipped(self):
        clone = self.add_clone("clone-a", "feat/a",
                               [("a.txt", "a\n")], NOW - 9000)
        wt = self.ws / "clone-a-wt"
        _git(clone, "worktree", "add", "-b", "feat/a-wt", str(wt),
             "main", env=self.env)
        (wt / "w.txt").write_text("w\n")
        _git(wt, "add", ".", env=self.env)
        _git(wt, "commit", "-m", "fresh work", epoch=NOW - 100,
             env=self.env)
        _touch_tree(wt, NOW - 100)
        out = self.run_discovery_trim(
            "--tier", "soft", extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertEqual(out.returncode, 3, out.stdout)
        self.assertIn("ARCHIVE-SKIP", out.stdout)
        self.assertIn("reason=clone-worktrees-standing", out.stdout)
        self.assertTrue(clone.exists())
        self.assertTrue(wt.exists())


class TestDiscoveryBranchCap(DiscoveryFixture):
    def test_branch_cap_binds_across_stores(self):
        clone_a = self.add_clone("clone-a", "feat/a",
                                 [("a.txt", "a\n")], NOW - 1000)
        clone_b = self.add_clone("clone-b", "feat/b",
                                 [("b.txt", "b\n")], NOW - 1000)
        # 12 landing-verified local branches across the
        # group's three stores — at each store's main tip
        # (the verified form the cap may take under
        # the verified-landing rule; the pre-cure fixture staged
        # unlanded branches, which the cap no longer takes
        # from any store)
        for i in range(4):
            _git(self.main, "branch", f"feat/p{i}", "main",
                 env=self.env)
        # a clone of this fixture's bare origin carries
        # no local main on every git configuration (the
        # origin's HEAD is unborn where init.defaultBranch
        # is unset): plant it from origin/main so each
        # store's derived base is main, as on the fleet
        for clone in (clone_a, clone_b):
            _git(clone, "branch", "-f", "main", "origin/main",
                 env=self.env)
        for i in range(4):
            _git(clone_a, "branch", f"feat/ca{i}", "main",
                 env=self.env)
        for i in range(4):
            _git(clone_b, "branch", f"feat/cb{i}", "main",
                 env=self.env)
        out = self.run_discovery_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stderr)
        caps = [ln for ln in out.stdout.splitlines()
                if ln.startswith("BRANCH-CAP repo=repo-a side=local")]
        self.assertEqual(len(caps), 1, out.stdout)
        # population across the three stores: 3x main +
        # feat/a + feat/b + 12 staged = 17; cap 10 -> the
        # 7 oldest selectable are archived. Every staged
        # tip ties at the shared main tip, so the ranking
        # walks by name across the stores.
        self.assertIn("archived=7", caps[0])
        # the first excess went, from the clones' stores
        self.assertFalse(_git(clone_a, "show-ref", "--verify",
                              "--quiet", "refs/heads/feat/ca3",
                              env=self.env, check=False).returncode == 0)
        self.assertFalse(_git(clone_a, "show-ref", "--verify",
                              "--quiet", "refs/heads/feat/ca0",
                              env=self.env, check=False).returncode == 0)
        self.assertFalse(_git(clone_b, "show-ref", "--verify",
                              "--quiet", "refs/heads/feat/cb2",
                              env=self.env, check=False).returncode == 0)
        self.assertTrue(_git(clone_b, "show-ref", "--verify",
                             "--quiet", "refs/heads/feat/cb3",
                             env=self.env, check=False).returncode == 0)
        # the principal's branches stand (last by name)
        self.assertTrue(self.branch_exists("feat/p0"))
        # a per-store cap archive stands for the clone store
        root = self.ws / "worktree-archive"
        capdirs = sorted(root.glob("*/repo-a-branch-cap*"))
        self.assertTrue(capdirs, list(root.glob("*/*")))


def _delete_object(repo, sha):
    (repo / ".git" / "objects" / sha[:2] / sha[2:]).unlink()


class TestFsEscalation(DiscoveryFixture):
    def test_damaged_clone_escalates_to_fs_move(self):
        # The clone's store cannot serve its bundle (a
        # blob object is deleted): the archive act
        # escalates in the same pass to a whole-clone
        # move into the package, recorded in the
        # manifest, the ARCHIVED line, and the ledger
        # form — the tree does not stand as a refusal.
        old = self.add_clone("clone-old", "feat/old",
                             [("o.txt", "o\n")], NOW - 9000)
        self.add_clone("clone-new", "feat/new",
                       [("n.txt", "n\n")], NOW - 1000)
        blob = _git(old, "rev-parse", "HEAD:o.txt",
                    env=self.env).stdout.strip()
        _delete_object(old, blob)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertIn("ARCHIVED repo=repo-a tree=clone-old",
                      out.stdout)
        self.assertIn("kind=clone form=fs-move", out.stdout)
        self.assertFalse(old.exists())
        pkgs = sorted((self.ws / "worktree-archive").glob(
            "*/repo-a__clone-old"))
        self.assertEqual(len(pkgs), 1, out.stdout)
        pkg = pkgs[0]
        self.assertTrue((pkg / "tree").is_dir())
        self.assertFalse((pkg / "branches.bundle").exists())
        manifest = (pkg / "manifest.txt").read_text()
        self.assertIn("form=fs-move", manifest)
        self.assertIn("escalation_reason=bundle-unverified",
                      manifest)
        self.assertIn("POPULATION repo=repo-a", out.stdout)

    def test_preserved_clone_escalates_to_fs_remove(self):
        # Every tip of the clone already stands in the
        # principal (its branches sit at the base tip),
        # so the filesystem disposition is removal: the
        # package holds the manifest alone.
        plain = self.ws / "clone-plain"
        _git(self.ws, "clone", "--branch", "main",
             str(self.origin), str(plain), env=self.env)
        _git(plain, "checkout", "-b", "feat/plain",
             env=self.env)
        _touch_tree(plain, NOW - 9000)
        self.add_clone("clone-new", "feat/new",
                       [("n.txt", "n\n")], NOW - 1000)
        blob = _git(plain, "rev-parse", "HEAD:base.txt",
                    env=self.env).stdout.strip()
        _delete_object(plain, blob)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "1"})
        self.assertIn("kind=clone form=fs-remove",
                      out.stdout)
        self.assertFalse(plain.exists())
        pkgs = sorted((self.ws / "worktree-archive").glob(
            "*/repo-a__clone-plain"))
        self.assertEqual(len(pkgs), 1, out.stdout)
        self.assertFalse((pkgs[0] / "tree").exists())
        self.assertIn("form=fs-remove",
                      (pkgs[0] / "manifest.txt").read_text())

    def test_failed_store_escalates_preserved_copies(self):
        # The principal's cap execution fails on the git
        # path (damaged store): its selected copies whose
        # tips stand on origin are deleted on that
        # preservation as fs dispositions, and the one
        # copy preserved nowhere stands, named. The
        # selected copies are landing-verified, so their
        # bundles pack main's history and meet the
        # deleted blob head-on: b-p0/b-p1 stand at main's
        # tip and are pushed; b-p2 is a landed branch at
        # a distinct older tip (its tree standing, taken
        # through its disposition), pushed nowhere — a
        # tip-equal b-p2 would read as preserved, since
        # its tip is the base's own tip and stands on
        # origin as main's head.
        blob = _git(self.main, "rev-parse", "HEAD:base.txt",
                    env=self.env).stdout.strip()
        self.add_landed_tree("repo-a-bp2-wt", "b-p2",
                             [("p2.txt", "2\n")], NOW - 9000)
        (self.main / "post.txt").write_text("post\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "post-landing",
             epoch=NOW - 8000, env=self.env)
        for i in range(2):
            _git(self.main, "branch", f"b-p{i}", "main",
                 env=self.env)
        _git(self.main, "push", "origin", "b-p0", "b-p1",
             env=self.env)
        _delete_object(self.main, blob)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertIn("BRANCH-CAP-FAIL repo=repo-a",
                      out.stdout)
        self.assertIn("BRANCH-ARCHIVED repo=repo-a "
                      "branch=b-p0 sides=local", out.stdout)
        self.assertIn("BRANCH-ARCHIVED repo=repo-a "
                      "branch=b-p1 sides=local", out.stdout)
        self.assertIn("form=fs-delete", out.stdout)
        self.assertIn("BRANCH-CAP-KEPT repo=repo-a "
                      "side=local branch=b-p2", out.stdout)
        self.assertIn("reason=store-git-failed",
                      out.stdout)
        self.assertFalse(self.branch_exists("b-p0"))
        self.assertTrue(self.branch_exists("b-p2"))
        self.assertIn("POPULATION repo=repo-a", out.stdout)

    def test_cap_phase_short_circuits_sibling_stores(self):
        # The principal's store is damaged (the base
        # blob is deleted, so its cap bundle cannot be
        # created): the first store's execution fails on
        # the git path, the sibling store is skipped by
        # name instead of re-walking the same history,
        # and the pass still prints its population proof.
        blob = _git(self.main, "rev-parse", "HEAD:base.txt",
                    env=self.env).stdout.strip()
        for i in range(3):
            _git(self.main, "branch", f"b-p{i}", "main",
                 env=self.env)
        clone = self.add_clone("clone-a", "feat/ca",
                               [("c.txt", "c\n")], NOW - 8000)
        _git(clone, "branch", "-f", "main", "origin/main",
             env=self.env)
        _git(clone, "branch", "feat/ca-x", "main", env=self.env)
        _delete_object(self.main, blob)
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertIn("BRANCH-CAP-FAIL repo=repo-a",
                      out.stdout)
        self.assertIn("BRANCH-CAP-SKIP repo=repo-a "
                      "store=clone-a "
                      "reason=store-git-failed", out.stdout)
        self.assertIn("POPULATION repo=repo-a", out.stdout)

    def test_cap_bundle_for_contained_branch_restores_tip(self):
        # The cap's archive subject under the
        # verified-landing rule is a contained branch:
        # its merge-base with the standing base is its
        # own tip, so the bundle carries the tip's
        # history whole (no prerequisite line) and the
        # tip restores from it in the principal. The
        # pre-cure form of this specimen archived an
        # UNLANDED branch and pinned the bundle's delta
        # header (the branch's merge-base as a
        # prerequisite — the form that priced a large
        # store's unlanded cut); that excess is no longer
        # cap material, so the delta form no longer
        # arises for cap bundles.
        self.add_landed_tree("repo-a-bdelta-wt", "b-delta",
                             [("d.txt", "d\n")], NOW - 9000)
        (self.main / "post.txt").write_text("post\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "post-landing",
             epoch=NOW - 8000, env=self.env)
        tip = _git(self.main, "rev-parse", "b-delta",
                   env=self.env).stdout.strip()
        out = self.run_discovery_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_BRANCH_CAP_REPO_A": "1"})
        self.assertIn("POPULATION repo=repo-a", out.stdout)
        self.assertFalse(self.branch_exists("b-delta"))
        root = self.ws / "worktree-archive"
        capdirs = sorted(root.glob("*/repo-a-branch-cap*"))
        self.assertEqual(len(capdirs), 1, out.stdout)
        rows = [ln.split("\t") for ln in
                (capdirs[0] / "manifest.tsv").read_text().splitlines()
                if ln and not ln.startswith("#")
                and not ln.startswith("branch\t")]
        self.assertEqual(len(rows), 1, rows)
        bundle = capdirs[0] / rows[0][4]
        self.assertTrue(bundle.exists())
        _git(self.main, "fetch", str(bundle), tip, env=self.env)
        self.assertEqual(
            _git(self.main, "rev-parse", "FETCH_HEAD",
                 env=self.env).stdout.strip(), tip)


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
        # against a cap of 1), which the 2026-12-24
        # ruling reads as an over-cap verdict, not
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

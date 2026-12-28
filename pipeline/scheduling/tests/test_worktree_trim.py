"""Deterministic fixture tests for the worktree trim job.

Real git repos are built in temporary directories; the two
bash scripts (ops/worktree_trim.sh, ops/worktree_archive_clean.sh)
run against them with the fake-clock seam (WORKTREE_TRIM_NOW)
and path overrides, never against the live workspace.

The archive is a folder holding the worktree directory itself
(moved with mv), its git admin directory (the index moves
with it, so a move-back restores the tree whole), and a
manifest. Restoration is mechanical: ops/worktree_restore.sh.

No held set (owner ruling): the cap binds the
whole population — no state exempts a tree or a branch,
not uncommitted or unlanded work, not a live process, not
a run record, not an explicit hold. A dirty tree is
auto-committed in place by the trim before ranking (a
detached tree onto the deterministic
trim/autocommit-<tree> branch) and re-enters the same pass
clean; a failed auto-commit is reported by name
(AUTOCOMMIT-FAILED) and ends the pass partial; a repo
still over cap at pass end is reported as CAP-OVER. An
archived tree's branch is not trimmed
while the archive stands; the purge (worktree_archive_clean.sh)
trims it — locally and via the origin retry queue — only when
it still points at the manifest's recorded head and that head
is landed in base.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

OPS = Path(__file__).resolve().parent.parent / "ops"
TRIM = OPS / "worktree_trim.sh"
CLEAN = OPS / "worktree_archive_clean.sh"

NOW = 1795000000  # fixed fake clock for every fixture pass
HOUR = 3600


def _env(ws, extra=None):
    env = dict(os.environ)
    env.update({
        "SCHEDULER_WORKSPACE": str(ws),
        "WORKTREE_ARCHIVE_ROOT": str(ws / "worktree-archive"),
        "WORKTREE_TRIM_STATE_DIR": str(ws / "state"),
        "WORKTREE_TRIM_NOW": str(NOW),
        "WORKTREE_TRIM_REPOS": "repo-a",
        # the trim reads no /proc and no run records (the
        # no-held-set ruling retired both seams); fixture
        # passes plant them only as inert specimens
        # the branch leg's code default is exercised as-is;
        # the stand-down test pins WT_TRIM_BRANCH_TRIM=off
        # explicitly so the kill-switch stays tested
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    })
    if extra:
        for key, value in extra.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
    return env


def _git(cwd, *args, epoch=None, env=None, check=True):
    e = dict(env or os.environ)
    if epoch is not None:
        e["GIT_AUTHOR_DATE"] = f"@{epoch} +0000"
        e["GIT_COMMITTER_DATE"] = f"@{epoch} +0000"
    out = subprocess.run(
        ["git", "-c", "core.fsync=none", "-C", str(cwd), *args],
        capture_output=True, text=True, env=e)
    if check and out.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {out.stderr}")
    return out


def _advance_main(fx, epoch=NOW - 3000):
    """One more commit on main after a landing, so a
    landed branch stands STRICTLY contained — main has
    moved past its tip, the production shape a day after
    a landing. (A branch left exactly at main's tip is
    the tip-equal case, pinned in TestTipEqual.)"""
    (fx.main / "post-landing.txt").write_text("post\n")
    _git(fx.main, "add", ".", env=fx.env)
    _git(fx.main, "commit", "-m", "post-landing",
         epoch=epoch, env=fx.env)


def _touch_tree(root, epoch):
    for p in Path(root).rglob("*"):
        if p.is_file() and ".git" not in p.parts:
            os.utime(p, (epoch, epoch))


def _archive_dir(manifest):
    return manifest.parent


class Fixture(unittest.TestCase):
    slug = "repo-a"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self._tmp.name)
        self.env = _env(self.ws)
        self.main = self.ws / self.slug
        self.main.mkdir(parents=True)
        _git(self.ws, "init", "-b", "main", self.slug, env=self.env)
        (self.main / "base.txt").write_text("base\n")
        _git(self.main, "add", ".", env=self.env)
        _git(self.main, "commit", "-m", "base", epoch=NOW - 100000,
             env=self.env)
        _touch_tree(self.main, NOW - 100000)

    def tearDown(self):
        self._tmp.cleanup()

    def add_tree(self, name, branch, files, activity):
        """files: list of (filename, content). One commit, dated
        and touched at `activity`. The tree is UNLANDED (its
        commit sits ahead of main) until land() is called."""
        path = self.ws / name
        _git(self.main, "worktree", "add", "-b", branch, str(path),
             "main", env=self.env)
        for fname, content in files:
            (path / fname).write_text(content)
        _git(path, "add", ".", env=self.env)
        _git(path, "commit", "-m", f"work on {branch}", epoch=activity,
             env=self.env)
        _touch_tree(path, activity)
        return path

    def land(self, branch):
        """Fast-forward main onto the branch's tip: the tree's
        work is landed (ahead=0, merged) — the containment
        state the branch legs read."""
        _git(self.main, "merge", "--ff-only", branch, env=self.env)

    def add_landed_tree(self, name, branch, files, activity):
        path = self.add_tree(name, branch, files, activity)
        self.land(branch)
        return path

    def run_trim(self, *args, extra_env=None):
        extra = dict(extra_env or {})
        if self.slug != "repo-a":
            extra.setdefault("WORKTREE_TRIM_REPOS", self.slug)
        env = _env(self.ws, extra)
        return subprocess.run(
            ["bash", str(TRIM), *args],
            capture_output=True, text=True, env=env)

    def archives(self):
        root = self.ws / "worktree-archive"
        if not root.is_dir():
            return []
        return sorted(root.glob("*/*/manifest.txt"))

    def queue(self):
        qf = self.ws / "state" / f"remote-pending-{self.slug}.txt"
        if not qf.exists():
            return []
        return [ln for ln in qf.read_text().splitlines() if ln]

    def add_origin(self):
        origin = self.ws / "origin.git"
        _git(self.ws, "init", "--bare", str(origin), env=self.env)
        _git(self.main, "remote", "add", "origin", str(origin),
             env=self.env)
        return origin

    def remote_branches(self):
        return _git(self.main, "ls-remote", "--heads", "origin",
                    env=self.env).stdout

    def branch_exists(self, branch):
        out = _git(self.main, "show-ref", "--verify", "--quiet",
                   f"refs/heads/{branch}", env=self.env, check=False)
        return out.returncode == 0


class TestClean(unittest.TestCase):
    def test_purges_only_expired(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            root = ws / "worktree-archive" / "2026-11-16"
            # retired layout: manifest inside the archive dir
            for name, expiry, branch in (
                    ("repo-a__old", NOW - 1, "feat/old"),
                    ("repo-a__fresh", NOW + HOUR, "feat/fresh")):
                d = root / name
                d.mkdir(parents=True)
                (d / "manifest.txt").write_text(
                    f"repo=repo-a\ntree={name.split('__')[1]}\n"
                    f"branch={branch}\nexpiry_epoch={expiry}\n")
                (d / "worktree.bundle").write_bytes(b"x" * 100)
            # current layout: the moved tree + sibling manifest
            sib = root / "repo-a__sib"
            sib.mkdir(parents=True)
            (sib / "sib.txt").write_text("sib\n")
            (root / "repo-a__sib.manifest.txt").write_text(
                "repo=repo-a\ntree=sib\nbranch=feat/sib\n"
                f"expiry_epoch={NOW - 1}\n")
            out = subprocess.run(
                ["bash", str(CLEAN)], capture_output=True, text=True,
                env=_env(ws))
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("PURGED repo=repo-a tree=old", out.stdout)
            self.assertIn("PURGED repo=repo-a tree=sib", out.stdout)
            self.assertFalse((root / "repo-a__old").exists())
            self.assertFalse(sib.exists())
            self.assertFalse(
                (root / "repo-a__sib.manifest.txt").exists())
            self.assertTrue((root / "repo-a__fresh").exists())
            # These manifests record no head,
            # so their branches are unverifiable — the purge
            # charges NO branch act for them (branch_local=
            # no-repo here: the fixture workspace holds no
            # repo-a checkout) and queues nothing. A purge
            # charges the branch trim only for a branch proven
            # to be the archive's own (see TestPurgeBranch).
            self.assertIn("branch_local=no-repo", out.stdout)
            queue = (ws / "state" / "remote-pending-repo-a.txt")
            self.assertFalse(queue.exists() and queue.read_text().strip())


class TestTrim(Fixture):
    def test_dry_run_census_no_changes(self):
        self.add_tree("repo-a-a-wt", "feat/a",
                      [("a.txt", "a\n")], NOW - 3000)
        self.add_tree("repo-a-b-wt", "feat/b",
                      [("b.txt", "b\n")], NOW - 2000)
        out = self.run_trim("--dry-run", "--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stderr)
        census = [ln for ln in out.stdout.splitlines()
                  if ln.startswith("CENSUS")]
        self.assertEqual(len(census), 2)
        self.assertIn("tree=repo-a-b-wt", census[0])  # newest first
        self.assertTrue((self.ws / "repo-a-a-wt").exists())
        self.assertEqual(self.archives(), [])

    def test_census_streams_a_convicted_size_batch(self):
        # F-04 specimen: the register's convicted form
        # priced a tree of 100k files across 20 dirs —
        # this fixture plants 20000 files in ONE
        # top-level directory (one census batch) and
        # pins the batch budget at 10s: the streaming
        # census must still read the batch's true
        # newest mtime, inside that one budget.
        path = self.add_tree("repo-a-big-wt", "feat/big",
                             [("seed.txt", "seed\n")], NOW - 100000)
        bulk = path / "bulk"
        bulk.mkdir()
        for i in range(20000):
            (bulk / f"f{i:05d}.txt").write_text("x")
        for p in bulk.iterdir():
            os.utime(p, (NOW - 5000, NOW - 5000))
        os.utime(bulk / "f19999.txt", (NOW - 1000, NOW - 1000))
        out = self.run_trim(
            "--dry-run", "--tier", "soft",
            extra_env={"WORKTREE_TRIM_TOUCH_BATCH_SECS": "10"})
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = [ln for ln in out.stdout.splitlines()
                if ln.startswith("CENSUS")
                and "tree=repo-a-big-wt" in ln]
        self.assertEqual(len(rows), 1)
        expected = datetime.fromtimestamp(
            NOW - 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIn(f"activity={expected}", rows[0])

    def test_cut_trims_oldest_to_cap(self):
        paths = []
        for i in range(5):
            paths.append(self.add_landed_tree(
                f"repo-a-t{i}-wt", f"feat/t{i}",
                [(f"t{i}.txt", f"{i}\n")], NOW - 5000 + i * 1000))
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "2"})
        self.assertEqual(out.returncode, 0, out.stderr)
        archived = [ln for ln in out.stdout.splitlines()
                    if ln.startswith("ARCHIVED")]
        self.assertEqual(len(archived), 3)
        for ln in archived:
            self.assertIn("expires=", ln)
            self.assertIn("note=branch-kept-until-purge", ln)
        self.assertFalse(paths[0].exists())
        self.assertFalse(paths[2].exists())
        self.assertTrue(paths[3].exists())
        self.assertTrue(paths[4].exists())
        manifests = self.archives()
        self.assertEqual(len(manifests), 3)
        for m in manifests:
            self.assertIn(f"expiry_epoch={NOW + HOUR}", m.read_text())
            self.assertIn("dirty=0", m.read_text())
            # the archive holds the tree itself: its own
            # file moved with it (later trees also carry
            # the earlier landed files — the fixture lands
            # each tree into main before growing the next),
            # admin directory alongside
            adir = _archive_dir(m)
            fields = dict(ln.split("=", 1) for ln in
                          m.read_text().splitlines() if "=" in ln)
            own = fields["tree"].removeprefix("repo-a-").removesuffix("-wt")
            self.assertTrue((adir / "tree" / f"{own}.txt").exists())
            self.assertTrue((adir / "worktree-admin").is_dir())
        # Branches are NOT trimmed while
        # their archives stand — the branch is the restore's
        # registration; the purge trims it (TestPurgeBranch)
        self.assertNotIn("BRANCH-TRIMMED", out.stdout)
        for i in range(5):
            self.assertTrue(self.branch_exists(f"feat/t{i}"))
        self.assertEqual(self.queue(), [])
        ledger = (self.ws / "state" / "ledger.jsonl").read_text()
        self.assertEqual(ledger.count("act=trim"), 3)

    def test_archive_failure_keeps_tree(self):
        tree = self.add_landed_tree("repo-a-x-wt", "feat/x",
                                    [("x.txt", "x\n")], NOW - 4000)
        blocker = self.ws / "archive-blocker"
        blocker.write_text("not a directory")
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "0",
                       "WORKTREE_ARCHIVE_ROOT": str(blocker)})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn("ARCHIVE-FAIL repo=repo-a tree=repo-a-x-wt",
                      out.stdout)
        self.assertTrue(tree.exists())
        self.assertTrue(self.branch_exists("feat/x"))

    def test_dirty_tree_is_autocommitted_then_archived(self):
        # Work state never holds a tree (owner ruling): the trim commits the dirty state in
        # place — tracked change and untracked file alike —
        # with a message naming the trim as the actor, and
        # the tree re-enters the same pass clean, so at
        # cap 0 it archives in that pass. The branch stands
        # (the purge owns branch trims) carrying the
        # auto-commit at its tip.
        tree = self.add_tree("repo-a-d-wt", "feat/d",
                             [("d.txt", "committed\n")], NOW - 4000)
        (tree / "d.txt").write_text("dirty change\n")
        (tree / "notes.txt").write_text("untracked notes\n")
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("AUTOCOMMIT repo=repo-a tree=repo-a-d-wt "
                      "branch=feat/d", out.stdout)
        self.assertNotIn("HELD", out.stdout)
        self.assertIn("ARCHIVED repo=repo-a tree=repo-a-d-wt",
                      out.stdout)
        self.assertFalse(tree.exists())
        self.assertTrue(self.branch_exists("feat/d"))
        self.assertEqual(
            _git(self.main, "show", "feat/d:d.txt",
                 env=self.env).stdout, "dirty change\n")
        self.assertEqual(
            _git(self.main, "show", "feat/d:notes.txt",
                 env=self.env).stdout, "untracked notes\n")
        subject = _git(self.main, "log", "-1", "--format=%s",
                       "feat/d", env=self.env).stdout.strip()
        self.assertTrue(subject.startswith("worktree-trim:"),
                        subject)

    def test_autocommit_excludes_the_noise_classes(self):
        # The capture set is the trim's own rule, never
        # the worktree's ignore state: untracked
        # dependency trees, bytecode caches, and build
        # products a lane's repo does not ignore are
        # held out of the preservation commit, while
        # the lane's real work state commits as ever.
        tree = self.add_tree("repo-a-n-wt", "feat/n",
                             [("n.txt", "committed\n")], NOW - 4000)
        (tree / "n.txt").write_text("dirty change\n")
        for rel in ("node_modules/pkg/index.js",
                    "__pycache__/n.cpython-312.pyc",
                    "dist/bundle.js", "build/out.o"):
            p = tree / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("byproduct\n")
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("AUTOCOMMIT repo=repo-a tree=repo-a-n-wt "
                      "branch=feat/n", out.stdout)
        self.assertNotIn("AUTOCOMMIT-FAILED", out.stdout)
        names = _git(self.main, "ls-tree", "-r", "--name-only",
                     "feat/n", env=self.env).stdout
        self.assertIn("n.txt", names)
        self.assertNotIn("node_modules", names)
        self.assertNotIn("__pycache__", names)
        self.assertNotIn("dist/", names)
        self.assertNotIn("build/", names)
        self.assertEqual(
            _git(self.main, "show", "feat/n:n.txt",
                 env=self.env).stdout, "dirty change\n")

    def test_autocommit_over_the_noise_bound_is_refused(self):
        # A capture staging more files than the noise
        # bound is not lane work state, whatever its
        # composition: the trim refuses it by name and
        # commits nothing — and under the owner's
        # autocommit-as-record ruling the refusal is a
        # record, not a pass
        # outcome: the tree is still trimmed (at cap 0
        # it archives, its state uncommitted) and the
        # pass does not end partial for it.
        tree = self.add_tree("repo-a-b-wt", "feat/b",
                             [("b.txt", "committed\n")], NOW - 4000)
        tip_before = _git(self.main, "rev-parse", "feat/b",
                          env=self.env).stdout.strip()
        for i in range(301):
            (tree / f"f{i:03d}.txt").write_text("x\n")
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("AUTOCOMMIT-FAILED repo=repo-a "
                      "tree=repo-a-b-wt branch=feat/b step=add "
                      "reason=capture-noise-bound-301",
                      out.stdout)
        self.assertFalse(tree.exists())
        self.assertEqual(
            _git(self.main, "rev-parse", "feat/b",
                 env=self.env).stdout.strip(), tip_before)

    def test_autocommit_add_failure_still_trims(self):
        # A dirty tree whose capture fails at the add
        # step (an unreadable file) is not held out of
        # the cut: the failure is recorded, the tree
        # archives with its state uncommitted, and the
        # pass ends whole.
        tree = self.add_tree("repo-a-x-wt", "feat/x",
                             [("x.txt", "committed\n")], NOW - 4000)
        tip_before = _git(self.main, "rev-parse", "feat/x",
                          env=self.env).stdout.strip()
        bad = tree / "bad.bin"
        bad.write_text("unreadable\n")
        os.chmod(bad, 0)
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("AUTOCOMMIT-FAILED repo=repo-a "
                      "tree=repo-a-x-wt branch=feat/x step=add "
                      "reason=add-failed", out.stdout)
        self.assertIn("ARCHIVED repo=repo-a tree=repo-a-x-wt",
                      out.stdout)
        self.assertFalse(tree.exists())
        self.assertEqual(
            _git(self.main, "rev-parse", "feat/x",
                 env=self.env).stdout.strip(), tip_before)

    def test_staged_state_is_dispositioned_never_committed(self):
        # The staged-revert near-miss form: an index carrying
        # changes staged before the pass — a tracked file
        # edited and staged, another deleted through the
        # index — is foreign state, whoever staged it. The
        # trim never commits over it. Under the checkout-
        # disposition ruling the staged class is a
        # disposition, not a refusal: the tree enters the
        # cut in the same pass (at cap 0 it archives), its
        # staged diff preserved as the archive's patch
        # record, and the branch tip stands exactly where
        # the pass found it. (The pre-disposition form of
        # this specimen — AUTOCOMMIT-FAILED and a partial
        # pass — was superseded by that ruling; its
        # specimens live in test_worktree_trim_disposition.py.)
        tree = self.add_tree("repo-a-s-wt", "feat/s",
                             [("s.txt", "committed\n"),
                              ("gone.txt", "standing\n")],
                             NOW - 4000)
        head_before = _git(tree, "rev-parse", "HEAD",
                           env=self.env).stdout.strip()
        (tree / "s.txt").write_text("reverted\n")
        _git(tree, "add", "s.txt", env=self.env)
        _git(tree, "rm", "-q", "gone.txt", env=self.env)
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("AUTOCOMMIT-FAILED", out.stdout)
        self.assertNotIn("AUTOCOMMIT repo=repo-a "
                         "tree=repo-a-s-wt ", out.stdout)
        self.assertFalse(tree.exists())
        self.assertIn("ARCHIVED repo=repo-a tree=repo-a-s-wt "
                      "branch=feat/s", out.stdout)
        self.assertIn("staged_patch=", out.stdout)
        arch = [m.parent for m in self.archives()
                if m.parent.name.endswith("repo-a-s-wt")]
        self.assertEqual(len(arch), 1)
        patch = (arch[0] / "staged.patch").read_text()
        self.assertIn("s.txt", patch)
        self.assertIn("gone.txt", patch)
        head_after = _git(self.main, "rev-parse", "feat/s",
                          env=self.env).stdout.strip()
        self.assertEqual(head_after, head_before)

    def test_pass_report_states_population_against_caps(self):
        # The proof obligation (owner restatement):
        # every pass report states the counts
        # it leaves behind against their caps — including
        # a pass with nothing to act on. The fixture repo
        # has no origin remote, so the origin count reads
        # na; local branches are main + the tree's branch.
        tree = self.add_landed_tree("repo-a-p-wt", "feat/p",
                                    [("p.txt", "p\n")], NOW - 4000)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("POPULATION repo=repo-a worktrees=1/10 "
                      "branches_local=2/10 branches_origin=na/10 "
                      "tier=soft", out.stdout)
        self.assertTrue(tree.exists())

    def test_branch_trimmed_on_origin(self):
        # The branch trim rides the PURGE,
        # not the trim — at trim time the branch stands in
        # both scopes; when the archive expires, the clean
        # phase deletes the local branch (tip == recorded
        # head, head landed) and queues the origin deletion,
        # which the same pass drains.
        origin = self.ws / "origin.git"
        _git(self.ws, "init", "--bare", str(origin), env=self.env)
        _git(self.main, "remote", "add", "origin", str(origin),
             env=self.env)
        self.add_landed_tree("repo-a-o-wt", "feat/o",
                             [("o.txt", "o\n")], NOW - 4000)
        _git(self.main, "push", "origin", "feat/o", env=self.env)
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("ARCHIVED repo=repo-a", out.stdout)
        self.assertNotIn("BRANCH-TRIMMED", out.stdout)
        self.assertTrue(self.branch_exists("feat/o"))
        self.assertIn("feat/o", self.remote_branches())
        self.assertEqual(self.queue(), [])
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WORKTREE_TRIM_NOW": str(NOW + HOUR + 1)})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("PURGED repo=repo-a tree=repo-a-o-wt", out.stdout)
        self.assertIn("branch_local=trimmed", out.stdout)
        self.assertIn("BRANCH-TRIMMED repo=repo-a branch=feat/o "
                      "scope=origin", out.stdout)
        self.assertFalse(self.branch_exists("feat/o"))
        remote = _git(self.main, "ls-remote", "--heads", "origin",
                      env=self.env).stdout
        self.assertNotIn("feat/o", remote)
        self.assertEqual(self.queue(), [])

    def test_remote_failure_queues_and_retries(self):
        # The queue/drain machinery, driven through the
        # purge: the purge queues the origin deletion locally
        # (no origin contact); the drain then fails against
        # the missing origin and keeps the obligation queued;
        # the next pass with origin back drains it.
        origin = self.ws / "origin.git"
        _git(self.ws, "init", "--bare", str(origin), env=self.env)
        _git(self.main, "remote", "add", "origin", str(origin),
             env=self.env)
        self.add_landed_tree("repo-a-r-wt", "feat/r",
                             [("r.txt", "r\n")], NOW - 4000)
        _git(self.main, "push", "origin", "feat/r", env=self.env)
        r_head = _git(self.main, "rev-parse", "feat/r",
                      env=self.env).stdout.strip()
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("ARCHIVED repo=repo-a", out.stdout)
        origin.rename(self.ws / "origin-gone.git")
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WORKTREE_TRIM_NOW": str(NOW + HOUR + 1)})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn("PURGED repo=repo-a tree=repo-a-r-wt", out.stdout)
        self.assertIn("branch_local=trimmed", out.stdout)
        self.assertIn("BRANCH-REMOTE-FAIL repo=repo-a branch=feat/r",
                      out.stdout)
        # the local branch was trimmed at the purge; the
        # origin obligation waits in the queue — in the
        # guarded form, carrying the head the purge
        # proved, as a seed charge
        self.assertFalse(self.branch_exists("feat/r"))
        self.assertEqual(self.queue(), [f"feat/r\t{r_head}\tseed"])
        # origin back: the next pass drains the queue on its own
        (self.ws / "origin-gone.git").rename(origin)
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WORKTREE_TRIM_NOW": str(NOW + HOUR + 2)})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("BRANCH-TRIMMED repo=repo-a branch=feat/r "
                      "scope=origin", out.stdout)
        self.assertEqual(self.queue(), [])
        remote = _git(self.main, "ls-remote", "--heads", "origin",
                      env=self.env).stdout
        self.assertNotIn("feat/r", remote)

    def test_standdown_keeps_all_branches(self):
        self.add_origin()
        self.add_landed_tree("repo-a-s-wt", "feat/s",
                             [("s.txt", "s\n")], NOW - 4000)
        _git(self.main, "push", "origin", "feat/s", env=self.env)
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WT_TRIM_CAP_REPO_A": "0",
                       "WT_TRIM_BRANCH_TRIM": "off"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        # the tree is archived; its branch is untouched in
        # both scopes and nothing is queued
        self.assertIn("ARCHIVED repo=repo-a", out.stdout)
        self.assertNotIn("BRANCH-TRIMMED", out.stdout)
        self.assertTrue(self.branch_exists("feat/s"))
        self.assertIn("feat/s", self.remote_branches())
        self.assertEqual(self.queue(), [])
        ledger = (self.ws / "state" / "ledger.jsonl").read_text()
        self.assertIn("act=branch-standdown", ledger)

    def test_pins_file_has_no_effect(self):
        # owner's ruling: no carve-out by name — a branch
        # named in a .worktree-trim-pins file is
        # treated exactly like any other: its landed tree
        # archives at the cut, and its branch trims at the
        # purge. (The held set is work state, not a name
        # list; a pins file confers no hold.)
        self.add_origin()
        (self.main / ".worktree-trim-pins").write_text("feat/p\n")
        self.add_landed_tree("repo-a-p-wt", "feat/p",
                             [("p.txt", "p\n")], NOW - 4000)
        _git(self.main, "push", "origin", "feat/p", env=self.env)
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("ARCHIVED repo=repo-a", out.stdout)
        self.assertNotIn("BRANCH-EXEMPT", out.stdout)
        self.assertNotIn("HELD repo=repo-a tree=repo-a-p-wt", out.stdout)
        self.assertTrue(self.branch_exists("feat/p"))
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WORKTREE_TRIM_NOW": str(NOW + HOUR + 1)})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("branch_local=trimmed", out.stdout)
        self.assertFalse(self.branch_exists("feat/p"))
        self.assertNotIn("feat/p", self.remote_branches())
        self.assertEqual(self.queue(), [])

    def test_dirty_tree_autocommits_on_a_pins_named_branch(self):
        # No name exempts a tree from the auto-commit path
        # either: a dirty tree on a pins-named branch is
        # committed in place and archived at cap 0 exactly
        # like any other dirty tree.
        (self.main / ".worktree-trim-pins").write_text("feat/k\n")
        tree = self.add_tree("repo-a-k-wt", "feat/k",
                             [("k.txt", "committed\n")], NOW - 4000)
        (tree / "k.txt").write_text("uncommitted gate work\n")
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("AUTOCOMMIT repo=repo-a tree=repo-a-k-wt "
                      "branch=feat/k", out.stdout)
        self.assertNotIn("HELD", out.stdout)
        self.assertIn("ARCHIVED repo=repo-a tree=repo-a-k-wt",
                      out.stdout)
        self.assertFalse(tree.exists())
        self.assertTrue(self.branch_exists("feat/k"))
        self.assertEqual(
            _git(self.main, "show", "feat/k:k.txt",
                 env=self.env).stdout, "uncommitted gate work\n")

    def test_bare_charges_never_discharge_on_origin(self):
        # A bare queue line — a branch name with no
        # evaluated tip — is a local-scope obligation
        # only: the drain refuses it as unguarded and
        # drops it, and the origin namesakes stand.
        # (The finalized strike: a purge's
        # bare charge for a local branch deleted the
        # origin program branch of the same name at an
        # unrelated live tip. Origin deletion now
        # requires the guarded form — the tip the
        # charge was proved against.)
        self.add_origin()
        self.add_tree("repo-a-p-wt", "feat/p",
                      [("p.txt", "p\n")], NOW - 4000)
        self.add_tree("repo-a-q-wt", "feat/q",
                      [("q.txt", "q\n")], NOW - 3000)
        _git(self.main, "push", "origin", "feat/p", "feat/q",
             env=self.env)
        state = self.ws / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / "remote-pending-repo-a.txt").write_text(
            "feat/p\nfeat/q\n")
        out = self.run_trim("--tier", "soft",
                            extra_env={"WT_TRIM_CAP_REPO_A": "10"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        remote = self.remote_branches()
        self.assertIn("feat/p", remote)
        self.assertIn("feat/q", remote)
        self.assertIn("BRANCH-DRAIN-SKIP repo=repo-a branch=feat/p "
                      "scope=origin reason=unguarded-charge",
                      out.stdout)
        self.assertIn("BRANCH-DRAIN-SKIP repo=repo-a branch=feat/q "
                      "scope=origin reason=unguarded-charge",
                      out.stdout)
        self.assertNotIn("BRANCH-TRIMMED repo=repo-a branch=feat/p "
                         "scope=origin", out.stdout)
        self.assertEqual(self.queue(), [])

    def test_deterministic_report(self):
        def build_and_run(ws):
            env = _env(ws)
            main = ws / "repo-a"
            main.mkdir(parents=True)
            _git(ws, "init", "-b", "main", "repo-a", env=env)
            (main / "base.txt").write_text("base\n")
            _git(main, "add", ".", env=env)
            _git(main, "commit", "-m", "base", epoch=NOW - 100000,
                 env=env)
            for i in range(3):
                path = ws / f"repo-a-t{i}-wt"
                _git(main, "worktree", "add", "-b", f"feat/t{i}",
                     str(path), "main", env=env)
                (path / f"t{i}.txt").write_text(f"{i}\n")
                _git(path, "add", ".", env=env)
                _git(path, "commit", "-m", f"t{i}",
                     epoch=NOW - 3000 + i * 1000, env=env)
                _touch_tree(path, NOW - 3000 + i * 1000)
                # landed, so the held set does not stand for
                # it and the cut is what the report exercises
                _git(main, "merge", "--ff-only", f"feat/t{i}",
                     env=env)
            out = subprocess.run(
                ["bash", str(TRIM), "--tier", "soft"],
                capture_output=True, text=True,
                env=_env(ws, {"WT_TRIM_CAP_REPO_A": "1"}))
            return out.stdout.replace(str(ws), "$WS")

        with tempfile.TemporaryDirectory() as a, \
                tempfile.TemporaryDirectory() as b:
            first = build_and_run(Path(a))
            second = build_and_run(Path(b))
        self.assertEqual(first, second)
        self.assertEqual(first.count("ARCHIVED"), 2)


    def test_targets_and_caps_from_config_file(self):
        # no WORKTREE_TRIM_REPOS env and no cap env: the
        # target set and the cap come from the deployment
        # config file in the state dir (repos.conf:
        # <slug> <soft-cap> <deep-cap>)
        self.add_landed_tree("repo-a-c-wt", "feat/c",
                             [("c.txt", "c\n")], NOW - 4000)
        state = self.ws / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / "repos.conf").write_text("repo-a 0 0\n")
        out = self.run_trim(
            "--tier", "soft",
            extra_env={"WORKTREE_TRIM_REPOS": None})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("ARCHIVED repo=repo-a tree=repo-a-c-wt",
                      out.stdout)
        self.assertEqual(len(self.archives()), 1)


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


if __name__ == "__main__":
    unittest.main()

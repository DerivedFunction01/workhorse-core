"""Venue-form trim specimens (owner ruling:
the same trim system maintains the local venues' disk
under the identical rules). The fixture builds a fake
venue home — run trees, clones, bundles — and runs
ops/worktree_trim_venue.sh against it: caps bind every
surface, dirty clones auto-commit in place before
ranking, a failed auto-commit is reported by name and
its clone is never cut unpreserved, and a population
left over cap is reported as a defect (exit 3).
"""

import os
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

OPS = Path(__file__).resolve().parents[1] / "ops"
SCRIPT = OPS / "worktree_trim_venue.sh"
NOW = int(time.time())

IDENT = {
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
}


def _git(cwd, *args, env):
    out = subprocess.run(
        ["git", "-c", "core.fsync=none", "-C", str(cwd), *args],
        env=env, capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)}: {out.stdout}{out.stderr}")
    return out


class VenueFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "venue-home"
        self.home.mkdir()
        self.env = {**os.environ, **IDENT}

    def tearDown(self):
        self.tmp.cleanup()

    def make_run_tree(self, name, epoch):
        d = self.home / "runs" / name
        d.mkdir(parents=True)
        (d / "log.txt").write_text("run\n")
        # The tree's files carry the tree's era, as a
        # real run's do — the trim ranks run trees by
        # the newest mtime in their top two levels, so
        # a fixture whose files keep wall-clock mtimes
        # would rank on the wrong signal entirely.
        os.utime(d / "log.txt", (epoch, epoch))
        os.utime(d, (epoch, epoch))
        return d

    def make_sized_run_tree(self, name, epoch, size):
        d = self.home / "runs" / name
        d.mkdir(parents=True)
        # Sparse: du -sb reports apparent size, so the
        # fixture's byte total is exact without writing
        # real payload.
        with open(d / "payload.bin", "wb") as fh:
            fh.truncate(size)
        os.utime(d / "payload.bin", (epoch, epoch))
        os.utime(d, (epoch, epoch))
        return d

    def make_cache_store(self, name, epoch, size, parent=None):
        d = (parent or (self.home / ".cache")) / name
        d.mkdir(parents=True)
        with open(d / "payload.bin", "wb") as fh:
            fh.truncate(size)
        os.utime(d / "payload.bin", (epoch, epoch))
        os.utime(d, (epoch, epoch))
        return d

    def make_clone(self, name, epoch, branch="main"):
        d = self.home / name
        d.mkdir(parents=True)
        _git(d, "init", "-b", branch, env=self.env)
        (d / "f.txt").write_text("base\n")
        _git(d, "add", "-A", env=self.env)
        _git(d, "commit", "-m", "base", env=self.env)
        self._age_clone(d, epoch)
        return d

    def _age_clone(self, d, epoch):
        os.utime(d / ".git" / "index", (epoch, epoch))
        os.utime(d, (epoch, epoch))

    def run_venue(self, extra_env=None, env=None):
        full = dict(env or self.env)
        full.update({
            "WORKTREE_TRIM_VENUE_HOME": str(self.home),
            "WORKTREE_TRIM_NOW": str(NOW),
        })
        if extra_env:
            full.update(extra_env)
        return subprocess.run(
            ["bash", str(SCRIPT)], env=full,
            capture_output=True, text=True)


class TestVenueTrim(VenueFixture):

    def test_run_trees_capped_oldest_first(self):
        names = [f"run-{i}" for i in range(5)]
        for i, name in enumerate(names):
            self.make_run_tree(name, NOW - 50000 + i * 10000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_CAP": "2"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("RUN-TREES before=5 after=2 cap=2", out.stdout)
        for name in names[:3]:
            self.assertIn(f"RUN-TREE-CUT path={self.home}/runs/{name}",
                          out.stdout)
            self.assertFalse((self.home / "runs" / name).exists())
        for name in names[3:]:
            self.assertTrue((self.home / "runs" / name).exists())

    def test_run_tree_fresh_content_outranks_newer_root(self):
        # The d1g7 shape: a tree whose root mtime froze
        # near launch while its job keeps writing inside
        # a shard subdirectory ranks by that fresh
        # content, not by the root — the count cut takes
        # the tree whose ACTIVITY is oldest.
        busy = self.make_run_tree("run-busy", NOW - 50000)
        shard = busy / "shard-00"
        shard.mkdir()
        (shard / "postings.bin").write_text("merge in progress\n")
        os.utime(shard / "postings.bin", (NOW - 1000, NOW - 1000))
        os.utime(shard, (NOW - 1000, NOW - 1000))
        os.utime(busy, (NOW - 50000, NOW - 50000))
        stale = self.make_run_tree("run-stale", NOW - 40000)
        young = self.make_run_tree("run-young", NOW - 30000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_CAP": "2"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"RUN-TREE-CUT path={stale}", out.stdout)
        self.assertFalse(stale.exists())
        self.assertTrue(busy.exists())
        self.assertTrue(young.exists())

    def test_live_run_tree_is_never_cut_by_the_count_leg(self):
        # root.pid names a live process: the tree is in
        # flight, and the count cut skips it by name and
        # takes the next-oldest dead trees instead.
        sleeper = subprocess.Popen(["sleep", "120"])
        self.addCleanup(sleeper.kill)
        live = self.make_run_tree("run-live", NOW - 50000)
        (live / "root.pid").write_text(f"{sleeper.pid}\n")
        os.utime(live / "root.pid", (NOW - 50000, NOW - 50000))
        os.utime(live, (NOW - 50000, NOW - 50000))
        dead_a = self.make_run_tree("run-dead-a", NOW - 40000)
        dead_b = self.make_run_tree("run-dead-b", NOW - 30000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_CAP": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            f"RUN-TREE-ACTIVE-SKIP path={live} pid={sleeper.pid}",
            out.stdout)
        self.assertTrue(live.exists())
        self.assertFalse(dead_a.exists())
        self.assertFalse(dead_b.exists())

    def test_dirty_clone_autocommits_and_ranks(self):
        a = self.make_clone("clone-a", NOW - 50000)
        b = self.make_clone("clone-b", NOW - 40000)
        c = self.make_clone("clone-c", NOW - 30000)
        (b / "f.txt").write_text("work in progress\n")
        out = self.run_venue({"WT_TRIM_VENUE_CLONE_CAP": "2"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"AUTOCOMMIT clone={b} branch=main", out.stdout)
        self.assertIn("CLONES before=3 after=2 cap=2", out.stdout)
        self.assertIn(f"CLONE-CUT path={a}", out.stdout)
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())
        self.assertTrue(c.exists())
        self.assertEqual(
            _git(b, "show", "main:f.txt", env=self.env).stdout,
            "work in progress\n")
        self.assertEqual(
            _git(b, "status", "--porcelain", env=self.env).stdout, "")

    def test_staged_clone_is_refused_never_committed(self):
        # The controller trim's rule, venue form: a clone
        # whose index already carries staged changes when
        # the pass arrives holds foreign state — the trim
        # refuses it by name, commits nothing, and the
        # clone stands with its index untouched.
        b = self.make_clone("clone-b", NOW - 40000)
        head_before = _git(b, "rev-parse", "HEAD",
                           env=self.env).stdout.strip()
        (b / "f.txt").write_text("staged elsewhere\n")
        _git(b, "add", "f.txt", env=self.env)
        out = self.run_venue({"WT_TRIM_VENUE_CLONE_CAP": "5"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn(
            f"AUTOCOMMIT-FAILED clone={b} step=add "
            "reason=staged-state-present", out.stdout)
        self.assertNotIn(f"AUTOCOMMIT clone={b} ", out.stdout)
        self.assertTrue(b.exists())
        self.assertEqual(
            _git(b, "rev-parse", "HEAD",
                 env=self.env).stdout.strip(), head_before)
        self.assertEqual(
            _git(b, "diff", "--cached", "--name-only",
                 env=self.env).stdout.strip(), "f.txt")

    def test_detached_dirty_clone_gets_the_trim_branch(self):
        d = self.make_clone("clone-d", NOW - 40000)
        _git(d, "checkout", "--detach", "HEAD", env=self.env)
        (d / "f.txt").write_text("detached work\n")
        out = self.run_venue({"WT_TRIM_VENUE_CLONE_CAP": "5"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            f"AUTOCOMMIT clone={d} branch=trim/autocommit-clone-d",
            out.stdout)
        self.assertEqual(
            _git(d, "show", "trim/autocommit-clone-d:f.txt",
                 env=self.env).stdout, "detached work\n")

    def test_autocommit_failure_keeps_clone_and_reports_over(self):
        a = self.make_clone("clone-a", NOW - 50000)
        b = self.make_clone("clone-b", NOW - 40000)
        (b / "f.txt").write_text("unpreservable\n")
        bare = {k: v for k, v in os.environ.items()
                if not k.startswith("GIT_")}
        # The global scope is pinned to an empty file:
        # a host can resolve a global config outside
        # $HOME (the passwd-home / XDG route) carrying an
        # identity, which would defeat the no-identity
        # condition no matter where HOME points.
        empty_global = self.home / "empty-gitconfig"
        empty_global.write_text("")
        bare.update({
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(empty_global),
            "HOME": str(self.home),
        })
        out = self.run_venue({"WT_TRIM_VENUE_CLONE_CAP": "1"},
                             env=bare)
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn(
            f"AUTOCOMMIT-FAILED clone={b} step=commit "
            "reason=no-identity", out.stdout)
        self.assertIn("CLONE-CAP-OVER live=2 cap=1", out.stdout)
        self.assertTrue(b.exists())
        self.assertEqual((b / "f.txt").read_text(), "unpreservable\n")

    def test_worktree_clone_cut_prunes_its_registration(self):
        main = self.make_clone("clone-main", NOW - 30000)
        wt = self.home / "clone-wt"
        _git(main, "worktree", "add", str(wt), "-b", "feat/w",
             env=self.env)
        self._age_clone(main, NOW - 30000)
        os.utime(wt, (NOW - 60000, NOW - 60000))
        self.make_clone("clone-c", NOW - 20000)
        out = self.run_venue({"WT_TRIM_VENUE_CLONE_CAP": "2"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"CLONE-CUT path={wt}", out.stdout)
        self.assertFalse(wt.exists())
        listing = _git(main, "worktree", "list", "--porcelain",
                       env=self.env).stdout
        self.assertNotIn(str(wt), listing)
        self.assertTrue(main.exists())

    def test_stale_bundle_cut_young_stands(self):
        old = self.home / "transport-old.bundle"
        old.write_bytes(b"bundle\n")
        os.utime(old, (NOW - 90000, NOW - 90000))
        young = self.home / "transport-young.bundle"
        young.write_bytes(b"bundle\n")
        os.utime(young, (NOW - 60, NOW - 60))
        out = self.run_venue()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"BUNDLE-CUT path={old}", out.stdout)
        self.assertFalse(old.exists())
        self.assertTrue(young.exists())


class TestVenueTrimBytesAndCaches(VenueFixture):

    def _line(self, out, prefix):
        m = re.search(rf"^{prefix} .*$", out.stdout, re.M)
        self.assertIsNotNone(m, out.stdout + out.stderr)
        return m.group(0)

    def test_run_bytes_cut_to_budget_oldest_first(self):
        names = [f"run-{i}" for i in range(4)]
        for i, name in enumerate(names):
            self.make_sized_run_tree(name, NOW - 50000 + i * 10000,
                                     200_000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_BYTES": "450000"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        line = self._line(out, "RUN-BYTES")
        fields = dict(kv.split("=") for kv in line.split()[1:])
        self.assertEqual(fields["budget"], "450000")
        self.assertGreater(int(fields["before"]), 450000)
        self.assertLessEqual(int(fields["after"]), 450000)
        for name in names[:2]:
            self.assertIn(f"RUN-TREE-CUT path={self.home}/runs/{name}",
                          out.stdout)
            self.assertFalse((self.home / "runs" / name).exists())
        for name in names[2:]:
            self.assertTrue((self.home / "runs" / name).exists())

    def test_live_run_tree_is_never_cut_by_the_byte_leg(self):
        # The convicted pass, as a fixture: the store is
        # over its byte budget and the only tree whose
        # bytes could cover the excess is a live run in
        # its merge phase (old root, fresh shard
        # content, root.pid alive). The leg cuts the
        # dead trees, skips the live one by name, and
        # ends partial with the overage named uncuttable
        # — it never takes the in-flight tree.
        sleeper = subprocess.Popen(["sleep", "120"])
        self.addCleanup(sleeper.kill)
        live = self.make_sized_run_tree("run-live", NOW - 50000, 900_000)
        shard = live / "shard-00"
        shard.mkdir()
        (shard / "postings.bin").write_text("merge in progress\n")
        os.utime(shard / "postings.bin", (NOW - 1000, NOW - 1000))
        os.utime(shard, (NOW - 1000, NOW - 1000))
        (live / "root.pid").write_text(f"{sleeper.pid}\n")
        os.utime(live / "root.pid", (NOW - 50000, NOW - 50000))
        os.utime(live, (NOW - 50000, NOW - 50000))
        dead = self.make_sized_run_tree("run-dead", NOW - 40000, 200_000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_BYTES": "450000"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn(
            f"RUN-TREE-ACTIVE-SKIP path={live} pid={sleeper.pid}",
            out.stdout)
        self.assertIn(
            f"RUN-BYTES-UNCUTTABLE path={live} "
            f"reason=active pid={sleeper.pid}", out.stdout)
        self._line(out, "RUN-BYTES-OVER")
        self.assertTrue(live.exists())
        self.assertFalse(dead.exists())

    def test_run_bytes_still_over_reports_partial(self):
        # An rm stub that refuses run-1: its bytes stay
        # in the after figure (the total minus the cuts
        # the leg could credit), the tree is named
        # uncuttable, and the pass reports partial.
        stub = self.home / ".local" / "bin"
        stub.mkdir(parents=True)
        rm = stub / "rm"
        rm.write_text(
            "#!/bin/bash\n"
            "for a in \"$@\"; do case \"$a\" in *run-1) exit 1;;"
            " esac; done\n"
            "exec /bin/rm \"$@\"\n")
        rm.chmod(0o755)
        for i in range(2):
            self.make_sized_run_tree(f"run-{i}", NOW - 50000 + i * 10000,
                                     200_000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_BYTES": "1000"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self._line(out, "RUN-BYTES-OVER")
        self.assertIn(
            f"RUN-BYTES-UNCUTTABLE path={self.home}/runs/run-1 "
            "reason=cut-failed", out.stdout)
        self.assertFalse((self.home / "runs" / "run-0").exists())
        self.assertTrue((self.home / "runs" / "run-1").exists())

    def _du_stub(self, body):
        stub = self.home / ".local" / "bin"
        stub.mkdir(parents=True, exist_ok=True)
        du = stub / "du"
        du.write_text(body)
        du.chmod(0o755)
        return du

    def test_run_bytes_measure_failure_is_partial_never_a_skip(self):
        # A du that fails everywhere: no tree can be
        # measured and none has a figure to carry, so
        # every tree is named unmeasured, nothing is
        # cut on the byte leg, and the pass ends
        # partial — the old form skipped the leg and
        # exited green with the budget unenforced.
        self._du_stub("#!/bin/bash\nexit 1\n")
        self.make_sized_run_tree("run-0", NOW - 50000, 200_000)
        self.make_sized_run_tree("run-1", NOW - 40000, 200_000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_BYTES": "1"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertNotIn("skipped=measure-timeout", out.stdout)
        self.assertNotIn("RUN-TREE-CUT", out.stdout)
        for name in ("run-0", "run-1"):
            self.assertIn(
                f"RUN-BYTES-UNMEASURED path={self.home}/runs/{name}",
                out.stdout)
            self.assertTrue((self.home / "runs" / name).exists())

    def test_run_bytes_one_tree_unmeasured_subset_still_enforced(self):
        # du fails for run-bad only: the measured
        # subset is still totalled and enforced (the
        # oldest measured tree is cut to budget), the
        # unmeasured tree is named, never cut by the
        # byte leg, and the pass ends partial.
        self._du_stub(
            "#!/bin/bash\n"
            "for a in \"$@\"; do case \"$a\" in *run-bad*) exit 1;;"
            " esac; done\n"
            "exec /usr/bin/du \"$@\"\n")
        self.make_sized_run_tree("run-old", NOW - 50000, 300_000)
        self.make_sized_run_tree("run-bad", NOW - 40000, 300_000)
        self.make_sized_run_tree("run-new", NOW - 30000, 300_000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_BYTES": "450000"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn(
            f"RUN-BYTES-UNMEASURED path={self.home}/runs/run-bad",
            out.stdout)
        self.assertIn(
            f"RUN-TREE-CUT path={self.home}/runs/run-old", out.stdout)
        self.assertFalse((self.home / "runs" / "run-old").exists())
        self.assertTrue((self.home / "runs" / "run-bad").exists())
        self.assertTrue((self.home / "runs" / "run-new").exists())
        line = self._line(out, "RUN-BYTES")
        fields = dict(kv.split("=") for kv in line.split()[1:])
        self.assertLessEqual(int(fields["after"]), 450000)

    def test_run_bytes_carried_figure_from_prior_pass(self):
        # Pass 1 measures cleanly and writes the carry
        # state; in pass 2 run-bad's measure fails, so
        # the tree is carried at pass 1's figure, named
        # as carried, and the pass stays green.
        self.make_sized_run_tree("run-a", NOW - 50000, 200_000)
        bad = self.make_sized_run_tree("run-bad", NOW - 40000, 200_000)
        first = self.run_venue()
        self.assertEqual(first.returncode, 0,
                         first.stdout + first.stderr)
        state = self.home / ".worktree-trim-venue-run-bytes"
        self.assertTrue(state.exists())
        carried = None
        for entry in state.read_text().splitlines():
            fig, _, path = entry.partition("\t")
            if path == str(bad):
                carried = fig
        self.assertIsNotNone(carried)
        self._du_stub(
            "#!/bin/bash\n"
            "for a in \"$@\"; do case \"$a\" in *run-bad*) exit 1;;"
            " esac; done\n"
            "exec /usr/bin/du \"$@\"\n")
        out = self.run_venue()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            f"RUN-BYTES-CARRIED path={bad} bytes={carried}",
            out.stdout)
        self.assertNotIn("RUN-BYTES-UNMEASURED", out.stdout)
        self.assertTrue(bad.exists())

    def test_run_bytes_measure_budget_exhausted_names_every_tree(self):
        # A zero measure budget: the deadline has
        # passed before the first measure starts, so
        # every tree reads unmeasured and the pass ends
        # partial with each one named — enforcement
        # degrades to a named partial, never a skip.
        self.make_sized_run_tree("run-0", NOW - 50000, 200_000)
        self.make_sized_run_tree("run-1", NOW - 40000, 200_000)
        out = self.run_venue(
            {"WT_TRIM_VENUE_RUN_BYTES_MEASURE_SECS": "0"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertNotIn("RUN-TREE-CUT", out.stdout)
        for name in ("run-0", "run-1"):
            self.assertIn(
                f"RUN-BYTES-UNMEASURED path={self.home}/runs/{name}",
                out.stdout)
            self.assertTrue((self.home / "runs" / name).exists())

    def test_run_bytes_born_tree_named_and_counted(self):
        # A du stub with a side effect: measuring
        # run-0 births run-born mid-pass. The born
        # tree is measured, named, and its bytes land
        # in the after figure — not silently absorbed
        # into a re-measure.
        runs = self.home / "runs"
        self._du_stub(
            "#!/bin/bash\n"
            "for a in \"$@\"; do\n"
            "  case \"$a\" in *run-0)\n"
            f"    if [ ! -d {runs}/run-born ]; then\n"
            f"      mkdir -p {runs}/run-born\n"
            f"      truncate -s 100000 {runs}/run-born/payload.bin\n"
            "    fi ;;\n"
            "  esac\n"
            "done\n"
            "exec /usr/bin/du \"$@\"\n")
        self.make_sized_run_tree("run-0", NOW - 50000, 200_000)
        self.make_sized_run_tree("run-1", NOW - 40000, 200_000)
        out = self.run_venue()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        m = re.search(r"^RUN-TREE-BORN path=(\S+) bytes=(\d+)$",
                      out.stdout, re.M)
        self.assertIsNotNone(m, out.stdout + out.stderr)
        self.assertEqual(m.group(1), str(runs / "run-born"))
        self.assertTrue((runs / "run-born").exists())
        line = self._line(out, "RUN-BYTES")
        fields = dict(kv.split("=") for kv in line.split()[1:])
        self.assertEqual(int(fields["after"]) - int(fields["before"]),
                         int(m.group(2)))

    def test_run_bytes_source_has_no_whole_store_measure(self):
        # The old form's two holes are gone from the
        # script itself: no whole-store measure to
        # time out, and no skip line that lets a pass
        # exit green with the budget unmeasured.
        src = SCRIPT.read_text()
        self.assertNotIn('du_bytes "$runs_dir"', src)
        self.assertNotIn("skipped=measure-timeout", src)

    def test_cache_cuts_oldest_first_to_budget(self):
        a = self.make_cache_store("cache-a", NOW - 50000, 300_000)
        b = self.make_cache_store("cache-b", NOW - 40000, 300_000)
        c = self.make_cache_store("cache-c", NOW - 30000, 300_000)
        out = self.run_venue({"WT_TRIM_VENUE_CACHE_BYTES": "650000"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"CACHE-CUT path={a} bytes=", out.stdout)
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())
        self.assertTrue(c.exists())
        line = self._line(out, "CACHE")
        fields = dict(kv.split("=") for kv in line.split()[1:])
        self.assertEqual(fields["budget"], "650000")
        self.assertLessEqual(int(fields["after"]), 650000)

    def test_cache_playwright_cuts_builds_keeps_newest(self):
        pw = self.home / ".cache" / "ms-playwright"
        old = self.make_cache_store("chromium-1000", NOW - 50000,
                                    300_000, parent=pw)
        new = self.make_cache_store("chromium-2000", NOW - 40000,
                                    300_000, parent=pw)
        # The store dir's own mtime is content too: age it
        # to the newest build, as a settled store stands.
        os.utime(pw, (NOW - 40000, NOW - 40000))
        out = self.run_venue({"WT_TRIM_VENUE_CACHE_BYTES": "350000"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"CACHE-CUT path={old} bytes=", out.stdout)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertTrue(pw.exists())

    def test_cache_active_store_skipped_and_cap_over(self):
        active = self.make_cache_store("cache-active", NOW - 10, 500_000)
        out = self.run_venue({"WT_TRIM_VENUE_CACHE_BYTES": "100000"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn(f"CACHE-ACTIVE-SKIP path={active}", out.stdout)
        self._line(out, "CACHE-CAP-OVER")
        self.assertTrue(active.exists())

    def test_cache_old_cut_active_kept_still_over(self):
        old = self.make_cache_store("cache-old", NOW - 50000, 300_000)
        active = self.make_cache_store("cache-active", NOW - 10, 500_000)
        out = self.run_venue({"WT_TRIM_VENUE_CACHE_BYTES": "100000"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn(f"CACHE-CUT path={old} bytes=", out.stdout)
        self.assertFalse(old.exists())
        self.assertIn(f"CACHE-ACTIVE-SKIP path={active}", out.stdout)
        self._line(out, "CACHE-CAP-OVER")
        self.assertTrue(active.exists())


class TestProtectedRoots(VenueFixture):
    """The broker home and its keeper staging are standing
    protected roots: no leg cuts them, whatever the census
    says, and the overage a protection causes is named, not
    silently absorbed."""

    def test_broker_home_clone_is_never_cut(self):
        broker = self.make_clone("venue-broker", NOW - 50000)
        a = self.make_clone("clone-a", NOW - 40000)
        b = self.make_clone("clone-b", NOW - 30000)
        out = self.run_venue({"WT_TRIM_VENUE_CLONE_CAP": "1"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn(f"PROTECTED-SKIP path={broker}", out.stdout)
        self.assertIn("CLONE-CAP-OVER", out.stdout)
        self.assertTrue(broker.exists())
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())

    def test_bundle_inside_broker_home_stands(self):
        broker = self.home / "venue-broker"
        broker.mkdir()
        inside = broker / "old.bundle"
        inside.write_text("bundle\n")
        os.utime(inside, (NOW - 90000, NOW - 90000))
        control = self.home / "control.bundle"
        control.write_text("bundle\n")
        os.utime(control, (NOW - 90000, NOW - 90000))
        out = self.run_venue()
        self.assertIn(f"PROTECTED-SKIP path={inside}", out.stdout)
        self.assertIn(f"BUNDLE-CUT path={control}", out.stdout)
        self.assertTrue(inside.exists())
        self.assertFalse(control.exists())


if __name__ == "__main__":
    unittest.main()

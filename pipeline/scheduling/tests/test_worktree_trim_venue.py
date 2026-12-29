"""Venue-form trim specimens (owner ruling:
the same trim system maintains the local venues' disk
under the identical rules, and no state exempts a
surface). The fixture builds a fake venue home — run
trees, clones, bundles — and runs
ops/worktree_trim_venue.sh against it: caps bind every
surface, dirty clones auto-commit in place before
ranking (the commit covers the index too), a failed
auto-commit is reported by name and its clone still
ranks and cuts, live and unmeasurable trees cut like
any other, and the pass ends with every population at
cap (exit 3 only when a cut itself is refused after
retries).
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

    def test_live_run_tree_is_cut_by_the_count_leg(self):
        # root.pid names a live process: no state
        # exempts a surface — the live tree ranks by
        # activity like any other and, as the oldest,
        # is the count leg's first cut.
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
        self.assertIn(f"RUN-TREE-CUT path={live}", out.stdout)
        self.assertFalse(live.exists())
        self.assertFalse(dead_a.exists())
        self.assertTrue(dead_b.exists())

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

    def test_staged_clone_autocommits_its_index(self):
        # The auto-commit covers the whole working
        # state, index included: a clone whose index
        # already carries staged changes when the pass
        # arrives is committed whole — the staged
        # content lands in the trim's commit like the
        # rest, and the clone ranks clean.
        b = self.make_clone("clone-b", NOW - 40000)
        head_before = _git(b, "rev-parse", "HEAD",
                           env=self.env).stdout.strip()
        (b / "f.txt").write_text("staged elsewhere\n")
        _git(b, "add", "f.txt", env=self.env)
        out = self.run_venue({"WT_TRIM_VENUE_CLONE_CAP": "5"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"AUTOCOMMIT clone={b} branch=main", out.stdout)
        self.assertTrue(b.exists())
        self.assertNotEqual(
            _git(b, "rev-parse", "HEAD",
                 env=self.env).stdout.strip(), head_before)
        self.assertEqual(
            _git(b, "show", "main:f.txt", env=self.env).stdout,
            "staged elsewhere\n")
        self.assertEqual(
            _git(b, "status", "--porcelain", env=self.env).stdout, "")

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

    def test_autocommit_failure_clone_still_ranks_and_cuts(self):
        # The failed commit is named, and the cap still
        # binds: the uncommittable clone is the oldest,
        # so the cut takes it like any other and the
        # pass ends at cap, green.
        a = self.make_clone("clone-a", NOW - 40000)
        b = self.make_clone("clone-b", NOW - 50000)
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
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            f"AUTOCOMMIT-FAILED clone={b} step=commit "
            "reason=no-identity", out.stdout)
        self.assertIn("CLONES before=2 after=1 cap=1", out.stdout)
        self.assertIn(f"CLONE-CUT path={b}", out.stdout)
        self.assertFalse(b.exists())
        self.assertTrue(a.exists())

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

    def test_every_bundle_is_cut_young_and_old(self):
        # A bundle is never a preservation claim and
        # carries no grace: the census's bundles are
        # all cut, whatever their age.
        old = self.home / "transport-old.bundle"
        old.write_bytes(b"bundle\n")
        os.utime(old, (NOW - 90000, NOW - 90000))
        young = self.home / "transport-young.bundle"
        young.write_bytes(b"bundle\n")
        os.utime(young, (NOW - 60, NOW - 60))
        out = self.run_venue()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"BUNDLE-CUT path={old}", out.stdout)
        self.assertIn(f"BUNDLE-CUT path={young}", out.stdout)
        self.assertFalse(old.exists())
        self.assertFalse(young.exists())

    def test_census_walk_timeout_skips_legs_and_partials(self):
        # The whole-home census walks are bounded
        # (the unbounded form let one wedged walk
        # consume a run's entire window: the
        # 2026-12-28 21:50Z run died at its limit
        # with no output). The seam prices the bound
        # at a fraction of a second over a home too
        # wide to enumerate inside it: each census
        # leg is skipped whole — no cuts from a
        # partial census — the skip is named, and
        # the pass closes partial.
        clone = self.make_clone("clone-a", NOW - 9000)
        bundle = self.home / "transport.bundle"
        bundle.write_bytes(b"bundle\n")
        for i in range(120000):
            (self.home / f"f{i:06d}.txt").touch()
        out = self.run_venue(
            {"WT_TRIM_VENUE_CENSUS_TIMEOUT_SECS": "0.05"})
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn("CLONE-CENSUS-SKIP", out.stdout)
        self.assertIn("reason=walk-timeout", out.stdout)
        self.assertIn("BUNDLE-CENSUS-SKIP", out.stdout)
        self.assertIn("CLONES before=unmeasured", out.stdout)
        self.assertTrue(clone.exists())
        self.assertTrue(bundle.exists())
        self.assertNotIn("CLONE-CUT", out.stdout)
        self.assertNotIn("BUNDLE-CUT", out.stdout)

    def test_census_walk_partial_error_proceeds_with_its_list(self):
        # A census walk that runs to completion with
        # a non-zero return — find exits 1 when an
        # entry vanishes mid-descent, and the home
        # mutates under the walk — still printed the
        # population it read: both census legs
        # proceed with their lists, the clone stands
        # measured, the bundle is cut, no skip is
        # named, and the pass closes clean. The find
        # stub in the home's bin dir (the family's
        # stub form) delegates to the real find and
        # exits 1 on the two census walks only,
        # discriminating on their -name patterns.
        stub = self.home / ".local" / "bin"
        stub.mkdir(parents=True)
        find = stub / "find"
        find.write_text(
            "#!/bin/bash\n"
            "for a in \"$@\"; do\n"
            "  case \"$a\" in '*.bundle'|'.git')\n"
            "    /usr/bin/find \"$@\"\n"
            "    exit 1 ;;\n"
            "  esac\n"
            "done\n"
            "exec /usr/bin/find \"$@\"\n")
        find.chmod(0o755)
        clone = self.make_clone("clone-a", NOW - 9000)
        bundle = self.home / "transport.bundle"
        bundle.write_bytes(b"bundle\n")
        out = self.run_venue()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("CENSUS-SKIP", out.stdout)
        self.assertIn("CLONES before=1 after=1", out.stdout)
        self.assertIn(f"BUNDLE-CUT path={bundle}", out.stdout)
        self.assertFalse(bundle.exists())
        self.assertTrue(clone.exists())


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

    def test_live_run_tree_is_cut_by_the_byte_leg(self):
        # The store is over its byte budget and the
        # tree whose bytes cover the excess is a live
        # run in its merge phase (old root, fresh shard
        # content, root.pid alive). No state exempts a
        # surface: the leg cuts by rank — the dead tree
        # first, then the live one — and ends at
        # budget, green.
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
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"RUN-TREE-CUT path={live}", out.stdout)
        self.assertFalse(live.exists())
        self.assertFalse(dead.exists())
        line = self._line(out, "RUN-BYTES")
        fields = dict(kv.split("=") for kv in line.split()[1:])
        self.assertLessEqual(int(fields["after"]), 450000)

    def test_cut_refused_after_retries_is_the_one_partial(self):
        # An rm stub that refuses run-1 outright: the
        # cut retries in-pass, still fails, and that
        # raw act failure — the only one left — ends
        # the pass at exit 3 with the tree named.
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
        self.assertIn(
            f"RUN-TREE-CUT-FAILED path={self.home}/runs/run-1",
            out.stdout)
        self.assertFalse((self.home / "runs" / "run-0").exists())
        self.assertTrue((self.home / "runs" / "run-1").exists())

    def _du_stub(self, body):
        stub = self.home / ".local" / "bin"
        stub.mkdir(parents=True, exist_ok=True)
        du = stub / "du"
        du.write_text(body)
        du.chmod(0o755)
        return du

    def test_run_bytes_measure_failure_cuts_the_tree(self):
        # A du that fails everywhere: no tree can be
        # measured, so no tree's bytes can be priced —
        # every tree is cut as unmeasured and the pass
        # ends green with the store empty. There is no
        # carry state: the venue form keeps none.
        self._du_stub("#!/bin/bash\nexit 1\n")
        self.make_sized_run_tree("run-0", NOW - 50000, 200_000)
        self.make_sized_run_tree("run-1", NOW - 40000, 200_000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_BYTES": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        for name in ("run-0", "run-1"):
            self.assertIn(
                f"RUN-BYTES-UNMEASURED-CUT "
                f"path={self.home}/runs/{name}", out.stdout)
            self.assertFalse((self.home / "runs" / name).exists())
        self.assertFalse(
            (self.home / ".worktree-trim-venue-run-bytes").exists())

    def test_run_bytes_one_tree_unmeasured_subset_still_enforced(self):
        # du fails for run-bad only: the measured
        # subset is still totalled and enforced (the
        # oldest measured tree is cut to budget), and
        # the unmeasured tree is cut in the same walk —
        # the pass ends at budget, green.
        self._du_stub(
            "#!/bin/bash\n"
            "for a in \"$@\"; do case \"$a\" in *run-bad*) exit 1;;"
            " esac; done\n"
            "exec /usr/bin/du \"$@\"\n")
        self.make_sized_run_tree("run-old", NOW - 50000, 300_000)
        self.make_sized_run_tree("run-bad", NOW - 40000, 300_000)
        self.make_sized_run_tree("run-new", NOW - 30000, 300_000)
        out = self.run_venue({"WT_TRIM_VENUE_RUN_BYTES": "450000"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(
            f"RUN-BYTES-UNMEASURED-CUT "
            f"path={self.home}/runs/run-bad", out.stdout)
        self.assertIn(
            f"RUN-TREE-CUT path={self.home}/runs/run-old", out.stdout)
        self.assertFalse((self.home / "runs" / "run-old").exists())
        self.assertFalse((self.home / "runs" / "run-bad").exists())
        self.assertTrue((self.home / "runs" / "run-new").exists())
        line = self._line(out, "RUN-BYTES")
        fields = dict(kv.split("=") for kv in line.split()[1:])
        self.assertLessEqual(int(fields["after"]), 450000)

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

    def test_cache_playwright_builds_are_candidates_newest_too(self):
        # The ms-playwright store enters as its builds,
        # each a candidate like any other store: at a
        # budget neither build fits, both cut, newest
        # included — no build is kept by form.
        pw = self.home / ".cache" / "ms-playwright"
        old = self.make_cache_store("chromium-1000", NOW - 50000,
                                    300_000, parent=pw)
        new = self.make_cache_store("chromium-2000", NOW - 40000,
                                    300_000, parent=pw)
        os.utime(pw, (NOW - 40000, NOW - 40000))
        out = self.run_venue({"WT_TRIM_VENUE_CACHE_BYTES": "100000"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"CACHE-CUT path={old} bytes=", out.stdout)
        self.assertIn(f"CACHE-CUT path={new} bytes=", out.stdout)
        self.assertFalse(old.exists())
        self.assertFalse(new.exists())

    def test_cache_active_store_is_cut_like_any_other(self):
        # A store written seconds ago is in-flight
        # provisioning on the old form's reading; no
        # state exempts a surface, so it ranks by its
        # content age and cuts when the budget needs
        # it — here it is the only store, and it goes.
        active = self.make_cache_store("cache-active", NOW - 10, 500_000)
        out = self.run_venue({"WT_TRIM_VENUE_CACHE_BYTES": "100000"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"CACHE-CUT path={active} bytes=", out.stdout)
        self.assertFalse(active.exists())
        line = self._line(out, "CACHE")
        fields = dict(kv.split("=") for kv in line.split()[1:])
        self.assertLessEqual(int(fields["after"]), 100000)


class TestNoProtectedRoots(VenueFixture):
    """There are no protected roots: a clone or a bundle
    standing where a standing service lives is a census
    member like any other, and the caps bind it."""

    def test_broker_home_clone_cuts_like_any_other(self):
        broker = self.make_clone("venue-broker", NOW - 50000)
        a = self.make_clone("clone-a", NOW - 40000)
        b = self.make_clone("clone-b", NOW - 30000)
        out = self.run_venue({"WT_TRIM_VENUE_CLONE_CAP": "1"})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("PROTECTED-SKIP", out.stdout)
        self.assertIn(f"CLONE-CUT path={broker}", out.stdout)
        self.assertFalse(broker.exists())
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())

    def test_bundle_inside_broker_home_is_cut(self):
        broker = self.home / "venue-broker"
        broker.mkdir()
        inside = broker / "old.bundle"
        inside.write_text("bundle\n")
        os.utime(inside, (NOW - 90000, NOW - 90000))
        control = self.home / "control.bundle"
        control.write_text("bundle\n")
        os.utime(control, (NOW - 90000, NOW - 90000))
        out = self.run_venue()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn(f"BUNDLE-CUT path={inside}", out.stdout)
        self.assertIn(f"BUNDLE-CUT path={control}", out.stdout)
        self.assertFalse(inside.exists())
        self.assertFalse(control.exists())


if __name__ == "__main__":
    unittest.main()

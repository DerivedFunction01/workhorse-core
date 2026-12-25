"""Pass-singleton specimens for the worktree trim (the
pass-singleton cure), sharing the fixture harness in
test_worktree_trim.py: a second parent finding the pass
lock held exits 0 with silent streams and spawns no
workers (its only trace is the act=pass-blocked line on
the ledger), worker mode never touches the lock, a dry
run is never blocked by it, and a pass whose predecessor
died without a terminal line writes that line for it
before its own start.

The lock is held from the specimen by flocking the
lockfile directly — the honest equivalent of a standing
pass, whose subject is the script's lock behaviour, not
the scheduler that fires it.
"""

import fcntl
import subprocess
import unittest

from tests.test_worktree_trim import NOW, TRIM, Fixture


class _LockHeld:
    """An exclusive flock on the pass lockfile, held on an
    open fd for the block's whole span — the state a
    standing pass's parent presents to a second parent."""

    def __init__(self, ws):
        self.path = ws / "state" / "trim-pass.lock"
        self._fd = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fd = open(self.path, "w")
        fcntl.flock(self._fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self._fd.close()
        self._fd = None


class TestSingleton(Fixture):
    def test_second_pass_exits_silently_when_lock_held(self):
        # A landed tree at cap 0: a real pass would census
        # and archive it, printing CENSUS and ARCHIVED
        # lines. The locked-out pass must do none of that.
        elder = self.add_landed_tree(
            "repo-a-e-wt", "feat/e", [("e.txt", "e\n")],
            NOW - 9000)
        with _LockHeld(self.ws):
            out = self.run_trim(
                "--tier", "soft",
                extra_env={"WT_TRIM_CAP_REPO_A": "0"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout, "")
        self.assertEqual(out.stderr, "")
        self.assertTrue(elder.exists())
        self.assertEqual(self.archives(), [])
        ledger = (self.ws / "state" / "ledger.jsonl").read_text()
        self.assertIn("act=pass-blocked", ledger)
        self.assertIn("reason=singleton-held", ledger)

    def test_killed_predecessor_is_terminalized(self):
        # A pass-start with no terminal line after it is
        # a pass that died whole (its job's timeout, the
        # host): the next pass writes its terminal line
        # before its own start, so every started pass
        # ends with a completion record.
        state = self.ws / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / "ledger.jsonl").write_text(
            "act=pass-start epoch=1790000000 tier=soft\n")
        self.add_landed_tree(
            "repo-a-e-wt", "feat/e", [("e.txt", "e\n")],
            NOW - 9000)
        out = self.run_trim("--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        lines = (state / "ledger.jsonl").read_text().splitlines()
        failed = [i for i, ln in enumerate(lines)
                  if ln.startswith("act=pass-failed ")
                  and "epoch=1790000000" in ln
                  and "reason=no-completion-record" in ln]
        starts = [i for i, ln in enumerate(lines)
                  if ln.startswith("act=pass-start ")
                  and f"epoch={NOW}" in ln]
        self.assertTrue(failed, lines)
        self.assertTrue(starts, lines)
        self.assertLess(failed[0], starts[0])
        self.assertTrue(any(
            ln.startswith("act=pass-complete ")
            and f"epoch={NOW}" in ln for ln in lines), lines)

    def test_worker_mode_never_touches_the_lock(self):
        # Workers are the standing pass's own children: a
        # worker invocation runs to completion while the
        # lockfile stands flocked.
        result = self.ws / "worker.out"
        ledger = self.ws / "worker.ledger"
        with _LockHeld(self.ws):
            out = subprocess.run(
                ["bash", str(TRIM), "--worker", "repo-a",
                 "--tier", "soft",
                 "--result-file", str(result),
                 "--ledger-file", str(ledger)],
                capture_output=True, text=True, env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(result.exists())

    def test_dry_run_is_not_blocked_by_held_lock(self):
        # A dry run takes no lock: with the lockfile
        # flocked it still censuses and reports.
        self.add_tree("repo-a-a-wt", "feat/a",
                      [("a.txt", "a\n")], NOW - 3000)
        with _LockHeld(self.ws):
            out = self.run_trim("--dry-run", "--tier", "soft")
        self.assertEqual(out.returncode, 0, out.stderr)
        census = [ln for ln in out.stdout.splitlines()
                  if ln.startswith("CENSUS")]
        self.assertEqual(len(census), 1)
        self.assertIn("tree=repo-a-a-wt", census[0])


if __name__ == "__main__":
    unittest.main()

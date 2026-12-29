"""The venue-trim dispatch's retry and evidence form.

The dispatch script runs against a fixture tree: the real
script and the real paths.sh copied into a scratch layout,
a stub venue-run at the layout's runner path, and a stub
ssh on the derived SCHED_PATH. The specimens pin the two
behaviors the failure commissioned: a
launch that fails once and then succeeds still trims the
hour (a transient transport window must not cost it), and
a launch that keeps failing names the runner's own error
in the pass output instead of a bare FAILED line.
"""
import os
import shutil
import subprocess
import unittest
from pathlib import Path

import testsupport

OPS = Path(__file__).resolve().parent.parent / "ops"

VENUE_RUN_STUB = """#!/usr/bin/env bash
count_file="$STUB_DIR/detach-count"
if [ "$1" = "--wait" ]; then exit 0; fi
n=0
[ -f "$count_file" ] && n="$(cat "$count_file")"
n=$((n + 1))
echo "$n" > "$count_file"
case "$STUB_MODE" in
  ok) echo '{"run_id": "venue-trim-TEST1"}' ;;
  flaky)
    if [ "$n" -lt 2 ]; then
      echo "stub launch error: transport refused" >&2
      exit 1
    fi
    echo '{"run_id": "venue-trim-TEST1"}' ;;
  down)
    echo "stub launch error: transport refused" >&2
    exit 1 ;;
  hang)
    sleep 60 ;;
esac
"""

SSH_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$STUB_DIR/ssh-argv"
printf 'RUN-TREES before=3 after=3 cap=150\\nVENUE-TRIM-EXIT rc=0\\n'
"""


class VenueTrimDispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        ops = self.tmp / "pipeline" / "scheduling" / "ops"
        ops.mkdir(parents=True)
        for name in ("venue_trim_dispatch.sh", "paths.sh"):
            shutil.copy(OPS / name, ops / name)
        venue_bin = self.tmp / "pipeline" / "venue" / "bin"
        venue_bin.mkdir(parents=True)
        self._write_exe(venue_bin / "venue-run", VENUE_RUN_STUB)
        local_bin = self.tmp / ".local" / "bin"
        local_bin.mkdir(parents=True)
        self._write_exe(local_bin / "ssh", SSH_STUB)
        self.targets = self.tmp / "targets.txt"
        self.targets.write_text("venue-trim 2222 local-fixture\n")
        self.script = ops / "venue_trim_dispatch.sh"

    @staticmethod
    def _write_exe(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def run_dispatch(self, mode, budget=None):
        env = dict(os.environ)
        env.update({
            "VENUE_TRIM_TARGETS": str(self.targets),
            "VENUE_TRIM_RETRY_PAUSE": "0",
            "STUB_DIR": str(self.tmp),
            "STUB_MODE": mode,
        })
        if budget is not None:
            env["VENUE_TRIM_TARGET_BUDGET_S"] = str(budget)
        proc = subprocess.run(
            ["bash", str(self.script)], capture_output=True, text=True,
            env=env, timeout=60)
        count_file = self.tmp / "detach-count"
        attempts = int(count_file.read_text()) if count_file.exists() else 0
        return proc, attempts

    def test_flaky_launch_retries_and_trims(self):
        proc, attempts = self.run_dispatch("flaky")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(attempts, 2)
        self.assertIn("== venue local-fixture run venue-trim-TEST1:",
                      proc.stdout)
        self.assertIn("VENUE-TRIM-EXIT rc=0", proc.stdout)

    def test_failed_launch_names_the_runner_error(self):
        proc, attempts = self.run_dispatch("down")
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(attempts, 2)
        self.assertIn("VENUE-TRIM-DISPATCH-FAILED venue=local-fixture",
                      proc.stdout)
        self.assertIn("dispatch-output:", proc.stdout)
        self.assertIn("transport refused", proc.stdout)

    def test_hung_launch_is_unmeasured_inside_its_budget(self):
        proc, attempts = self.run_dispatch("hang", budget=3)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertEqual(attempts, 1)
        self.assertIn("VENUE-TRIM-UNMEASURED venue=local-fixture",
                      proc.stdout)

    def test_clean_launch_attempts_once(self):
        proc, attempts = self.run_dispatch("ok")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(attempts, 1)

    def test_report_read_rides_the_workspace_venue_keypair(self):
        """The report read's identity
        (REPORT-MISSING): the derived default is the
        workspace key home's venue keypair — the identity
        the venue containers authorize — never the home
        .ssh pair, whose auth failure read as an empty
        report with stderr discarded."""
        proc, _attempts = self.run_dispatch("ok")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        argv = (self.tmp / "ssh-argv").read_text().splitlines()
        identity = ""
        for flag, value in zip(argv, argv[1:]):
            if flag == "-i":
                identity = value
        self.assertTrue(
            identity.endswith("/.keys/id_ed25519_venue"), identity)
        self.assertNotIn("/.ssh/", identity)


if __name__ == "__main__":
    unittest.main()

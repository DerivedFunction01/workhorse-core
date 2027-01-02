"""Pins for bin/venue-cli-guard, the scripted venue CLI guard leg: a faked venue tree (a fake funnel in the real funnel's resolution form, a fake route-check), a faked home, and command seams for every fetched restore command, so no specimen touches the network or the real per-user tree.
The pins: the unconfigured no-op, the healthy plant recording ok with no restore command run, the healthy durable plant (the funnel's preferred home) recording ok, the missing plant restored in the runbook's order with the shim removed and no ping, a restore step's failure planting the one coalesced ping at exit 1,
and the stands-but-does-not-answer plant uninstalled before its reinstall."""

import importlib.util
import json
import os
import unittest
from pathlib import Path
import testsupport

BIN = Path(__file__).resolve().parents[1] / "bin" / "venue-cli-guard"
SPEC = importlib.util.spec_from_loader(
    "venue_cli_guard", loader=None
)
MOD = importlib.util.module_from_spec(SPEC)
MOD.__dict__["__file__"] = str(BIN)
with open(BIN, encoding="utf-8") as fh:
    code = fh.read()
exec(compile(code, str(BIN), "exec"), MOD.__dict__)

from dispatch.ledger import Ledger  # noqa: E402
from dispatch.outbox import Outbox  # noqa: E402

NOW = "2026-12-10T12:00:00+00:00"

FUNNEL = '''\
import os
import shutil
from pathlib import Path


def colab_bin():
    env_bin = os.environ.get("COLAB_BIN")
    if env_bin:
        return env_bin
    root = os.environ.get("COLAB_PLANT_HOME")
    plant = (Path(root) if root else
             Path.home() / "workspace" / ".keys" / "colab-cli-plant")
    durable_bin = plant / "tools" / "google-colab-cli" / "bin" / "colab"
    if durable_bin.exists():
        return str(durable_bin)
    venv_bin = Path.home() / ".local" / "share" / "uv" / "tools" / "google-colab-cli" / "bin" / "colab"
    if venv_bin.exists():
        return str(venv_bin)
    on_path = shutil.which("colab")
    shim = Path.home() / ".local" / "bin" / "colab"
    if on_path and Path(on_path) != shim:
        return on_path
    raise FileNotFoundError(
        "google-colab-cli is not resolvable: the durable plant "
        "home's and the uv tool venv's binaries are absent")
'''


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def script(path, lines):
    write(path, "#!/bin/sh\n" + "\n".join(lines) + "\n")
    path.chmod(0o755)
    return path


class VenueCliGuardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        self.calls = self.tmp / "calls.txt"

        # The fakes every specimen shares: a good colab (answers the version subcommand, logging its argv to the probe log), a bad colab (stands but never answers),
        # and a fake uv that logs its argv and answers tool list from the env.
        self.probe_calls = self.tmp / "probe-calls.txt"
        self.good_colab = script(
            self.tmp / "good-colab",
            [f'echo "$@" >> "{self.probe_calls}"',
             'echo "Version: 1.0.0"', "exit 0"],
        )
        self.bad_colab = script(
            self.tmp / "bad-colab",
            ['echo "plant broken" >&2', "exit 1"],
        )
        self.fake_uv = script(
            self.tmp / "fake-uv",
            [
                f'echo "uv $@" >> "{self.calls}"',
                'if [ "$1" = "tool" ] && [ "$2" = "list" ]; then',
                '  printf "%s\\n" "$FAKE_UV_TOOL_LIST"',
                "fi",
                "exit 0",
            ],
        )

        self.home = self.tmp / "home"
        self.home.mkdir(parents=True)
        self.state_dir = self.tmp / "guard-state"
        self.outbox_dir = self.tmp / "sched-state"
        self.outbox_dir.mkdir(parents=True)
        self.venue = self.build_venue(self.tmp / "venue")

        path_bin = self.tmp / "path-bin"
        path_bin.mkdir()
        os.environ.update(
            {
                "PATH": f"{path_bin}:/usr/bin:/bin",
                "VENUE_CLI_GUARD_STATE_DIR": str(self.state_dir),
                "VENUE_CLI_GUARD_OUTBOX_DIR": str(self.outbox_dir),
                "VENUE_CLI_GUARD_VENUE_DIR": str(self.venue),
                "VENUE_CLI_GUARD_HOME": str(self.home),
                "VENUE_CLI_GUARD_NOW": NOW,
            }
        )
        for name in (
            "COLAB_BIN",
            "VENUE_CLI_GUARD_UV_INSTALL_CMD",
            "VENUE_CLI_GUARD_PIP_DOWNLOAD_CMD",
            "VENUE_CLI_GUARD_UV_TOOL_INSTALL_CMD",
            "FAKE_UV_TOOL_LIST",
            "FAKE_ROUTE_CHECK_RC",
        ):
            os.environ.pop(name, None)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def build_venue(self, venue):
        write(venue / "config" / "repos.json", "{}")
        write(venue / "var" / "lease-fake-session.json", "{}")
        write(venue / "sync" / "cli.py", FUNNEL)
        write(
            venue / "var" / "route-check.py",
            "import os\n"
            "import sys\n"
            f'with open("{self.calls}", "a") as fh:\n'
            '    fh.write("route-check " + " ".join(sys.argv[1:])'
            ' + "\\n")\n'
            'sys.exit(int(os.environ.get("FAKE_ROUTE_CHECK_RC",'
            ' "0")))\n',
        )
        return venue

    def seams(self, download_rc=0):
        """The restore's three command seams, as shell strings over helper scripts: the installer lands the fake uv, the download marks its wheelhouse,
        the install plants a good venv binary plus the shim the guard must delete."""
        installer = script(
            self.tmp / "install-uv.sh",
            [
                f'echo "uv-installer" >> "{self.calls}"',
                'mkdir -p "$HOME/.local/bin"',
                f'cp "{self.fake_uv}" "$HOME/.local/bin/uv"',
                'chmod +x "$HOME/.local/bin/uv"',
            ],
        )
        download = script(
            self.tmp / "download.sh",
            [
                f'echo "pip-download $1" >> "{self.calls}"',
                ': > "$1/wheel"',
                f"exit {download_rc}",
            ],
        )
        install = script(
            self.tmp / "install-tool.sh",
            [
                f'echo "uv-tool-install $1" >> "{self.calls}"',
                'venv="$HOME/.local/share/uv/tools/google-colab-cli/bin"',
                'mkdir -p "$venv"',
                f'cp "{self.good_colab}" "$venv/colab"',
                'chmod +x "$venv/colab"',
                'mkdir -p "$HOME/.local/bin"',
                f'cp "{self.good_colab}" "$HOME/.local/bin/colab"',
                'chmod +x "$HOME/.local/bin/colab"',
            ],
        )
        os.environ.update(
            {
                "VENUE_CLI_GUARD_UV_INSTALL_CMD": f"sh {installer}",
                "VENUE_CLI_GUARD_PIP_DOWNLOAD_CMD":
                    f"sh {download} {{wheelhouse}}",
                "VENUE_CLI_GUARD_UV_TOOL_INSTALL_CMD":
                    f"sh {install} {{wheelhouse}}",
            }
        )

    def plant_uv(self):
        target = self.home / ".local" / "bin" / "uv"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.fake_uv.read_bytes())
        target.chmod(0o755)

    def plant_colab(self, source):
        target = (
            self.home / ".local" / "share" / "uv" / "tools"
            / "google-colab-cli" / "bin" / "colab"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        target.chmod(0o755)
        return target

    def plant_durable_colab(self, source):
        target = (
            self.home / "workspace" / ".keys" / "colab-cli-plant"
            / "tools" / "google-colab-cli" / "bin" / "colab"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        target.chmod(0o755)
        return target

    def record(self):
        return json.loads(
            (self.state_dir / "pass-record.json").read_text()
        )

    def steps(self, record):
        return {s["step"]: s["status"] for s in record["steps"]}

    def call_lines(self):
        if not self.calls.exists():
            return []
        return self.calls.read_text().splitlines()

    def pending(self):
        outbox = Outbox(str(self.outbox_dir), Ledger(str(self.outbox_dir)))
        return outbox.pending()

    def test_unconfigured_noop(self):
        # No repos.json: the venue machinery is not
        # configured here, whatever else stands.
        bare = self.tmp / "venue-bare"
        write(bare / "var" / "lease-fake-session.json", "{}")
        write(bare / "sync" / "cli.py", FUNNEL)
        os.environ["VENUE_CLI_GUARD_VENUE_DIR"] = str(bare)
        self.assertEqual(MOD.main(["--once"]), 0)
        self.assertEqual(self.record()["outcome"], "unconfigured")
        # Registry stands but no lease plant stands.
        empty = self.tmp / "venue-empty"
        write(empty / "config" / "repos.json", "{}")
        write(empty / "sync" / "cli.py", FUNNEL)
        os.environ["VENUE_CLI_GUARD_VENUE_DIR"] = str(empty)
        self.assertEqual(MOD.main(["--once"]), 0)
        self.assertEqual(self.record()["outcome"], "unconfigured")
        self.assertEqual(self.call_lines(), [])
        self.assertFalse((self.outbox_dir / "outbox.json").exists())

    def test_healthy_plant_records_ok_and_restores_nothing(self):
        self.plant_uv()
        self.plant_colab(self.good_colab)
        self.seams()
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        self.assertEqual(record["outcome"], "ok")
        self.assertTrue(record["probe"]["answers"])
        # The probe spoke the CLI's actual version face: the subcommand, never the --version flag the real CLI rejects with exit 2;
        # a probe in the flag form fails every verify against a healthy plant.
        self.assertEqual(
            self.probe_calls.read_text().splitlines(), ["version"])
        # No restore command ran: the uv fake never logged, no seam fired, route-check is a verify-only act
        # and the healthy path skips it.
        self.assertEqual(self.call_lines(), [])
        self.assertFalse((self.outbox_dir / "outbox.json").exists())

    def test_healthy_durable_plant_records_ok(self):
        # The funnel prefers the durable plant binary over
        # the tool venv's; a healthy plant standing only in
        # the durable home (the per-user tree wiped) is a
        # healthy plant, not a restore trigger.
        self.plant_uv()
        self.plant_durable_colab(self.good_colab)
        self.seams()
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        self.assertEqual(record["outcome"], "ok")
        self.assertTrue(record["probe"]["answers"])
        self.assertEqual(self.call_lines(), [])
        self.assertFalse((self.outbox_dir / "outbox.json").exists())

    def test_missing_plant_restored_in_order(self):
        self.seams()
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        self.assertEqual(record["outcome"], "restored")
        self.assertEqual(
            self.steps(record),
            {
                "uv-install": "ok",
                "pip-download": "ok",
                "uv-tool-uninstall": "not-needed",
                "uv-tool-install": "ok",
                "shim-remove": "ok",
                "wheelhouse-clean": "ok",
            },
        )
        lines = self.call_lines()
        order = [
            next(i for i, line in enumerate(lines)
                 if line.startswith(prefix))
            for prefix in (
                "uv-installer",
                "pip-download",
                "uv tool list",
                "uv-tool-install",
                "route-check fake-session",
            )
        ]
        self.assertEqual(order, sorted(order))
        # The shim the install recreated is deleted, the wheelhouse is cleaned, the venv binary stands,
        # and no ping was planted.
        self.assertFalse((self.home / ".local" / "bin" / "colab").exists())
        self.assertFalse((self.state_dir / "wheelhouse").exists())
        self.assertTrue(
            (
                self.home / ".local" / "share" / "uv" / "tools"
                / "google-colab-cli" / "bin" / "colab"
            ).exists()
        )
        self.assertFalse((self.outbox_dir / "outbox.json").exists())

    def test_restore_failure_plants_one_coalesced_ping(self):
        self.seams(download_rc=3)
        self.assertEqual(MOD.main(["--once"]), 1)
        record = self.record()
        self.assertEqual(record["outcome"], "restore-failed")
        self.assertEqual(record["failed_step"], "pip-download")
        pending = self.pending()
        self.assertEqual(len(pending), 1)
        ping = pending[0]
        self.assertEqual(ping["job_id"], "venue-cli-guard")
        self.assertEqual(ping["kind"], "agent-due")
        self.assertEqual(ping["body_ref"], "bodies/venue-cli-guard.md")
        self.assertEqual(ping["detail"]["failed_step"], "pip-download")
        self.assertEqual(record["ping_id"], ping["id"])
        # A repeat pass coalesces into the standing ping.
        self.assertEqual(MOD.main(["--once"]), 1)
        pending = self.pending()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["coalesced_count"], 2)

    def test_unanswering_binary_uninstalled_before_reinstall(self):
        self.plant_uv()
        self.plant_colab(self.bad_colab)
        os.environ["FAKE_UV_TOOL_LIST"] = "google-colab-cli v1"
        self.seams()
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        self.assertEqual(record["outcome"], "restored")
        self.assertEqual(
            self.steps(record)["uv-install"], "not-needed"
        )
        self.assertEqual(
            self.steps(record)["uv-tool-uninstall"], "ok"
        )
        lines = self.call_lines()
        uninstall_at = next(
            i for i, line in enumerate(lines)
            if line == "uv tool uninstall google-colab-cli"
        )
        install_at = next(
            i for i, line in enumerate(lines)
            if line.startswith("uv-tool-install")
        )
        self.assertLess(uninstall_at, install_at)

    def test_restore_verify_prices_sessions_not_ledgers(self):
        # The lease ledgers stand beside a real session lease that sorts after them: the verify must price the session, never a ledger (the handover specimen: lease-handover.json sorted first, its session long expired,
        # and the verify false-failed every restore while the plant stood restored).
        (self.venue / "var" / "lease-fake-session.json").unlink()
        for name in (
            "lease-handover.json",
            "lease-spend.json",
            "lease-request.json",
            "lease-live-session.json",
        ):
            write(self.venue / "var" / name, "{}")
        self.seams()
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        self.assertEqual(record["outcome"], "restored")
        route_lines = [
            line for line in self.call_lines()
            if line.startswith("route-check")
        ]
        self.assertEqual(
            route_lines, ["route-check live-session"]
        )

    def test_route_failure_never_convicts_the_plant(self):
        # A failed route-check records the route face;
        # it never convicts a restored plant.
        os.environ["FAKE_ROUTE_CHECK_RC"] = "3"
        self.seams()
        self.assertEqual(MOD.main(["--once"]), 0)
        record = self.record()
        self.assertEqual(record["outcome"], "restored")
        self.assertEqual(record["route"]["session"], "fake-session")
        self.assertFalse(record["route"]["ok"])
        self.assertFalse((self.outbox_dir / "outbox.json").exists())

    def test_usage_refusal(self):
        self.assertEqual(MOD.main(["--bogus"]), 2)


if __name__ == "__main__":
    unittest.main()

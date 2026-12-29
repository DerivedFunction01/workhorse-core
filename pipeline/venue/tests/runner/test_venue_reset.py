"""The venue hard reset, host form (template/reset.sh
+ the kit setup.sh plants): over a fake kit and
target with stubbed docker — the plan names the
boundary, an unset cadence never fires, a fire tears
down in order (containers, folder, re-install from
the kit) with the kit surviving, and an incomplete
kit aborts before any teardown."""

import os
import stat
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
RESET_SRC = REPO / "adapters" / "local" / "template" / "reset.sh"

DOCKER_STUB = """#!/bin/bash
echo "docker $*" >> "$STUB_DIR/calls"
if [ "$1" = "ps" ]; then echo "fresh-container-id"; fi
exit 0
"""

MOUNTPOINT_STUB = """#!/bin/bash
exit 1
"""

SETUP_STUB = """#!/bin/bash
echo "setup $*" >> "$STUB_DIR/calls"
target=""
prev=""
for a in "$@"; do
  if [ "$prev" = "--target" ]; then target="$a"; fi
  prev="$a"
done
mkdir -p "$target"
echo fresh > "$target/FRESH-MARKER"
"""


def _kit(tmp_path):
    kit = tmp_path / "reset-kit-fake"
    local = kit / "repo" / "pipeline" / "venue" / "adapters" / "local"
    local.mkdir(parents=True)
    (kit / "repo" / "pipeline" / "platform").mkdir(parents=True)
    setup = local / "setup.sh"
    setup.write_text(SETUP_STUB)
    target = tmp_path / "compute"
    (target / "runs").mkdir(parents=True)
    (target / "docker-compose.yml").write_text("services: {}\n")
    (kit / "reset.sh").write_text(RESET_SRC.read_text())
    (kit / "values.env").write_text(
        f"TARGET={target}\nVENUE_NAME=fake\nCPUS=4\nMEM=8g\n"
        "PIDS=4096\nWORKSPACE_GB=96\nTOTAL_GB=128\n")
    (kit / ".env").write_text(
        "TS_OAUTH_CLIENT_ID=tskey-client-fake\n"
        "TS_OAUTH_CLIENT_SECRET=tskey-secret-fake\n"
        "TS_TAG=tag:venue-fake\nTS_HOSTNAME=fake\n")
    (kit / "authorized_keys").write_text("ssh-ed25519 AAAA fake\n")
    (kit / "reset.conf").write_text("RESET_EVERY_DAYS=\n")
    stub = tmp_path / "stubbin"
    stub.mkdir()
    for name, body in (("docker", DOCKER_STUB),
                       ("mountpoint", MOUNTPOINT_STUB)):
        f = stub / name
        f.write_text(body)
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ)
    env.update({"PATH": f"{stub}:{os.environ['PATH']}",
                "STUB_DIR": str(tmp_path)})
    return kit, target, env


def _run(kit, env, *args):
    return subprocess.run(
        ["bash", str(kit / "reset.sh"), *args],
        capture_output=True, text=True, env=env, timeout=60)


def test_plan_names_the_boundary(tmp_path):
    kit, target, env = _kit(tmp_path)
    out = _run(kit, env, "--plan")
    assert out.returncode == 0
    assert f"target={target}" in out.stdout
    assert "due=off" in out.stdout
    assert "rm -rf target" in out.stdout
    assert (target / "runs").exists()  # the plan acts on nothing


def test_unset_cadence_never_fires(tmp_path):
    kit, target, env = _kit(tmp_path)
    out = _run(kit, env, "--due")
    assert out.returncode == 0
    assert (target / "runs").exists()
    assert "RESET-SKIP reason=off" in (kit / "reset.log").read_text()


def test_fire_tears_down_in_order_and_the_kit_survives(tmp_path):
    kit, target, env = _kit(tmp_path)
    out = _run(kit, env, "--fire")
    assert out.returncode == 0, out.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls[0].startswith("docker compose down")
    assert any(c.startswith("setup ") and f"--target {target}" in c
               for c in calls[1:])
    assert (target / "FRESH-MARKER").exists()
    assert not (target / "runs").exists()  # the old folder went entire
    assert (kit / "reset.sh").exists() and (kit / "values.env").exists()
    stamp = (kit / "last-reset.epoch").read_text().strip()
    assert stamp.isdigit()
    log = (kit / "reset.log").read_text()
    assert "RESET-FIRED" in log and "fresh-container-id" in log


def test_incomplete_kit_aborts_before_teardown(tmp_path):
    kit, target, env = _kit(tmp_path)
    (kit / "authorized_keys").unlink()
    out = _run(kit, env, "--fire")
    assert out.returncode == 1
    assert (target / "runs").exists()
    assert "RESET-ABORT" in (kit / "reset.log").read_text()
    assert not (tmp_path / "calls").exists()  # docker never ran

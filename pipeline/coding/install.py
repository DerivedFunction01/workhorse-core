#!/usr/bin/env python3
"""Provisioning install for the coding agents (D8: optional external
dependencies, never package dependencies).

Reads each agent's pin and provisioning command from the registry and
installs exactly that. An agent whose provisioning command is not yet
declared is refused by name, never guessed. Idempotent: an agent already
at its pin is reported and left alone.
"""
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coding  # noqa: E402


def installed_version(agent):
    binary = shutil.which(agent["native_bin"])
    if not binary:
        return None
    proc = subprocess.run(agent["version"]["verification"].split(),
                          capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def main(argv=None):
    apply = "--apply" in (argv or sys.argv[1:])
    reg = coding.load_registry()
    rc = 0
    for agent_id, agent in reg["agents"].items():
        pin = agent["version"]["pin"]
        current = installed_version(agent)
        if current and pin in current:
            print(f"{agent_id}: at pin {pin}, nothing to do")
            continue
        command = agent["install"]["provisioning"]["command"]
        if not command:
            print(f"{agent_id}: provisioning command not declared in the "
                  "registry; refused, not guessed")
            rc = 2
            continue
        if not apply:
            print(f"{agent_id}: would run {' '.join(command)} (pin {pin}); "
                  "pass --apply to install")
            continue
        proc = subprocess.run(command)
        if proc.returncode != 0:
            print(f"{agent_id}: install failed rc={proc.returncode}")
            rc = 1
            continue
        after = installed_version(agent)
        if not after or pin not in after:
            print(f"{agent_id}: installed but version read does not show pin "
                  f"{pin}: {after}")
            rc = 1
        else:
            print(f"{agent_id}: installed at pin {pin}")
    return rc


if __name__ == "__main__":
    sys.exit(main())

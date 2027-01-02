#!/usr/bin/env python3
"""Provisioning entry for the coding agents: a thin delegate to the
registry-driven sync in coding.py (bin/coding sync). Kept as a named
script because venue provisioning calls it by name; the sync itself,
its plant, and its pins live in the registry and the core, not here.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coding  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(prog="install")
    parser.add_argument("--apply", action="store_true",
                        help="install or repair every agent off its pin")
    apply = parser.parse_args(argv).apply
    reg = coding.load_registry()
    rc = 0
    for agent_id, state in coding.sync_agents(reg, apply=apply):
        print(f"{agent_id}: {state}")
        if state.startswith(("refused", "install failed")):
            rc = 2
    return rc


if __name__ == "__main__":
    sys.exit(main())

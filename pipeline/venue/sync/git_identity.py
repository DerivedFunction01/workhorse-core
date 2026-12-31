#!/usr/bin/env python3
"""The git identity plant: a tree the machinery forms carries
the source repo's configured identity, never whatever the
forming shell happens to hold.
The defect this cures: session
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path


def repo_identity(local_path) -> "dict | None":
    """The repo-local configured pair at local_path, or None
    when either half is not configured there. Reads the
    checkout's own config only — never the global chain —
    """
    root = Path(local_path).expanduser()
    if not (root / ".git").exists():
        return None

    def _get(key: str) -> "str | None":
        r = subprocess.run(
            ["git", "-C", str(root), "config", "--local", "--get", key],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            return None
        return r.stdout.rstrip("\n")

    name, email = _get("user.name"), _get("user.email")
    if not name or not email:
        return None
    return {"name": name, "email": email}


def plant_health(local_path) -> dict:
    """The plant's health at a checkout, as a named state:
    {"healthy": bool, "state": "healthy" |
    "identity-incomplete" | "no-checkout"}. A branch run
    refuses pre-claim on an unhealthy plant instead of
    surfacing as a transport failure after launch."""
    root = Path(local_path).expanduser() if local_path else None
    if root is None or not (root / ".git").exists():
        return {"healthy": False, "state": "no-checkout"}
    if repo_identity(local_path) is None:
        return {"healthy": False, "state": "identity-incomplete"}
    return {"healthy": True, "state": "healthy"}


def plant_payload(tree: str, name: str, email: str) -> str:
    """The session-side plant script: set both values
    repo-locally in the tree at `tree` (resolved against the
    exec's cwd, the transfer BASE idiom), read them back,
    """
    return (
        "import json, subprocess\n"
        "from pathlib import Path\n"
        f"tree = Path({tree!r})\n"
        "if not (tree / '.git').exists():\n"
        "    print(json.dumps({'planted': False, 'error': f'no .git at {tree}'}))\n"
        "    raise SystemExit(0)\n"
        "def git(*a):\n"
        "    return subprocess.run(['git', '-C', str(tree), *a], capture_output=True, text=True)\n"
        f"r1 = git('config', 'user.name', {name!r})\n"
        f"r2 = git('config', 'user.email', {email!r})\n"
        "if r1.returncode != 0 or r2.returncode != 0:\n"
        "    print(json.dumps({'planted': False, 'error': (r1.stderr + r2.stderr).strip()[-300:]}))\n"
        "    raise SystemExit(0)\n"
        "name = git('config', '--local', '--get', 'user.name').stdout.rstrip('\\n')\n"
        "email = git('config', '--local', '--get', 'user.email').stdout.rstrip('\\n')\n"
        f"ok = name == {name!r} and email == {email!r}\n"
        "print(json.dumps({'planted': ok, 'name': name, 'email': email}))\n"
    )


def parse_plant_output(stdout: str) -> "dict | None":
    """The plant's verdict from an exec's stdout: the last
    line that parses as a JSON object (the real CLI's
    preamble precedes payload output — the same production
    """
    for line in reversed(stdout.splitlines()):
        try:
            parsed = json.loads(line)
        except (ValueError, json.JSONDecodeError):
            continue
        if isinstance(parsed, dict) and "planted" in parsed:
            return parsed
    return None

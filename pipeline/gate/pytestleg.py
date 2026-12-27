#!/usr/bin/env python3
"""The pytest leg kind: builds the declared scratch
venv, resolves the suite argv against it and the
derived worker count, and verdicts on pytest's exit
code; targeting substitutes the resolved test files."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from . import venvbuild
from . import env as env_home


def _scratch_env(pkg) -> dict | None:
    """The pytest child's environment: an unset or
    /tmp-rooted caller TMPDIR pins basetemp to the
    package's var scratch; any other is respected."""
    tmpdir = env_home.get("TMPDIR")
    if tmpdir:
        resolved = os.path.abspath(tmpdir)
        if resolved != "/tmp" and not resolved.startswith(
                "/tmp" + os.sep):
            return None
    scratch = pkg.root / "var" / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    env = dict(env_home.mapping())
    env["TMPDIR"] = str(scratch)
    return env


def _suite_venv(pkg, suite: dict) -> str | None:
    """Build (or refresh) the suite's scratch venv and
    install the declaration's requirement pins; returns
    the venv python, or None when either step fails."""
    venv_dir = pkg.root / "var" / "suite-venv"
    try:
        rc = venvbuild.build_venv(venvbuild.VenvConfig(
            root=pkg.root, venv_dir=venv_dir,
            python_spec="3.12", fallback=True))
    except SystemExit:
        rc = 1
    if rc != 0:
        return None
    python = str(venv_dir / "bin" / "python")
    pins = [f"{name}{spec}" for name, spec in
            sorted(suite.get("requirements", {}).items())]
    if pins:
        uv = venvbuild.find_uv()
        install = ([uv, "pip", "install", "--python", python, *pins]
                   if uv is not None
                   else [python, "-m", "pip", "install", *pins])
        if subprocess.run(install, check=False).returncode != 0:
            return None
    return python


def run_pytest(pkg, leg: dict, targeted_files,
               repo_root: Path, workers: int, run_argv) -> int:
    """The leg's run: consume the package's `suite`
    declaration and verdict on pytest's exit code; the
    runner supplies the worker count and argv runner."""
    suite = pkg.decl.get("suite")
    if not isinstance(suite, dict) or not suite.get("argv"):
        print("pytest leg declared without a suite "
              f"declaration (package {pkg.name})")
        return 2
    if targeted_files is not None and not targeted_files:
        print("==> no tests affected by the changes")
        return 0
    python = _suite_venv(pkg, suite)
    if python is None:
        print(f"suite venv build failed (package {pkg.name})")
        return 2
    argv = [
        item.replace("{python}", python)
            .replace("{workers}", str(workers))
        for item in suite["argv"]
    ]
    if targeted_files is not None:
        rel = [str((repo_root / f).relative_to(pkg.root))
               for f in targeted_files]
        expanded: list[str] = []
        for item in argv:
            if item == "tests":
                expanded.extend(rel)
            else:
                expanded.append(item)
        argv = expanded
    return run_argv(argv, pkg.root, _scratch_env(pkg))

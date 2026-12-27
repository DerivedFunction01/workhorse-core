"""The unified test-fixture home: every fixture directory
and fixture git repo a suite creates rides this module —
creation, teardown, and the reaping of residue from runs
that died before their teardown.

One home by ruling: a test that creates a fixture repo
outside this module (a direct tempfile.mkdtemp, a bare
git init) fails the gate's fixture-home leg
(gate.fixturehome). The form follows the proven
synthetic_repo shape: the fixture lives under a root the
machinery owns and reaps, never in the ambient temp dir
at large, where nothing ever collects it.

The root is <tempdir>/fixture-home (tempfile.gettempdir,
so the standing TMPDIR discipline decides the volume),
overridable with the FIXTURE_HOME_DIR environment
variable — the home's own tests use the override to keep
their fixtures out of the shared root.

Every created directory carries an owner stamp (the
creating pid and the creation time). Each creation first
reaps stale siblings: a directory whose owner pid is
dead, or whose age exceeds a day, is removed. A run
killed mid-suite therefore leaves residue only until the
next run's first creation — the interrupted-run class is
closed by construction, the way basetemp retention
closes it for the pytest form.

Consumers in unittest suites take a directory or a repo
and register the home's own release as their cleanup:

    self.tmp = testsupport.scratch_dir("wb-diff-")
    self.addCleanup(testsupport.release, self.tmp)

Pytest consumers use synthetic_repo_at with tmp_path:

    repo = testsupport.synthetic_repo_at(tmp_path)
"""

from __future__ import annotations

import json
import sys
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
import importlib.util as _env_importlib
_env_spec = _env_importlib.spec_from_file_location(
    "pipeline_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "env.py"))
env = _env_importlib.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

_STAMP = ".fixture-owner"
_MAX_AGE_SECONDS = 24 * 60 * 60
_UNSAFE_PREFIX = re.compile(r"[^A-Za-z0-9._-]+")


def fixture_root() -> Path:
    """The home root every fixture lives under."""
    override = env.get("FIXTURE_HOME_DIR")
    if override:
        return Path(override)
    return Path(tempfile.gettempdir()) / "fixture-home"


def _stamp(path: Path) -> None:
    payload = {"pid": os.getpid(), "created": time.time()}
    (path / _STAMP).write_text(json.dumps(payload),
                               encoding="utf-8")


def _owner_dead(stamp: Path) -> bool:
    try:
        payload = json.loads(stamp.read_text(encoding="utf-8"))
        pid = int(payload["pid"])
    except (OSError, ValueError, KeyError):
        return False
    if pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def reap_stale(root: Path | None = None) -> list[Path]:
    """Remove fixture dirs whose run is gone: the owner
    pid is dead, or the dir is older than a day. Returns
    the removed paths. Live owners are never touched."""
    home = Path(root) if root is not None else fixture_root()
    removed: list[Path] = []
    if not home.is_dir():
        return removed
    now = time.time()
    for child in sorted(home.iterdir()):
        if not child.is_dir():
            continue
        stamp = child / _STAMP
        try:
            age = now - child.stat().st_mtime
            stamped = stamp.is_file()
        except OSError:
            continue
        if age > _MAX_AGE_SECONDS or (
                stamped and _owner_dead(stamp)):
            shutil.rmtree(child, ignore_errors=True)
            if not child.exists():
                removed.append(child)
    return removed


def scratch_dir(prefix: str = "scratch-",
                root: Path | None = None) -> Path:
    """A fresh fixture directory under the home root,
    owner-stamped; stale siblings are reaped first."""
    home = Path(root) if root is not None else fixture_root()
    reap_stale(home)
    home.mkdir(parents=True, exist_ok=True)
    safe = _UNSAFE_PREFIX.sub("-", prefix) or "scratch-"
    path = Path(tempfile.mkdtemp(prefix=safe, dir=str(home)))
    _stamp(path)
    return path


def release(path: Path) -> None:
    """Remove a fixture directory. Refuses any path that
    is not inside the home root — release is the home's
    teardown and reaches nothing outside it."""
    target = Path(path)
    home = fixture_root()
    resolved = target.resolve()
    if resolved != home and home not in resolved.parents \
            and not _under_override_root(resolved):
        raise ValueError(
            f"release outside the fixture home: {target}")
    shutil.rmtree(target, ignore_errors=True)


def _under_override_root(resolved: Path) -> bool:
    override = env.get("FIXTURE_HOME_DIR")
    if not override:
        return False
    root = Path(override).resolve()
    return resolved == root or root in resolved.parents


def _write_files(root: Path, files: dict[str, str]) -> None:
    for relpath, content in files.items():
        target = root / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True,
                   capture_output=True, text=True)


def synthetic_repo(prefix: str = "repo-",
                   files: dict[str, str] | None = None,
                   commit: bool = False,
                   root: Path | None = None) -> Path:
    """A fixture git repo under the home root: the files
    written, git init -b main run, a local fixture
    identity configured so the suite can commit. With
    commit=True the files are staged and committed as
    the initial commit."""
    path = scratch_dir(prefix, root=root)
    return synthetic_repo_at(path, files=files, commit=commit)


def synthetic_repo_at(root: Path,
                      files: dict[str, str] | None = None,
                      commit: bool = False) -> Path:
    """Initialize a fixture git repo at an existing
    directory — the tmp_path form: the caller owns the
    directory (pytest's basetemp reaps it), the home
    owns the repo construction."""
    path = Path(root)
    path.mkdir(parents=True, exist_ok=True)
    if files:
        _write_files(path, files)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.name", "Fixture")
    _git(path, "config", "user.email", "fixture@localhost")
    if commit and files:
        _git(path, "add", "-A")
        _git(path, "commit", "-q", "-m", "fixture")
    return path


def synthetic_bare_repo_at(root: Path) -> Path:
    """Initialize a bare fixture repo at a directory —
    the origin form: a remote the fixture repos push to
    and clone from."""
    path = Path(root)
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "--bare", "-b", "main")
    return path

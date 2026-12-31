#!/usr/bin/env python3
"""Runner foundation: repo roots, the module handles, the funnel.
Every runner leaf builds on these: REPO/RUNS (derived from this
file's location, one level deeper than bin/ was for the
monolith — the root it lands on is the same), the sync/cli.py funnel
"""

import importlib.util as _ilu
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# The paths spine (paths.py at the package root) owns the
# root derivation. It is loaded by path from this file's
# own location, and its root is the path as loaded, never
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).parent.parent.parent / "paths.py")
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

# The venue env home, loaded by the same derived-path
# form: the runner package is imported top-level, so no
# relative import reaches the venue root.
_env_spec = _ilu.spec_from_file_location(
    "pipeline_venue_env", Path(__file__).parent.parent.parent / "env.py")
env = _ilu.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

REPO = _paths.REPO
PLATFORM_ARGV = _paths.PLATFORM_ARGV
RUNS = _paths.RUNS_DIR
# The run-record store's database form (records_store):
# one SQLite file beside the file store it replaces.
RUNS_DB = RUNS.parent / "runs.db"
# The venue adapter's job manifests (plan §7 V3): adapter
# material under adapters/<venue>/jobs, never core tree.
JOBS = _paths.ADAPTER_JOBS_DIR
LOCAL_JOBS = _paths.LOCAL_ADAPTER_JOBS_DIR

sys.path.insert(0, str(REPO / "bin"))
import _load

cli = _load.sync("cli")
lease = _load.sync("lease")

# Venue identity + the unified-writer seam, single-sourced in
# the lease core's foundation (S5, plan §7 V1 / §4.15): run
# records stamp the same venue the lease records stamp, and
VENUE = lease.foundation.VENUE
staged_write = lease.foundation.staged_write
repo_registry = _load.sync("repo_registry")
transfer = _load.sync("transfer")
git_identity = _load.sync("git_identity")

# The funnel, re-exported under the names this module's consumers
# (bin/venue-lease & friends historically, the test suites) use.
colab = cli.colab
colab_bin = cli.colab_bin
colab_env = cli.colab_env
json_object_from_output = cli.json_object_from_output
TOKEN = cli.TOKEN


def mirror(op: str) -> None:
    subprocess.run([sys.executable, str(REPO / "ops" / "mirror_transient.py"), op], capture_output=True)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def epoch(value) -> "float | None":
    """A served stamp → epoch seconds, else None (a
    missing or malformed stamp is an honest unknown).
    A naive stamp reads as UTC — every stamp this
    """
    if value is None:
        return None
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()


def boot_id() -> "str | None":
    """The machine instance's boot identity, or None when
    the read fails: one boot's processes share it and a
    restart replaces it, so a run record stamped with it
    """
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip() or None
    except OSError:
        return None

"""The gap actuate's shared core: roots, constants,
the store handles and the owner/outbox readers.
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import importlib.util as _env_importlib
_env_spec = _env_importlib.spec_from_file_location(
    "pipeline_scheduling_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = _env_importlib.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

HERE = Path(__file__).resolve()
SCHED_ROOT = HERE.parents[2]  # pipeline/scheduling
PIPELINE_ROOT = HERE.parents[3]  # pipeline
REPO_ROOT = HERE.parents[4]

BODY_REF = "bodies/gap-actuate.md"
BIN_DIR = SCHED_ROOT / "bin"
SAMPLER_SEAT_CALLER = "venue-runner"
VENUE_RUN_TIMEOUT_S = 120
# A pass carries a fire budget: once spent, remaining
# candidates record as deferred for the next pass.
# GAP_ACTUATE_FIRE_BUDGET_S re-points it for tests.
PASS_FIRE_BUDGET_S = 210.0



def _env_path(name, default):
    raw = env.get(name)
    return Path(raw) if raw else default


def stores():
    return {
        "overview": _env_path(
            "GAP_ACTUATE_OVERVIEW",
            SCHED_ROOT / "state" / "gap-overview" / "overview.json",
        ),
        "state": _env_path(
            "GAP_ACTUATE_STATE_DIR", SCHED_ROOT / "state" / "gap-actuate"
        ),
        "outbox_dir": _env_path(
            "GAP_ACTUATE_OUTBOX_DIR", SCHED_ROOT / "state"
        ),
        "venue_run": _env_path(
            "GAP_ACTUATE_VENUE_RUN",
            PIPELINE_ROOT / "venue" / "bin" / "venue-run",
        ),
        "venue_var": _env_path(
            "GAP_ACTUATE_VENUE_VAR", PIPELINE_ROOT / "venue" / "var"
        ),
        "venue_runs": _env_path(
            "GAP_ACTUATE_VENUE_RUNS",
            PIPELINE_ROOT / "venue" / "results" / "runs",
        ),
        "owners": _env_path(
            "GAP_ACTUATE_OWNERS",
            SCHED_ROOT / "bodies" / "restart-reconcile-owners.yaml",
        ),
    }


# The parse intent's home for this cluster is the
# workrecord lib's util — the same seam bin/gap-overview
# binds, loaded the same way; never copied here.
import importlib.util as _importlib_util
import sys as _sys
import types as _types
from importlib.machinery import SourceFileLoader as _SourceFileLoader

_LIB_DIR = PIPELINE_ROOT / "workrecord" / "lib"
if "workrecord_lib" not in _sys.modules:
    _pkg = _types.ModuleType("workrecord_lib")
    _pkg.__path__ = [str(_LIB_DIR)]
    _sys.modules["workrecord_lib"] = _pkg
_util_spec = _importlib_util.spec_from_file_location(
    "workrecord_lib.util", str(_LIB_DIR / "util.py")
)
_util = _importlib_util.module_from_spec(_util_spec)
_sys.modules["workrecord_lib.util"] = _util
_util_spec.loader.exec_module(_util)

parse_iso = _util.parse_instant


def _load_writer():
    """The platform's unified writer, loaded by path; None standalone."""
    path = PIPELINE_ROOT / "platform" / "writer.py"
    if not path.is_file():
        return None
    spec = _importlib_util.spec_from_file_location(
        "pipeline_platform_writer", str(path)
    )
    module = _importlib_util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _routecheck():
    """routecheck loaded from the venue tree; None when it does not stand."""
    runner = PIPELINE_ROOT / "venue" / "sync" / "runner"
    if not (runner / "routecheck.py").is_file():
        return None
    if "venue_runner" not in _sys.modules:
        pkg = _types.ModuleType("venue_runner")
        pkg.__path__ = [str(runner)]
        _sys.modules["venue_runner"] = pkg
    full = "venue_runner.routecheck"
    module = _sys.modules.get(full)
    if module is not None:
        return module
    spec = _importlib_util.spec_from_file_location(
        full, str(runner / "routecheck.py")
    )
    module = _importlib_util.module_from_spec(spec)
    _sys.modules[full] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        _sys.modules.pop(full, None)
        return None
    return module


_FROZEN_BOUND = "unread"


def _frozen_bound_s():
    """FROZEN_EVIDENCE_S loaded from bin/gap-overview; None when absent."""
    global _FROZEN_BOUND
    if _FROZEN_BOUND != "unread":
        return _FROZEN_BOUND
    _FROZEN_BOUND = None
    path = BIN_DIR / "gap-overview"
    if path.is_file():
        spec = _importlib_util.spec_from_loader(
            "gap_actuate_overview_home",
            _SourceFileLoader("gap_actuate_overview_home", str(path)),
        )
        module = _importlib_util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
            bound = getattr(module, "FROZEN_EVIDENCE_S", None)
            if isinstance(bound, (int, float)):
                _FROZEN_BOUND = bound
        except Exception:
            _FROZEN_BOUND = None
    return _FROZEN_BOUND


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_owners(path):
    """(exact, namespaces, prefixes) caller routing from the owners config."""
    empty = ({}, {}, {})
    if str(SCHED_ROOT) not in _sys.path:
        _sys.path.insert(0, str(SCHED_ROOT))
    try:
        from server import registry
    except ImportError:
        return empty
    try:
        with open(path, encoding="utf-8") as fh:
            config = registry.parse_yaml(fh.read(), str(path))
    except (OSError, registry.EntryError):
        return empty
    if not isinstance(config, dict):
        return empty

    def chats(section):
        mapping = config.get(section)
        if not isinstance(mapping, dict):
            return {}
        resolved = {}
        for caller, spec in mapping.items():
            if isinstance(spec, dict) \
                    and isinstance(spec.get("chat"), str) \
                    and spec["chat"]:
                resolved[str(caller)] = spec["chat"]
        return resolved

    return chats("owners"), chats("namespaces"), chats("prefixes")


def resolve_owner(caller, owners):
    """Exact caller first, else the caller's namespace,
    else the longest dash-family prefix, else None —
    the restart-reconcile resolution order."""
    if not caller:
        return None
    exact, namespaces, prefixes = owners
    if caller in exact:
        return exact[caller]
    chat = namespaces.get(caller.split(":", 1)[0])
    if chat:
        return chat
    best = None
    for prefix, chat in prefixes.items():
        if caller.startswith(prefix):
            if best is None or len(prefix) > len(best[0]):
                best = (prefix, chat)
    return best[1] if best else None


def _load_outbox(state_dir):
    """The scheduler outbox substrate; None when absent."""
    if str(PIPELINE_ROOT) not in _sys.path:
        _sys.path.insert(0, str(PIPELINE_ROOT))
    try:
        from dispatch.ledger import Ledger
        from dispatch.outbox import Outbox
    except ImportError:
        return None
    return Outbox(state_dir, Ledger(state_dir))



"""The gap overview's shared core: roots, constants,
the store handles, the path-loaded sibling faces, and
the armed/todo primitives every measure family reads.
"""

import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
SCHED_ROOT = HERE.parents[2]  # pipeline/scheduling
PIPELINE_ROOT = HERE.parents[3]  # pipeline
REPO_ROOT = HERE.parents[4]
WS_ROOT = REPO_ROOT.parent
BIN_DIR = SCHED_ROOT / "bin"

EVIDENCE_STALE_S = 1800  # two cadences: evidence not advancing
TERMINAL_WINDOW_S = 14400  # unconsumed candidates look back 4h
LANE_LOOKBACK_S = 86400  # a caller stays a measured lane 24h past its newest run
LOCAL_TEST_EPISODE_BOUND_S = 86400  # an undispositioned episode defects at 24h
PING_ACK_BOUND_S = 3600  # four cadences: disposition posted + reconcile ping acked
RECONCILE_BODY_REF = "bodies/restart-reconcile.md"
FROZEN_EVIDENCE_S = 900  # one cadence: a non-terminal run's evidence frozen
SAMPLER_STALE_S = 900  # one cadence: a venue-state sample aged out
CONCENTRATION_TENANTS = 3  # a live session at/above this, beside an empty one, concentrates
TERMINAL_RUN_STATES = ("succeeded", "failed", "complete", "orphaned")  # settled = history


def _env_path(name, default):
    raw = os.environ.get(name)
    return Path(raw) if raw else default


def stores():
    return {
        "armed": _env_path(
            "GAP_OVERVIEW_ARMED_DIR",
            PIPELINE_ROOT / "workrecord" / "armed",
        ),
        "repos_registry": _env_path(
            "GAP_OVERVIEW_REPOS_REGISTRY",
            PIPELINE_ROOT / "workrecord" / "state" / "repos-registry.json",
        ),
        "runs": _env_path(
            "GAP_OVERVIEW_RUNS_DB",
            PIPELINE_ROOT / "venue" / "results" / "runs.db",
        ),
        "callers": _env_path(
            "GAP_OVERVIEW_CALLERS",
            PIPELINE_ROOT / "venue" / "config" / "callers.json",
        ),
        "attention_db": _env_path(
            "GAP_OVERVIEW_ATTENTION_DB",
            PIPELINE_ROOT / "workrecord" / "state" / "attention.db",
        ),
        "register_db": _env_path(
            "GAP_OVERVIEW_REGISTER_DB",
            PIPELINE_ROOT / "workrecord" / "state" / "register.db",
        ),
        "goals": _env_path(
            "GAP_OVERVIEW_GOALS",
            PIPELINE_ROOT / "workrecord" / "state" / "goals.json",
        ),
        "local_test_dispositions": _env_path(
            "GAP_OVERVIEW_LOCAL_TEST_DISPOSITIONS",
            SCHED_ROOT / "state" / "local-test-watch-dispositions.json",
        ),
        "specimen_state": _env_path(
            "GAP_OVERVIEW_SPECIMEN_STATE",
            SCHED_ROOT / "state" / "specimen-watcher" / "state.json",
        ),
        "specimen_heartbeat": _env_path(
            "GAP_OVERVIEW_SPECIMEN_HEARTBEAT",
            SCHED_ROOT / "state" / "specimen-watcher" / "heartbeat.jsonl",
        ),
        "outbox": _env_path(
            "GAP_OVERVIEW_OUTBOX", SCHED_ROOT / "state" / "outbox.json"
        ),
        "decision_journal": _env_path(
            "GAP_OVERVIEW_DECISION_JOURNAL",
            SCHED_ROOT / "state" / "decision-actuate" / "journal.json",
        ),
        "venue_var": _env_path(
            "GAP_OVERVIEW_VENUE_VAR", PIPELINE_ROOT / "venue" / "var"
        ),
        "state": _env_path(
            "GAP_OVERVIEW_STATE_DIR", SCHED_ROOT / "state" / "gap-overview"
        ),
        "boots": _env_path(
            "GAP_OVERVIEW_BOOTS", SCHED_ROOT / "state" / "serve-boots.json"
        ),
    }


# The parse intent's home for this cluster is the
# workrecord lib's util (the date-family map: scheduling
# ops bind it by derived path) — the tolerant instant
# parse lives there, never copied here. util is a package
# module (it imports its sibling paths relatively), so it
# is loaded under a synthetic package rooted at the lib
# dir, the local_test_ledger seam's form.
import importlib.util as _importlib_util
import sys as _sys
import types as _types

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

_husk_spec = _importlib_util.spec_from_file_location(
    "gap_husk", str(BIN_DIR / "gap_husk.py"))
_husk = _importlib_util.module_from_spec(_husk_spec)
_husk_spec.loader.exec_module(_husk)

_held_spec = _importlib_util.spec_from_file_location(
    "gap_held", str(BIN_DIR / "gap_held.py"))
_held = _importlib_util.module_from_spec(_held_spec)
_held_spec.loader.exec_module(_held)

_attendant_spec = _importlib_util.spec_from_file_location(
    "gap_attendant", str(BIN_DIR / "gap_attendant.py"))
_attendant = _importlib_util.module_from_spec(_attendant_spec)
_attendant_spec.loader.exec_module(_attendant)

_waiting_spec = _importlib_util.spec_from_file_location(
    "gap_waiting", str(BIN_DIR / "gap_waiting.py"))
_waiting = _importlib_util.module_from_spec(_waiting_spec)
_waiting_spec.loader.exec_module(_waiting)

_presence_spec = _importlib_util.spec_from_file_location(
    "gap_presence", str(BIN_DIR / "gap_presence.py"))
_presence = _importlib_util.module_from_spec(_presence_spec)
_presence_spec.loader.exec_module(_presence)

_goals_spec = _importlib_util.spec_from_file_location(
    "gap_goals", str(BIN_DIR / "gap_goals.py"))
_goals = _importlib_util.module_from_spec(_goals_spec)
_goals_spec.loader.exec_module(_goals)

_runs_spec = _importlib_util.spec_from_file_location(
    "gap_runs", str(BIN_DIR / "gap_runs.py"))
_runs = _importlib_util.module_from_spec(_runs_spec)
_runs_spec.loader.exec_module(_runs)


def _load_writer():
    """The pipeline platform's unified writer (contract
    15), loaded by path. None when the tree runs
    standalone, outside the mega repo."""
    path = PIPELINE_ROOT / "platform" / "writer.py"
    if not path.is_file():
        return None
    spec = _importlib_util.spec_from_file_location(
        "pipeline_platform_writer", str(path)
    )
    module = _importlib_util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def project_roots(registry_path):
    """project name -> root, from the work record's repos
    registry (keyed by repo directory name)."""
    roots = {}
    try:
        data = read_json(registry_path)
    except (OSError, json.JSONDecodeError):
        return roots
    for key, entry in (data.get("repos") or {}).items():
        root = entry.get("root")
        if not root:
            continue
        roots[key] = root
        if entry.get("project"):
            roots[entry["project"]] = root
        roots[Path(root).name] = root
    return roots


def _load_harness():
    """The workrecord harness's armed-row sync and its
    project sweep, imported in place (its lib package
    rides its own tree). None when the tree runs
    standalone, outside the mega repo."""
    root = PIPELINE_ROOT / "workrecord"
    if not (root / "lib" / "progress"
            / "attention.py").is_file():
        return None
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        from lib.progress import attention
        from lib.discovery import sweep as sweep_mod
    except Exception:
        return None
    return attention, sweep_mod


def reconcile_armed(st):
    """Reconcile the armed store against the todo files
    before the measure reads it: rows for closed,
    disarmed, or archived todos are removed, missing
    rows for armed todos are written, lapsed rows are
    refreshed (the harness's sync_all over the registry
    roots). Production form only: the pass runs it when
    the armed dir and the registry are the live stores,
    or when GAP_OVERVIEW_ARMED_RECONCILE=1 forces it;
    =0 disables it outright — fixture runs, which
    override the stores, never reconcile. Never raises:
    a reconcile failure is named in the outcome and the
    measure proceeds on the store as it stands."""
    mode = os.environ.get("GAP_OVERVIEW_ARMED_RECONCILE")
    if mode == "0":
        return {"action": "disabled"}
    if mode != "1":
        armed_default = (
            PIPELINE_ROOT / "workrecord" / "armed")
        registry_default = (
            PIPELINE_ROOT / "workrecord" / "state"
            / "repos-registry.json")
        if st["armed"].resolve() != armed_default.resolve() \
                or st["repos_registry"].resolve() \
                != registry_default.resolve():
            return {"action": "skipped",
                    "reason": "fixture stores"}
    harness = _load_harness()
    if harness is None:
        return {"action": "unavailable"}
    attention, sweep_mod = harness
    try:
        # The project set is the harness's own sweep over
        # the registry roots — the same enumeration the
        # workbench server measures from. sync_all's
        # removal leg trusts the set's completeness: a
        # project the enumeration misses would lose its
        # live rows, so the set is never hand-built from
        # the registry's root paths (a repo root need not
        # carry its plans at its top — the workrecord's
        # own plans live under its pipeline subdir, found
        # by the sweep's manifest walk).
        roots = sorted(
            set(project_roots(st["repos_registry"]).values()))
        swept = sweep_mod.sweep(roots)
        outcome = attention.sync_all(swept.projects)
    except Exception as exc:
        return {"action": "error", "error": str(exc)}
    return {"action": "reconciled",
            "projects": len(swept.projects), **outcome}


CHECKPOINT_PREFIX = "progress-checkpoint:"


def todo_measure(todo_path):
    """(status, newest progress, stop line) from a todo
    file; (None, None, None) when the file is absent.

    Progress evidence is the newest of two machine
    records the workbench itself writes into the file:
    a conforming progress-checkpoint stamp (an ISO
    instant at the head of the line) and a transition
    record (the set-status act log, one JSON object per
    line carrying its `at`). Prose checkpoints carry no
    instant and never count; a lane whose checkpoints
    stand in prose form still moves its basis by its
    transitions, so a frozen armed_at never ages a
    working row stalled on this measure's face."""
    try:
        lines = Path(todo_path).read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()
    except OSError:
        return None, None, None
    status = None
    newest = None
    stop = None
    for line in lines:
        if status is None and line.startswith("status:"):
            status = line.split(":", 1)[1].strip()
        elif line.startswith(CHECKPOINT_PREFIX):
            stamp = line[len(CHECKPOINT_PREFIX):].split("—", 1)[0].strip()
            dt = parse_iso(stamp)
            if dt and (newest is None or dt > newest):
                newest = dt
        elif line.startswith("transition:"):
            try:
                rec = json.loads(line[len("transition:"):].strip())
            except json.JSONDecodeError:
                rec = None
            if isinstance(rec, dict):
                dt = parse_iso(rec.get("at"))
                if dt and (newest is None or dt > newest):
                    newest = dt
        elif line.startswith("stop:"):
            stop = line[len("stop:"):].strip()
    return status, newest, stop


TERMINAL_TODO_STATES = ("done", "complete", "completed", "closed")



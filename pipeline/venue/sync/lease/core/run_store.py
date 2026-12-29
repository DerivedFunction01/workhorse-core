"""The lease readers' run-store seam: every run record
the lease machinery reads comes through here, from the
records layer's database wrapper."""

import importlib.util as _ilu
import sys
import types
from pathlib import Path

_paths_spec = _ilu.spec_from_file_location(
    "venue_paths",
    Path(__file__).resolve().parent.parent.parent.parent / "paths.py")
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

_foundation_spec = _ilu.spec_from_file_location(
    "lease_run_store_foundation",
    Path(__file__).resolve().parent / "foundation.py")
_foundation = _ilu.module_from_spec(_foundation_spec)
_foundation_spec.loader.exec_module(_foundation)

_STORE_MODULE = None


def _store_module():
    """The runner's records_store, loaded by path under
    a synthetic package (the venue_state leaves form)."""
    global _STORE_MODULE
    if _STORE_MODULE is not None:
        return _STORE_MODULE
    runner_dir = _paths.RUNNER_DIR
    package = types.ModuleType("lease_run_store")
    package.__path__ = [str(runner_dir)]
    sys.modules["lease_run_store"] = package
    shim = types.ModuleType("lease_run_store.foundation")
    shim.VENUE = _foundation.VENUE
    shim.epoch = _foundation.epoch
    shim.now = _foundation.stamp
    sys.modules["lease_run_store.foundation"] = shim
    spec = _ilu.spec_from_file_location(
        "lease_run_store.records_store", runner_dir / "records_store.py")
    module = _ilu.module_from_spec(spec)
    sys.modules["lease_run_store.records_store"] = module
    spec.loader.exec_module(module)
    _STORE_MODULE = module
    return module


def store(repo: Path):
    """The wrapper's Store over repo's runs database."""
    return _store_module().Store(Path(repo) / "results" / "runs.db")


def records(repo: Path) -> list:
    """Every run record in repo's store, in run-id
    order."""
    return sorted(store(repo).iter_all(),
                  key=lambda rec: str(rec.get("run_id") or ""))


def record_entries(repo: Path) -> list:
    """(record, name) pairs over the store, in run-id
    order: the name is the record's run id."""
    return [(rec, str(rec.get("run_id") or ""))
            for rec in records(repo)]


def record(repo: Path, run_id: str):
    """One run record by id from the store, or None."""
    return store(repo).read(run_id)

import importlib.util
"""Terminal-event seq assignment (F-03): concurrent
emitters draw unique, strictly increasing seqs from
the store's outbox."""

import multiprocessing as mp
import sys
import types
from datetime import datetime
from pathlib import Path

from module_loader import load_module

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "sync" / "runner"
STARTED = "2026-12-08T11:00:00+00:00"
FINISHED = "2026-12-08T12:00:00+00:00"


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


_PKG_SEQ = [0]


def _load_records(root):
    """One stub package rooted at root, its records
    module loaded from the worktree."""
    _PKG_SEQ[0] += 1
    pkg_name = f"records_seq_unit_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg_name)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg_name] = package
    foundation = types.ModuleType(f"{pkg_name}.foundation")
    foundation.REPO = root
    foundation.RUNS = root / "runs"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg_name}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    for name in ("outcome", "records_face", "records_shards",
                 "records_store", "records_share",
                 "records_history"):
        load_module(f"{pkg_name}.{name}", RUNNER / f"{name}.py",
                    register=True)
    return load_module(f"{pkg_name}.records",
                       RUNNER / "records.py", register=True)


def _rec(run_id, state="complete"):
    return {"run_id": run_id, "job": "j", "caller": "c",
            "session": "s", "venue": "colab", "state": state,
            "started_at": STARTED, "ended_at": FINISHED}


def _store_mod(records):
    return sys.modules[
        f"{records.__name__.rsplit('.', 1)[0]}.records_store"]


def _emit_child(records, prefix, count):
    for i in range(count):
        assert records.emit_terminal_event(_rec(f"{prefix}-{i}"))


def test_concurrent_emitters_unique_seqs(tmp_path):
    records = _load_records(tmp_path)
    ctx = mp.get_context("fork")
    procs = [ctx.Process(target=_emit_child,
                         args=(records, f"p{p}", 25))
             for p in range(4)]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(60)
        assert proc.exitcode == 0
    events = _store_mod(records).default_store().outbox_after(0)
    assert sorted(e["seq"] for e in events) == list(range(1, 101))


def test_emit_uses_the_store_seq(tmp_path):
    records = _load_records(tmp_path)
    first, second = _rec("r-db-1"), _rec("r-db-2", state="failed")
    assert records.emit_terminal_event(first) is True
    assert records.emit_terminal_event(second) is True
    events = _store_mod(records).default_store().outbox_after(0)
    assert [e["seq"] for e in events] == [1, 2]
    assert first["terminal_event_state"] == "complete"
    assert second["terminal_event_state"] == "failed"
    assert not records.outbox_path().exists()

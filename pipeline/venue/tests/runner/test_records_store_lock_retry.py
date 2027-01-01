import importlib.util
"""The store's lock retry: a mutation under a held
write lock lands when the holder closes; only a lock
outlasting the attempts raises."""

import sqlite3
import sys
import threading
import types
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "sync" / "runner"
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-08T11:00:00+00:00"
_PKG_SEQ = [0]


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _load_store(root):
    """One stub package rooted at root, its records_store
    module loaded from the worktree."""
    _PKG_SEQ[0] += 1
    pkg_name = f"records_lock_unit_{_PKG_SEQ[0]}"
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
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg_name}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    for name in ("records_face", "records_shards", "records_history", "records_store"):
        load_module(f"{pkg_name}.{name}", RUNNER / f"{name}.py", register=True)
    return sys.modules[f"{pkg_name}.records_store"]


def _rec(run_id="run-lock-1", state="running"):
    return {"run_id": run_id, "job": "lock-specimen", "caller": "alpha",
            "state": state, "started_at": STARTED}


def _short_connect(mod, attempts):
    real = mod.connect

    def connect(db_path, **kw):
        attempts.append(1)
        return real(db_path, busy_timeout_ms=50)

    return connect


def test_terminal_write_lands_after_the_holder_closes(tmp_path, monkeypatch):
    mod = _load_store(tmp_path)
    db = tmp_path / "runs.db"
    store = mod.Store(db, lock_attempts=8, lock_delay_s=0)
    store.append_with_outbox(_rec())
    holder = mod.connect(db)
    holder.execute("BEGIN IMMEDIATE")
    attempts = []
    monkeypatch.setattr(mod, "connect", _short_connect(mod, attempts))
    outcome = {}

    def save():
        try:
            outcome["seq"] = store.append_with_outbox(
                _rec(state="complete"), event={"kind": "terminal"})
        except Exception as exc:  # noqa: BLE001 - the specimen reads it
            outcome["error"] = exc

    thread = threading.Thread(target=save)
    thread.start()
    while len(attempts) < 3 and thread.is_alive():
        thread.join(0.05)
    holder.execute("COMMIT")
    holder.close()
    thread.join(10)
    assert "error" not in outcome
    assert store.read("run-lock-1")["state"] == "complete"
    assert len(attempts) >= 3


def test_a_lock_outlasting_the_attempts_raises(tmp_path, monkeypatch):
    mod = _load_store(tmp_path)
    db = tmp_path / "runs.db"
    store = mod.Store(db, lock_attempts=3, lock_delay_s=0)
    store.append_with_outbox(_rec())
    holder = mod.connect(db)
    holder.execute("BEGIN IMMEDIATE")
    attempts = []
    monkeypatch.setattr(mod, "connect", _short_connect(mod, attempts))
    try:
        store.append_with_outbox(_rec(state="complete"))
        raised = None
    except Exception as exc:  # noqa: BLE001 - the specimen reads it
        raised = exc
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert raised is not None and "locked" in str(raised).lower()
    assert len(attempts) == 3


class _FlakyConn:
    """A readonly connection whose executes raise a lock
    error while its budget lasts, then delegate."""

    def __init__(self, real, fails):
        self._real = real
        self._fails = fails

    def execute(self, *args, **kw):
        if self._fails > 0:
            self._fails -= 1
            raise sqlite3.OperationalError("database is locked")
        return self._real.execute(*args, **kw)

    def close(self):
        self._real.close()


def _flaky_readonly(mod, attempts, flaky_connections):
    real = mod.connect_readonly

    def connect_readonly(db_path, **kw):
        attempts.append(1)
        conn = real(db_path, busy_timeout_ms=50)
        if len(attempts) <= flaky_connections:
            return _FlakyConn(conn, fails=1)
        return conn

    return connect_readonly


def test_read_lands_after_locked_attempts(tmp_path, monkeypatch):
    mod = _load_store(tmp_path)
    db = tmp_path / "runs.db"
    store = mod.Store(db, lock_attempts=8, lock_delay_s=0)
    store.append_with_outbox(_rec())
    attempts = []
    monkeypatch.setattr(mod, "connect_readonly",
                        _flaky_readonly(mod, attempts, 2))
    rec = store.read("run-lock-1")
    assert rec["state"] == "running"
    assert len(attempts) == 3


def test_a_lock_outlasting_the_attempts_raises_on_read(tmp_path,
                                                      monkeypatch):
    mod = _load_store(tmp_path)
    db = tmp_path / "runs.db"
    store = mod.Store(db, lock_attempts=3, lock_delay_s=0)
    store.append_with_outbox(_rec())
    attempts = []
    monkeypatch.setattr(mod, "connect_readonly",
                        _flaky_readonly(mod, attempts, 99))
    try:
        store.read("run-lock-1")
        raised = None
    except Exception as exc:  # noqa: BLE001 - the specimen reads it
        raised = exc
    assert raised is not None and "locked" in str(raised).lower()
    assert len(attempts) == 3


def test_iter_all_lands_after_locked_attempts(tmp_path, monkeypatch):
    mod = _load_store(tmp_path)
    db = tmp_path / "runs.db"
    store = mod.Store(db, lock_attempts=8, lock_delay_s=0)
    store.append_with_outbox(_rec())
    attempts = []
    monkeypatch.setattr(mod, "connect_readonly",
                        _flaky_readonly(mod, attempts, 2))
    recs = list(store.iter_all())
    assert [r["run_id"] for r in recs] == ["run-lock-1"]
    assert len(attempts) == 3


def test_iter_all_lock_outlasting_the_attempts_raises(tmp_path,
                                                      monkeypatch):
    mod = _load_store(tmp_path)
    db = tmp_path / "runs.db"
    store = mod.Store(db, lock_attempts=3, lock_delay_s=0)
    store.append_with_outbox(_rec())
    attempts = []
    monkeypatch.setattr(mod, "connect_readonly",
                        _flaky_readonly(mod, attempts, 99))
    try:
        list(store.iter_all())
        raised = None
    except Exception as exc:  # noqa: BLE001 - the specimen reads it
        raised = exc
    assert raised is not None and "locked" in str(raised).lower()
    assert len(attempts) == 3


class _LateFlakyConn:
    """A readonly connection that answers its first execute
    and raises a lock error on the second, mid-scan."""

    def __init__(self, real):
        self._real = real
        self._seen = 0

    def execute(self, *args, **kw):
        self._seen += 1
        if self._seen == 2:
            raise sqlite3.OperationalError("database is locked")
        return self._real.execute(*args, **kw)

    def close(self):
        self._real.close()


def test_iter_all_mid_scan_lock_restarts_the_scan(tmp_path,
                                                  monkeypatch):
    mod = _load_store(tmp_path)
    db = tmp_path / "runs.db"
    store = mod.Store(db, lock_attempts=4, lock_delay_s=0)
    store.append_with_outbox(_rec("run-lock-1"))
    store.append_with_outbox(_rec("run-lock-2"))
    real = mod.connect_readonly
    calls = []

    def connect_readonly(db_path, **kw):
        calls.append(1)
        conn = real(db_path, busy_timeout_ms=50)
        return _LateFlakyConn(conn) if len(calls) == 1 else conn

    monkeypatch.setattr(mod, "connect_readonly", connect_readonly)
    recs = list(store.iter_all())
    assert [r["run_id"] for r in recs] == ["run-lock-1", "run-lock-2"]
    assert len(calls) == 2

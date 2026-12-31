"""Stall-cure step 4: the run record's progress counter
and freshness stamps (records.py), and the UNKNOWN
decision rule (unknown_settle.py).

All fixtures are fabricated records for fictional jobs —
no live record is ever an input. The record store is a
tmp dir behind a stub foundation, in the suites' standing
form; the UNKNOWN battery drives settle_unknown over
hand-built records at hand-set epochs: first sight spares
one window, advancing evidence clears, the first deadline
extends once with a stamped new deadline, and the second
deadline dead-letters — no record waits a third window.
"""

import importlib.util
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module

import pytest  # noqa: E402

T0 = 1_800_000_000.0


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _iso(at_epoch):
    return datetime.fromtimestamp(at_epoch, tz=timezone.utc).isoformat()


def _load(tmp_path):
    package = types.ModuleType("runner_us_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_us_unit"] = package
    foundation = types.ModuleType("runner_us_unit.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = tmp_path / "runs"
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.VENUE = "local"
    foundation.now = lambda: _iso(T0)
    foundation.epoch = lambda value: (
        datetime.fromisoformat(str(value)).timestamp()
        if value
        else None
    )
    foundation.staged_write = lambda path, payload: Path(path).write_bytes(
        payload if isinstance(payload, bytes) else payload.encode()
    )
    sys.modules["runner_us_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    outcome = types.ModuleType("runner_us_unit.outcome")
    outcome.classify_outcome = lambda rec: None
    # records_face imports TERMINAL_STATES from outcome since
    # the decomposition; the stub carries the real constant.
    _outcome_spec = importlib.util.spec_from_file_location(
        "runner_us_outcome_real", str(REPO / "sync" / "runner" / "outcome.py")
    )
    _outcome_real = importlib.util.module_from_spec(_outcome_spec)
    _outcome_spec.loader.exec_module(_outcome_real)
    outcome.TERMINAL_STATES = _outcome_real.TERMINAL_STATES
    sys.modules["runner_us_unit.outcome"] = outcome
    records = load_module(
        "runner_us_unit.records", REPO / "sync" / "runner" / "records.py", register=True
    )
    unknown = load_module(
        "runner_us_unit.unknown_settle",
        REPO / "sync" / "runner" / "unknown_settle.py",
        register=True,
    )
    return records, unknown


def _rec(**extra):
    rec = {
        "run_id": "widget-check-20260101T000000Z",
        "job": "widget-check",
        "state": "running",
        "started_at": _iso(T0 - 3600),
        "last_evidence_at": _iso(T0 - 60),
    }
    rec.update(extra)
    return rec


# --- records: progress counter and freshness stamps ---


def test_prepare_stamps_progress_and_freshness(tmp_path):
    records, _ = _load(tmp_path)
    rec = _rec(last_checkpoint_units=5)
    records.save_record(rec)
    assert rec["progress_units"] == 5
    assert rec["progress_at"] == rec["last_evidence_at"]
    assert rec["observed_at"] == _iso(T0)
    assert rec["source_event_at"] == rec["last_evidence_at"]


def test_progress_counter_is_monotonic_across_saves(tmp_path):
    records, _ = _load(tmp_path)
    rec = _rec(last_checkpoint_units=5)
    records.save_record(rec)
    rec["last_checkpoint_units"] = 3
    records.save_record(rec)
    assert rec["progress_units"] == 5
    rec["last_checkpoint_units"] = 9
    records.save_record(rec)
    assert rec["progress_units"] == 9


def test_progress_units_reader_and_stamp_progress(tmp_path):
    records, _ = _load(tmp_path)
    assert records.progress_units({}) is None
    assert records.progress_units({"last_checkpoint_units": 4}) == 4
    assert records.progress_units({"progress_units": 6, "last_checkpoint_units": 4}) == 6
    rec = {}
    assert records.stamp_progress(rec, 3, at=_iso(T0)) is True
    assert rec["progress_units"] == 3 and rec["progress_at"] == _iso(T0)
    assert records.stamp_progress(rec, 3) is False
    assert records.stamp_progress(rec, 2) is False
    assert records.stamp_progress(rec, "many") is False
    assert records.stamp_progress(rec, 8) is True


def test_legacy_record_without_progress_reads_none(tmp_path):
    records, _ = _load(tmp_path)
    rec = _rec()
    records.save_record(rec)
    assert "progress_units" not in rec
    assert records.progress_units(rec) is None
    assert rec["source_event_at"] == rec["last_evidence_at"]


# --- unknown_settle: the decision windows ---


def test_unknown_first_sight_spares_one_window(tmp_path):
    _, unknown = _load(tmp_path)
    rec = _rec()
    decision = unknown.settle_unknown(rec, at_epoch=T0, save=lambda r: None)
    assert decision["action"] == "spare" and decision["window"] == 1
    assert rec["unknown_since"] == _iso(T0)
    assert rec["unknown_windows"] == 0
    assert rec["unknown_deadline"] == _iso(T0 + 900)


def test_unknown_inside_the_window_keeps_sparing(tmp_path):
    _, unknown = _load(tmp_path)
    rec = _rec(unknown_since=_iso(T0), unknown_windows=0)
    decision = unknown.settle_unknown(rec, at_epoch=T0 + 600, save=lambda r: None)
    assert decision["action"] == "spare"
    assert rec["unknown_windows"] == 0 and "unknown_extended_at" not in rec


def test_unknown_advancing_evidence_clears(tmp_path):
    _, unknown = _load(tmp_path)
    rec = _rec(unknown_since=_iso(T0), unknown_windows=0)
    decision = unknown.settle_unknown(
        rec, at_epoch=T0 + 100, evidence_advanced=True, save=lambda r: None
    )
    assert decision["action"] == "clear"
    assert "unknown_since" not in rec and "unknown_windows" not in rec
    assert rec["unknown_cleared_at"] == _iso(T0 + 100)


def test_unknown_first_deadline_extends_once_with_a_new_deadline(tmp_path):
    _, unknown = _load(tmp_path)
    rec = _rec(unknown_since=_iso(T0), unknown_windows=0)
    decision = unknown.settle_unknown(rec, at_epoch=T0 + 901, save=lambda r: None)
    assert decision["action"] == "extend"
    assert rec["unknown_windows"] == 1
    assert rec["unknown_extended_at"] == _iso(T0 + 901)
    assert rec["unknown_deadline"] == _iso(T0 + 901 + 900)
    # Inside the extension the rule spares again — the
    # extension is a window, not an instant verdict.
    decision = unknown.settle_unknown(rec, at_epoch=T0 + 1200, save=lambda r: None)
    assert decision["action"] == "spare" and rec["unknown_windows"] == 1


def test_unknown_second_deadline_dead_letters(tmp_path):
    _, unknown = _load(tmp_path)
    rec = _rec(
        unknown_since=_iso(T0),
        unknown_windows=1,
        unknown_extended_at=_iso(T0 + 901),
    )
    marks = []

    def fake_mark(r, state, **fields):
        marks.append((state, fields))
        r.update(state=state, **fields)

    decision = unknown.settle_unknown(rec, at_epoch=T0 + 901 + 901, mark=fake_mark)
    assert decision["action"] == "dead-letter"
    assert len(marks) == 1
    state, fields = marks[0]
    assert state == "orphaned"
    assert fields["verdict"] == "UNKNOWN_DEAD_LETTER"
    assert fields["unknown_windows"] == 2
    assert fields["dead_lettered_at"] == _iso(T0 + 1802)
    assert "--resume" in fields["error"]


def test_unknown_terminal_record_decides_nothing(tmp_path):
    _, unknown = _load(tmp_path)
    rec = _rec(state="complete", unknown_since=_iso(T0))
    decision = unknown.settle_unknown(rec, at_epoch=T0 + 99999, save=lambda r: None)
    assert decision["action"] == "none"

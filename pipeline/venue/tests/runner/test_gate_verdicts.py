import importlib.util
"""Gate verdict reuse (gate_verdicts): the verb surface
over the run-record store.

Pins: a verdict is reusable only from a terminal record
whose stamp matches (tree sha, check form) exactly — the
form as a set, so path order never splits a key; the
newest stamp wins; an invalidated or non-terminal stamp
is never served; stamp refuses an unkeyed or non-integer
verdict; the store forms round-trip through records.py
(lookup finds what stamp + save planted, invalidate
retires it, list names what stands). All fixtures are
fabricated records for fictional jobs — no live record
is ever an input. The record store is a tmp dir behind
a stub foundation, in the suites' standing form.
"""

import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

T0 = 1_800_000_000.0
CLOCK = [T0]

TREE_A = "a" * 40
TREE_B = "b" * 40
FORM = ["pkg/mod_a", "tests/test_a.py"]


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _iso(at_epoch):
    return datetime.fromtimestamp(at_epoch, tz=timezone.utc).isoformat()


def _load(tmp_path):
    package = types.ModuleType("runner_gv_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_gv_unit"] = package
    foundation = types.ModuleType("runner_gv_unit.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = tmp_path / "runs"
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.VENUE = "local"
    foundation.now = lambda: _iso(CLOCK[0])
    foundation.epoch = lambda value: (
        datetime.fromisoformat(str(value)).timestamp() if value else None
    )
    foundation.staged_write = lambda path, payload: Path(path).write_bytes(
        payload if isinstance(payload, bytes) else payload.encode()
    )
    sys.modules["runner_gv_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    outcome = types.ModuleType("runner_gv_unit.outcome")
    outcome.classify_outcome = lambda rec: None
    outcome.TERMINAL_STATES = ("complete", "failed", "orphaned")
    sys.modules["runner_gv_unit.outcome"] = outcome
    records = load_module(
        "runner_gv_unit.records", REPO / "sync" / "runner" / "records.py", register=True
    )
    verdicts = load_module(
        "runner_gv_unit.gate_verdicts",
        REPO / "sync" / "runner" / "gate_verdicts.py",
        register=True,
    )
    return records, verdicts


def _rec(run_id, *, state="complete", tree=TREE_A, form=FORM, rc=0, gv=None):
    rec = {"run_id": run_id, "job": "widget-gate", "state": state}
    if gv is not None:
        gv.stamp_verdict(rec, tree_sha=tree, check_form=form, check_rc=rc)
    return rec


def test_key_normalizes_form_as_a_set(tmp_path):
    _records, gv = _load(tmp_path)
    assert gv.verdict_key(TREE_A, ["b.py", "a.py"]) == gv.verdict_key(TREE_A, ["a.py", "b.py", "a.py"])
    assert gv.verdict_key("", FORM) == ""
    assert gv.verdict_key(TREE_A, []) == ""


def test_lookup_serves_only_terminal_matching_uninvalidated(tmp_path):
    _records, gv = _load(tmp_path)
    good = _rec("run-good", gv=gv)
    running = _rec("run-live", state="running", gv=gv)
    other_tree = _rec("run-other", tree=TREE_B, gv=gv)
    dead = _rec("run-dead", gv=gv)
    gv.invalidate_verdict(dead, reason="substrate defect")
    hit = gv.lookup_verdict([running, other_tree, dead, good], tree_sha=TREE_A, check_form=FORM)
    assert hit is not None
    assert hit["source_run_id"] == "run-good"
    assert hit["check_rc"] == 0
    assert gv.lookup_verdict([running, other_tree, dead], tree_sha=TREE_A, check_form=FORM) is None
    assert gv.lookup_verdict([good], tree_sha=TREE_A, check_form=["pkg/other"]) is None


def test_lookup_newest_stamp_wins(tmp_path):
    _records, gv = _load(tmp_path)
    first = _rec("run-first", rc=2, gv=gv)
    CLOCK[0] = T0 + 60
    second = _rec("run-second", rc=0, gv=gv)
    hit = gv.lookup_verdict([first, second], tree_sha=TREE_A, check_form=list(reversed(FORM)))
    assert hit["source_run_id"] == "run-second"
    assert hit["check_rc"] == 0


def test_stamp_refuses_unkeyed_and_non_integer(tmp_path):
    _records, gv = _load(tmp_path)
    rec = {"run_id": "run-x", "state": "complete"}
    assert gv.stamp_verdict(rec, tree_sha="", check_form=FORM, check_rc=0) is None
    assert gv.stamp_verdict(rec, tree_sha=TREE_A, check_form=FORM, check_rc="red") is None
    assert "gate_verdict" not in rec
    assert gv.invalidate_verdict(rec, reason="nothing stands") is False


def test_store_round_trip_lookup_invalidate_list(tmp_path):
    records, gv = _load(tmp_path)
    rec = _rec("run-stored", gv=gv)
    records.save_record(rec)
    hit = gv.store_lookup_verdict(tree_sha=TREE_A, check_form=FORM)
    assert hit is not None and hit["source_run_id"] == "run-stored"
    assert [v["key"] for v in gv.store_list_verdicts()] == [hit["key"]]
    assert gv.store_invalidate_verdict(tree_sha=TREE_A, check_form=FORM, reason="mis-composed tree") is True
    assert gv.store_lookup_verdict(tree_sha=TREE_A, check_form=FORM) is None
    assert gv.store_list_verdicts() == []
    assert gv.store_invalidate_verdict(tree_sha=TREE_A, check_form=FORM, reason="again") is False

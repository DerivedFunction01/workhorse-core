import importlib.util
"""Placement face: the route-check verdict on the run
record at birth, and the refused fire's store.

The defect: placement validation consumed only its
refusal half. A proceeding fire's verdict was computed
and dropped entire — the record carried session_pin and
pin_resolved and no verdict field, so a fire's session
choice could not be verified against the fleet at fire
time — and a refused fire minted no record at all, so
its verdict lived only in the invoking shell's output.

The pins below, over fabricated ground truth in the
routecheck suite's form: a pinned fire that proceeds
stamps a block carrying the form, the named target, the
verdict entire (value and evidence) and the resolved
session, completed by bind_session with the session the
fire bound; a pinned refusal writes its face to the
refusal store beside the records (the fire's identity,
the verdict entire, the refusal line as printed) and
mints no record; an unnamed fire's block records the
unnamed form and states that no leg ran, never a
fabricated verdict; a record carrying no block (the
pre-cure shape) reads entire through the bind. These
drive placement.py against a stub foundation, in the
test_launch_placement_pin form.
"""

import json
import os
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

from datetime import datetime, timezone  # noqa: E402

NOW = 1_800_000_000.0


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _staged_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def _epoch(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()


def load_placement():
    package = types.ModuleType("runner_placement_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_placement_unit"] = package
    foundation = types.ModuleType("runner_placement_unit.foundation")
    foundation.RUNS = Path("/fixture-runs")
    foundation.VENUE = Path("/fixture-venue")
    foundation.epoch = _epoch
    foundation.now = lambda: "2026-12-09T00:00:00+00:00"
    foundation.staged_write = _staged_write
    sys.modules["runner_placement_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_placement_unit.routecheck", REPO / "sync" / "runner" / "routecheck.py", register=True)
    return load_module("runner_placement_unit.placement", REPO / "sync" / "runner" / "placement.py", register=True)


def _roots(tmp_path):
    var = tmp_path / "var"
    runs = tmp_path / "runs"
    var.mkdir()
    runs.mkdir()
    foundation = sys.modules.get("runner_placement_unit.foundation")
    if foundation is not None:
        foundation.RUNS_DB = tmp_path / "runs.db"
    store_mod = sys.modules.get("runner_placement_unit.records_store")
    if store_mod is not None and not hasattr(store_mod, "backend"):
        sys.modules.pop("runner_placement_unit.records_store", None)
    return var, runs


def _liveness(var, name, payload, age_s=0):
    p = var / f"liveness-{name}.json"
    p.write_text(json.dumps(payload))
    stamp = NOW - age_s
    os.utime(p, (stamp, stamp))


def test_pinned_proceeding_fire_stamps_the_block_with_its_verdict(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-alpha", {"open": {}}, age_s=60)
    block, refusal = placement.fire_face("sess-alpha", var_dir=var, runs_dir=runs, now_epoch=NOW)
    assert refusal is None
    assert block["form"] == "pinned"
    assert block["target"] == "sess-alpha"
    assert block["verdict"] == "OK"
    assert block["evidence"]  # the evidence the verdict read, in its own terms
    assert block["resolved"] == "sess-alpha"
    assert block["session"] is None  # bound later, by bind_session
    rec = {"run_id": "job-x-20261209T000000Z", "placement": block}
    bound = placement.bind_session(rec, "sess-alpha")
    assert bound == "sess-alpha"
    assert rec["session"] == "sess-alpha"
    assert rec["placement"]["session"] == "sess-alpha"


def test_pinned_block_names_the_resolved_generation(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-gamma", {"open": {}}, age_s=7200)  # frozen at the rename
    _liveness(var, "sess-gamma-r1000000001", {"open": {}}, age_s=30)
    block, refusal = placement.fire_face("sess-gamma", var_dir=var, runs_dir=runs, now_epoch=NOW)
    assert refusal is None
    assert block["target"] == "sess-gamma"
    assert block["resolved"] == "sess-gamma-r1000000001"
    assert block["verdict"] == "OK"


def test_pinned_refusal_writes_the_refusals_face_and_mints_no_record(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {"pulse-failing": {"since": "2026-12-08T01:49:40Z", "detail": "unreachable"}}})
    _liveness(var, "sess-alpha", {"open": {}}, age_s=30)
    block, refusal = placement.fire_face("sess-main", var_dir=var, runs_dir=runs, now_epoch=NOW)
    assert refusal is not None and "STALE" in refusal
    assert "live alternative: sess-alpha" in refusal
    before = sorted(p.name for p in runs.glob("*.json"))
    path = placement.record_refusal(block, refusal, job="job-x", caller="caller-y", runs_dir=runs)
    assert path.parent == runs / "refusals"
    entry = json.loads(path.read_text())
    assert entry["kind"] == "placement-refusal"
    assert entry["job"] == "job-x" and entry["caller"] == "caller-y"
    assert entry["target"] == "sess-main"
    assert entry["verdict"] == "STALE"
    assert "pulse-failing" in entry["evidence"]
    assert entry["resolved"] == "sess-main"
    assert entry["refusal"] == refusal  # the line as printed, preserved
    assert entry["at"]
    # No run record minted: the runs root gains no file,
    # and the refusal file never stands among the record
    assert sorted(p.name for p in runs.glob("*.json")) == before


def test_unnamed_fire_block_records_the_unnamed_form(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    block, refusal = placement.fire_face(None, var_dir=var, runs_dir=runs, now_epoch=NOW)
    assert refusal is None
    assert block["form"] == "unnamed"
    assert block["target"] is None
    assert block["verdict"] is None  # no leg ran; no verdict is fabricated
    assert "no placement leg ran" in block["evidence"]
    assert block["resolved"] is None
    rec = {"run_id": "job-x-20261209T000000Z", "placement": block}
    placement.bind_session(rec, "generated-name-7")
    assert rec["placement"]["session"] == "generated-name-7"
    assert rec["session"] == "generated-name-7"


def test_record_without_a_placement_block_reads_entire():
    # The old shape: a record born before the block takes
    # the bind's session stamp alone — no block is
    placement = load_placement()
    rec = {"run_id": "job-x-20261209T000000Z", "job": "job-x", "state": "complete", "session_pin": "sess-alpha"}
    before = json.loads(json.dumps(rec))
    placement.bind_session(rec, "sess-alpha")
    assert rec["session"] == "sess-alpha"
    assert "placement" not in rec
    assert set(rec) == set(before) | {"session"}


# --- Power-of-two-choices and expiring pins (Step 6) ---
# All names below are fictional: no real session, job,


def _run_rec(runs, run_id, session, job="job-x"):
    stamp = datetime.fromtimestamp(NOW, timezone.utc).isoformat()
    store_mod = sys.modules.get("runner_placement_unit.records_store")
    if store_mod is None or not hasattr(store_mod, "Store"):
        sys.modules.pop("runner_placement_unit.records_store", None)
        store_mod = load_module(
            "runner_placement_unit.records_store",
            REPO / "sync" / "runner" / "records_store.py", register=True)
    store = store_mod.Store(runs.parent / "runs.db")
    store.append_with_outbox({"run_id": run_id, "session": session,
                              "state": "running", "job": job,
                              "started_at": stamp,
                              "last_evidence_at": stamp})


def test_choose_face_places_on_the_less_loaded_session(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-one", {"open": {}}, age_s=30)
    _liveness(var, "sess-two", {"open": {}}, age_s=30)
    for i in range(3):
        _run_rec(runs, f"job-{i}", "sess-one")
    block = placement.choose_face(var_dir=var, runs_dir=runs, now_epoch=NOW)
    assert block["form"] == "p2c"
    assert block["resolved"] == "sess-two"
    assert block["choice"]["loads"] == {"sess-one": 3, "sess-two": 0}
    assert block["session"] is None  # bound later, by bind_session
    rec = {"run_id": "job-x-20261209T000000Z", "placement": block}
    placement.bind_session(rec, "sess-two")
    assert rec["placement"]["session"] == "sess-two"


def test_choose_face_with_no_eligible_session_fabricates_nothing(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    block = placement.choose_face(var_dir=var, runs_dir=runs, now_epoch=NOW)
    assert block["form"] == "p2c"
    assert block["resolved"] is None and block["choice"] is None
    assert "no eligible session" in block["evidence"]


def test_expired_pin_is_ignored_onto_the_p2c_choice(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-pinned", {"open": {}}, age_s=30)
    _liveness(var, "sess-free", {"open": {}}, age_s=30)
    for i in range(4):
        _run_rec(runs, f"job-{i}", "sess-pinned")
    pin = {"target": "sess-pinned", "reason": "warm cache",
           "expires_at": NOW - 10}  # already expired at fire time
    block, refusal = placement.fire_face(None, var_dir=var, runs_dir=runs,
                                         now_epoch=NOW, pin=pin)
    assert refusal is None
    assert block["form"] == "p2c"  # the pin did not govern the placement
    assert block["resolved"] == "sess-free"
    assert block["pin"]["status"] == "expired-ignored"
    assert block["pin"]["target"] == "sess-pinned"
    assert "expired" in block["evidence"] and "ignored" in block["evidence"]


def test_pin_missing_its_reason_is_ignored(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-pinned", {"open": {}}, age_s=30)
    _liveness(var, "sess-free", {"open": {}}, age_s=30)
    for i in range(4):
        _run_rec(runs, f"job-{i}", "sess-pinned")
    pin = {"target": "sess-pinned", "expires_at": NOW + 3600}  # no reason
    block, _refusal = placement.fire_face(None, var_dir=var, runs_dir=runs,
                                          now_epoch=NOW, pin=pin)
    assert block["form"] == "p2c"
    assert block["resolved"] == "sess-free"
    assert block["pin"]["status"] == "invalid-ignored"
    assert "missing reason" in block["evidence"]


def test_unexpired_complete_pin_is_honored_with_its_face(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-pinned", {"open": {}}, age_s=30)
    pin = {"target": "sess-pinned", "reason": "warm cache",
           "expires_at": NOW + 3600}
    block, refusal = placement.fire_face(None, var_dir=var, runs_dir=runs,
                                         now_epoch=NOW, pin=pin)
    assert refusal is None
    assert block["form"] == "pinned"
    assert block["target"] == "sess-pinned"
    assert block["verdict"] == "OK"
    assert block["pin"] == {"target": "sess-pinned", "reason": "warm cache",
                            "expires_at": NOW + 3600, "status": "honored"}


def test_honored_pin_still_refuses_on_a_stale_target(tmp_path):
    # A valid pin is an exception to the choice, never to
    # the route-check refusal: STALE still refuses, and
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-pinned", {"open": {"pulse-failing": {
        "since": "2026-12-08T01:49:40Z", "detail": "unreachable"}}})
    _liveness(var, "sess-free", {"open": {}}, age_s=30)
    pin = {"target": "sess-pinned", "reason": "warm cache",
           "expires_at": NOW + 3600}
    block, refusal = placement.fire_face(None, var_dir=var, runs_dir=runs,
                                         now_epoch=NOW, pin=pin)
    assert block["pin"]["status"] == "honored"
    assert refusal is not None and "STALE" in refusal
    assert "live alternative: sess-free" in refusal

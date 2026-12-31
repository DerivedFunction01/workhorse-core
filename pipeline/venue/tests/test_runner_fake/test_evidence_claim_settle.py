import importlib.util
"""Consolidation C1/C2 fixture specimens: the evidence
face's stamps and shared freshness/terminal-face read,
and the claim-to-advance binding.

All fixtures are fabricated records for fictional jobs
in a tmp record store behind a stub foundation — no
live record, live venue, or live scheduler state is
ever an input. The specimens replay the register's
Dec 13 records in fixture form:

- T203731Z: read as a launch death on a frozen record
  face; it had completed venue-side. The starting
  settle must settle it from the checkpoint terminal
  face, never as a launch death.
- T143046Z: written off on an evidence face frozen for
  hours while its session read live. The UNKNOWN
  settle must not dead-letter a record whose evidence
  face is fresh at the deadline.
- T182537Z: born 48 s before a VM boot, claimant dead,
  no session ever assigned. Past its launch-confirmation
  deadline the claim self-terminalizes dispatch-blocked.
- The .claim-81792 stillborn claim: a claim sidecar
  frozen at claiming with no claimant pid ever stamped;
  the closing pass names and removes it.
"""

import json
import os
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

T0 = 1_800_000_000.0


def _iso(at_epoch):
    return datetime.fromtimestamp(at_epoch, tz=timezone.utc).isoformat()


def _evict(pkg):
    for name in [k for k in sys.modules if k == pkg or k.startswith(pkg + ".")]:
        del sys.modules[name]


def _foundation(pkg, tmp_path, venue="colab"):
    foundation = types.ModuleType(f"{pkg}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = tmp_path / "runs"
    foundation.VENUE = venue
    foundation.now = lambda: _iso(T0)
    foundation.epoch = lambda v: (
        datetime.fromisoformat(str(v)).timestamp() if v else None)
    foundation.boot_id = lambda: "fixture-boot"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    return foundation


def _package(pkg, tmp_path, venue="colab"):
    _evict(pkg)
    package = types.ModuleType(pkg)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[pkg] = package
    _foundation(pkg, tmp_path, venue)
    outcome = types.ModuleType(f"{pkg}.outcome")
    outcome.classify_outcome = lambda rec: None
    # records_face imports TERMINAL_STATES from outcome since
    # the decomposition; the stub carries the real constant.
    _outcome_spec = importlib.util.spec_from_file_location(
        "evidence_outcome_real", str(REPO / "sync" / "runner" / "outcome.py")
    )
    _outcome_real = importlib.util.module_from_spec(_outcome_spec)
    _outcome_spec.loader.exec_module(_outcome_real)
    outcome.TERMINAL_STATES = _outcome_real.TERMINAL_STATES
    sys.modules[f"{pkg}.outcome"] = outcome
    return load_module(f"{pkg}.records", REPO / "sync" / "runner" / "records.py",
                       register=True)


def _reaped_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


# --- the evidence face -------------------------------------------------


def test_save_stamps_the_evidence_face(tmp_path):
    records = _package("runner_c1_records", tmp_path)
    rec = {"run_id": "fixture-face-20260101T000000Z", "job": "fixture-face",
           "venue": "colab", "state": "running", "started_at": _iso(T0 - 60)}
    records.write_record(rec, tmp_path / "runs")
    on_disk = records.load_run_record(rec["run_id"])
    assert on_disk["evidence_sampled_at"] == on_disk["observed_at"]
    assert on_disk["evidence_source_at"] == _iso(T0 - 60)
    assert on_disk["evidence_leg"] == "record-write"
    records.stamp_evidence(on_disk, "checkpoint", source_at=_iso(T0 - 30))
    assert on_disk["evidence_leg"] == "checkpoint"
    face = records.evidence_face(on_disk, at_epoch=T0)
    assert face["leg"] == "checkpoint" and face["age_s"] == 30.0 and face["fresh"]


def test_evidence_face_freshness_prices_the_venue_clock(tmp_path):
    records = _package("runner_c1_fresh", tmp_path)
    base = {"run_id": "x", "job": "j", "state": "running",
            "started_at": _iso(T0 - 1000), "evidence_source_at": _iso(T0 - 1000)}
    # 1,000 s old: stale on the ephemeral clock (900 s),
    # fresh on the persistent clock (1,800 s).
    assert not records.evidence_face({**base, "venue": "colab"}, at_epoch=T0)["fresh"]
    assert records.evidence_face({**base, "venue": "local"}, at_epoch=T0)["fresh"]
    assert records.venue_write_off_s("colab") == 900
    assert records.venue_write_off_s("local") == 1800


def test_checkpoint_terminal_face_shapes(tmp_path):
    records = _package("runner_c1_face", tmp_path)
    face = records.checkpoint_terminal_face({"checkpoint": {"exit_code": 0}})
    assert face["state"] == "complete" and face["exit_code"] == 0
    face = records.checkpoint_terminal_face({"checkpoint": {"exit_code": 7}})
    assert face["state"] == "failed" and face["exit_code"] == 7
    assert records.checkpoint_terminal_face({"checkpoint": {"completed_units": 3}}) is None
    assert records.checkpoint_terminal_face(None) is None


# --- T203731Z: the starting settle reads the terminal face first -------


def _load_starting_settle(pkg, tmp_path):
    records = _package(pkg, tmp_path)
    driver_face = types.ModuleType(f"{pkg}.driver_face")
    driver_face.driver_face = lambda rec: {"reading": "dead"}
    sys.modules[f"{pkg}.driver_face"] = driver_face
    settle = load_module(f"{pkg}.starting_settle",
                         REPO / "sync" / "runner" / "starting_settle.py",
                         register=True)
    return records, settle


def test_starting_settle_prefers_the_checkpoint_terminal_face(tmp_path, monkeypatch):
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "var"))
    records, settle = _load_starting_settle("runner_c1_starting", tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    rec = {"run_id": "fixture-census-20260101T203731Z", "job": "fixture-census",
           "venue": "colab", "state": "starting", "started_at": old,
           "launch_phase": "uploaded"}
    finding = settle._colab_starting_launch_test(
        rec, terminal_state={"checkpoint": {"exit_code": 0, "completed_units": 9}})
    assert finding is not None and "checkpoint terminal face" in finding["action"]
    assert rec["state"] == "complete" and rec["exit_code"] == 0
    assert rec["venue_terminal_face"]["leg"] == "checkpoint"


def test_starting_settle_without_a_terminal_face_still_settles_stale(tmp_path, monkeypatch):
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "var"))
    records, settle = _load_starting_settle("runner_c1_starting2", tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    rec = {"run_id": "fixture-stale-20260101T000000Z", "job": "fixture-stale",
           "venue": "colab", "state": "starting", "started_at": old,
           "launch_phase": "uploaded"}
    finding = settle._colab_starting_launch_test(rec)
    assert finding is not None and "launch-lost" in finding["action"]
    assert rec["state"] == "failed" and rec["launch_lost"] is True


# --- T143046Z: the UNKNOWN settle's shared-read guards ------------------


def _load_unknown(pkg, tmp_path):
    records = _package(pkg, tmp_path)
    unknown = load_module(f"{pkg}.unknown_settle",
                          REPO / "sync" / "runner" / "unknown_settle.py",
                          register=True)
    return records, unknown


def _unknown_rec(**over):
    rec = {"run_id": "fixture-pricing-20260101T143046Z", "job": "fixture-pricing",
           "venue": "colab", "state": "polling", "started_at": _iso(T0 - 7200),
           "unknown_since": _iso(T0), "unknown_windows": 1,
           "unknown_extended_at": _iso(T0 + 901),
           "last_evidence_at": _iso(T0 - 3600)}
    rec.update(over)
    return rec


def test_unknown_dead_letter_bars_a_fresh_evidence_face(tmp_path):
    records, unknown = _load_unknown("runner_c1_unknown", tmp_path)
    rec = _unknown_rec(last_evidence_at=_iso(T0 + 1790),
                       evidence_source_at=_iso(T0 + 1790))
    decision = unknown.settle_unknown(rec, at_epoch=T0 + 1802,
                                      mark=lambda *a, **k: None,
                                      save=lambda r: None)
    assert decision["action"] == "clear"
    assert "unknown_since" not in rec


def test_unknown_dead_letter_yields_to_a_terminal_face(tmp_path, monkeypatch):
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "var"))
    records, unknown = _load_unknown("runner_c1_unknown2", tmp_path)
    rec = _unknown_rec()
    decision = unknown.settle_unknown(
        rec, at_epoch=T0 + 1802,
        terminal_state={"checkpoint": {"exit_code": 1}})
    assert decision["action"] == "terminal-face"
    assert rec["state"] == "failed" and rec["exit_code"] == 1


# --- T182537Z + the stillborn claim: claim-to-advance -------------------


def _load_claims(pkg, tmp_path):
    records = _package(pkg, tmp_path)
    return load_module(f"{pkg}.claims", REPO / "sync" / "runner" / "claims.py",
                       register=True)


def test_pre_claim_prices_the_advance_deadline_from_the_venue_clock(tmp_path):
    claims = _load_claims("runner_c2_claims", tmp_path)
    rec = claims.pre_claim("job", "fixture-claim-20260101T000000Z", None,
                           "workhorse", venue="colab")
    assert rec["advance_deadline_s"] == 900
    rec = claims.pre_claim("job", "fixture-claim-20260101T000100Z", None,
                           "workhorse", venue="local")
    assert rec["advance_deadline_s"] == 1800


def test_expired_claim_self_terminalizes_dispatch_blocked(tmp_path):
    claims = _load_claims("runner_c2_expired", tmp_path)
    past = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
    born = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    rec = {"run_id": "fixture-pricing-20260101T182537Z", "job": "fixture-pricing",
           "venue": "colab", "state": "claiming", "started_at": born,
           "claim_by": "daemonize-parent", "birth_form": "daemonize",
           "claim_deadline": past, "advance_deadline": past,
           "daemon_child_pid": _reaped_pid()}
    marked = {}
    finding = claims.settle_expired_claim(
        rec, mark=lambda r, state, **f: marked.update(state=state, **f))
    assert finding is not None and "dispatch-blocked" in finding["action"]
    assert marked["state"] == "failed" and "dispatch-blocked" in marked["error"]
    # A live claimant never expires, at any age.
    live = {**rec, "daemon_child_pid": os.getpid()}
    assert claims.settle_expired_claim(live, mark=lambda *a, **k: None) is None


def test_stillborn_claim_sidecar_is_named_and_removed(tmp_path):
    claims = _load_claims("runner_c2_stillborn", tmp_path)
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    sidecar = runs / ".fixture-claim-20260101T082241Z.json.claim-81792"
    sidecar.write_text(json.dumps(
        {"run_id": "fixture-claim-20260101T082241Z", "job": "fixture-claim",
         "venue": "colab", "state": "claiming", "started_at": past,
         "claim_by": "daemonize-parent", "advance_deadline": past}))
    findings = claims.settle_expired_claims()
    assert any("stillborn" in f["action"] for f in findings)
    assert not sidecar.exists()

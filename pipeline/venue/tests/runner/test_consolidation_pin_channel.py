import importlib.util
"""Consolidation Lane B (register C6, C7): pins prefer
and fail over, placement reconciles against the
server-side sessions listing, and dispatch's channel
verdict is read inside the placement machinery.

Fixtures only: fabricated liveness faces, fabricated
session listings, fabricated channel faces. Specimens,
in fixture form: T060417Z (a generation absent from the
server-side listing composing capacity from lease /
sampler faces), T200650Z (a cpu-highram fire pinned to a
local-shape session), and the Dec 13 channel-stall wave
(a convicted kernel-exec face killing fires one by one
at run-dir create).
"""

import json
import os
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

NOW = 1_800_000_000.0

entry_dispatch = load_module(
    "entry_dispatch_consol", REPO / "sync" / "runner" / "entry_dispatch.py")
rc = load_module("routecheck_consol", REPO / "sync" / "runner" / "routecheck.py")


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _staged_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def load_placement():
    package = types.ModuleType("runner_consol_placement_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_consol_placement_unit"] = package
    foundation = types.ModuleType("runner_consol_placement_unit.foundation")
    foundation.RUNS = Path("/fixture-runs")
    foundation.now = lambda: "2026-12-13T00:00:00+00:00"
    foundation.staged_write = _staged_write
    sys.modules["runner_consol_placement_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_consol_placement_unit.routecheck",
                REPO / "sync" / "runner" / "routecheck.py", register=True)
    return load_module("runner_consol_placement_unit.placement",
                       REPO / "sync" / "runner" / "placement.py", register=True)


def _roots(tmp_path):
    var = tmp_path / "var"
    runs = tmp_path / "runs"
    var.mkdir()
    runs.mkdir()
    foundation = sys.modules.get("runner_consol_placement_unit.foundation")
    if foundation is not None:
        foundation.RUNS_DB = tmp_path / "runs.db"
    return var, runs


def _liveness(var, name, payload, age_s=0):
    p = Path(var) / f"liveness-{name}.json"
    p.write_text(json.dumps(payload))
    stamp = NOW - age_s
    os.utime(p, (stamp, stamp))


# --- entry_dispatch: dual-plant refusal, --session honored ---


def _seams(tmp_path, local_jobs=(), colab_jobs=(), declared=None):
    declared = declared or {}
    trees = {}
    for kind, names in (("local", local_jobs), ("colab", colab_jobs)):
        root = tmp_path / f"{kind}_jobs"
        for name in names:
            job_dir = root / name
            job_dir.mkdir(parents=True, exist_ok=True)
            manifest = {"job": name}
            if (kind, name) in declared:
                manifest["venue"] = declared[(kind, name)]
            (job_dir / "job.json").write_text(json.dumps(manifest))
        trees[kind] = root
    runs = tmp_path / "runs"
    runs.mkdir(exist_ok=True)
    return {"local_jobs": trees["local"], "colab_jobs": trees["colab"],
            "runs": runs, "load_run_record": lambda key: None}


def test_dual_plant_undecided_refuses_by_name(tmp_path):
    """A job planted in both trees with no declared venue
    refuses by name instead of silently re-routing to
    either kind's form."""
    seams = _seams(tmp_path, local_jobs=("dual-job",), colab_jobs=("dual-job",))
    with pytest.raises(entry_dispatch.VenueIndeterminate) as exc:
        entry_dispatch.classify(["dual-job"], seams)
    assert "dual-job" in str(exc.value) and "dual-plant" in str(exc.value)
    with pytest.raises(entry_dispatch.VenueIndeterminate):
        entry_dispatch.resolve_job("dual-job", seams)


def test_dual_plant_session_flag_is_honored_explicitly(tmp_path):
    """--session is the caller's own declaration of the
    Colab kind: classification routes Colab, and a
    consumer resolving ahead of dispatch with the
    explicit kind gets the Colab manifest — the plant
    population never re-routes it to the local form."""
    seams = _seams(tmp_path, local_jobs=("dual-job",), colab_jobs=("dual-job",))
    assert entry_dispatch.classify(["dual-job", "--session", "s1"], seams) == "colab"
    kind, path = entry_dispatch.resolve_job("dual-job", seams, explicit_kind="colab")
    assert kind == "colab"
    assert path == seams["colab_jobs"] / "dual-job" / "job.json"
    kind, path = entry_dispatch.resolve_job("dual-job", seams, explicit_kind="local")
    assert kind == "local"
    assert path == seams["local_jobs"] / "dual-job" / "job.json"


def test_dual_plant_declared_venue_still_decides(tmp_path):
    seams = _seams(tmp_path, local_jobs=("smoke",), colab_jobs=("smoke",),
                   declared={("local", "smoke"): "local"})
    assert entry_dispatch.classify(["smoke"], seams) == "local"
    kind, _path = entry_dispatch.resolve_job("smoke", seams)
    assert kind == "local"


# --- routecheck: server-side listing reconciliation (T060417Z) ---


def test_listing_absent_generation_composes_no_capacity(tmp_path):
    """The named generation's sampler face reads fresh
    and idle, but the server-side listing does not carry
    it: the verdict is UNKNOWN with the absence named,
    and the load face excludes it entire."""
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-ghost", {"open": {}}, age_s=30)
    _liveness(var, "sess-live", {"open": {}}, age_s=30)
    listing = {"sess-live"}
    verdict, why = rc.session_verdict("sess-ghost", var_dir=str(var),
                                      runs_dir=str(runs), now=NOW, listing=listing)
    assert verdict == "UNKNOWN"
    assert "absent from the server-side sessions listing" in why
    face = rc.load_face(var_dir=str(var), runs_dir=str(runs), now=NOW, listing=listing)
    assert set(face) == {"sess-live"}
    refusal = rc.refusal_for("sess-ghost", var_dir=str(var), runs_dir=str(runs),
                             now=NOW, listing=listing)
    assert refusal is not None and "UNKNOWN" in refusal


def test_listing_does_not_bind_a_local_target(tmp_path):
    """A local target's lease record carries the local
    venue stamp, and the Colab server's listing never
    carries it: absent from the listing, the local name
    verdicts on its own face and stands in the load face
    — the listing binds only names the Colab server could
    carry (the c05l specimen: pinned local fires refused
    at the pre-claim whenever the listing read succeeded)."""
    var, runs = _roots(tmp_path)
    _liveness(var, "local-fixture", {"open": {}}, age_s=30)
    (var / "lease-local-fixture.json").write_text(
        json.dumps({"venue": "local", "session": "local-fixture"}))
    _liveness(var, "sess-live", {"open": {}}, age_s=30)
    listing = {"sess-live"}
    verdict, _why = rc.session_verdict("local-fixture", var_dir=str(var),
                                       runs_dir=str(runs), now=NOW,
                                       listing=listing)
    assert verdict == "OK"
    face = rc.load_face(var_dir=str(var), runs_dir=str(runs), now=NOW,
                        listing=listing)
    assert set(face) == {"sess-live", "local-fixture"}
    refusal = rc.refusal_for("local-fixture", var_dir=str(var),
                             runs_dir=str(runs), now=NOW, listing=listing)
    assert refusal is None


def test_listing_carried_generation_verdicts_on_its_face(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-live", {"open": {}}, age_s=30)
    verdict, _why = rc.session_verdict("sess-live", var_dir=str(var),
                                       runs_dir=str(runs), now=NOW,
                                       listing={"sess-live"})
    assert verdict == "OK"


def test_no_listing_leaves_the_standing_faces_alone(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-alpha", {"open": {}}, age_s=30)
    verdict, _why = rc.session_verdict("sess-alpha", var_dir=str(var),
                                       runs_dir=str(runs), now=NOW)
    assert verdict == "OK"


# --- routecheck: channel verdict (the channel-stall wave) ---


def test_channel_stall_face_convicts_and_refuses_by_name(tmp_path):
    """A kernel-exec round-trip face reading stalled
    convicts the channel: the session verdicts STALE on
    the channel's evidence, and channel_verdict's refusal
    names the channel — the one dispatch refusal, instead
    of 75 fires dying at run-dir create."""
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-stall", {"open": {}, "channel": {"exec": "stalled"}}, age_s=30)
    verdict, why = rc.session_verdict("sess-stall", var_dir=str(var),
                                      runs_dir=str(runs), now=NOW)
    assert verdict == "STALE" and "channel convicted" in why
    face = rc.channel_verdict("sess-stall", var_dir=str(var), runs_dir=str(runs), now=NOW)
    assert face["verdict"] == "CONVICTED"
    assert face["channel"] == "colab-exec"
    assert "channel refused" in face["refusal"] and "sess-stall" in face["refusal"]
    assert rc.channel_refusal("sess-stall", var_dir=str(var), runs_dir=str(runs),
                              now=NOW) == face["refusal"]


def test_channel_pid_face_at_capacity_convicts(tmp_path):
    """The local form: a pid face at capacity (the
    local-aux exhaustion wave's face) convicts the local
    channel."""
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-local", {"open": {}, "pids_current": 4096,
                                  "pids_capacity": 4096}, age_s=30)
    face = rc.channel_verdict("sess-local", var_dir=str(var), runs_dir=str(runs), now=NOW)
    assert face["verdict"] == "CONVICTED"
    assert face["channel"] == "local-pids"
    assert "pid face exhausted" in face["evidence"]


def test_channel_answering_face_verdicts_ok(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-ok", {"open": {}, "channel": {"exec": "ok"}}, age_s=30)
    face = rc.channel_verdict("sess-ok", var_dir=str(var), runs_dir=str(runs), now=NOW)
    assert face["verdict"] == "OK" and face["refusal"] is None
    assert rc.channel_refusal("sess-ok", var_dir=str(var), runs_dir=str(runs),
                              now=NOW) is None


def test_channel_absent_face_convicts_nothing(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-plain", {"open": {}}, age_s=30)
    face = rc.channel_verdict("sess-plain", var_dir=str(var), runs_dir=str(runs), now=NOW)
    assert face["verdict"] == "UNKNOWN" and face["refusal"] is None
    verdict, _why = rc.session_verdict("sess-plain", var_dir=str(var),
                                       runs_dir=str(runs), now=NOW)
    assert verdict == "OK"


# --- routecheck: pin failover (T200650Z) ---


def _failover_fleet(var, runs):
    _liveness(var, "sess-local", {"open": {}, "shape": "local"}, age_s=3600)
    _liveness(var, "sess-peer", {"open": {}, "shape": "cpu-highram"}, age_s=30)
    _liveness(var, "sess-wrong", {"open": {}, "shape": "cpu"}, age_s=30)
    return {"sess-local": "local", "sess-peer": "cpu-highram", "sess-wrong": "cpu"}


def test_pin_refusal_fails_over_once_to_the_shape_validating_venue(tmp_path):
    """The pinned target refuses (aged evidence); the
    failover lands on the live venue whose declared
    shape is the job's required shape — never on the
    equally live venue declaring another shape."""
    var, runs = _roots(tmp_path)
    shapes = _failover_fleet(var, runs)
    fo = rc.failover_for("sess-local", var_dir=str(var), runs_dir=str(runs),
                         now=NOW, required_shape="cpu-highram", shapes=shapes)
    assert fo is not None
    assert fo["to"] == "sess-peer"
    assert fo["refusal"] is None
    assert fo["verdict"] == "STALE"


def test_pin_refusal_is_terminal_only_on_a_fleet_wide_refusal(tmp_path):
    """No live venue validates the required shape: the
    failover is exhausted and the refusal is the
    fleet-wide line."""
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-local", {"open": {}, "shape": "local"}, age_s=3600)
    _liveness(var, "sess-wrong", {"open": {}, "shape": "cpu"}, age_s=30)
    shapes = {"sess-local": "local", "sess-wrong": "cpu"}
    fo = rc.failover_for("sess-local", var_dir=str(var), runs_dir=str(runs),
                         now=NOW, required_shape="cpu-highram", shapes=shapes)
    assert fo is not None and fo["to"] is None
    assert "fleet-wide refusal" in fo["refusal"]
    assert "cpu-highram" in fo["refusal"]


def test_no_failover_is_owed_when_the_pin_verdicts_ok(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-fine", {"open": {}}, age_s=30)
    assert rc.failover_for("sess-fine", var_dir=str(var), runs_dir=str(runs),
                           now=NOW) is None


# --- placement: listing reconciliation + failover face ---


def test_pinned_face_refuses_a_listing_absent_generation(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-ghost", {"open": {}}, age_s=30)
    block, refusal = placement.fire_face(
        "sess-ghost", var_dir=var, runs_dir=runs, now_epoch=NOW,
        listing={"sess-live"})
    assert block["verdict"] == "UNKNOWN"
    assert "server-side sessions listing" in block["evidence"]
    assert refusal is not None and "UNKNOWN" in refusal


def test_failover_face_moves_the_block_and_stamps_the_move(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    shapes = _failover_fleet(var, runs)
    block, refusal = placement.fire_face("sess-local", var_dir=var, runs_dir=runs,
                                         now_epoch=NOW)
    assert refusal is not None
    block, refusal = placement.failover_face(
        block, var_dir=var, runs_dir=runs, now_epoch=NOW,
        required_shape="cpu-highram", shapes=shapes)
    assert refusal is None
    assert block["target"] == "sess-peer"
    assert block["verdict"] == "OK"
    assert block["failover"]["from"] == "sess-local"
    assert block["failover"]["verdict"] == "STALE"


def test_pinned_dispatch_face_refuses_a_convicted_channel(tmp_path):
    """Dispatch's pinned read, composed in placement: a
    convicted channel verdicts the target STALE on the
    channel's evidence, so with no other venue standing
    the refusal is the fleet-wide line carrying the
    channel conviction — the fire refuses at dispatch on
    the channel's name, once."""
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-stall", {"open": {}, "channel": {"exec": "stalled"}}, age_s=30)
    block, refusal, pin = placement.pinned_dispatch_face(
        "sess-stall", var_dir=var, runs_dir=runs, now_epoch=NOW)
    assert refusal is not None and "channel convicted" in refusal
    assert "fleet-wide refusal" in refusal
    assert pin == "sess-stall"


def test_pinned_dispatch_face_fails_over_off_a_convicted_channel(tmp_path):
    """With a clean venue standing, the convicted
    channel's fire moves to it in the same composition:
    the channel conviction is the failover's evidence."""
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-stall", {"open": {}, "channel": {"exec": "stalled"}}, age_s=30)
    _liveness(var, "sess-clean", {"open": {}, "channel": {"exec": "ok"}}, age_s=30)
    block, refusal, pin = placement.pinned_dispatch_face(
        "sess-stall", var_dir=var, runs_dir=runs, now_epoch=NOW)
    assert refusal is None
    assert pin == "sess-clean"
    assert block["failover"]["from"] == "sess-stall"
    assert "channel convicted" in block["failover"]["evidence"]


def test_pinned_dispatch_face_fails_over_and_returns_the_new_pin(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    shapes = _failover_fleet(var, runs)
    block, refusal, pin = placement.pinned_dispatch_face(
        "sess-local", var_dir=var, runs_dir=runs, now_epoch=NOW,
        required_shape="cpu-highram", shapes=shapes)
    assert refusal is None
    assert pin == "sess-peer"
    assert block["failover"]["from"] == "sess-local"


def test_failover_acquire_retries_once_on_the_validating_venue(tmp_path):
    """The acquire seam's failover: a fresh fire's
    shape-mismatch on its pin retries exactly once, on
    the venue whose declared shape is the job's, and the
    move is stamped on the record."""
    placement = load_placement()
    var, runs = _roots(tmp_path)
    shapes = _failover_fleet(var, runs)
    calls = []

    def acquire(rec, shape_id, caller, pin, window, resume):
        calls.append(pin)
        if pin == "sess-local":
            return {"action": "shape-mismatch"}
        return {"action": "adopted", "record": {"session": pin}}

    rec = {"run_id": "run-1"}
    got, pin = placement.failover_acquire(
        {"action": "shape-mismatch"}, acquire=acquire, rec=rec,
        shape_id="cpu-highram", caller="caller-x", pin_session="sess-local",
        min_window_s=600, resume=None, var_dir=var, runs_dir=runs)
    assert got["action"] == "adopted"
    assert pin == "sess-peer"
    assert calls == ["sess-local", "sess-peer"] or calls == ["sess-peer"]
    assert rec["placement_failover"] == {
        "from": "sess-local", "to": "sess-peer", "verdict": "shape-mismatch"}


def test_failover_acquire_leaves_a_resume_and_a_fleet_wide_refusal(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-local", {"open": {}, "shape": "local"}, age_s=30)

    def acquire(rec, shape_id, caller, pin, window, resume):
        raise AssertionError("no retry is owed")

    rec = {"run_id": "run-1"}
    got, pin = placement.failover_acquire(
        {"action": "pin-unavailable"}, acquire=acquire, rec=rec,
        shape_id="cpu-highram", caller="caller-x", pin_session="sess-local",
        min_window_s=600, resume="run-0", var_dir=var, runs_dir=runs)
    assert got == {"action": "pin-unavailable"} and pin == "sess-local"
    got, pin = placement.failover_acquire(
        {"action": "pin-unavailable"}, acquire=acquire, rec=rec,
        shape_id="cpu-highram", caller="caller-x", pin_session="sess-local",
        min_window_s=600, resume=None, var_dir=var, runs_dir=runs)
    assert got == {"action": "pin-unavailable"} and pin == "sess-local"
    assert "placement_failover" not in rec


# --- placement_preclaim: the listing read at the parent ---


def load_preclaim(listing_sessions):
    package = types.ModuleType("runner_consol_preclaim_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_consol_preclaim_unit"] = package
    foundation = types.ModuleType("runner_consol_preclaim_unit.foundation")
    foundation.RUNS = Path("/fixture-runs")
    foundation.now = lambda: "2026-12-13T00:00:00+00:00"
    foundation.staged_write = _staged_write
    foundation.colab = object()
    lease = types.SimpleNamespace(
        live_sessions=lambda colab, repo: listing_sessions,
        resolve_caller=lambda repo, flag=None, env=None: "caller-x",
    )
    foundation.lease = lease
    sys.modules["runner_consol_preclaim_unit.foundation"] = foundation
    load_module("runner_consol_preclaim_unit.routecheck",
                REPO / "sync" / "runner" / "routecheck.py", register=True)
    load_module("runner_consol_preclaim_unit.placement",
                REPO / "sync" / "runner" / "placement.py", register=True)
    return load_module("runner_consol_preclaim_unit.placement_preclaim",
                       REPO / "sync" / "runner" / "placement_preclaim.py",
                       register=True)


def test_preclaim_refuses_a_listing_absent_pin_before_any_claim(tmp_path, monkeypatch):
    """The daemonize parent reads the server-side listing
    through the lease seam: a pin the listing does not
    carry refuses at the parent, before the claim."""
    preclaim = load_preclaim([{"session": "sess-live"}])
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-ghost", {"open": {}}, age_s=0)
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(var))
    monkeypatch.delenv("VENUE_RUN_SESSION", raising=False)
    refusal = preclaim.placement_preclaim_refusal(
        "job-x", ["job-x", "--session", "sess-ghost"],
        repo=tmp_path, runs_dir=runs, venue="colab")
    assert refusal is not None and "UNKNOWN" in refusal
    assert "server-side sessions listing" in refusal
    assert list((runs / "refusals").glob("*.json"))  # the refusal store face stands


def test_preclaim_proceeds_for_a_listing_carried_pin(tmp_path, monkeypatch):
    preclaim = load_preclaim([{"session": "sess-live"}])
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-live", {"open": {}}, age_s=0)
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(var))
    monkeypatch.delenv("VENUE_RUN_SESSION", raising=False)
    refusal = preclaim.placement_preclaim_refusal(
        "job-x", ["job-x", "--session", "sess-live"],
        repo=tmp_path, runs_dir=runs, venue="colab")
    assert refusal is None


def test_failover_face_fleet_wide_refusal_keeps_the_pin_block(tmp_path):
    placement = load_placement()
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-local", {"open": {}, "shape": "local"}, age_s=3600)
    block, refusal = placement.fire_face("sess-local", var_dir=var, runs_dir=runs,
                                         now_epoch=NOW)
    assert refusal is not None
    block2, refusal2 = placement.failover_face(
        block, var_dir=var, runs_dir=runs, now_epoch=NOW,
        required_shape="cpu-highram", shapes={"sess-local": "local"})
    assert block2 is block
    assert "fleet-wide refusal" in refusal2

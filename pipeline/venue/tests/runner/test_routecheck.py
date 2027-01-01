import importlib.util
"""Placement validation (routecheck): the dispatch refusal's
verdict matrix over fabricated ground truth.

The sampler's liveness files and the run records are the
fleet's own evidence; the leaf reads them and nothing else.
Pins: a blocking open episode verdicts STALE even with
live jobs standing (the episode trumps), aged evidence
verdicts STALE, no evidence verdicts UNKNOWN, fresh
evidence and live jobs verdict OK, BUSY is a fresh-read
verdict only and never a refusal, and a refusal names
the live alternative when one stands. The idle-capacity
episode is the sampler's affirmative capacity finding:
standing alone it resolves OK at any sampler-file age,
and it never masks a blocking episode, a live job tree,
or runs the face itself names in flight.
"""

import json
import os
import sys
import time
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "sync" / "runner"
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

rc = None
NOW = 1_800_000_000.0
_PKG_SEQ = [0]
_STORES = {}


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _stamp(age_s):
    return datetime.fromtimestamp(
        NOW - age_s, tz=timezone.utc).isoformat()


def _roots(tmp_path):
    """A fresh stub package per test: foundation bound
    to tmp, the records chain and routecheck loaded
    """
    global rc
    var = tmp_path / "var"
    runs = tmp_path / "runs"
    var.mkdir()
    runs.mkdir()
    _PKG_SEQ[0] += 1
    pkg = f"rc_unit_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg] = package
    foundation = types.ModuleType(f"{pkg}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = runs
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: _stamp(0)
    foundation.epoch = _epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    mods = {}
    for name in ("records_face", "records_shards",
                 "records_history", "records_store",
                 "routecheck"):
        mods[name] = load_module(
            f"{pkg}.{name}", RUNNER / f"{name}.py",
            register=True)
    rc = mods["routecheck"]
    _STORES[str(runs)] = mods["records_store"].Store(
        tmp_path / "runs.db")
    return str(var), str(runs)


def _liveness(var, name, payload, age_s=0):
    p = Path(var) / f"liveness-{name}.json"
    p.write_text(json.dumps(payload))
    stamp = NOW - age_s
    os.utime(p, (stamp, stamp))


def _run(runs, run_id, session, state, age_s=0):
    _STORES[runs].append_with_outbox({
        "run_id": run_id, "session": session, "state": state,
        "observed_at": _stamp(age_s),
        "started_at": _stamp(age_s)})


def test_open_episode_verdicts_stale_and_refuses(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {"pulse-failing": {"since": "2026-12-08T01:49:40Z", "detail": "last pulse 'unreachable'"}}})
    _run(runs, "job-1", "sess-main", "running")  # live jobs do not clear an episode
    verdict, why = rc.session_verdict("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "STALE" and "pulse-failing" in why
    refusal = rc.refusal_for("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert refusal is not None and "STALE" in refusal


def test_pulse_episode_overridden_by_fresher_run_evidence(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {"pulse-failing": {"since": "2026-12-08T01:49:40Z", "detail": "last pulse 'unreachable'"}}}, age_s=3600)
    _run(runs, "job-1", "sess-main", "running")  # evidence fresher than the episode's standing
    verdict, why = rc.session_verdict("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK" and "overridden" in why


def _pulse_lease(var, name, stamp_iso):
    p = Path(var) / f"lease-{name}.json"
    p.write_text(json.dumps({"session": name, "last_pulse_at": stamp_iso,
                             "last_pulse_result": "failed"}))


def test_pulse_episode_overridden_by_reverified_idle_file(tmp_path):
    # The teal r1797208045 specimen: the pulse and idle
    # episodes opened in the same checker pass (equal since
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {
        "pulse-failing": {"since": "2027-01-15T07:00:00Z", "detail": "last pulse 'failed'"},
        "idle-capacity": {"since": "2027-01-15T07:00:00Z", "detail": "idle"}}})
    _pulse_lease(var, "sess-main", "2027-01-15T07:00:00Z")
    verdict, why = rc.session_verdict("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK" and "overridden" in why


def test_pulse_block_with_latch_episode_overridden_by_reverified_idle(tmp_path):
    # The full teal form: the latch episode rides the pulse
    # episode (its own clearing condition names the pulse
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {
        "pulse-failing": {"since": "2027-01-15T07:00:00Z", "detail": "last pulse 'failed'"},
        "contact-unlatched": {"since": "2027-01-15T07:30:00Z", "detail": "latch unproven"},
        "idle-capacity": {"since": "2027-01-15T07:00:00Z", "detail": "idle"}}})
    _pulse_lease(var, "sess-main", "2027-01-15T07:00:00Z")
    verdict, why = rc.session_verdict("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK" and "overridden" in why


def test_latch_episode_alone_still_blocks(tmp_path):
    # A latch episode with no pulse episode beside it is
    # its own face and blocks on the standing rule.
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {
        "contact-unlatched": {"since": "2027-01-15T07:30:00Z", "detail": "latch unproven"},
        "idle-capacity": {"since": "2027-01-15T07:00:00Z", "detail": "idle"}}})
    _pulse_lease(var, "sess-main", "2027-01-15T07:00:00Z")
    verdict, why = rc.session_verdict("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "STALE" and "contact-unlatched" in why


def test_pulse_episode_stands_when_its_stamp_is_fresher_than_the_idle_file(tmp_path):
    # A pulse failure stamped after the idle file's last
    # re-verification is the fresher evidence: no override.
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {
        "pulse-failing": {"since": "2027-01-15T07:00:00Z", "detail": "last pulse 'failed'"},
        "idle-capacity": {"since": "2027-01-15T07:00:00Z", "detail": "idle"}}}, age_s=600)
    _pulse_lease(var, "sess-main", "2027-01-15T07:59:00Z")
    verdict, why = rc.session_verdict("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "STALE" and "pulse-failing" in why


def test_pulse_episode_stands_when_the_idle_file_is_stale(tmp_path):
    # An idle finding in a file older than the freshness
    # bound is not re-verified evidence, however old the
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {
        "pulse-failing": {"since": "2027-01-15T06:00:00Z", "detail": "last pulse 'failed'"},
        "idle-capacity": {"since": "2027-01-15T06:00:00Z", "detail": "idle"}}}, age_s=3600)
    p = Path(var) / "lease-sess-main.json"
    p.write_text(json.dumps({"session": "sess-main",
                             "last_pulse_at": "2027-01-15T06:00:00Z",
                             "last_pulse_result": "failed"}))
    verdict, why = rc.session_verdict("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "STALE" and "pulse-failing" in why


def test_fresh_sampler_evidence_verdicts_ok(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-alpha", {"open": {}}, age_s=60)
    verdict, _why = rc.session_verdict("sess-alpha", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK"
    assert rc.refusal_for("sess-alpha", var_dir=var, runs_dir=runs, now=NOW) is None


def test_live_jobs_verdict_ok_and_busy_only_on_a_fresh_read(tmp_path):
    var, runs = _roots(tmp_path)
    _run(runs, "job-9", "sess-alpha", "polling")
    verdict, _ = rc.session_verdict("sess-alpha", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK"
    verdict, why = rc.session_verdict("sess-alpha", var_dir=var, runs_dir=runs, fresh=True, now=NOW)
    assert verdict == "BUSY" and "job-9" in why
    # BUSY is never a dispatch refusal: adoption is bind_idle's rule.
    assert rc.refusal_for("sess-alpha", var_dir=var, runs_dir=runs, now=NOW) is None


def test_aged_evidence_verdicts_stale(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-peer", {"open": {}}, age_s=3600)
    verdict, why = rc.session_verdict("sess-peer", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "STALE" and "age" in why


def test_no_evidence_verdicts_unknown_and_refuses(tmp_path):
    var, runs = _roots(tmp_path)
    verdict, _ = rc.session_verdict("sess-absent", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "UNKNOWN"
    refusal = rc.refusal_for("sess-absent", var_dir=var, runs_dir=runs, now=NOW)
    assert refusal is not None and "UNKNOWN" in refusal


def test_terminal_and_stale_runs_are_not_evidence(tmp_path):
    var, runs = _roots(tmp_path)
    _run(runs, "job-old", "sess-alpha", "running", age_s=3600)  # aged past the cadence
    _run(runs, "job-done", "sess-alpha", "completed")           # terminal
    verdict, _ = rc.session_verdict("sess-alpha", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "UNKNOWN"


def test_refusal_names_the_live_alternative(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {"pulse-failing": {"since": "2026-12-08T01:49:40Z", "detail": "unreachable"}}})
    _liveness(var, "sess-alpha", {"open": {}}, age_s=30)
    refusal = rc.refusal_for("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert refusal is not None and "live alternative: sess-alpha" in refusal


def test_renewed_generation_resolves_and_verdicts_ok(tmp_path):
    # The sampler-stall specimen: a renewal renamed the
    # session and the old name's liveness file froze; the
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-gamma", {"open": {}}, age_s=7200)  # frozen at the rename
    _liveness(var, "sess-gamma-r1000000001", {"open": {}}, age_s=30)
    _run(runs, "job-live", "sess-gamma-r1000000001", "running")
    verdict, why = rc.session_verdict("sess-gamma", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK"
    assert "resolved sess-gamma -> sess-gamma-r1000000001" in why
    assert rc.refusal_for("sess-gamma", var_dir=var, runs_dir=runs, now=NOW) is None


def test_exact_name_with_current_evidence_stands_unresolved(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-gamma", {"open": {}}, age_s=30)
    _liveness(var, "sess-gamma-r1000000001", {"open": {}}, age_s=10)
    verdict, why = rc.session_verdict("sess-gamma", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK"
    assert "resolved" not in why


def test_family_without_a_live_generation_stands_as_written(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-gamma", {"open": {}}, age_s=7200)  # aged, no successor
    verdict, why = rc.session_verdict("sess-gamma", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "STALE"
    assert "resolved" not in why


def test_idle_capacity_alone_resolves_ok_at_any_age(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-beta", {"open": {"idle-capacity": {
        "since": "2027-01-15T05:00:00Z",
        "detail": "venue sess-beta idle: no live job trees — capacity available"}}},
        age_s=10800)  # the sampler file aged 3h; the episode is the state
    verdict, why = rc.session_verdict("sess-beta", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK" and "idle-capacity" in why and "age 10800s" in why
    verdict, _ = rc.session_verdict("sess-beta", var_dir=var, runs_dir=runs, fresh=True, now=NOW)
    assert verdict == "OK"  # a fresh read of an idle venue is not BUSY
    assert rc.refusal_for("sess-beta", var_dir=var, runs_dir=runs, now=NOW) is None


def test_idle_capacity_never_masks_a_blocking_episode(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-beta", {"open": {
        "idle-capacity": {"since": "2027-01-15T05:00:00Z", "detail": "capacity available"},
        "pulse-stale": {"since": "2027-01-15T07:00:00Z", "detail": "no pulse in cadence"}}})
    verdict, why = rc.session_verdict("sess-beta", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "STALE" and "pulse-stale" in why and "idle" not in why


def test_idle_capacity_with_live_jobs_reads_the_jobs_face(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-beta", {"open": {"idle-capacity": {
        "since": "2027-01-15T05:00:00Z", "detail": "capacity available"}}})
    _run(runs, "job-7", "sess-beta", "running")
    verdict, why = rc.session_verdict("sess-beta", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK" and "live job tree" in why and "idle-capacity episode" not in why
    verdict, _ = rc.session_verdict("sess-beta", var_dir=var, runs_dir=runs, fresh=True, now=NOW)
    assert verdict == "BUSY"


def test_verdict_face_carries_the_verdict_entire(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-alpha", {"open": {}}, age_s=60)
    face = rc.verdict_face("sess-alpha", var_dir=var, runs_dir=runs, now=NOW)
    assert face["target"] == "sess-alpha"
    assert face["resolved"] == "sess-alpha"
    assert face["verdict"] == "OK"
    assert face["evidence"]  # the why, in the verdict's own terms
    assert face["refusal"] is None


def test_verdict_face_refusal_line_is_refusal_fors_line(tmp_path):
    # The face a refusal stamps and the line a refusal
    # prints are one verdict: the face's refusal line is
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-main", {"open": {"pulse-failing": {"since": "2026-12-08T01:49:40Z", "detail": "unreachable"}}})
    _liveness(var, "sess-alpha", {"open": {}}, age_s=30)
    face = rc.verdict_face("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert face["verdict"] == "STALE"
    assert face["refusal"] == rc.refusal_for("sess-main", var_dir=var, runs_dir=runs, now=NOW)
    assert "live alternative: sess-alpha" in face["refusal"]


def test_verdict_face_names_the_resolved_generation(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-gamma", {"open": {}}, age_s=7200)  # frozen at the rename
    _liveness(var, "sess-gamma-r1000000001", {"open": {}}, age_s=30)
    face = rc.verdict_face("sess-gamma", var_dir=var, runs_dir=runs, now=NOW)
    assert face["target"] == "sess-gamma"
    assert face["resolved"] == "sess-gamma-r1000000001"
    assert face["verdict"] == "OK"


def test_idle_capacity_with_work_in_flight_falls_through(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-beta", {
        "open": {"idle-capacity": {"since": "2027-01-15T05:00:00Z", "detail": "capacity available"}},
        "work": {"runs_in_flight": ["job-9"]}}, age_s=10800)
    verdict, why = rc.session_verdict("sess-beta", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "STALE" and "no fresh evidence" in why


# --- Power-of-two-choices placement (Step 6) ---
# All names below are fictional: no real session, job,


class _StubRng:
    """A sampler that returns a fixed pair, so a test can
    prove the choice is made over the sample, never over
    """

    def __init__(self, pair):
        self._pair = pair

    def sample(self, pool, k):
        assert k == 2 and all(n in pool for n in self._pair)
        return list(self._pair)


def _run_job(runs, run_id, session, job, age_s=0):
    _STORES[runs].append_with_outbox({
        "run_id": run_id, "session": session,
        "state": "running", "job": job,
        "observed_at": _stamp(age_s),
        "started_at": _stamp(age_s)})


def test_p2c_places_on_the_less_loaded_of_the_sample(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-one", {"open": {}}, age_s=30)
    _liveness(var, "sess-two", {"open": {}}, age_s=30)
    for i in range(3):
        _run(runs, f"other-{i}", "sess-one", "running")
    choice = rc.choose_session(var_dir=var, runs_dir=runs, now=NOW)
    assert choice["session"] == "sess-two"
    assert sorted(choice["sampled"]) == ["sess-one", "sess-two"]
    assert choice["loads"] == {"sess-one": 3, "sess-two": 0}
    assert "power-of-two-choices" in choice["basis"]


def _lease(var, name, shape):
    p = Path(var) / f"lease-{name}.json"
    p.write_text(json.dumps({"session": name, "shape": shape}))


def test_p2c_require_shape_excludes_other_shapes_before_the_choice(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "local-one", {"open": {}}, age_s=30)
    _liveness(var, "sess-highram", {"open": {}}, age_s=30)
    _lease(var, "local-one", "local-aux")
    _lease(var, "sess-highram", "cpu-highram")
    for i in range(3):
        _run(runs, f"other-{i}", "sess-highram", "running")
    choice = rc.choose_session(var_dir=var, runs_dir=runs, now=NOW,
                               require_shape="cpu-highram")
    assert choice["session"] == "sess-highram"
    assert choice["sampled"] == ["sess-highram"]


def test_p2c_require_shape_none_when_no_candidate_carries_it(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "local-one", {"open": {}}, age_s=30)
    _lease(var, "local-one", "local-aux")
    choice = rc.choose_session(var_dir=var, runs_dir=runs, now=NOW,
                               require_shape="cpu-highram")
    assert choice is None


def test_p2c_never_scans_for_the_global_minimum(tmp_path):
    var, runs = _roots(tmp_path)
    for name in ("sess-a", "sess-b", "sess-c"):
        _liveness(var, name, {"open": {}}, age_s=30)
    for i in range(5):
        _run(runs, f"a-{i}", "sess-a", "running")
    _run(runs, "b-0", "sess-b", "running")
    # sess-c is the global minimum (load 0) but stands
    # outside the sample: the choice is sess-b, the less
    choice = rc.choose_session(var_dir=var, runs_dir=runs, now=NOW,
                               rng=_StubRng(["sess-a", "sess-b"]))
    assert choice["session"] == "sess-b"
    assert choice["sampled"] == ["sess-a", "sess-b"]


def test_p2c_funnel_seven_same_tree_jobs_spread(tmp_path):
    # The funnel specimen: seven jobs of one tree placed
    # in sequence, each landing written as a run record
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-a", {"open": {}}, age_s=30)
    _liveness(var, "sess-b", {"open": {}}, age_s=30)
    placed = {"sess-a": 0, "sess-b": 0}
    for i in range(7):
        choice = rc.choose_session(var_dir=var, runs_dir=runs, now=NOW,
                                   tree="tree-x")
        assert choice is not None
        placed[choice["session"]] += 1
        _run_job(runs, f"tree-x-{i}", choice["session"], f"tree-x-{i}")
    assert set(placed) == {"sess-a", "sess-b"}  # both sessions carry the tree
    assert max(placed.values()) <= 4            # nothing stacks to 7
    assert min(placed.values()) >= 3            # and the idle session is used


def test_spread_cap_excludes_a_session_at_cap(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-a", {"open": {}}, age_s=30)
    _liveness(var, "sess-b", {"open": {}}, age_s=30)
    for i in range(3):
        _run_job(runs, f"tree-x-a{i}", "sess-a", f"tree-x-{i}")
    for i in range(5):
        _run_job(runs, f"other-b{i}", "sess-b", f"other-{i}")
    # sess-a is less loaded but already carries the cap
    # of tree-x jobs; the cap moves the choice to sess-b.
    choice = rc.choose_session(var_dir=var, runs_dir=runs, now=NOW, tree="tree-x")
    assert choice["session"] == "sess-b"


def test_spread_cap_is_soft_when_every_session_is_at_cap(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-a", {"open": {}}, age_s=30)
    _liveness(var, "sess-b", {"open": {}}, age_s=30)
    for i in range(3):
        _run_job(runs, f"tree-x-a{i}", "sess-a", f"tree-x-{i}")
        _run_job(runs, f"tree-x-b{i}", "sess-b", f"tree-x-{i}")
    _run_job(runs, "extra-a", "sess-a", "other-1")  # sess-a the more loaded
    choice = rc.choose_session(var_dir=var, runs_dir=runs, now=NOW, tree="tree-x")
    assert choice["session"] == "sess-b"  # load decides; the cap does not strand
    assert "relaxed" in choice["basis"]


def test_choose_session_none_when_no_session_is_eligible(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-down", {"open": {"pulse-failing": {
        "since": "2026-12-08T01:49:40Z", "detail": "unreachable"}}})
    assert rc.choose_session(var_dir=var, runs_dir=runs, now=NOW) is None
    assert rc.best_alternative(var_dir=var, runs_dir=runs, skip="sess-x", now=NOW) is None


def test_best_alternative_is_the_p2c_choice(tmp_path):
    var, runs = _roots(tmp_path)
    _liveness(var, "sess-stale", {"open": {"pulse-failing": {
        "since": "2026-12-08T01:49:40Z", "detail": "unreachable"}}})
    _liveness(var, "sess-a", {"open": {}}, age_s=30)
    _liveness(var, "sess-b", {"open": {}}, age_s=30)
    for i in range(2):
        _run(runs, f"a-{i}", "sess-a", "running")
    alt = rc.best_alternative(var_dir=var, runs_dir=runs, skip="sess-stale", now=NOW)
    assert alt == "sess-b"  # the less loaded eligible session, not the first listed
    refusal = rc.refusal_for("sess-stale", var_dir=var, runs_dir=runs, now=NOW)
    assert refusal is not None and "live alternative: sess-b" in refusal


def _venue_state(var, name, state, jobs=None, age_s=0, signal="evidence"):
    p = Path(var) / f"venue-state-{name}.json"
    p.write_text(json.dumps({
        "venue": name, "state": state, "signal": signal,
        "sampled_at": _stamp(age_s), "jobs": jobs or [],
        "pids_current": 0}))


def test_renewed_generation_idle_venue_state_verdicts_ok(tmp_path):
    # A renewed Colab generation: no liveness file ever
    # stands for one; the sampler's venue-state face is
    # its only composed evidence.
    var, runs = _roots(tmp_path)
    _venue_state(var, "walnut-1-r1798000000", "idle")
    verdict, why = rc.session_verdict(
        "walnut-1-r1798000000", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK" and "venue-state idle" in why
    verdict, why = rc.session_verdict(
        "walnut-1-r1798000000", var_dir=var, runs_dir=runs, now=NOW,
        listing=["walnut-1"])
    assert verdict == "OK" and "venue-state idle" in why


def test_base_name_resolves_to_idle_generation(tmp_path):
    var, runs = _roots(tmp_path)
    _venue_state(var, "walnut-1-r1798000000", "idle")
    verdict, why = rc.session_verdict(
        "walnut-1", var_dir=var, runs_dir=runs, now=NOW,
        listing=["walnut-1"])
    assert verdict == "OK" and "walnut-1-r1798000000" in why


def test_renewed_generation_advancing_verdicts_busy_on_fresh(tmp_path):
    var, runs = _roots(tmp_path)
    _venue_state(var, "walnut-1-r1798000000", "advancing",
                 jobs=[{"run_id": "job-9"}])
    verdict, why = rc.session_verdict(
        "walnut-1-r1798000000", var_dir=var, runs_dir=runs, now=NOW,
        fresh=True)
    assert verdict == "BUSY" and "advancing" in why
    verdict, why = rc.session_verdict(
        "walnut-1-r1798000000", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "OK" and "advancing" in why


def test_renewed_generation_gone_and_stale_verdict_unknown(tmp_path):
    var, runs = _roots(tmp_path)
    _venue_state(var, "walnut-1-r1798000000", "gone")
    verdict, _why = rc.session_verdict(
        "walnut-1-r1798000000", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "UNKNOWN"
    _venue_state(var, "walnut-1-r1798000000", "idle", age_s=3600)
    verdict, _why = rc.session_verdict(
        "walnut-1-r1798000000", var_dir=var, runs_dir=runs, now=NOW)
    assert verdict == "UNKNOWN"


def test_kind_aggregate_face_is_never_a_candidate(tmp_path):
    var, runs = _roots(tmp_path)
    _venue_state(var, "colab", "idle",
                 jobs=[{"run_id": "other-1", "session": "sess-live"}])
    _venue_state(var, "sess-live", "idle")
    face = rc.load_face(var_dir=var, runs_dir=runs, now=NOW)
    assert set(face) == {"sess-live"}
    assert rc.best_alternative(
        var_dir=var, runs_dir=runs, skip="sess-live", now=NOW) is None
    choice = rc.choose_session(var_dir=var, runs_dir=runs, now=NOW)
    assert choice["session"] == "sess-live"


def test_best_alternative_honors_required_shape_without_a_shapes_map(tmp_path):
    var, runs = _roots(tmp_path)
    _venue_state(var, "sess-a", "idle")
    _venue_state(var, "sess-b", "idle")
    (Path(var) / "lease-sess-a.json").write_text(json.dumps({"shape": "cpu"}))
    (Path(var) / "lease-sess-b.json").write_text(json.dumps({"shape": "gpu"}))
    alt = rc.best_alternative(var_dir=var, runs_dir=runs, skip="sess-x",
                              now=NOW, required_shape="gpu", shapes=None)
    assert alt == "sess-b"
    assert rc.best_alternative(var_dir=var, runs_dir=runs, skip="sess-x",
                               now=NOW, required_shape="tpu",
                               shapes=None) is None


def _load_placement(tmp_path, runs):
    _PKG_SEQ[0] += 1
    pkg = f"runner_rc_placement_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg] = package
    foundation = types.ModuleType(f"{pkg}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = Path(runs)
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: _stamp(0)
    foundation.epoch = _epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module(f"{pkg}.routecheck", RUNNER / "routecheck.py", register=True)
    return load_module(f"{pkg}.placement", RUNNER / "placement.py",
                       register=True)


def test_failover_acquire_keeps_the_first_refusals_reason(tmp_path):
    var, runs = _roots(tmp_path)
    placement = _load_placement(tmp_path, runs)
    _liveness(var, "sess-local", {"open": {}, "shape": "local"}, age_s=30)
    _liveness(var, "sess-peer", {"open": {}, "shape": "cpu-highram"},
              age_s=30)

    def acquire(rec, shape_id, caller, pin, window, resume):
        return {"action": "pin-unavailable",
                "reason": "no lease record for the named session"}

    rec = {"run_id": "run-2"}
    got, pin = placement.failover_acquire(
        {"action": "pin-unavailable",
         "reason": "named session is absent (absence unconfirmed)"},
        acquire=acquire, rec=rec, shape_id="cpu-highram",
        caller="caller-x", pin_session="sess-local",
        min_window_s=600, resume=None, var_dir=var, runs_dir=runs)
    assert pin == "sess-peer"
    assert got["action"] == "pin-unavailable"
    assert rec["session_pin"] == "sess-peer"
    assert rec["placement_failover"]["first_reason"] == (
        "named session is absent (absence unconfirmed)")

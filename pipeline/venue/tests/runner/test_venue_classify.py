import importlib.util
"""Venue-state classification (sync/runner/venue_classify.py):
the two-sample classifier and the state-file writer.

The pins drive the classifier over hand-built sample pairs —
the dummy form the plan rules for this mechanism: no live
venue, no SSH, the samples are the recorded-shape fixtures.
Each case names the state the pair must verdict: advancing,
frozen within grace (stalled), frozen past grace (wedged),
past the record's timeout (wedged), saturated, idle,
tree-gone, the mixed pair (venue advancing, the wedged job
still carrying its verdict), and the first sample ever (no
deltas, no wedged verdicts — a classification issues on two
samples). The pre-launch pins carry the bake-off specimen:
a record in a pre-launch state with no launch stamps
verdicts pre-launch whatever its sampled tree reads — the
sampler's tree for such a run is its standing run
directory, not a process — and contributes no live tree,
so the venue never inherits wedged (or a false advancing)
from a run that never launched; a launched record frozen
past grace still wedges on the same samples. The memory
pins carry the sampler's per-job RSS and the venue's
cgroup reading through the faces as diagnosis only —
no verdict reads them — and the old-shape pin holds a
pre-memory sample (no rss_bytes on its jobs, no memory
keys at all) classifying entire with the faces None. The
evidence-leg pins drive samples marked "signal":
"evidence" (the record projection's form): the same
frozen pair that verdicts wedged over process ticks
verdicts evidence-frozen at any age, its face carries
the evidence names and no process names, and an
advancing evidence clock verdicts evidence-advancing.
The writer pins ride the foundation stub whose
staged_write emulates the unified writer's protocol (stage
beside, rename over): a failed write leaves the standing
state file byte-identical.
"""

import json
import os
import sys
import types
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

T_PREV = "2026-11-26T20:00:00+00:00"
T_NOW = "2026-11-26T20:02:00+00:00"
SEEN_RECENT = "2026-11-26T19:57:00+00:00"  # age 300 s at T_NOW
SEEN_OLD = "2026-11-26T19:40:00+00:00"  # age 1320 s at T_NOW


def _load_classify():
    package = types.ModuleType("runner_vc_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_vc_unit"] = package
    foundation = types.ModuleType("runner_vc_unit.foundation")

    def _epoch(value):
        # The production foundation's epoch, mirrored.
        try:
            return datetime.fromisoformat(str(value)).timestamp()
        except (TypeError, ValueError):
            return None

    def _staged_write(path, data, mode=None):
        # The unified writer's protocol, emulated: stage the
        # complete bytes beside the target, rename over.
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.test-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    foundation.epoch = _epoch
    foundation.staged_write = _staged_write
    sys.modules["runner_vc_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    return load_module(
        "runner_vc_unit.venue_classify",
        REPO / "sync" / "runner" / "venue_classify.py",
        register=True,
    )


vc = _load_classify()
classify = vc.classify


def _job(run_id, ticks, alive=True, pid=4242, rss=None):
    return {
        "run_id": run_id,
        "root_pid": pid,
        "tree_alive": alive,
        "cpu_ticks": ticks,
        "rss_bytes": rss,
    }


def _sample(jobs, at=T_NOW, pids_current=40, pids_max=1024, **extra):
    sample = {
        "venue": "test-venue",
        "at": at,
        "pids_current": pids_current,
        "pids_max": pids_max,
        "jobs": jobs,
    }
    sample.update(extra)
    return sample


def _rec(caller="workhorse", first_seen=SEEN_RECENT, **extra):
    rec = {"caller": caller, "first_seen_at": first_seen}
    rec.update(extra)
    return rec


def test_advancing():
    prev = _sample([_job("run-a", 1000)], at=T_PREV)
    cur = _sample([_job("run-a", 1500)])
    state = classify(prev, cur, {"run-a": _rec()})
    assert state["state"] == "advancing"
    (job,) = state["jobs"]
    assert job["verdict"] == "advancing"
    assert job["cpu_s"] == 15.0
    assert job["cpu_delta_s"] == 5.0
    assert job["caller"] == "workhorse"
    assert job["root_pid"] == 4242
    assert job["tree_alive"] is True
    assert state["venue"] == "test-venue"
    assert state["sampled_at"] == T_NOW
    assert state["pids_current"] == 40
    assert state["pids_capacity"] == 1024


def test_frozen_within_grace_is_stalled():
    prev = _sample([_job("run-a", 1000)], at=T_PREV)
    cur = _sample([_job("run-a", 1000)])
    state = classify(prev, cur, {"run-a": _rec(first_seen=SEEN_RECENT)})
    (job,) = state["jobs"]
    assert job["verdict"] == "stalled"
    assert job["cpu_delta_s"] == 0.0
    # A live tree, neither wedged nor advancing-driven:
    # the venue reads advancing by the otherwise rule.
    assert state["state"] == "advancing"


def test_frozen_past_grace_is_wedged():
    prev = _sample([_job("run-a", 1000)], at=T_PREV)
    cur = _sample([_job("run-a", 1000)])
    state = classify(prev, cur, {"run-a": _rec(first_seen=SEEN_OLD)})
    (job,) = state["jobs"]
    assert job["verdict"] == "wedged"
    assert state["state"] == "wedged"


def test_frozen_past_record_timeout_is_wedged():
    # Age 300 s is inside the 600 s grace; the record's own
    # 120 s timeout is the limb that verdicts it.
    prev = _sample([_job("run-a", 1000)], at=T_PREV)
    cur = _sample([_job("run-a", 1000)])
    state = classify(prev, cur, {"run-a": _rec(first_seen=SEEN_RECENT, timeout_s=120)})
    (job,) = state["jobs"]
    assert job["verdict"] == "wedged"
    assert state["state"] == "wedged"


def test_never_launched_frozen_tree_is_pre_launch():
    # The bake-off shape: the record stands at starting
    # with no launch stamps, first seen long past the
    # grace — the tree's frozen reading is the standing
    # run directory's, and there is no job to wedge. The
    # venue, holding no live tree at all, reads idle.
    prev = _sample([_job("run-a", 1000)], at=T_PREV)
    cur = _sample([_job("run-a", 1000)])
    state = classify(prev, cur, {"run-a": _rec(first_seen=SEEN_OLD, state="starting")})
    (job,) = state["jobs"]
    assert job["verdict"] == "pre-launch"
    assert job["cpu_delta_s"] == 0.0
    assert job["tree_alive"] is True
    assert state["state"] == "idle"


def test_never_launched_advancing_ticks_still_pre_launch():
    # Whatever the tree reads: ticks grew under the run
    # directory (the session's own housekeeping writes
    # there), and the verdict is still the record's fact.
    # The delta is reported as measured; the venue does
    # not read advancing on a directory's accounting.
    prev = _sample([_job("run-a", 1000)], at=T_PREV)
    cur = _sample([_job("run-a", 1500)])
    state = classify(prev, cur, {"run-a": _rec(state="claiming")})
    (job,) = state["jobs"]
    assert job["verdict"] == "pre-launch"
    assert job["cpu_delta_s"] == 5.0
    assert state["state"] == "idle"


def test_pre_launch_beside_a_launched_wedged_job():
    # The mixed pair the specimen actually produced: the
    # never-launched corpse and a genuinely wedged
    # launched job on one session. The venue wedges on
    # the launched job alone; the corpse's verdict is its
    # own and drives nothing.
    prev = _sample([_job("run-a", 1000), _job("run-b", 2000, pid=5151)], at=T_PREV)
    cur = _sample([_job("run-a", 1000), _job("run-b", 2000, pid=5151)])
    records = {
        "run-a": _rec(first_seen=SEEN_OLD, state="starting"),
        "run-b": _rec(caller="other", first_seen=SEEN_OLD, state="running",
                      launch_at=SEEN_OLD),
    }
    state = classify(prev, cur, records)
    assert state["state"] == "wedged"
    verdicts = {j["run_id"]: j["verdict"] for j in state["jobs"]}
    assert verdicts == {"run-a": "pre-launch", "run-b": "wedged"}


def test_launched_frozen_past_grace_still_wedges():
    # The full-record shape of a launched run (state and
    # launch stamp both carried): frozen past grace, it
    # wedges exactly as the enrichment-less record does.
    prev = _sample([_job("run-a", 1000)], at=T_PREV)
    cur = _sample([_job("run-a", 1000)])
    rec = _rec(first_seen=SEEN_OLD, state="running", launch_confirmed_at=SEEN_OLD)
    state = classify(prev, cur, {"run-a": rec})
    (job,) = state["jobs"]
    assert job["verdict"] == "wedged"
    assert state["state"] == "wedged"


def test_saturated_outranks_job_states():
    prev = _sample([_job("run-a", 1000)], at=T_PREV, pids_current=880)
    cur = _sample([_job("run-a", 1500)], pids_current=900)
    state = classify(prev, cur, {"run-a": _rec()})
    assert state["state"] == "saturated"
    (job,) = state["jobs"]
    assert job["verdict"] == "advancing"
    assert state["pids_capacity"] == 1024


def test_saturation_floor_is_the_system_reserve():
    # Capacity 800: the ratio's line is 680, the reserve
    # floor is 800 - 128 = 672. A table at 675 reads
    # saturated on the floor alone — program work is
    # refused while the free remainder is inside the
    # reserve, whatever the ratio's line says.
    prev = _sample([], at=T_PREV, pids_current=660, pids_declared=800)
    cur = _sample([], pids_current=675, pids_declared=800)
    state = classify(prev, cur, {})
    assert state["state"] == "saturated"
    assert state["pids_capacity"] == 800


def test_declared_capacity_wins_over_pids_max():
    prev = _sample([], at=T_PREV, pids_current=80)
    cur = _sample([], pids_current=90, pids_declared=100)
    state = classify(prev, cur, {})
    assert state["pids_capacity"] == 100
    assert state["state"] == "saturated"


def test_idle_when_no_jobs():
    state = classify(_sample([], at=T_PREV), _sample([]), {})
    assert state["state"] == "idle"
    assert state["jobs"] == []


def test_tree_gone():
    prev = _sample([_job("run-a", 1000)], at=T_PREV)
    cur = _sample([_job("run-a", 1000, alive=False)])
    state = classify(prev, cur, {"run-a": _rec()})
    (job,) = state["jobs"]
    assert job["verdict"] == "gone"
    assert job["tree_alive"] is False
    assert job["cpu_delta_s"] is None
    assert state["state"] == "idle"


def test_mixed_advancing_and_wedged():
    prev = _sample([_job("run-a", 1000), _job("run-b", 2000, pid=5151)], at=T_PREV)
    cur = _sample([_job("run-a", 1600), _job("run-b", 2000, pid=5151)])
    records = {"run-a": _rec(), "run-b": _rec(caller="other", first_seen=SEEN_OLD)}
    state = classify(prev, cur, records)
    assert state["state"] == "advancing"
    verdicts = {j["run_id"]: j["verdict"] for j in state["jobs"]}
    assert verdicts == {"run-a": "advancing", "run-b": "wedged"}


def test_first_sample_ever_no_deltas_no_wedged():
    # Even a job whose stamps are past grace and timeout
    # verdicts nothing on the first sample: no delta exists
    # and a classification issues on two samples.
    cur = _sample([_job("run-a", 5000)])
    state = classify(None, cur, {"run-a": _rec(first_seen=SEEN_OLD, timeout_s=60)})
    (job,) = state["jobs"]
    assert job["verdict"] == "stalled"
    assert job["cpu_delta_s"] is None
    assert job["cpu_s"] == 50.0
    assert state["state"] == "advancing"


def test_job_absent_now_is_omitted():
    prev = _sample([_job("run-a", 1000), _job("run-b", 2000, pid=5151)], at=T_PREV)
    cur = _sample([_job("run-b", 2100, pid=5151)])
    state = classify(prev, cur, {"run-b": _rec()})
    assert [j["run_id"] for j in state["jobs"]] == ["run-b"]


def test_new_job_in_second_sample_is_stalled():
    prev = _sample([], at=T_PREV)
    cur = _sample([_job("run-a", 700)])
    state = classify(prev, cur, {"run-a": _rec(first_seen=SEEN_OLD, timeout_s=60)})
    (job,) = state["jobs"]
    assert job["verdict"] == "stalled"
    assert job["cpu_delta_s"] is None


def test_sample_hz_overrides_default():
    prev = _sample([_job("run-a", 2000)], at=T_PREV)
    cur = _sample([_job("run-a", 2500)], hz=1000)
    state = classify(prev, cur, {"run-a": _rec()})
    (job,) = state["jobs"]
    assert job["cpu_s"] == 2.5
    assert job["cpu_delta_s"] == 0.5
    assert job["verdict"] == "advancing"


def test_memory_faces_carry_through():
    # The sample's memory readings land on the faces as
    # read: the job's rss_bytes and the venue's cgroup
    # current / max. They move no verdict — the pair
    # verdicts exactly as the same ticks verdict without
    # them (advancing here).
    prev = _sample(
        [_job("run-a", 1000, rss=200_000_000)],
        at=T_PREV,
        memory_current_bytes=1_000_000_000,
        memory_max_bytes=16_000_000_000,
    )
    cur = _sample(
        [_job("run-a", 1500, rss=260_000_000)],
        memory_current_bytes=1_200_000_000,
        memory_max_bytes=16_000_000_000,
    )
    state = classify(prev, cur, {"run-a": _rec()})
    assert state["memory_current_bytes"] == 1_200_000_000
    assert state["memory_max_bytes"] == 16_000_000_000
    (job,) = state["jobs"]
    assert job["rss_bytes"] == 260_000_000
    assert job["verdict"] == "advancing"


def test_old_shape_sample_classifies_with_memory_absent():
    # The compatibility face: a sample in the pre-memory
    # shape — its job entries carry no rss_bytes key and
    # the sample carries no memory keys at all (an
    # old-shape store line, the record-projection leg's
    # sample) — classifies entire, its memory faces None,
    # never a crash, and its verdicts unmoved.
    bare_job = {
        "run_id": "run-a",
        "root_pid": 4242,
        "tree_alive": True,
        "cpu_ticks": 1000,
    }
    prev = _sample([bare_job], at=T_PREV)
    cur = _sample([dict(bare_job, cpu_ticks=1500)])
    state = classify(prev, cur, {"run-a": _rec()})
    assert state["memory_current_bytes"] is None
    assert state["memory_max_bytes"] is None
    (job,) = state["jobs"]
    assert job["rss_bytes"] is None
    assert job["verdict"] == "advancing"
    assert state["state"] == "advancing"


def test_write_state_schema_and_name(tmp_path):
    state = classify(
        _sample([], at=T_PREV), _sample([_job("run-a", 1500)]), {"run-a": _rec()}
    )
    target = vc.write_state(state, tmp_path)
    assert target == tmp_path / "venue-state-test-venue.json"
    written = json.loads(target.read_text())
    assert set(written) == {
        "venue",
        "state",
        "sampled_at",
        "pids_current",
        "pids_capacity",
        "cores",
        "memory_current_bytes",
        "memory_max_bytes",
        "jobs",
    }
    (job,) = written["jobs"]
    assert set(job) == {
        "run_id",
        "caller",
        "root_pid",
        "tree_alive",
        "cpu_s",
        "cpu_delta_s",
        "rss_bytes",
        "verdict",
    }


def _evidence_job(run_id, ticks, live=True):
    return {
        "run_id": run_id,
        "root_pid": None,
        "session_live": live,
        "record_standing": True,
        "evidence_ticks": ticks,
    }


def _evidence_sample(jobs, at=T_NOW):
    return {
        "venue": "test-venue",
        "at": at,
        "hz": 1,
        "signal": "evidence",
        "pids_current": len(jobs),
        "pids_max": None,
        "jobs": jobs,
    }


def test_evidence_leg_frozen_pair_is_evidence_frozen_at_any_age():
    # The same frozen pair that verdicts wedged over
    # process ticks (test_frozen_past_grace_is_wedged)
    # verdicts evidence-frozen on the projection leg: the
    # record is old (first seen 1320 s before T_NOW) and
    # the freeze composes no wedged verdict at any age.
    # The face carries the evidence names and no process
    # names — no cpu face, no tree face.
    prev = _evidence_sample([_evidence_job("run-a", 3540)], at=T_PREV)
    cur = _evidence_sample([_evidence_job("run-a", 3540)])
    state = classify(prev, cur, {"run-a": _rec(first_seen=SEEN_OLD)})
    assert state["state"] == "evidence-frozen"
    assert state["signal"] == "evidence"
    (job,) = state["jobs"]
    assert job["verdict"] == "evidence-frozen"
    assert job["evidence_s"] == 3540.0
    assert job["evidence_delta_s"] == 0.0
    assert job["session_live"] is True and job["record_standing"] is True
    assert "cpu_s" not in job and "cpu_delta_s" not in job
    assert "tree_alive" not in job


def test_evidence_leg_advancing_and_gone():
    prev = _evidence_sample([_evidence_job("run-a", 100)], at=T_PREV)
    cur = _evidence_sample([_evidence_job("run-a", 460)])
    state = classify(prev, cur, {"run-a": _rec()})
    assert state["state"] == "advancing"
    assert state["jobs"][0]["verdict"] == "evidence-advancing"
    assert state["jobs"][0]["evidence_delta_s"] == 360.0
    dead = _evidence_sample([_evidence_job("run-a", 460, live=False)])
    state = classify(cur, dead, {"run-a": _rec()})
    assert state["jobs"][0]["verdict"] == "gone"
    assert state["state"] == "idle"


def _process_job_on_projection(run_id, ticks, alive=True, hz=100, **extra):
    """A process face as the Colab process read lands it on
    a projection sample: the process names, at the job's
    own hz, beside the leg's evidence faces."""
    job = {
        "run_id": run_id,
        "root_pid": 4242,
        "tree_alive": alive,
        "cpu_ticks": ticks,
        "hz": hz,
        "rss_bytes": 2048,
    }
    job.update(extra)
    return job


def test_mixed_process_job_wedges_on_real_ticks():
    # The first honest Colab wedged: a projection sample
    # whose process-read job froze on real ticks past its
    # grace verdicts wedged, in the process vocabulary,
    # while its evidence sibling on the same sample
    # verdicts evidence-frozen — each face keeping its own
    # names, the state signal naming the mix.
    prev = _evidence_sample(
        [_process_job_on_projection("run-p", 5000), _evidence_job("run-e", 3540)],
        at=T_PREV,
    )
    cur = _evidence_sample(
        [_process_job_on_projection("run-p", 5000), _evidence_job("run-e", 3540)]
    )
    recs = {"run-p": _rec(first_seen=SEEN_OLD), "run-e": _rec(first_seen=SEEN_OLD)}
    state = classify(prev, cur, recs)
    assert state["signal"] == "mixed"
    assert state["state"] == "wedged"
    proc, evid = state["jobs"]
    assert proc["verdict"] == "wedged"
    assert proc["cpu_s"] == 50.0
    assert proc["cpu_delta_s"] == 0.0
    assert "evidence_s" not in proc
    assert evid["verdict"] == "evidence-frozen"
    assert "cpu_s" not in evid and "tree_alive" not in evid


def test_mixed_process_job_advancing_on_real_ticks():
    prev = _evidence_sample([_process_job_on_projection("run-p", 5000)], at=T_PREV)
    cur = _evidence_sample([_process_job_on_projection("run-p", 6200)])
    state = classify(prev, cur, {"run-p": _rec(first_seen=SEEN_OLD)})
    assert state["signal"] == "process"
    assert state["state"] == "advancing"
    (job,) = state["jobs"]
    assert job["verdict"] == "advancing"
    assert job["cpu_delta_s"] == 12.0


def test_mixed_face_change_breaks_the_delta():
    # A job whose face changed kind between samples has no
    # honest delta in either direction: evidence last pass
    # and process now (a first read standing) verdicts
    # stalled on its new face, never advancing on the
    # difference between two quantities; process last pass
    # and evidence now verdicts stalled likewise.
    prev = _evidence_sample([_evidence_job("run-p", 7200)], at=T_PREV)
    cur = _evidence_sample([_process_job_on_projection("run-p", 999999)])
    state = classify(prev, cur, {"run-p": _rec(first_seen=SEEN_OLD)})
    (job,) = state["jobs"]
    assert job["verdict"] == "stalled"
    assert job["cpu_delta_s"] is None
    prev = _evidence_sample([_process_job_on_projection("run-p", 999999)], at=T_PREV)
    cur = _evidence_sample([_evidence_job("run-p", 7200)])
    state = classify(prev, cur, {"run-p": _rec(first_seen=SEEN_OLD)})
    (job,) = state["jobs"]
    assert job["verdict"] == "stalled"
    assert job["evidence_delta_s"] is None


def test_mixed_payload_face_carried_and_decides_nothing():
    # The payload's own progress stamp rides the face and
    # softens nothing: a tree frozen on real ticks past
    # grace verdicts wedged with a payload stamp standing
    # later than both samples.
    prev = _evidence_sample(
        [_process_job_on_projection("run-p", 5000)], at=T_PREV
    )
    cur = _evidence_sample(
        [
            _process_job_on_projection(
                "run-p", 5000, payload_progress_at=1795500000
            )
        ]
    )
    state = classify(prev, cur, {"run-p": _rec(first_seen=SEEN_OLD)})
    (job,) = state["jobs"]
    assert job["verdict"] == "wedged"
    assert job["payload_progress_at"] == 1795500000


def test_write_state_failure_leaves_standing_file(tmp_path):
    state = classify(None, _sample([]), {})
    target = vc.write_state(state, tmp_path)
    before = target.read_bytes()

    def _denied(path, data, mode=None):
        raise PermissionError("write denied")

    original = vc.staged_write
    vc.staged_write = _denied
    try:
        with pytest.raises(PermissionError):
            vc.write_state({**state, "state": "saturated"}, tmp_path)
    finally:
        vc.staged_write = original
    assert target.read_bytes() == before

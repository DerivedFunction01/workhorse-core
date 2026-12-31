"""The reap-suspension lift re-proof, staged (cure (2)).
The standing reap-suspension (venue_actuate's
suspended_callers declaration, config/reap-suspensions
"""

from datetime import datetime, timezone

from unit_harness import lease  # noqa: F401

reap_rebind = lease.reap_rebind
_leaves = reap_rebind._runner_leaves()
classify = _leaves["venue_classify"].classify
reap_decisions = _leaves["venue_actuate"].reap_decisions

PROGRAMME = "results-program"
SPECIMEN_A = "results-counts-item1-specimen-a-20260101T000000Z"
SPECIMEN_B = "results-phase1-d1-refire-20260103T000000Z"
DEAD_PROBE = "results-capture-10001full-20260102T000000Z"

T_PREV = "2026-01-01T02:00:00+00:00"
T_NOW = "2026-01-01T04:00:00+00:00"
NOW_EPOCH = datetime(2026, 1, 1, 4, 0, tzinfo=timezone.utc).timestamp()

ALIVE_FACE = {
    "root_pid_alive": True,
    "run_dir_present": True,
    "heartbeat_advanced": True,
}
DEAD_FACE = {"root_pid_alive": False, "run_dir_present": False}


def _record(state="running"):
    return {
        "state": state,
        "caller": f"{PROGRAMME}:lane-a",
        "started_at": "2026-01-01T00:00:00+00:00",
        "timeout_s": 43200,
    }


def _process_sample(run_id, ticks, at):
    return {
        "venue": "colab",
        "at": at,
        "hz": 1,
        "signal": "evidence",
        "pids_current": 1,
        "pids_max": None,
        "jobs": [
            {
                "run_id": run_id,
                "root_pid": 4242,
                "tree_alive": True,
                "cpu_ticks": ticks,
                "hz": 100,
                "rss_bytes": 2048,
            }
        ],
        "errors": [],
    }


def _wedged_state(run_id):
    """Specimen-a's cured classification, derived — not
    fabricated: its two process samples classify through
    """
    return {
        "venue": "colab",
        "state": "wedged",
        "signal": "process",
        "jobs": [
            {
                "run_id": run_id,
                "caller": f"{PROGRAMME}:lane-a",
                "root_pid": 4242,
                "tree_alive": True,
                "cpu_s": 50.0,
                "cpu_delta_s": 0.0,
                "rss_bytes": 2048,
                "verdict": "wedged",
            }
        ],
    }


def test_specimen_a_classifies_wedged_on_real_ticks():
    prev = _process_sample(SPECIMEN_A, 5000, T_PREV)
    cur = _process_sample(SPECIMEN_A, 5000, T_NOW)
    state = classify(prev, cur, {SPECIMEN_A: _record()})
    (job,) = state["jobs"]
    assert job["verdict"] == "wedged"
    assert job["cpu_delta_s"] == 0.0
    assert state["state"] == "wedged"


def test_specimen_a_is_not_reaped_on_its_alive_face():
    decisions, suspended, uncorroborated = reap_decisions(
        _wedged_state(SPECIMEN_A),
        {SPECIMEN_A: _record()},
        now_epoch=NOW_EPOCH,
        pidless=True,
        suspended_callers=frozenset(),
        corroboration={SPECIMEN_A: ALIVE_FACE},
    )
    assert decisions == []
    assert suspended == []
    assert len(uncorroborated) == 1
    assert uncorroborated[0]["run_id"] == SPECIMEN_A
    assert uncorroborated[0]["face"] == "alive"


def test_specimen_a_is_named_suspended_under_the_declaration():
    decisions, suspended, uncorroborated = reap_decisions(
        _wedged_state(SPECIMEN_A),
        {SPECIMEN_A: _record()},
        now_epoch=NOW_EPOCH,
        pidless=True,
        suspended_callers=frozenset({PROGRAMME}),
        corroboration={},
    )
    assert decisions == []
    assert [s["run_id"] for s in suspended] == [SPECIMEN_A]
    assert suspended[0]["reason"] == "wedged"


def test_specimen_b_terminal_record_decides_nothing():
    decisions, suspended, uncorroborated = reap_decisions(
        _wedged_state(SPECIMEN_B),
        {SPECIMEN_B: _record(state="failed")},
        now_epoch=NOW_EPOCH,
        pidless=True,
        suspended_callers=frozenset(),
        corroboration={SPECIMEN_B: DEAD_FACE},
    )
    assert decisions == []
    assert suspended == []
    assert uncorroborated == []


def test_dead_probe_convicts_with_its_corroboration_named():
    decisions, suspended, uncorroborated = reap_decisions(
        _wedged_state(DEAD_PROBE),
        {DEAD_PROBE: _record()},
        now_epoch=NOW_EPOCH,
        pidless=True,
        suspended_callers=frozenset(),
        corroboration={DEAD_PROBE: DEAD_FACE},
    )
    assert len(decisions) == 1
    assert decisions[0]["run_id"] == DEAD_PROBE
    assert decisions[0]["reason"] == "wedged"
    assert decisions[0]["evidence"]["corroboration"] == "root-pid-dead"
    assert uncorroborated == []


def test_the_lifted_set_reaps_nothing():
    # The lift-safety property over the programme's
    # standing set: with the declaration empty, specimen-a
    for run_id, rec, face in (
        (SPECIMEN_A, _record(), ALIVE_FACE),
        (SPECIMEN_B, _record(state="failed"), DEAD_FACE),
    ):
        decisions, _suspended, _uncorroborated = reap_decisions(
            _wedged_state(run_id),
            {run_id: rec},
            now_epoch=NOW_EPOCH,
            pidless=True,
            suspended_callers=frozenset(),
            corroboration={run_id: face},
        )
        assert decisions == []

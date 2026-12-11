"""The reap-suspension lift re-proof, staged (cure (2)).

The standing reap-suspension (venue_actuate's
suspended_callers declaration, config/reap-suspensions
.json) was declared after the frozen-evidence incident —
nine kills on verdicts composed from frozen record
projections — and its lift condition, as the machinery's
own text carries it, is that the classifier cure lands
and is proven against that night's reap set. Cure (1)
renamed the projection's signal honestly; cure (2) (the
Colab process read, colab_sample) gives the classifier
the real quantity. This suite is the staged proof over
that night's set, in record+read form, in the tracked
specimen example's shape (config/reap-specimens.example
.json: the programme, its false-reap specimen and taxed
specimen, and the dead probe — fictional ids, fixed):

- specimen-a, the false reap: frozen on the projection
  while its root stood alive and its heartbeat advanced.
  Over the cured machinery its two process samples —
  frozen on REAL ticks, past grace — classify wedged
  (the cure convicts the quantity honestly), and the
  decision seam, handed the specimen's fresh face (every
  leg alive), decides nothing: uncorroborated, face
  alive. Under the suspension it is named suspended
  before corroboration is ever asked.
- specimen-b, the taxed specimen: its record stands
  terminal in the store. The seam decides nothing on a
  terminal record, whatever face it is handed.
- the dead probe: a wedged process tree whose fresh
  face reads its root dead and its run directory gone
  convicts, with the corroboration named.

The set-level pin closes the proof: over the programme's
standing set with the suspension lifted (an empty
declaration), the seam's decisions are empty entire —
lifting cannot reap the set's living or settled members
on the cured faces. THE LIFT ITSELF IS NOT THIS SUITE'S
ACT: the declaration is untracked deployment data, and
editing it is a separate act on this proof's face, by
the seat that owns the suspension. This suite stages
the proof the lift condition names; it declares nothing.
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
    the cured classifier in this suite's first pin, and
    the seam pins below consume states of exactly this
    shape."""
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
    # on its alive face and specimen-b on its terminal
    # record between them produce no decision at all.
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

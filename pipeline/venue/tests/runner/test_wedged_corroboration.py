"""The frozen-projection classifier cure: a wedged
verdict licenses no reap without corroborating death
evidence from a fresh face (venue_classify.death_evidence,
consumed at venue_actuate.reap_decisions — the one seam
both actuator legs share).

The specimens are the recorded sets the cure was priced
against, driven over their recorded evidence:

- The false reaps (scratch-settle-b/correlation-table.md,
  the recorded night, plus the suspension plan's own
  specimen): nine runs reaped on a frozen
  "wedged" verdict (cpu_delta_s 0.0 on every stamped
  record, the actuator's own exit code 143 on every
  `reaped` block — the payload found standing trees and
  killed them) while their payloads were alive in
  jittered backoff. Two carry independent venue-side
  alive reads in the record: l14-ir read advancing at
  22:46:15Z, reaped 23:00:33Z; the conjunction cr-eq
  read alive by the ps sampler 54 s before its
  01:28:01Z reap. On their recorded evidence — a fresh
  face reading the tree alive — every one classifies
  NON-REAPABLE under the cure.
- The genuinely dead (wedged reaps, settled
  over verified-gone trees by the trees' own exit
  stamps): on their recorded evidence — a fresh face
  reading the root pid dead — every one still CONVICTS.

Dummy-first in the suite's standing form: the seam is
pure over hand-built state dicts and records; no venue,
no process, no clock is touched.
"""

import sys
import types
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

NOW = 1_800_000_000.0


def _package():
    package = types.ModuleType("runner_wc_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_wc_unit"] = package
    foundation = types.ModuleType("runner_wc_unit.foundation")

    def _epoch(value):
        try:
            return datetime.fromisoformat(str(value)).timestamp()
        except (TypeError, ValueError):
            return None

    foundation.epoch = _epoch
    foundation.staged_write = lambda path, text: Path(path).write_text(text)
    sys.modules["runner_wc_unit.foundation"] = foundation
    envelope = types.ModuleType("runner_wc_unit.envelope")
    envelope.SYSTEM_RESERVE_THREADS = 2
    sys.modules["runner_wc_unit.envelope"] = envelope
    return package


_package()
vc = load_module(
    "runner_wc_unit.venue_classify",
    REPO / "sync" / "runner" / "venue_classify.py",
    register=True,
)
va = load_module(
    "runner_wc_unit.venue_actuate",
    REPO / "sync" / "runner" / "venue_actuate.py",
    register=True,
)

ALIVE = {"root_pid_alive": True, "run_dir_present": True}
DEAD_PID = {"root_pid_alive": False}
DEAD_DIR = {"run_dir_present": False}
DEAD_HEARTBEAT = {"heartbeat_advanced": False}


def _decide(run_id, face, *, caller="lane-a", pidless=False, suspended_callers=frozenset()):
    state = {
        "venue": "local-fixture",
        "state": "wedged",
        "jobs": [
            {
                "run_id": run_id,
                "caller": caller,
                "root_pid": None if pidless else 4242,
                "tree_alive": True,
                "cpu_s": 120.0,
                "cpu_delta_s": 0.0,
                "verdict": "wedged",
            }
        ],
    }
    recs = {
        run_id: {
            "state": "running",
            "caller": caller,
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 43200,
        }
    }
    corroboration = None if face is None else {run_id: face}
    return va.reap_decisions(
        state,
        recs,
        now_epoch=NOW,
        pidless=pidless,
        suspended_callers=suspended_callers,
        corroboration=corroboration,
    )


# --- the fresh face's vocabulary ---


def test_each_death_leg_corrobates_and_names_itself():
    assert vc.death_evidence(DEAD_PID) == "root-pid-dead"
    assert vc.death_evidence(DEAD_DIR) == "run-dir-gone"
    assert vc.death_evidence(DEAD_HEARTBEAT) == "heartbeat-not-advancing"
    assert vc.DEATH_EVIDENCES == (
        "root-pid-dead",
        "run-dir-gone",
        "heartbeat-not-advancing",
    )


def test_life_and_silence_are_never_death_evidence():
    # A leg reading life corroborates nothing; a leg
    # unread (None) is silence, not a reading; a face
    # never taken is not a dict at all.
    assert vc.death_evidence(ALIVE) is None
    assert vc.death_evidence({"root_pid_alive": None}) is None
    assert vc.death_evidence({}) is None
    assert vc.death_evidence(None) is None
    assert vc.death_evidence("wedged") is None


def test_face_reading_names_dead_alive_unread():
    assert vc.face_reading(DEAD_PID) == "dead"
    assert vc.face_reading(ALIVE) == "alive"
    assert vc.face_reading({"root_pid_alive": None}) == "unread"
    assert vc.face_reading(None) == "unread"


# --- the seam ---


def test_wedged_without_any_face_is_withheld_unread():
    decisions, suspended, uncorroborated = _decide("run-w", None)
    assert decisions == [] and suspended == []
    assert uncorroborated == [
        {"run_id": "run-w", "caller": "lane-a", "reason": "wedged", "face": "unread"}
    ]


def test_wedged_with_an_alive_face_is_withheld_alive():
    decisions, suspended, uncorroborated = _decide("run-w", ALIVE)
    assert decisions == [] and suspended == []
    assert uncorroborated[0]["face"] == "alive"


def test_wedged_with_a_dead_face_decides_and_stamps_the_evidence():
    for face, name in (
        (DEAD_PID, "root-pid-dead"),
        (DEAD_DIR, "run-dir-gone"),
        (DEAD_HEARTBEAT, "heartbeat-not-advancing"),
    ):
        decisions, suspended, uncorroborated = _decide("run-w", face)
        assert suspended == [] and uncorroborated == []
        assert len(decisions) == 1
        assert decisions[0]["evidence"]["corroboration"] == name


def test_the_requirement_binds_the_pidless_form_too():
    decisions, _s, uncorroborated = _decide("run-w", None, pidless=True)
    assert decisions == [] and uncorroborated[0]["face"] == "unread"
    decisions, _s, _u = _decide("run-w", DEAD_PID, pidless=True)
    assert len(decisions) == 1


def test_suspension_is_named_before_corroboration():
    # A suspended run with no face at all reports
    # reap-suspended, never reap-uncorroborated: the
    # standing hold is the named reason while it stands.
    decisions, suspended, uncorroborated = _decide(
        "run-d",
        None,
        caller="results-program:lane-02",
        suspended_callers=frozenset({"results-program"}),
    )
    assert decisions == [] and uncorroborated == []
    assert [s["run_id"] for s in suspended] == ["run-d"]


# --- the recorded specimens ---

# The nine actuator reaps plus the suspension's
# specimen (run id, reaped.at as stamped in the run's
# record / the suspension plan).
# Every record's verdict face is the same: verdict
# "wedged", cpu_delta_s 0.0, timeout_s 43200, the
# actuator's exit code 143 — a standing tree killed by
# the reap itself. The fresh face on the recorded
# evidence reads the tree alive (see the module
# docstring for the two independent alive reads).
FALSE_REAPS = [
    "derivative-efts-hits-s01-s0elim-shared-20261204T221004Z",
    "derivative-efts-hits-s01-s1ref-shared-20261204T221015Z",
    "derivative-efts-counts-item2-l14-ir-20261204T221347Z",
    "derivative-efts-counts-s01-s1lock-ir-20261204T214550Z",
    "derivative-efts-counts-item2-ir-cr-20261204T224053Z",
    "derivative-efts-counts-item2-fx-cr-20261204T224104Z",
    "derivative-efts-counts-item2-cr-eq-20261204T224118Z",
    "derivative-efts-counts-item2-cp-cr-20261204T224131Z",
    "derivative-efts-counts-item2-ir-eq-20261204T224600Z",
    "derivative-efts-counts-item2-cr-eq-20261205T011151Z",
]

# The wedged reaps over genuinely dead trees:
# each settled by the tree's own exit stamp (0, 0, 0, 1)
# over a verified-gone table — the fresh face their
# settlements record reads the root pid dead.
GENUINELY_DEAD = [
    "derivative-capture-29302full-20261202T021839Z",
    "derivative-scan-1533526-20261202T000109Z",
    "b3-t09full-20261202T175254Z",
    "derivative-batch2-slice1-liquid-20261202T023040Z",
]


def test_every_false_reap_specimen_classifies_non_reapable():
    for run_id in FALSE_REAPS:
        decisions, suspended, uncorroborated = _decide(
            run_id, ALIVE, caller="results-program:lane-02", pidless=True
        )
        assert decisions == [], run_id
        assert suspended == [], run_id
        assert uncorroborated == [
            {
                "run_id": run_id,
                "caller": "results-program:lane-02",
                "reason": "wedged",
                "face": "alive",
            }
        ], run_id


def test_every_genuinely_dead_specimen_still_convicts():
    for run_id in GENUINELY_DEAD:
        decisions, suspended, uncorroborated = _decide(
            run_id, DEAD_PID, caller="results-program:lane-02", pidless=True
        )
        assert suspended == [] and uncorroborated == [], run_id
        assert len(decisions) == 1, run_id
        assert decisions[0]["reason"] == "wedged", run_id
        assert decisions[0]["evidence"]["corroboration"] == "root-pid-dead", run_id

"""Duty election: the holder is a pure function of the
candidates' mirrored heartbeats and the priority order -
both up, either alone, neither, and the mid-duty death.
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(VENUE))

from sync.runner import duty_election  # noqa: E402

NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)
CANDS = ["machine-a", "machine-b"]


def _hb(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


def test_both_up_the_priority_first_holds():
    out = duty_election.elect(CANDS, {"machine-a": _hb(1), "machine-b": _hb(1)}, NOW)
    assert out["holder"] == "machine-a"


def test_first_stale_the_second_holds():
    out = duty_election.elect(CANDS, {"machine-a": _hb(30), "machine-b": _hb(1)}, NOW)
    assert out["holder"] == "machine-b"


def test_neither_fresh_the_vm_holds():
    out = duty_election.elect(CANDS, {"machine-a": _hb(30), "machine-b": None}, NOW)
    assert out["holder"] == "vm"


def test_mid_duty_death_moves_at_the_next_read():
    before = duty_election.elect(CANDS, {"machine-a": _hb(1), "machine-b": _hb(1)}, NOW)
    later = NOW + timedelta(minutes=6)
    after = duty_election.elect(
        CANDS, {"machine-a": _hb(1), "machine-b": (NOW + timedelta(minutes=5)).isoformat()}, later)
    assert before["holder"] == "machine-a"
    assert after["holder"] == "machine-b", "a holder whose heartbeat stops is out at the freshness bound"


def test_no_candidates_the_vm_holds():
    assert duty_election.elect([], {}, NOW)["holder"] == "vm"


def test_a_standing_stop_keeps_the_duty_on_the_vm():
    out = duty_election.elect(CANDS, {"machine-a": _hb(1), "machine-b": _hb(1)}, NOW, stop="halt")
    assert out["holder"] == "vm" and out["stop"] == "halt"
    out = duty_election.elect(CANDS, {"machine-a": _hb(1)}, NOW, stop="kill")
    assert out["holder"] == "vm"

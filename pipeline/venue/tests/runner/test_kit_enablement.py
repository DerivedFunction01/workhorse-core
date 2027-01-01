"""Kit enablement as a chain: enablement sits at the
highest standing node and rolls on positive evidence -
roll-down on the holder's aged stopping stamp, failback
when a higher node stands again, the VM floor when no
node stands, no roll on silence, and the epoch fence on
every roll.
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(VENUE))

from sync.runner import kit_enablement as ke  # noqa: E402

NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)
CHAIN = ["machine-a", "machine-b"]


def _iso(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


def _faces(a_stop=None, a_hb=None, b_stop=None, b_hb=None):
    return {"machine-a": {"stopping_at": a_stop, "heartbeat_at": a_hb},
            "machine-b": {"stopping_at": b_stop, "heartbeat_at": b_hb}}


def test_enablement_defaults_off_and_enable_carries_an_epoch(tmp_path):
    assert ke.read_record(tmp_path)["holder"] is None
    rec = ke.enable(tmp_path, "machine-a", source="test", now=NOW)
    assert rec["holder"] == "machine-a" and rec["epoch"] == 1


def test_no_holder_no_seat_the_enable_is_the_base_act(tmp_path):
    faces = _faces(a_hb=_iso(1), b_hb=_iso(1))
    assert ke.chain_seat(tmp_path, CHAIN, faces, now=NOW) is None


def test_roll_down_on_the_holders_aged_stopping_stamp(tmp_path):
    ke.enable(tmp_path, "machine-a", source="test", now=NOW)
    out = ke.chain_seat(tmp_path, CHAIN, _faces(a_stop=_iso(10), b_hb=_iso(1)), now=NOW)
    assert out["to"] == "machine-b" and out["why"] == "roll-down" and out["epoch"] == 2
    assert ke.read_record(tmp_path)["holder"] == "machine-b"


def test_silence_grounds_no_roll(tmp_path):
    ke.enable(tmp_path, "machine-a", source="test", now=NOW)
    assert ke.chain_seat(tmp_path, CHAIN, _faces(b_hb=_iso(1)), now=NOW) is None
    assert ke.chain_seat(tmp_path, CHAIN, _faces(a_stop=_iso(1), b_hb=_iso(1)), now=NOW) is None


def test_roll_to_the_floor_and_resume_off_it(tmp_path):
    ke.enable(tmp_path, "machine-a", source="test", now=NOW)
    out = ke.chain_seat(tmp_path, CHAIN, _faces(a_stop=_iso(10)), now=NOW)
    assert out["to"] == "vm" and out["why"] == "floor"
    out = ke.chain_seat(tmp_path, CHAIN, _faces(b_hb=_iso(1)), now=NOW)
    assert out["to"] == "machine-b" and out["why"] == "floor-resume"


def test_failback_a_higher_node_standing_again_resumes(tmp_path):
    ke.enable(tmp_path, "machine-b", source="test", now=NOW)
    out = ke.chain_seat(tmp_path, CHAIN, _faces(a_hb=_iso(1), b_hb=_iso(1)), now=NOW)
    assert out["to"] == "machine-a" and out["why"] == "failback"


def test_a_disabled_node_is_skipped_both_ways(tmp_path):
    ke.enable(tmp_path, "machine-a", source="test", now=NOW)
    ke.disable(tmp_path, "machine-b", source="test", now=NOW)
    out = ke.chain_seat(tmp_path, CHAIN, _faces(a_stop=_iso(10), b_hb=_iso(1)), now=NOW)
    assert out["to"] == "vm", "a disabled standby is passed over, down to the floor"


def test_disable_vacates_and_the_chain_seats_nothing(tmp_path):
    ke.enable(tmp_path, "machine-a", source="test", now=NOW)
    rec = ke.disable(tmp_path, "machine-a", source="test", now=NOW)
    assert rec["holder"] is None
    assert ke.chain_seat(tmp_path, CHAIN, _faces(a_hb=_iso(1), b_hb=_iso(1)), now=NOW) is None


def test_the_fence_a_stale_grant_and_a_stop_bind_the_act_path(tmp_path):
    rec = ke.enable(tmp_path, "machine-a", source="test", now=NOW)
    grant = {**ke.grant_for(rec, "machine-a"), "confirmed_at": NOW.isoformat()}
    assert ke.kit_may_act(grant, "machine-a", NOW) is True
    stale = {**grant, "confirmed_at": _iso(30)}
    assert ke.kit_may_act(stale, "machine-a", NOW) is False
    assert ke.kit_may_act(grant, "machine-a", NOW, stop="halt") is False
    assert ke.grant_for(rec, "machine-b") is None

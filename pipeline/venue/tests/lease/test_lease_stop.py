"""The lease stop: the recorded state every minting path
reads - set, read, gate, kill, resume - over a scratch
repo with a stub colab callable.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(VENUE))

from sync.lease.core import records  # noqa: E402
from sync.lease.lifecycle import lease_stop  # noqa: E402

NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)


class _Result:
    returncode = 0
    stdout = ""
    stderr = ""


def _colab(*args, **kwargs):
    return _Result()


def _repo(tmp_path):
    (tmp_path / "var").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    return tmp_path


def test_stop_round_trip_and_gate(tmp_path):
    repo = _repo(tmp_path)
    assert lease_stop.current(repo) is None
    assert lease_stop.mint_refusal(repo) is None
    lease_stop.set_stop(repo, "halt", source="test", now_dt=NOW)
    stop = lease_stop.current(repo)
    assert stop["level"] == "halt" and stop["source"] == "test"
    refusal = lease_stop.mint_refusal(repo)
    assert refusal["action"] == "refused-stop" and refusal["stop"] == "halt"
    assert lease_stop.clear_stop(repo) is True
    assert lease_stop.current(repo) is None
    assert lease_stop.mint_refusal(repo) is None


def test_kill_releases_colab_leases_and_spares_local(tmp_path):
    repo = _repo(tmp_path)
    base = {"shape": "cpu", "acquired_at": NOW.isoformat(),
            "deadline": "2027-01-02T00:00:00+00:00", "jobs": []}
    records.save_record(repo, {**base, "session": "fable-fleet-01"})
    records.save_record(repo, {**base, "session": "machine-a", "venue": "local"})
    lease_stop.set_stop(repo, "kill", source="test", now_dt=NOW)
    out = lease_stop.execute_kill(_colab, repo)
    assert [o["action"] for o in out] == ["released"]
    assert records.load_record(repo, "fable-fleet-01") is None
    assert records.load_record(repo, "machine-a") is not None
    # Idempotent: a second broadcast finds nothing to do.
    assert lease_stop.execute_kill(_colab, repo) == []

"""The contention tunables carry env-backed defaults:
each value reads its VENUE_* name at use through the one
tunables home, so retuning the launch window is a config
act, not a code change. The stub lands on the tunables
module's own env binding - the single seam every
consumer's reader passes through.
"""

import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "sync"))

from runner import launch, reader, upload_window  # noqa: E402
import transfer  # noqa: E402


def _env(values):
    return types.SimpleNamespace(
        get=lambda name, default=None: values.get(name, default))


def test_run_dir_attempt_budget_default_and_override(monkeypatch):
    assert upload_window.run_dir_attempt_budget_s() == 40
    monkeypatch.setattr(upload_window.tunables, "env",
                        _env({"VENUE_RUN_DIR_ATTEMPT_BUDGET_S": "25"}))
    assert upload_window.run_dir_attempt_budget_s() == 25
    assert upload_window.run_dir_attempt_timeout_s(0, 300) == 25


def test_probe_attempt_budget_default_and_override(monkeypatch):
    assert upload_window.probe_attempt_budget_s() == 40
    monkeypatch.setattr(upload_window.tunables, "env",
                        _env({"VENUE_RUN_PROBE_ATTEMPT_BUDGET_S": "25"}))
    assert upload_window.probe_attempt_budget_s() == 25
    assert upload_window.probe_attempt_timeout_s(0, 300) == 25


def test_plant_probe_timeout_default_and_override(monkeypatch):
    assert launch.plant_probe_timeout_s() == 120
    monkeypatch.setattr(launch.tunables, "env",
                        _env({"VENUE_RUN_PLANT_PROBE_TIMEOUT_S": "45"}))
    assert launch.plant_probe_timeout_s() == 45


def test_poll_failure_bound_default_and_override(monkeypatch):
    assert reader.poll_failure_bound() == 3
    monkeypatch.setattr(reader.tunables, "env",
                        _env({"VENUE_RUN_POLL_FAILURE_BOUND": "5"}))
    assert reader.poll_failure_bound() == 5


def test_transfer_tunables_default_and_override(monkeypatch):
    assert transfer.part_attempts() == 3
    assert transfer.part_backoff_s() == 5
    assert transfer.transfer_budget_s() == 1200
    assert transfer.health_window_minutes() == 30
    monkeypatch.setattr(transfer.tunables, "env", _env({
        "VENUE_RUN_PART_ATTEMPTS": "4",
        "VENUE_RUN_PART_BACKOFF_S": "2",
        "VENUE_TRANSFER_UPLOAD_BUDGET_S": "900",
        "VENUE_RUN_HEALTH_WINDOW_MINUTES": "15",
    }))
    assert transfer.part_attempts() == 4
    assert transfer.part_backoff_s() == 2
    assert transfer.transfer_budget_s() == 900
    assert transfer.health_window_minutes() == 15

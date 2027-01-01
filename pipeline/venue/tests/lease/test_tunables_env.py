"""The reaping tunables carry env-backed defaults:
the reap's read bounds and the absence-confirmation
window read their VENUE_LEASE_* names at use through
the one tunables home. The stub lands on the tunables
module's own env binding - the single seam every
consumer's reader passes through.
"""

import sys
import types
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(VENUE))

from sync.lease.core import foundation  # noqa: E402
from sync.lease.sessions import sessions  # noqa: E402


def _env(values):
    return types.SimpleNamespace(
        get=lambda name, default=None: values.get(name, default))


def test_reap_read_bounds_default_and_override(monkeypatch):
    assert sessions.reap_read_attempts() == 2
    assert sessions.reap_read_timeout_s() == 45
    monkeypatch.setattr(sessions.tunables, "env", _env({
        "VENUE_LEASE_REAP_READ_ATTEMPTS": "3",
        "VENUE_LEASE_REAP_READ_TIMEOUT_S": "60",
    }))
    assert sessions.reap_read_attempts() == 3
    assert sessions.reap_read_timeout_s() == 60


def test_absent_confirm_default_and_override(monkeypatch):
    assert foundation.absent_confirm_s() == 900
    monkeypatch.setattr(foundation.tunables, "env",
                        _env({"VENUE_LEASE_ABSENT_CONFIRM_S": "300"}))
    assert foundation.absent_confirm_s() == 300

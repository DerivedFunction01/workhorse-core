"""The reap's census legs degrade on a writer failure:
the census faces are re-derived whole next pass, so an
ops-route refusal on a census write defers the leg and
the pass still completes - it never dies there.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(VENUE))

from sync.lease.core import foundation  # noqa: E402
from sync.lease.lifecycle import reap as reap_mod  # noqa: E402

NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)


def _repo(tmp_path):
    (tmp_path / "var").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    return tmp_path


def test_a_writer_failure_on_a_census_leg_defers_it(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setattr(
        reap_mod.sessions, "list_snapshot", lambda *a, **k: None)

    def _raise(*a, **k):
        raise foundation.WRITER.WriterError(
            "io_error", "ops server unreachable")

    monkeypatch.setattr(
        reap_mod.access, "detect_unattributed", _raise)
    monkeypatch.setattr(
        reap_mod.orphans, "detect_nameless",
        lambda *a, **k: {"rows": []})
    out = reap_mod._reap_pass(None, repo, NOW)
    assert out["action"] == "none"
    assert out["unattributed"]["deferred"] == "unattributed"
    assert out["nameless"] == {"rows": []}
    events = (repo / "var" / "reaper-events.jsonl").read_text()
    assert "census-leg-deferred" in events


def test_a_healthy_census_leg_stands_unchanged(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setattr(
        reap_mod.sessions, "list_snapshot", lambda *a, **k: None)
    monkeypatch.setattr(
        reap_mod.access, "detect_unattributed",
        lambda *a, **k: {"detected": [], "cleared": []})
    monkeypatch.setattr(
        reap_mod.orphans, "detect_nameless",
        lambda *a, **k: {"rows": []})
    out = reap_mod._reap_pass(None, repo, NOW)
    assert out["unattributed"] == {"detected": [], "cleared": []}

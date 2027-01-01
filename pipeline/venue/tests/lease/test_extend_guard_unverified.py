"""Extend guard: the unverified-entry face is a decision,
never a failure episode (sync/extend_guard.py)."""

import importlib.util
import json
import sys
from datetime import timedelta
from importlib.machinery import SourceFileLoader
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "sync"))
import extend_guard as guard_mod  # noqa: E402

spec = importlib.util.spec_from_loader("lease_fake_harness", SourceFileLoader("lease_fake_harness", str(REPO / "tests" / "test_lease_fake" / "fake_harness.py")))
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
lease_mod = harness.lease_mod
FakeColab = harness.FakeColab
scratch_repo = harness.scratch_repo
PNOW = harness.PNOW


def test_guard_records_no_episode_for_an_unverified_entry(tmp_path, monkeypatch):
    repo = scratch_repo(tmp_path, monkeypatch)
    saved = {}
    monkeypatch.setattr(guard_mod, "_save_state", lambda repo, state: saved.update(state))
    rec = {
        "session": "hp-local",
        "venue": "local",
        "target": "hp-target",
        "shape": "local-compact",
        "shape_spec": {"gpu": None, "tpu": None, "high_mem": False},
        "rate_cu_per_hour": None,
        "caller": "alpha",
        "acquired_at": PNOW.isoformat(),
        "deadline": (PNOW + timedelta(hours=1)).isoformat(),
        "last_used_at": PNOW.isoformat(),
        "jobs": [],
    }
    var = Path(repo) / "var"
    var.mkdir(parents=True, exist_ok=True)
    (var / "lease-hp-local.json").write_text(json.dumps(rec))
    monkeypatch.setattr(lease_mod, "extend", lambda *a, **k: {"action": "extend-unverified-entry", "session": "hp-local"})
    code, lines = guard_mod.run_guard(lease_mod, FakeColab(), repo, now_dt=PNOW)
    assert code == 0
    assert lines == [{"session": "hp-local", "action": "extend-unverified-entry", "decision": True}]
    assert "hp-local" not in saved.get("episodes", {})
    assert saved["verdicts"]["hp-local"]["action"] == "extend-unverified-entry"

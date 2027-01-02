"""The family pass driver: due-stamped legs in their
standing order, speech merged by exit precedence, and a
failed leg never starving the legs behind it.
"""

import importlib.util
from importlib.machinery import SourceFileLoader
import json
import sys
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent.parent / "bin" / "venue-family-pass"
_spec = importlib.util.spec_from_loader("venue_family_pass", SourceFileLoader("venue_family_pass", str(BIN)))
fp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fp)


def _run(monkeypatch, tmp_path, exits, argv=()):
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path))
    calls = []
    table = {name: rc for (name, _a, _c), rc in zip(fp.LEGS, exits)}

    def fake_run_leg(leg_argv):
        for name, argv_known, _c in fp.LEGS:
            if tuple(leg_argv) == tuple(argv_known):
                calls.append(name)
                return table[name]
        raise AssertionError(f"unknown leg argv {leg_argv}")

    monkeypatch.setattr(fp, "run_leg", fake_run_leg)
    rc = fp.main(list(argv))
    state = json.loads((tmp_path / fp.STATE_NAME).read_text())
    return rc, calls, state


def test_fresh_state_runs_every_leg_in_order(monkeypatch, tmp_path):
    rc, calls, state = _run(monkeypatch, tmp_path, [0, 0, 0, 0, 0])
    assert rc == 0
    assert calls == [name for name, _a, _c in fp.LEGS]
    assert set(state) == {name for name, _a, _c in fp.LEGS}


def test_due_stamps_hold_the_slow_legs(monkeypatch, tmp_path):
    _run(monkeypatch, tmp_path, [0, 0, 0, 0, 0])
    rc, calls, _state = _run(monkeypatch, tmp_path, [0, 0, 0, 0, 0])
    assert rc == 0
    # An immediate second pass: the 5-minute legs are due
    # again only after their cadence; at the same instant
    # nothing is due.
    assert calls == []


def test_force_runs_one_leg_now(monkeypatch, tmp_path):
    _run(monkeypatch, tmp_path, [0, 0, 0, 0, 0])
    rc, calls, _state = _run(monkeypatch, tmp_path, [0, 0, 0, 0], argv=("--force", "extend-guard"))
    assert rc == 0
    assert calls == ["extend-guard"]


def test_speech_merges_by_precedence_and_never_starves(monkeypatch, tmp_path):
    rc, calls, _state = _run(monkeypatch, tmp_path, [1, 0, 3, 0, 0])
    assert rc == 3
    assert len(calls) == 5, "a failed first leg must not starve the rest"
    rc, calls, _state = _run(monkeypatch, tmp_path, [0, 1, 0, 0, 0], argv=("--force", "cli-guard"))
    assert rc == 1

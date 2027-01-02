"""The node-pass driver compiles and its cycle runs the
due legs, stamps state through the writer, and merges
each leg's exit onto the cycle record.
"""

import importlib.util
from importlib.machinery import SourceFileLoader
import json
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent.parent / "bin" / "venue-node-pass"
_spec = importlib.util.spec_from_loader("venue_node_pass", SourceFileLoader("venue_node_pass", str(BIN)))
np = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(np)


def test_cycle_runs_due_legs_and_stamps(tmp_path, monkeypatch):
    calls = []

    class Proc:
        returncode = 0

    def fake_run(argv, **kw):
        calls.append(argv[1])
        return Proc()

    monkeypatch.setattr(np.subprocess, "run", fake_run)
    state = {}
    record = np.cycle(tmp_path, state, 1_700_000_000.0)
    assert record["exits"] == {"sampler": 0, "liveness": 0, "transient-restore": 0,
                               "extend": 0, "catalog": 0}
    assert len(calls) == 5
    record = np.cycle(tmp_path, state, 1_700_000_030.0)
    assert record["exits"] == {"sampler": 0}, "the stamped legs hold their cadences"

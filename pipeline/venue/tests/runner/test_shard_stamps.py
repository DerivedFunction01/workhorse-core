"""Shard record stamps (shard-composition build, step 1):
the stamps are the composition's whole contract, defined
in records.py so every reader reads one shape.

- a SHARD record carries shard_parent / shard_index /
  shard_count; the PARENT carries shard_run_ids (index
  order) and shard_count; a plain run carries neither;
- the stamps enter a solo run through the dispatch
  environment's VENUE_SHARD_* trio, read by the one reader
  (shard_stamp_from_env): no trio, no stamp; a defective
  trio — partial, empty parent, non-integer, count under
  1, index outside the set — raises, never half-applies;
- a shard's launch environment carries its coordinates
  back to its script as SHARD_PARENT / SHARD_INDEX /
  SHARD_COUNT, stamped from the record by the launch
  wrapper beside the TMPDIR and share stamps.
"""

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

from sync.runner import records  # noqa: E402

TARGET = {"host": "machine.invalid", "user": "agent"}
SCRIPT = b"#!/bin/sh\ntrue\n"


def _env(parent="set-1", index="0", count="3"):
    env = {}
    if parent is not None:
        env["VENUE_SHARD_PARENT"] = parent
    if index is not None:
        env["VENUE_SHARD_INDEX"] = index
    if count is not None:
        env["VENUE_SHARD_COUNT"] = count
    return env


def test_no_trio_no_stamp():
    assert records.shard_stamp_from_env({}) is None
    assert records.shard_stamp_from_env({"VENUE_CALLER": "workhorse"}) is None


def test_complete_trio_stamps():
    assert records.shard_stamp_from_env(_env(index="2")) == {
        "shard_parent": "set-1",
        "shard_index": 2,
        "shard_count": 3,
    }


def test_partial_trio_raises():
    with pytest.raises(ValueError, match="missing VENUE_SHARD_COUNT"):
        records.shard_stamp_from_env(_env(count=None))
    with pytest.raises(ValueError, match="missing VENUE_SHARD_PARENT"):
        records.shard_stamp_from_env(_env(parent=None))


def test_empty_parent_raises():
    with pytest.raises(ValueError, match="VENUE_SHARD_PARENT is empty"):
        records.shard_stamp_from_env(_env(parent=""))


def test_non_integer_and_bounds_raise():
    with pytest.raises(ValueError, match="must be integers"):
        records.shard_stamp_from_env(_env(index="k"))
    with pytest.raises(ValueError, match="at least 1"):
        records.shard_stamp_from_env(_env(count="0"))
    with pytest.raises(ValueError, match="outside a set of 3"):
        records.shard_stamp_from_env(_env(index="3"))


def test_predicates_and_parent_stamp():
    shard = {"shard_parent": "p", "shard_index": 0, "shard_count": 2}
    parent = {}
    records.stamp_parent(parent, ["run-a", "run-b"])
    plain = {"run_id": "r"}
    assert records.is_shard(shard) and not records.is_shard(parent)
    assert records.is_shard_parent(parent) and not records.is_shard_parent(shard)
    assert not records.is_shard(plain) and not records.is_shard_parent(plain)
    assert parent == {"shard_run_ids": ["run-a", "run-b"], "shard_count": 2}


class FakeSSH:
    def __init__(self):
        self.calls = []

    def __call__(self, target, remote, input_bytes=None, timeout=90):
        step = "launch" if "launched" in remote or "nohup" in remote else (
            "mkdir" if "mkdir" in remote else "upload")
        self.calls.append((step, remote))
        out = b"launched\n" if step == "launch" else b""
        return subprocess.CompletedProcess(["ssh"], 0, out, b"")

    def remote(self, step):
        return next(remote for s, remote in self.calls if s == step)


def test_launch_env_carries_the_shard_coordinates(monkeypatch):
    """A shard record's coordinates ride its launch
    environment: the job's script reads SHARD_INDEX /
    SHARD_COUNT / SHARD_PARENT without knowing the set
    was composed for it."""
    fake = FakeSSH()
    mod = load_module("venue_run_shard_unit", REPO / "bin" / "venue-run")
    monkeypatch.setattr(mod, "_ssh", fake)
    monkeypatch.setattr(mod, "LAUNCH_BACKOFF_S", (0, 0))
    rec = {
        "run_id": "job-local-20261129T120000Z",
        "shard_parent": "job-shardset-20261129T115959Z",
        "shard_index": 1,
        "shard_count": 4,
    }
    assert mod._launch(rec, SCRIPT, TARGET) is None
    remote = fake.remote("launch")
    assert (
        "SHARD_PARENT=job-shardset-20261129T115959Z "
        "SHARD_INDEX=1 SHARD_COUNT=4 " in remote
    )


def test_launch_env_without_a_stamp_carries_no_shard_vars(monkeypatch):
    fake = FakeSSH()
    mod = load_module("venue_run_shard_plain_unit", REPO / "bin" / "venue-run")
    monkeypatch.setattr(mod, "_ssh", fake)
    monkeypatch.setattr(mod, "LAUNCH_BACKOFF_S", (0, 0))
    rec = {"run_id": "job-local-20261129T120000Z"}
    assert mod._launch(rec, SCRIPT, TARGET) is None
    assert "SHARD_" not in fake.remote("launch")

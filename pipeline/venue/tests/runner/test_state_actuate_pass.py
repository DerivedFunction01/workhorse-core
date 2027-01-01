"""Step 8's specimens (F-13): the actuate entry's
target pass probes concurrently in a bounded pool,
and venue_actuate's match reads its table once."""

import json
import os
import sys
import time
import types
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

DARK = [f"dark-{i}" for i in range(5)]
HEALTHY = "healthy"
TARGETS = DARK + [HEALTHY]
RUN_DIR = "venue-runs/job-20261126T200000Z"


def load_entry():
    return load_module(
        "venue_state_actuate_pass_unit", REPO / "bin" / "venue-state-actuate"
    )


def load_venue_actuate():
    package = types.ModuleType("runner_sap_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_sap_unit"] = package
    foundation = types.ModuleType("runner_sap_unit.foundation")

    def _epoch(value):
        try:
            return datetime.fromisoformat(str(value)).timestamp()
        except (TypeError, ValueError):
            return None

    foundation.epoch = _epoch
    foundation.env = types.SimpleNamespace(get=os.environ.get)
    foundation.staged_write = lambda path, text: Path(path).write_text(text)
    sys.modules["runner_sap_unit.foundation"] = foundation
    return load_module(
        "runner_sap_unit.venue_actuate",
        REPO / "sync" / "runner" / "venue_actuate.py",
        register=True,
    )


va = load_venue_actuate()


def _proc(ppid, pgid, cmdline="", cwd=""):
    return {"ppid": ppid, "pgid": pgid, "cmdline": cmdline, "cwd": cwd}


def _drive(entry, monkeypatch, pass_target):
    local_venue = types.SimpleNamespace(
        local_targets=lambda repo: {t: {"host": f"{t}.invalid"} for t in TARGETS}
    )
    lease = types.SimpleNamespace(
        local_venue=local_venue,
        reap_rebind=types.SimpleNamespace(
            disarmed_sessions=lambda repo: set()
        ),
    )
    monkeypatch.setattr(
        entry,
        "_load",
        types.SimpleNamespace(
            REPO=REPO, BIN=REPO / "bin", sync=lambda name: lease
        ),
    )
    mods = {
        "colab_actuate": types.SimpleNamespace(
            colab_state_sessions=lambda var_dir, local_ids: []
        )
    }
    monkeypatch.setattr(entry, "_load_runner_modules", lambda: mods)
    monkeypatch.setattr(entry, "_pass_target", pass_target)
    argv = []
    for target_id in TARGETS:
        argv += ["--target", target_id]
    return entry.main(argv)


def test_healthy_target_probes_inside_the_budget_behind_dark_ones(
    monkeypatch, capsys
):
    entry = load_entry()
    stamps = {}
    t0 = time.monotonic()

    def pass_target(target_id, *args, **kwargs):
        start = time.monotonic()
        if target_id in DARK:
            time.sleep(3)
        stamps[target_id] = (start, time.monotonic())
        return {"target": target_id, "action": "no-state"}

    rc = _drive(entry, monkeypatch, pass_target)
    assert rc == 0
    # Serially the healthy target starts after all five
    # dark targets end (15 s); pooled, inside one wave.
    assert stamps[HEALTHY][0] - t0 < 10
    lines = [json.loads(line) for line in
             capsys.readouterr().out.splitlines() if line.strip()]
    assert [line["target"] for line in lines] == TARGETS


def test_error_line_stands_in_its_targets_slot(monkeypatch, capsys):
    entry = load_entry()

    def pass_target(target_id, *args, **kwargs):
        if target_id == "dark-2":
            raise RuntimeError("boom")
        return {"target": target_id, "action": "no-state"}

    rc = _drive(entry, monkeypatch, pass_target)
    assert rc == 1
    lines = [json.loads(line) for line in
             capsys.readouterr().out.splitlines() if line.strip()]
    assert [line["target"] for line in lines] == TARGETS
    assert lines[2]["action"] == "error"
    assert lines[2]["error"] == "boom"


def test_exhausted_budget_skips_every_target_by_enumeration(
    monkeypatch, capsys
):
    entry = load_entry()
    monkeypatch.setattr(entry, "PASS_BUDGET_S", 0)
    calls = []

    def pass_target(target_id, *args, **kwargs):
        calls.append(target_id)
        return {"target": target_id, "action": "no-state"}

    rc = _drive(entry, monkeypatch, pass_target)
    assert rc == 1
    assert calls == []
    lines = [json.loads(line) for line in
             capsys.readouterr().out.splitlines() if line.strip()]
    assert lines == [
        {
            "target": "targets",
            "action": "budget-exhausted",
            "elapsed_s": 0,
            "remaining": TARGETS,
        }
    ]


def test_exec_timeout_clamps_to_the_deadline():
    entry = load_entry()
    now = time.time()
    assert entry._exec_timeout(None) == entry.REAP_TIMEOUT_S
    assert entry._exec_timeout(now + 10_000) == entry.REAP_TIMEOUT_S
    clamped = entry._exec_timeout(now + 30)
    assert 0 < clamped <= 30
    assert entry._exec_timeout(now - 5) == 0.0


def test_fresh_faces_retired_the_pass_takes_no_fresh_probe(monkeypatch):
    """Step 11 (actuate-tier collapse): the pass executes
    the sampler's stamped decisions and takes no fresh
    probe of its own — _fresh_faces is retired, and a
    face carrying no stamp licenses nothing here.
    """
    entry = load_entry()
    assert not hasattr(entry, "_fresh_faces")
    seen = []

    def fake_run(args, **kwargs):
        seen.append(kwargs.get("timeout"))
        raise AssertionError("the pass takes no fresh probe")

    monkeypatch.setattr(entry.subprocess, "run", fake_run)
    state = {"sampled_at": "fresh", "jobs": []}
    actuate = types.SimpleNamespace(
        load_state=lambda var_dir, target_id: state,
        epoch=lambda stamp: time.time(),
    )
    mods = {
        "actuate": actuate,
        "records": types.SimpleNamespace(
            load_run_record=lambda run_id: None
        ),
    }
    local_venue = types.SimpleNamespace(
        ensure_transport=lambda target: True,
        ssh_args=lambda repo, target: ["ssh", "machine"],
    )
    out = entry._pass_target(
        "m", {"host": "m"}, REPO, REPO / "var", mods, local_venue,
        deadline=None,
    )
    assert out == {"target": "m", "action": "no-stamped-decisions"}
    assert seen == []


class _CountingTable(dict):
    """A process table counting its full iterations
    (F-13: the match reads the table once)."""

    def __init__(self, rows):
        super().__init__(rows)
        self.items_calls = 0

    def items(self):
        self.items_calls += 1
        return super().items()


def test_match_reads_the_table_once_with_all_three_legs():
    procs = _CountingTable(
        {
            1: _proc(0, 1, "/sbin/init"),
            4242: _proc(1, 4242, f"bash {RUN_DIR}/run.sh", RUN_DIR),
            4243: _proc(4242, 4242, "python worker.py", "/tmp"),
            4244: _proc(4243, 4242, "python helper.py", "/tmp"),
            4245: _proc(1, 4242, "setsid-less sibling", "/var"),
            700: _proc(1, 700, "unrelated", "/var"),
        }
    )
    matched = va.matching_pids(procs, 4242, RUN_DIR)
    assert matched == [4242, 4243, 4244, 4245]
    assert procs.items_calls == 1


def test_tree_walk_crosses_a_name_matched_intermediate():
    # The intermediate names the run dir (the name leg
    # matches it before the walk); its child, in another
    procs = {
        1: _proc(0, 1, "/sbin/init"),
        4242: _proc(1, 4242, "bash run.sh", "/root"),
        4300: _proc(4242, 4300, f"python shard.py --out {RUN_DIR}/part", "/root"),
        4301: _proc(4300, 4301, "python helper.py", "/tmp"),
    }
    matched = va.matching_pids(procs, 4242, RUN_DIR)
    assert matched == [4242, 4300, 4301]


def test_match_reads_the_table_once_for_survivors():
    procs = _CountingTable(
        {
            1: _proc(0, 1, "/sbin/init"),
            4245: _proc(1, 4242, "surviving sibling", "/var"),
            900: _proc(1, 900, f"python shard.py --out {RUN_DIR}/part", "/root"),
        }
    )
    left = va.survivors(procs, 4242, RUN_DIR, pgid=4242)
    assert left == [900, 4245]
    assert procs.items_calls == 1


def test_match_reads_the_table_once_for_a_name_only_match():
    procs = _CountingTable(
        {
            1: _proc(0, 1, "/sbin/init"),
            900: _proc(1, 900, f"python shard.py --out {RUN_DIR}/part", "/root"),
            901: _proc(1, 900, "python next-server.py", RUN_DIR),
        }
    )
    matched = va.matching_pids(procs, 4242, RUN_DIR)
    assert matched == [900, 901]
    assert procs.items_calls == 1



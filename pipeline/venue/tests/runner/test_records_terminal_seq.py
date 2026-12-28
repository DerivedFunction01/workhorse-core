"""Terminal-event seq assignment (F-03) and the one-read
write_record (F-11): concurrent emitters draw unique,
strictly increasing seqs on both backends; the seq comes
from the lock-held counter and the journal tail, never
from a full journal read; a refused or accepted terminal
write reads the standing record exactly once."""

import json
import multiprocessing as mp
import sys
import types
from datetime import datetime
from pathlib import Path

from module_loader import load_module

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "sync" / "runner"
STARTED = "2026-12-08T11:00:00+00:00"
FINISHED = "2026-12-08T12:00:00+00:00"


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


_PKG_SEQ = [0]


def _load_records(root):
    """One stub package rooted at root, its records
    module loaded from the worktree."""
    _PKG_SEQ[0] += 1
    pkg_name = f"records_seq_unit_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg_name)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg_name] = package
    foundation = types.ModuleType(f"{pkg_name}.foundation")
    foundation.REPO = root
    foundation.RUNS = root / "runs"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg_name}.foundation"] = foundation
    for name in ("outcome", "records_face", "records_shards",
                 "records_store", "records_share",
                 "records_history"):
        load_module(f"{pkg_name}.{name}", RUNNER / f"{name}.py",
                    register=True)
    return load_module(f"{pkg_name}.records",
                       RUNNER / "records.py", register=True)


def _rec(run_id, state="complete"):
    return {"run_id": run_id, "job": "j", "caller": "c",
            "session": "s", "venue": "colab", "state": state,
            "started_at": STARTED, "ended_at": FINISHED}


def _emit_child(records, prefix, count):
    for i in range(count):
        assert records.emit_terminal_event(_rec(f"{prefix}-{i}"))


def test_concurrent_emitters_unique_seqs_file_backend(tmp_path):
    records = _load_records(tmp_path)
    ctx = mp.get_context("fork")
    procs = [ctx.Process(target=_emit_child,
                         args=(records, f"p{p}", 25))
             for p in range(4)]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(60)
        assert proc.exitcode == 0
    outbox = records.outbox_path()
    seqs = sorted(json.loads(line)["seq"]
                  for line in outbox.read_text().splitlines())
    assert seqs == list(range(1, 101))
    counter = outbox.with_name(outbox.name + ".seq")
    assert int(counter.read_text().strip()) == 100


def test_emit_never_reads_the_whole_journal(tmp_path, monkeypatch):
    records = _load_records(tmp_path)
    outbox = records.outbox_path()
    outbox.parent.mkdir(parents=True, exist_ok=True)
    seeded = [{"seq": i, "ts": FINISHED, "kind": "run-terminal",
               "detail": {}} for i in range(1, 2001)]
    outbox.write_text("".join(json.dumps(e) + "\n" for e in seeded))
    real_read_text, real_read_bytes = Path.read_text, Path.read_bytes

    def guarded_text(self, *args, **kwargs):
        assert self != outbox, "emit re-read the whole journal"
        return real_read_text(self, *args, **kwargs)

    def guarded_bytes(self, *args, **kwargs):
        assert self != outbox, "emit re-read the whole journal"
        return real_read_bytes(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guarded_text)
    monkeypatch.setattr(Path, "read_bytes", guarded_bytes)
    assert records.emit_terminal_event(_rec("r-new")) is True
    monkeypatch.undo()
    lines = outbox.read_text().splitlines()
    assert json.loads(lines[-1])["seq"] == 2001
    counter = outbox.with_name(outbox.name + ".seq")
    assert int(counter.read_text().strip()) == 2001


def test_emit_seq_takes_the_max_of_counter_and_tail(tmp_path):
    records = _load_records(tmp_path)
    outbox = records.outbox_path()
    outbox.parent.mkdir(parents=True, exist_ok=True)
    seeded = [{"seq": 48, "kind": "run-terminal"},
              {"seq": 50, "kind": "run-terminal"}]
    outbox.write_text("".join(json.dumps(e) + "\n" for e in seeded))
    # A counter left behind by a crash: the tail wins.
    outbox.with_name(outbox.name + ".seq").write_text("3\n")
    assert records.emit_terminal_event(_rec("r-tail")) is True
    last = json.loads(outbox.read_text().splitlines()[-1])
    assert last["seq"] == 51


def test_emit_seq_counter_only_when_journal_absent(tmp_path):
    records = _load_records(tmp_path)
    outbox = records.outbox_path()
    outbox.parent.mkdir(parents=True, exist_ok=True)
    outbox.with_name(outbox.name + ".seq").write_text("41\n")
    assert records.emit_terminal_event(_rec("r-counter")) is True
    only = json.loads(outbox.read_text().splitlines()[-1])
    assert only["seq"] == 42


def test_db_backend_emit_uses_the_store_seq(tmp_path, monkeypatch):
    records = _load_records(tmp_path)
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    first, second = _rec("r-db-1"), _rec("r-db-2", state="failed")
    assert records.emit_terminal_event(first) is True
    assert records.emit_terminal_event(second) is True
    store_mod = sys.modules[f"{records.__name__.rsplit('.', 1)[0]}"
                            ".records_store"]
    events = store_mod.default_store().outbox_after(0)
    assert [e["seq"] for e in events] == [1, 2]
    assert first["terminal_event_state"] == "complete"
    assert second["terminal_event_state"] == "failed"
    assert not records.outbox_path().exists()


def test_write_record_reads_the_record_once(tmp_path, monkeypatch):
    records = _load_records(tmp_path)
    records.save_record(_rec("r-once"))
    target = records.RUNS / "r-once.json"
    reads = []
    real_read_text = Path.read_text

    def counting_text(self, *args, **kwargs):
        if self == target:
            reads.append(1)
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counting_text)
    try:
        records.write_record(_rec("r-once", state="failed"),
                             records.RUNS)
        raise AssertionError("a conflicting terminal write landed")
    except records.TerminalWriteRefused:
        pass
    assert len(reads) == 1
    reads.clear()
    records.write_record(_rec("r-once"), records.RUNS)
    assert len(reads) == 1

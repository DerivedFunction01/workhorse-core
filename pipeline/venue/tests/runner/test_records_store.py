"""The SQLite run-record store: round-trip fidelity,
the terminal guard, the query scopes, the importer
edge corpus, and records-layer wrapper parity."""

import json
import sys
import types
from datetime import datetime
from pathlib import Path

import pytest

from module_loader import load_module

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "sync" / "runner"
STARTED = "2026-12-08T11:00:00+00:00"
LATER = "2026-12-08T12:00:00+00:00"


def _epoch(value):
    """ISO stamp to epoch, else None."""
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _load_records(pkg_name, root, records_file):
    """One stub package rooted at root, its records
    module loaded from records_file."""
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
    return load_module(f"{pkg_name}.records", records_file,
                       register=True)


_PKG_SEQ = [0]


def _store(tmp_path):
    """A Store over a scratch database, loaded under
    its own stub package."""
    _PKG_SEQ[0] += 1
    pkg_name = f"store_unit_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg_name)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg_name] = package
    foundation = types.ModuleType(f"{pkg_name}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = tmp_path / "runs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    sys.modules[f"{pkg_name}.foundation"] = foundation
    load_module(f"{pkg_name}.records_shards",
                RUNNER / "records_shards.py", register=True)
    store_mod = load_module(f"{pkg_name}.records_store",
                            RUNNER / "records_store.py",
                            register=True)
    return store_mod.Store(tmp_path / "runs.db"), store_mod


UNIVERSAL = {"run_id": "run-a", "job": "job-a", "caller": "test:lane",
             "state": "polling", "venue": "test-venue",
             "session": "sess-1", "started_at": STARTED}
COMMON = {**UNIVERSAL, "run_id": "run-b", "exit_code": None,
          "error": None, "timeout_s": 1800, "resumed": False,
          "share": {"workers": 4, "basis": "state-divided",
                    "free_fraction": 0.5},
          "transport": {"kind": "branch", "repo": "r"},
          "results": {"route": "branch"},
          "pulled": [{"path": "a.txt", "bytes": 3}],
          "extra_args": ["--x"]}
RESIDUE = {**UNIVERSAL, "run_id": "run-c", "state": "complete",
           "exit_code": 0,
           "driver_face": {"nested": {"deep": [1, 2]}},
           "hold": {"reason": "operator"},
           "terminal_correction": {"from_state": "failed",
                                   "evidence": "exit file"},
           "one_off_key": {"a": 1},
           "measured_shape": {"name": "cpu"},
           "upload_progress": {"done": 1, "total": 2},
           "shard_parent": "run-a", "shard_index": 0,
           "shard_count": 2, "shard_run_ids": ["run-c"],
           "unknown_windows": [{"since": STARTED}]}


def test_ping_and_empty_reads(tmp_path):
    store, _ = _store(tmp_path)
    assert store.ping() is True
    assert store.read("nope") is None
    assert store.count() == 0
    assert store.newest_for_job("job-a") is None
    assert store.outbox_after(0) == []


def test_round_trip_representative_records(tmp_path):
    store, _ = _store(tmp_path)
    for rec in (UNIVERSAL, COMMON, RESIDUE):
        assert store.append_with_outbox(dict(rec)) is None
    for rec in (UNIVERSAL, COMMON, RESIDUE):
        assert store.read(rec["run_id"]) == rec
    assert store.count() == 3
    assert store.count(state="complete") == 1
    assert [r["run_id"] for r in store.iter_all()] == \
        ["run-a", "run-b", "run-c"]


def test_rewrite_sheds_absent_scalars(tmp_path):
    # The file form replaces the whole document: an
    # omitted scalar sheds, an explicit null clears.
    store, _ = _store(tmp_path)
    store.append_with_outbox(
        {**UNIVERSAL, "outcome_class": "ran-red",
         "exit_code": 7, "error": "boom"})
    store.append_with_outbox(dict(UNIVERSAL))
    rec = store.read("run-a")
    assert "outcome_class" not in rec
    assert "exit_code" not in rec
    assert "error" not in rec
    store.append_with_outbox({**UNIVERSAL, "error": None})
    assert store.read("run-a")["error"] is None


def test_terminal_guard_refusal_and_allowances(tmp_path):
    store, store_mod = _store(tmp_path)
    store.append_with_outbox({**UNIVERSAL, "state": "complete",
                              "exit_code": 0,
                              "terminal_event_state": "complete"})
    with pytest.raises(store_mod.TerminalWriteRefused):
        store.append_with_outbox({**UNIVERSAL, "state": "polling"})
    # The same-state form passes.
    store.append_with_outbox({**UNIVERSAL, "state": "complete",
                              "exit_code": 0,
                              "terminal_event_state": "complete",
                              "collected_at": STARTED})
    # The resume form passes (resumed, event stamps cleared).
    store.append_with_outbox({**UNIVERSAL, "state": "polling",
                              "resumed": True})
    assert store.read("run-a")["state"] == "polling"


def test_newest_for_job_and_scopes(tmp_path):
    store, _ = _store(tmp_path)
    older = {**UNIVERSAL, "run_id": "run-old"}
    newer = {**UNIVERSAL, "run_id": "run-new",
             "started_at": LATER}
    store.append_with_outbox(older)
    store.append_with_outbox(newer)
    store.append_with_outbox({**RESIDUE, "run_id": "run-z",
                              "job": "job-b", "started_at": LATER})
    assert store.newest_for_job("job-a")["run_id"] == "run-new"
    assert [r["run_id"] for r in
            store.for_jobs_newest_first(["job-a", "job-b"])] == \
        ["run-z", "run-new", "run-old"]
    assert [r["run_id"] for r in store.runs_on(session="sess-1")] == \
        ["run-old", "run-new", "run-z"]
    assert store.count(job="job-b") == 1


def test_wrapper_round_trip_byte_equal(tmp_path):
    # The module-level wrapper: save through it, load
    # back the identical dict.
    _, store_mod = _store(tmp_path)
    rec = dict(RESIDUE)
    store_mod.save_record(rec)
    assert store_mod.load_run_record("run-c") == rec
    assert store_mod.newest_record_for_job("job-a")["run_id"] == \
        "run-c"


def test_share_census_and_failure_history_scopes(tmp_path):
    store, store_mod = _store(tmp_path)
    base = {**UNIVERSAL, "target": "aux-host"}
    share = {"workers": 4, "basis": "state", "free_fraction": 1.0}
    store.append_with_outbox({**base, "run_id": "run-s1",
                              "share": share})
    store.append_with_outbox({**base, "run_id": "run-s2"})
    store.append_with_outbox({**base, "run_id": "run-s3",
                              "state": "claiming",
                              "share": {**share, "workers": 2}})
    store.append_with_outbox({**base, "run_id": "run-s4",
                              "state": "complete",
                              "share": {**share, "workers": 9}})
    store.append_with_outbox({**base, "run_id": "run-s5",
                              "state": "failed"})
    census = store.share_census(target="aux-host")
    assert census == {"workers": 6, "stamped": 2, "unstamped": 1,
                      "unreadable": 0, "tenants": 3, "claiming": 1}
    history = store_mod.store_failure_history(days=3650)
    assert history["runs"] == 5 and history["failed"] == 1
    assert history["complete"] == 1


def test_outbox_append_and_after(tmp_path):
    store, _ = _store(tmp_path)
    event = {"kind": "run-terminal",
             "detail": {"run_id": "run-a", "state": "complete"}}
    seq1 = store.append_with_outbox(
        {**UNIVERSAL, "state": "complete"}, event)
    seq2 = store.append_with_outbox(
        {**UNIVERSAL, "run_id": "run-b", "state": "failed"},
        {"kind": "run-terminal", "detail": {"run_id": "run-b"}})
    assert (seq1, seq2) == (1, 2)
    after = store.outbox_after(seq1)
    assert [e["seq"] for e in after] == [2]
    assert after[0]["detail"] == {"run_id": "run-b"}


def test_readonly_read_under_a_held_write_lock(tmp_path):
    # A reader opening while a writer holds its
    # transaction still reads the standing rows.
    store, store_mod = _store(tmp_path)
    store.append_with_outbox({**UNIVERSAL, "state": "running"})
    writer = store_mod.connect(tmp_path / "runs.db")
    writer.execute("BEGIN IMMEDIATE")
    try:
        reader = store_mod.connect_readonly(tmp_path / "runs.db")
        rows = reader.execute(
            "SELECT run_id FROM runs").fetchall()
        assert [r[0] for r in rows] == ["run-a"]
        reader.close()
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def test_find_claim_and_stamped_ids(tmp_path):
    store, _ = _store(tmp_path)
    claim = {**UNIVERSAL, "state": "claiming",
             "advance_deadline": LATER}
    store.append_with_outbox(claim)
    assert store.find_claim("run-a")["run_id"] == "run-a"
    store.append_with_outbox(
        {**claim, "launch_confirmed_at": STARTED})
    assert store.find_claim("run-a") is None
    live = {**UNIVERSAL, "run_id": "run-live",
            "share": {"workers": 2, "basis": "state",
                      "free_fraction": 1.0}}
    store.append_with_outbox(live)
    store.append_with_outbox({**RESIDUE, "run_id": "run-done"})
    assert store.stamped_run_ids(session="sess-1") == {"run-live"}


def _write(path, text):
    """Plant one fixture file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_import_dir_edge_corpus(tmp_path):
    store, _ = _store(tmp_path)
    runs = tmp_path / "runs"
    good1 = {**UNIVERSAL, "run_id": "imp-1", "state": "complete",
             "exit_code": 0}
    good2 = {**UNIVERSAL, "run_id": "imp-2", "started_at": LATER}
    _write(runs / "imp-1.json", json.dumps(good1))
    _write(runs / "imp-2.json", json.dumps(good2))
    _write(runs / "imp-1-copy.json", json.dumps(good1))
    _write(runs / "nonobject.json", "[1, 2, 3]")
    _write(runs / "broken.json", "{not json")
    _write(runs / "norunid.json", json.dumps({"job": "job-a"}))
    refusal = {"kind": "placement-refusal", "job": "job-a",
               "caller": "test:lane", "target": None,
               "verdict": "refused", "evidence": {"why": "x"},
               "resolved": None, "refusal": "no session",
               "at": STARTED}
    _write(runs / "refusals" / "ref-1.json", json.dumps(refusal))
    outbox = tmp_path / "ui-outbox.jsonl"
    lines = [
        {"seq": 1, "ts": STARTED, "kind": "run-terminal",
         "detail": {"run_id": "imp-1"}},
        {"seq": 2, "ts": STARTED, "kind": "run-terminal",
         "detail": {"run_id": "imp-2"}},
        {"seq": 2, "ts": STARTED, "kind": "run-terminal",
         "detail": {"run_id": "dupe"}},
        {"seq": 4, "ts": STARTED, "kind": "run-terminal",
         "detail": {"run_id": "imp-4"}},
        "not json",
    ]
    outbox.write_text("\n".join(
        json.dumps(x) if isinstance(x, dict) else x
        for x in lines) + "\n")
    report = store.import_dir(runs, outbox)
    assert report["source_files"] == 6
    assert report["imported"] == 3
    assert report["duplicates"] == 1
    assert sorted(report["quarantined"]["not_json"]) == \
        ["broken.json", "nonobject.json", "ui-outbox.jsonl:5"]
    assert report["quarantined"]["no_run_id"] == ["norunid.json"]
    assert report["refusals_imported"] == 1
    assert report["outbox_imported"] == 3
    assert report["outbox_quarantined_seq"] == [2]
    assert report["outbox_seq_gaps"] == [3]
    assert store.read("imp-1") == good1
    assert [e["seq"] for e in store.outbox_after(0)] == [1, 2, 4]


def _drive(records):
    """The scripted op sequence, on one records module."""
    out = []
    rec = {"run_id": "job-20261208T110000Z", "job": "job",
           "caller": "test:lane", "state": "claiming",
           "started_at": STARTED}
    out.append(records.claim_first_save(rec))
    rec["state"] = "polling"
    out.append(records.stamp_progress(rec, 3))
    records.save_record(rec)
    merged = records.save_collector_evidence(
        {"run_id": rec["run_id"], "collector_note": "seen"})
    out.append(merged["collector_note"])
    loaded = records.load_run_record(rec["run_id"])
    out.append(loaded["progress_units"])
    out.append(records.newest_record_for_job("job")["run_id"])
    records.mark_terminal(loaded, "complete", exit_code=0,
                          finished_at=STARTED)
    out.append(loaded["terminal_event_state"])
    out.append(records.stamp_consumption(loaded, "delivered"))
    stale = {"run_id": rec["run_id"], "job": "job",
             "state": "polling", "started_at": STARTED}
    try:
        records.save_record(stale)
        out.append("no-raise")
    except Exception as exc:  # the guard's refusal
        out.append(type(exc).__name__)
    rec2 = {"run_id": "job2-20261208T110000Z", "job": "job2",
            "caller": "test:lane", "state": "claiming",
            "started_at": STARTED}
    records.claim_first_save(rec2)
    records.mark_terminal(rec2, "failed", exit_code=3,
                          finished_at=STARTED)
    records.correct_terminal(rec2, "complete",
                             evidence="exit file read 0",
                             exit_code=0)
    out.append(rec2["state"])
    return out


def _tree(root):
    """Every file under a twin root, as {relpath: bytes}."""
    return {str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_records_db_backend_parity(tmp_path, monkeypatch):
    # The same op sequence over the records layer,
    # once per backend: identical return values.
    db_pkg = "runner_db_current"
    db_records = _load_records(
        db_pkg, tmp_path / "dbroot", RUNNER / "records.py")
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
    db_out = _drive(db_records)
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "file")
    file_records = _load_records(
        "runner_file_current", tmp_path / "fileroot",
        RUNNER / "records.py")
    assert db_out == _drive(file_records)
    assert (tmp_path / "dbroot" / "runs.db").exists()
    assert not list((tmp_path / "dbroot" / "runs").glob("*.json"))
    monkeypatch.delenv("VENUE_RUNS_BACKEND")
    store_mod = sys.modules[f"{db_pkg}.records_store"]
    assert store_mod.backend() == "db"
    events = store_mod.default_store().outbox_after(0)
    assert [e["seq"] for e in events] == [1, 2, 3]
    assert [e["detail"]["state"] for e in events] == \
        ["complete", "failed", "complete"]
    # The flag's default is the database; 'file' is the
    # soak's rollback override.
    plain = _load_records(
        "runner_plain_current", tmp_path / "plainroot",
        RUNNER / "records.py")
    assert sys.modules["runner_plain_current.records_store"] \
        .backend() == "db"
    assert plain is not None


def test_terminal_face_reads_the_stamps_not_state_alone(tmp_path):
    # A disposition can stamp the terminal facts
    # without moving the state; the face test reads both.
    records = _load_records(
        "runner_face_current", tmp_path / "faceroot",
        RUNNER / "records.py")
    assert records.is_terminal_face({"state": "failed"})
    assert records.is_terminal_face(
        {"state": "starting", "finished_at": "2026-01-01T00:00:00Z"})
    assert not records.is_terminal_face({"state": "starting"})
    assert not records.is_terminal_face({"state": "running"})


def test_records_wrapper_parity(tmp_path, monkeypatch):
    # File-form parity: the current layer pinned to
    # the file backend against the pristine module.
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "file")
    # The pristine module loads from a scratch tree at
    # the real module's depth, for its env home.
    tree = tmp_path / "pristine_tree" / "sync" / "runner"
    tree.mkdir(parents=True)
    (tree / "records.py").write_bytes(
        Path(__file__).with_name("pristine_records.py")
        .read_bytes())
    (tree.parent.parent / "env.py").write_bytes(
        (REPO / "env.py").read_bytes())
    pristine = _load_records(
        "runner_parity_pristine", tmp_path / "pristine",
        tree / "records.py")
    current = _load_records(
        "runner_parity_current", tmp_path / "current",
        RUNNER / "records.py")
    assert _drive(pristine) == _drive(current)
    current_tree = _tree(tmp_path / "current")
    # The cured emit claims its seq under flock from
    # a counter file: two sidecars the pristine lacks.
    sidecars = {
        name: current_tree.pop(name)
        for name in ("var/ui-outbox.jsonl.lock",
                     "var/ui-outbox.jsonl.seq")}
    assert sidecars == {"var/ui-outbox.jsonl.lock": b"",
                        "var/ui-outbox.jsonl.seq": b"3\n"}
    assert _tree(tmp_path / "pristine") == current_tree


def test_stamped_run_ids_binding_matrix(tmp_path):
    store, _ = _store(tmp_path)
    base = {**UNIVERSAL, "state": "running",
            "started_at": STARTED}
    rows = [
        {**base, "run_id": "r-target", "target": "aux-host",
         "session": "sess-1", "share": {"workers": 2}},
        {**base, "run_id": "r-session", "session": "sess-1",
         "share": {"workers": 3}},
        {**base, "run_id": "r-other", "target": "other-host",
         "session": "sess-1", "share": {"workers": 5}},
        {**base, "run_id": "r-held", "state": "held",
         "target": "aux-host", "share": {"workers": 7}},
        {**base, "run_id": "r-done", "state": "complete",
         "target": "aux-host", "share": {"workers": 11}},
        {**base, "run_id": "r-unstamped", "target": "aux-host"},
        {**base, "run_id": "r-zero", "target": "aux-host",
         "share": {"workers": 0}},
    ]
    for rec in rows:
        store.append_with_outbox(rec)
    live = {"r-target", "r-session", "r-other"}
    assert store.stamped_run_ids() == live
    assert store.stamped_run_ids(target="aux-host") == {"r-target"}
    assert store.stamped_run_ids(session="sess-1") == live
    assert store.stamped_run_ids(
        target="aux-host", session="sess-1") == {
            "r-target", "r-session"}
    assert store.stamped_run_ids(
        target="aux-host", session="sess-9") == {"r-target"}
    assert store.stamped_run_ids(
        session="sess-1", exclude_run_id="r-session") == {
            "r-target", "r-other"}

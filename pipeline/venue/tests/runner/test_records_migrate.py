"""The file-store importer: report counts against
the census, the resume refusal, idempotence, the
stratified sample checker, and the export form."""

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


_PKG_SEQ = [0]


def _migrate(tmp_path):
    """A Store and the migrate module over a scratch
    database, under their own stub package."""
    _PKG_SEQ[0] += 1
    pkg_name = f"migrate_unit_{_PKG_SEQ[0]}"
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
    migrate = load_module(f"{pkg_name}.records_migrate",
                          RUNNER / "records_migrate.py",
                          register=True)
    return store_mod.Store(tmp_path / "runs.db"), migrate


def _rec(run_id, venue, state, **extra):
    """One census-shaped fixture record."""
    return {"run_id": run_id, "job": "job-a",
            "caller": "test:lane", "session": "sess-1",
            "started_at": STARTED, "venue": venue,
            "state": state, **extra}


RECORDS = [
    _rec("r1", "colab", "complete", exit_code=0),
    _rec("r2", "colab", "failed", error="boom",
         finished_at=LATER),
    _rec("r3", "local", "complete", exit_code=0,
         share={"workers": 4, "basis": "state-divided",
                "free_fraction": 0.5},
         transport={"kind": "branch", "repo": "r"},
         results={"route": "branch"},
         pulled=[{"path": "a.txt", "bytes": 3}],
         extra_args=["--x"]),
    _rec("r4", "local", "polling",
         measured_shape={"name": "cpu"},
         upload_progress={"done": 1, "total": 2}),
    _rec("r5", "colab", "polling",
         driver_face={"nested": {"deep": [1, 2]}},
         hold={"reason": "operator"},
         one_off_key={"a": 1}),
    _rec("r6", "local", "claiming",
         advance_deadline=LATER),
]

REFUSAL = {"kind": "placement-refusal", "job": "job-a",
           "caller": "test:lane", "target": None,
           "verdict": "refused", "evidence": {"why": "x"},
           "resolved": None, "refusal": "no session",
           "at": STARTED}


def _write(path, text):
    """Plant one fixture file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _corpus(tmp_path):
    """The fixture file store: census-band records
    plus the edge corpus; returns (runs, outbox)."""
    runs = tmp_path / "runs"
    for rec in RECORDS:
        _write(runs / f"{rec['run_id']}.json",
               json.dumps(rec))
    _write(runs / "r1-copy.json", json.dumps(RECORDS[0]))
    _write(runs / "nonobject.json", "[1, 2, 3]")
    _write(runs / "broken.json", "{not json")
    _write(runs / "norunid.json",
           json.dumps({"job": "job-a"}))
    _write(runs / "refusals" / "ref-1.json",
           json.dumps(REFUSAL))
    outbox = tmp_path / "ui-outbox.jsonl"
    lines = [
        {"seq": 1, "ts": STARTED, "kind": "run-terminal",
         "detail": {"run_id": "r1"}},
        {"seq": 2, "ts": STARTED, "kind": "run-terminal",
         "detail": {"run_id": "r2"}},
        {"seq": 2, "ts": STARTED, "kind": "run-terminal",
         "detail": {"run_id": "dupe"}},
        {"seq": 4, "ts": STARTED, "kind": "run-terminal",
         "detail": {"run_id": "r4"}},
        "not json",
    ]
    outbox.write_text("\n".join(
        json.dumps(x) if isinstance(x, dict) else x
        for x in lines) + "\n")
    return runs, outbox


def test_import_counts_match_census(tmp_path):
    store, migrate = _migrate(tmp_path)
    runs, outbox = _corpus(tmp_path)
    census = migrate.census_dir(runs)
    assert census["source_files"] == 10
    assert census["records"] == 6
    assert census["duplicate_files"] == 1
    assert census["refusals"] == 1
    report = migrate.import_dir(store, runs, outbox)
    assert report["source_files"] == 10
    assert report["imported"] == 7
    assert report["duplicates"] == 1
    assert report["duplicate_files"] == 1
    assert report["missing"] == []
    assert sorted(report["quarantined"]["not_json"]) == \
        ["broken.json", "nonobject.json",
         "ui-outbox.jsonl:5"]
    assert report["quarantined"]["no_run_id"] == \
        ["norunid.json"]
    assert report["refusals_imported"] == 1
    assert report["outbox_imported"] == 3
    assert report["outbox_quarantined_seq"] == [2]
    assert report["outbox_seq_gaps"] == [3]
    assert report["by_venue"] == {"colab": 3, "local": 3}
    assert report["by_state"] == {
        "claiming": 1, "complete": 2, "failed": 1,
        "polling": 2}
    assert report["by_venue_state"] == {
        "colab": {"complete": 1, "failed": 1,
                  "polling": 1},
        "local": {"claiming": 1, "complete": 1,
                  "polling": 1}}
    assert migrate.counts_match(report, census) == \
        {"match": True, "mismatches": []}


def test_import_refuses_nonempty_without_resume(tmp_path):
    store, migrate = _migrate(tmp_path)
    runs, outbox = _corpus(tmp_path)
    migrate.import_dir(store, runs, outbox)
    with pytest.raises(migrate.ImportRefused):
        migrate.import_dir(store, runs, outbox)
    report = migrate.import_dir(store, runs, outbox,
                                 resume=True)
    assert report["imported"] == 7
    assert store.count() == 6


def test_second_import_changes_no_records(tmp_path):
    store, migrate = _migrate(tmp_path)
    runs, outbox = _corpus(tmp_path)
    migrate.import_dir(store, runs, outbox)
    records = list(store.iter_all())
    events = store.outbox_after(0)
    report = migrate.import_dir(store, runs, outbox,
                                 resume=True)
    assert list(store.iter_all()) == records
    assert store.outbox_after(0) == events
    assert store.count() == 6
    assert report["duplicates"] == 7
    assert report["outbox_imported"] == 0


def test_sample_check_clean_then_convicts(tmp_path):
    store, migrate = _migrate(tmp_path)
    runs, outbox = _corpus(tmp_path)
    migrate.import_dir(store, runs, outbox)
    verdict = migrate.sample_check(store, runs, size=300,
                                   seed=7)
    assert verdict["ok"] is True
    assert verdict["discrepancies"] == []
    assert verdict["population"] == 6
    assert verdict["sampled"] == 6
    assert verdict["strata"][
        "colab|polling|residue"] == 1
    assert verdict["strata"][
        "local|complete|child+list+share"] == 1
    rec = store.read("r3")
    rec["error"] = "planted"
    store.append_with_outbox(rec)
    verdict = migrate.sample_check(store, runs, size=300,
                                   seed=7)
    assert verdict["ok"] is False
    assert [(d["run_id"], d["field"])
            for d in verdict["discrepancies"]] == \
        [("r3", "error")]
    assert verdict["discrepancies"][0]["source"] == \
        "<absent>"
    assert verdict["discrepancies"][0]["imported"] == \
        "planted"


def test_draw_sample_is_seeded_and_stratified(tmp_path):
    store, migrate = _migrate(tmp_path)
    runs, outbox = _corpus(tmp_path)
    migrate.import_dir(store, runs, outbox)
    population = list(store.iter_all())
    first = migrate.draw_sample(population, 4, seed=3)
    second = migrate.draw_sample(population, 4, seed=3)
    assert [r["run_id"] for r in first] == \
        [r["run_id"] for r in second]
    assert len(first) == 4
    assert len({r["run_id"] for r in first}) == 4


def test_export_round_trip(tmp_path):
    store, migrate = _migrate(tmp_path)
    runs, outbox = _corpus(tmp_path)
    migrate.import_dir(store, runs, outbox)
    target = tmp_path / "exported"
    report = migrate.export_dir(store, target)
    assert report == {"exported": 6,
                      "refusals_exported": 1}
    for rec in RECORDS:
        parsed = json.loads(
            (target / f"{rec['run_id']}.json")
            .read_text())
        assert parsed == rec
    files = list((target / "refusals").glob("*.json"))
    assert len(files) == 1
    entry = json.loads(files[0].read_text())
    assert entry == {
        key: REFUSAL[key]
        for key in ("job", "caller", "target", "verdict",
                    "at", "evidence", "resolved",
                    "refusal")}

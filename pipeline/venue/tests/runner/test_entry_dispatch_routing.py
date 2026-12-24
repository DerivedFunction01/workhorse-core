"""Entry routing (sync/runner/entry_dispatch.py): venue is
required — no default-to-Colab fallthrough.

The determinate routes are preserved exactly and pinned
first: kind tokens, a record's carried venue, a manifest
tree, a name both trees hold decided by a declared venue.
The refusal pins: a record carrying no venue (or another
value) determines none; a bare dispatch naming a job in
neither tree determines none; an invocation with no
positional at all determines none. Each refuses
VenueIndeterminate instead of silently routing to the
kind whose refusal it would have borrowed.
"""

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

dispatch = load_module("entry_dispatch_unit", REPO / "sync" / "runner" / "entry_dispatch.py")


def _seams(tmp_path, records=None, local_jobs=(), colab_jobs=(), declared=None):
    """Seams over a tmp store: manifest trees holding the
    named jobs (declared maps a (kind, name) to the venue
    its manifest declares), a runs dir whose files the
    record reader serves by run id or stem."""
    declared = declared or {}
    trees = {}
    for kind, names in (("local", local_jobs), ("colab", colab_jobs)):
        root = tmp_path / f"{kind}_jobs"
        for name in names:
            job_dir = root / name
            job_dir.mkdir(parents=True, exist_ok=True)
            manifest = {"job": name}
            if (kind, name) in declared:
                manifest["venue"] = declared[(kind, name)]
            (job_dir / "job.json").write_text(json.dumps(manifest))
        trees[kind] = root
    runs = tmp_path / "runs"
    runs.mkdir(exist_ok=True)
    by_id = {}
    for rec in records or ():
        by_id[rec["run_id"]] = rec
        (runs / f"{rec['run_id']}.json").write_text(json.dumps(rec))

    def load_run_record(key):
        if key in by_id:
            return by_id[key]
        path = runs / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text())
        return None

    return {"local_jobs": trees["local"], "colab_jobs": trees["colab"],
            "runs": runs, "load_run_record": load_run_record}


def test_kind_tokens_route_as_before(tmp_path):
    seams = _seams(tmp_path)
    assert dispatch.classify(["--seal", "job"], seams) == "local"
    assert dispatch.classify(["--sweep"], seams) == "colab"
    assert dispatch.classify(["job", "--session", "s1"], seams) == "colab"
    assert dispatch.classify(["job", "--target", "machine-a"], seams) == "local"


def test_resume_routes_by_the_job_not_the_token(tmp_path):
    """--resume declares no kind (both kinds carry the
    re-drive form): the named job's manifest tree decides,
    in either token order."""
    seams = _seams(tmp_path, local_jobs=("loc-job",), colab_jobs=("col-job",))
    assert dispatch.classify(["loc-job", "--resume", "run-1"], seams) == "local"
    assert dispatch.classify(["--resume", "run-1", "loc-job"], seams) == "local"
    assert dispatch.classify(["col-job", "--resume", "run-1"], seams) == "colab"
    assert dispatch.classify(["--resume=run-1", "col-job"], seams) == "colab"


def test_resume_falls_back_to_the_records_carried_venue(tmp_path):
    """A job in neither tree (its manifest has left the
    trees) still routes by the run being re-driven: the
    record's carried venue is the evidence."""
    seams = _seams(tmp_path, records=[
        {"run_id": "run-local", "job": "gone", "venue": "local"},
        {"run_id": "run-colab", "job": "gone", "venue": "colab"},
        {"run_id": "run-bare", "job": "gone"},
    ])
    assert dispatch.classify(["gone", "--resume", "run-local"], seams) == "local"
    assert dispatch.classify(["gone", "--resume", "run-colab"], seams) == "colab"
    with pytest.raises(dispatch.VenueIndeterminate):
        dispatch.classify(["gone", "--resume", "run-bare"], seams)


def test_resume_with_no_evidence_refuses_indeterminate(tmp_path):
    seams = _seams(tmp_path, local_jobs=("loc-job",))
    with pytest.raises(dispatch.VenueIndeterminate):
        dispatch.classify(["ghost", "--resume", "run-9"], seams)


def test_attach_routes_by_the_records_carried_venue(tmp_path):
    seams = _seams(tmp_path, records=[
        {"run_id": "run-local", "job": "j", "venue": "local"},
        {"run_id": "run-colab", "job": "j", "venue": "colab"},
    ])
    assert dispatch.classify(["--poll", "run-local"], seams) == "local"
    assert dispatch.classify(["--wait", "run-colab"], seams) == "colab"


def test_stop_is_an_attach_spelling(tmp_path):
    """--stop rides the attach classification (the per-run
    stop cure): the target resolves by its record's
    carried venue in both spellings — the Colab value
    form, the local positional form, and the equals form —
    and a --reason value is never mistaken for the
    target."""
    seams = _seams(tmp_path, records=[
        {"run_id": "run-local", "job": "j", "venue": "local"},
        {"run_id": "run-colab", "job": "j", "venue": "colab"},
    ])
    assert dispatch.classify(["--stop", "run-local"], seams) == "local"
    assert dispatch.classify(["--stop", "run-colab"], seams) == "colab"
    assert dispatch.classify(["--stop=run-colab"], seams) == "colab"
    assert dispatch.classify(
        ["--reason", "owner cancel", "--stop", "run-local"], seams) == "local"
    assert dispatch.classify(
        ["--stop", "run-colab", "--reason", "owner cancel"], seams) == "colab"


def test_attach_record_without_a_venue_refuses_indeterminate(tmp_path):
    """The record-kind fallthrough pin: a record carrying
    no venue field decided Colab by default; it now
    determines no venue and refuses."""
    seams = _seams(tmp_path, records=[{"run_id": "run-bare", "job": "j"}])
    with pytest.raises(dispatch.VenueIndeterminate):
        dispatch.classify(["--poll", "run-bare"], seams)
    seams = _seams(tmp_path, records=[{"run_id": "run-x", "job": "j", "venue": "martian"}])
    with pytest.raises(dispatch.VenueIndeterminate):
        dispatch.classify(["--poll", "run-x"], seams)


def test_store_scan_attach_decides_by_the_matched_record(tmp_path):
    seams = _seams(tmp_path, records=[
        {"run_id": "jobx-20261126T020000Z", "job": "jobx", "venue": "local"},
    ])
    assert dispatch.classify(["--wait", "jobx"], seams) == "local"
    seams = _seams(tmp_path, records=[
        {"run_id": "jobx-20261126T020000Z", "job": "jobx"},
    ])
    with pytest.raises(dispatch.VenueIndeterminate):
        dispatch.classify(["--wait", "jobx"], seams)


def test_bare_dispatch_routes_by_the_manifest_trees(tmp_path):
    seams = _seams(tmp_path, local_jobs=("loc-job",), colab_jobs=("col-job",))
    assert dispatch.classify(["loc-job"], seams) == "local"
    assert dispatch.classify(["col-job"], seams) == "colab"


def test_bare_dispatch_both_trees_decided_by_declared_venue(tmp_path):
    seams = _seams(tmp_path, local_jobs=("smoke",), colab_jobs=("smoke",),
                   declared={("local", "smoke"): "local"})
    assert dispatch.classify(["smoke"], seams) == "local"


def test_bare_dispatch_unknown_job_refuses_indeterminate(tmp_path):
    """The bare-dispatch fallthrough pin: a job in neither
    tree routed Colab to borrow its no-manifest refusal;
    it now refuses venue-indeterminate at the router."""
    seams = _seams(tmp_path, local_jobs=("loc-job",), colab_jobs=("col-job",))
    with pytest.raises(dispatch.VenueIndeterminate):
        dispatch.classify(["ghost-job"], seams)


def test_no_positional_invocation_refuses_indeterminate(tmp_path):
    seams = _seams(tmp_path)
    with pytest.raises(dispatch.VenueIndeterminate):
        dispatch.classify([], seams)
    with pytest.raises(dispatch.VenueIndeterminate):
        dispatch.classify(["--caller", "someone"], seams)


def test_args_after_double_dash_never_classify(tmp_path):
    seams = _seams(tmp_path, local_jobs=("loc-job",))
    assert dispatch.classify(["loc-job", "--", "--sweep"], seams) == "local"


def test_resolve_job_serves_the_kind_and_its_manifest_path(tmp_path):
    """resolve_job is _job_kind's rule in (kind, path) form —
    the daemonize pre-claim's resolution, pinned against the
    same seams classification routes by."""
    seams = _seams(tmp_path, local_jobs=("loc-job",), colab_jobs=("col-job",))
    kind, path = dispatch.resolve_job("loc-job", seams)
    assert kind == "local"
    assert path == seams["local_jobs"] / "loc-job" / "job.json"
    kind, path = dispatch.resolve_job("col-job", seams)
    assert kind == "colab"
    assert path == seams["colab_jobs"] / "col-job" / "job.json"


def test_resolve_job_both_trees_decided_by_declared_venue(tmp_path):
    seams = _seams(tmp_path, local_jobs=("smoke",), colab_jobs=("smoke",),
                   declared={("local", "smoke"): "local"})
    kind, path = dispatch.resolve_job("smoke", seams)
    assert kind == "local"
    assert path == seams["local_jobs"] / "smoke" / "job.json"
    seams = _seams(tmp_path / "b", local_jobs=("smoke",), colab_jobs=("smoke",),
                   declared={("colab", "smoke"): "colab"})
    kind, path = dispatch.resolve_job("smoke", seams)
    assert kind == "colab"
    assert path == seams["colab_jobs"] / "smoke" / "job.json"


def test_resolve_job_in_neither_tree_resolves_to_none(tmp_path):
    seams = _seams(tmp_path, local_jobs=("loc-job",), colab_jobs=("col-job",))
    assert dispatch.resolve_job("ghost-job", seams) == (None, None)

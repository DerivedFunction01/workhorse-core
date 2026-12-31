import importlib.util
"""The governed mid-session /content reclamation leg
(content_reclaim; the --reclaim-content verb).

The pins: a tree whose record stands terminal and names
the session is reclaimable, with its census bytes; a
non-terminal run's tree is never in the set at any age;
a tree no record resolves, and a tree whose record
names another session, admit nothing; the dry face
removes nothing and journals nothing; the live face
removes exactly the planned ids and journals each
outcome on the run's own record through the records
layer; a census channel failure admits nothing and
journals nothing. The second range's pins ride the
same words: a top-level detached output tree (the
record's remote_out tree) whose record stands terminal,
names the session, and names this tree through its
remote_out field is reclaimed and stamped with its
tree's name; a polling output tree, an output tree
whose record's remote_out names another tree, and an
output tree whose record names another session are
held with their reasons; the dry face reports both
ranges and removes and journals nothing.

Pre-cure every case fails at the load: no content_reclaim
module exists — the fleet's only reclamation forms were
the local store prune and the session's own death, so a
full session's dead trees had no governed mid-session
remedy (the specimen face: gate fires dying at run-dir
create with Errno 28 on both live sessions).
"""

import json
import subprocess
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package, load_module  # noqa: E402

SESSION = "fixture-session-1"
NOW = "2026-12-10T06:00:00+00:00"


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class ScriptedColab:
    """Exec outcomes follow the script: ("stdout", text)
    returns text, ("fail", stderr) returns rc 1,
    ("timeout",) raises. Every exec's argv is recorded,
    and the staged script's text is readable per call."""

    def __init__(self, script):
        self.script = list(script)
        self.exec_argv = []

    def __call__(self, *argv, timeout=None):
        assert argv[0] == "exec", argv
        self.exec_argv.append(argv)
        outcome = self.script.pop(0)
        if outcome[0] == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        if outcome[0] == "fail":
            return subprocess.CompletedProcess(argv, 1, "", outcome[1])
        if outcome[0] == "stdout":
            return subprocess.CompletedProcess(argv, 0, outcome[1], "")
        raise AssertionError(outcome)

    def staged_texts(self):
        return [Path(a[-1]).read_text() for a in self.exec_argv]


def load_reclaim(tmp_path, colab, store):
    evict_package("runner_reclaim_unit")
    package = types.ModuleType("runner_reclaim_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_reclaim_unit"] = package
    foundation = types.ModuleType("runner_reclaim_unit.foundation")
    foundation.REPO = tmp_path
    foundation.colab = colab
    foundation.json_object_from_output = _json_object_from_output
    foundation.now = lambda: NOW
    sys.modules["runner_reclaim_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    records = types.ModuleType("runner_reclaim_unit.records")
    records.TERMINAL_STATES = ("complete", "failed", "orphaned")
    saved = []

    def load_run_record(run_id):
        rec = store.get(run_id)
        return dict(rec) if rec is not None else None

    def save_record(rec):
        saved.append(dict(rec))
        store[rec["run_id"]] = dict(rec)

    records.load_run_record = load_run_record
    records.save_record = save_record
    sys.modules["runner_reclaim_unit.records"] = records
    module = load_module(
        "runner_reclaim_unit.content_reclaim",
        REPO / "sync" / "runner" / "content_reclaim.py", register=True)
    return module, saved


def _census(trees):
    return ("stdout", json.dumps({"trees": trees}) + "\n")


def _census_both(trees, out_trees):
    return ("stdout", json.dumps({"trees": trees, "out_trees": out_trees}) + "\n")


def _record(run_id, state, session=SESSION, started="2026-12-01T00:00:00+00:00",
            remote_out=None):
    rec = {"run_id": run_id, "state": state, "session": session,
           "started_at": started}
    if remote_out is not None:
        rec["remote_out"] = remote_out
    return rec


def test_terminal_tree_is_reclaimable_with_its_bytes_on_the_dry_face(tmp_path):
    store = {"run-a": _record("run-a", "complete"),
             "run-b": _record("run-b", "failed")}
    colab = ScriptedColab([_census({"run-a": 5000, "run-b": 700})])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=True)
    assert report["error"] is None
    assert report["reclaimable"] == [
        {"run_id": "run-a", "state": "complete", "bytes": 5000},
        {"run_id": "run-b", "state": "failed", "bytes": 700},
    ]
    assert report["bytes_reclaimable"] == 5700
    # The dry face removes nothing and journals nothing:
    # one exec (the census), no removal payload staged,
    # no record saved.
    assert len(colab.exec_argv) == 1
    staged = sorted(p.name for p in (tmp_path / "var").iterdir())
    assert staged == [f"content-reclaim-census-{SESSION}.py"]
    assert saved == []
    assert report["reclaimed"] == [] and report["bytes_reclaimed"] == 0


def test_non_terminal_tree_is_never_reclaimed_at_any_age(tmp_path):
    # The record's birth is as old as a record can read;
    # age is not the predicate — terminal standing is.
    store = {"run-c": _record("run-c", "polling",
                              started="2026-01-01T00:00:00+00:00")}
    colab = ScriptedColab([_census({"run-c": 9000})])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    assert report["reclaimable"] == []
    assert report["skipped"] == [
        {"run_id": "run-c", "bytes": 9000,
         "reason": "state 'polling' is not terminal"}]
    # Nothing reclaimable: no removal exec is issued.
    assert len(colab.exec_argv) == 1
    assert saved == []


def test_absent_and_foreign_session_trees_admit_nothing(tmp_path):
    store = {"run-d": _record("run-d", "complete", session="fixture-session-2")}
    colab = ScriptedColab([_census({"run-x": 100, "run-d": 200})])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    assert report["reclaimable"] == []
    reasons = {e["run_id"]: e["reason"] for e in report["skipped"]}
    assert reasons == {
        "run-x": "no record resolves this tree",
        "run-d": "the record names another session",
    }
    assert len(colab.exec_argv) == 1
    assert saved == []


def test_live_face_removes_exactly_the_planned_ids_and_journals(tmp_path):
    store = {"run-a": _record("run-a", "complete"),
             "run-c": _record("run-c", "polling")}
    outcomes = {"outcomes": {"run-a": {"removed": True, "bytes": 5000,
                                       "error": None}}}
    colab = ScriptedColab([
        _census({"run-a": 5000, "run-c": 9000}),
        ("stdout", json.dumps(outcomes) + "\n"),
    ])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    assert report["error"] is None
    assert report["reclaimed"] == [{"run_id": "run-a", "bytes": 5000}]
    assert report["bytes_reclaimed"] == 5000
    assert report["failed"] == []
    # The removal payload names exactly the planned id —
    # the non-terminal tree is never handed to it.
    removal_text = colab.staged_texts()[1]
    assert "'run-a'" in removal_text and "run-c" not in removal_text
    # The outcome is journaled on the run's own record.
    assert len(saved) == 1
    assert store["run-a"]["content_reclaim"] == {
        "at": NOW, "session": SESSION, "removed": True, "bytes": 5000}
    assert "content_reclaim" not in store["run-c"]


def test_live_face_journals_a_failed_removal(tmp_path):
    store = {"run-a": _record("run-a", "orphaned")}
    outcomes = {"outcomes": {"run-a": {"removed": False, "bytes": 4000,
                                       "error": "permission denied"}}}
    colab = ScriptedColab([
        _census({"run-a": 4000}),
        ("stdout", json.dumps(outcomes) + "\n"),
    ])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    assert report["reclaimed"] == []
    assert report["failed"] == [{"run_id": "run-a", "error": "permission denied"}]
    assert store["run-a"]["content_reclaim"] == {
        "at": NOW, "session": SESSION, "removed": False, "bytes": 4000,
        "error": "permission denied"}
    assert len(saved) == 1


def test_terminal_out_tree_is_reclaimed_and_stamped(tmp_path):
    tree = "jobx-out-run-e"
    store = {"run-e": _record("run-e", "failed", remote_out=tree)}
    outcomes = {"outcomes": {tree: {"removed": True, "bytes": 5113,
                                     "error": None}}}
    colab = ScriptedColab([
        _census_both({}, {tree: 5113}),
        ("stdout", json.dumps(outcomes) + "\n"),
    ])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    assert report["error"] is None
    assert report["reclaimable"] == [] and report["reclaimed"] == []
    face = report["out_trees"]
    assert face["reclaimable"] == [
        {"run_id": "run-e", "tree": tree, "state": "failed", "bytes": 5113}]
    assert face["bytes_reclaimable"] == 5113
    assert face["reclaimed"] == [
        {"run_id": "run-e", "bytes": 5113, "tree": tree}]
    assert face["bytes_reclaimed"] == 5113
    assert face["failed"] == []
    # Two execs: the census and the output range's
    # removal, whose payload names exactly the planned
    # tree.
    assert len(colab.exec_argv) == 2
    assert f"'{tree}'" in colab.staged_texts()[1]
    # The outcome is journaled on the run's own record,
    # the stamp carrying the tree's name.
    assert len(saved) == 1
    assert store["run-e"]["content_reclaim"] == {
        "at": NOW, "session": SESSION, "removed": True, "bytes": 5113,
        "tree": tree}


def test_polling_out_tree_is_held(tmp_path):
    tree = "jobx-out-run-p"
    store = {"run-p": _record("run-p", "polling", remote_out=tree)}
    colab = ScriptedColab([_census_both({}, {tree: 8000})])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    face = report["out_trees"]
    assert face["reclaimable"] == []
    assert face["skipped"] == [
        {"run_id": "run-p", "tree": tree, "bytes": 8000,
         "reason": "state 'polling' is not terminal"}]
    # Nothing reclaimable in either range: no removal
    # exec is issued.
    assert len(colab.exec_argv) == 1
    assert saved == []


def test_out_tree_whose_record_remote_out_mismatches_is_held(tmp_path):
    tree = "jobx-out-run-f"
    store = {"run-f": _record("run-f", "complete",
                              remote_out="jobx-out-run-other")}
    colab = ScriptedColab([_census_both({}, {tree: 300})])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    face = report["out_trees"]
    assert face["reclaimable"] == []
    assert face["skipped"] == [
        {"run_id": "run-f", "tree": tree, "bytes": 300,
         "reason": "the record's remote_out names another tree"}]
    assert len(colab.exec_argv) == 1
    assert saved == []


def test_out_tree_whose_record_names_another_session_is_held(tmp_path):
    tree = "jobx-out-run-g"
    store = {"run-g": _record("run-g", "complete",
                              session="fixture-session-2", remote_out=tree)}
    colab = ScriptedColab([_census_both({}, {tree: 300})])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    face = report["out_trees"]
    assert face["reclaimable"] == []
    assert face["skipped"] == [
        {"run_id": "run-g", "tree": tree, "bytes": 300,
         "reason": "the record names another session"}]
    assert len(colab.exec_argv) == 1
    assert saved == []


def test_dry_face_reports_both_ranges(tmp_path):
    out_tree = "jobx-out-run-e"
    held_tree = "joby-out-run-p"
    store = {
        "run-a": _record("run-a", "complete"),
        "run-e": _record("run-e", "failed", remote_out=out_tree),
        "run-p": _record("run-p", "polling", remote_out=held_tree),
    }
    colab = ScriptedColab([
        _census_both({"run-a": 5000}, {out_tree: 5113, held_tree: 8000})])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=True)
    assert report["error"] is None
    assert report["reclaimable"] == [
        {"run_id": "run-a", "state": "complete", "bytes": 5000}]
    assert report["bytes_reclaimable"] == 5000
    face = report["out_trees"]
    assert face["reclaimable"] == [
        {"run_id": "run-e", "tree": out_tree, "state": "failed", "bytes": 5113}]
    assert face["bytes_reclaimable"] == 5113
    assert face["skipped"] == [
        {"run_id": "run-p", "tree": held_tree, "bytes": 8000,
         "reason": "state 'polling' is not terminal"}]
    # The dry face removes nothing and journals nothing:
    # one exec (the census), no removal payload staged,
    # no record saved.
    assert len(colab.exec_argv) == 1
    staged = sorted(p.name for p in (tmp_path / "var").iterdir())
    assert staged == [f"content-reclaim-census-{SESSION}.py"]
    assert saved == []
    assert report["reclaimed"] == [] and face["reclaimed"] == []


def test_census_channel_failure_admits_nothing(tmp_path):
    store = {"run-a": _record("run-a", "complete")}
    colab = ScriptedColab([("fail", "channel closed")])
    reclaim, saved = load_reclaim(tmp_path, colab, store)
    report = reclaim.reclaim(SESSION, dry_run=False)
    assert report["error"] is not None and "channel closed" in report["error"]
    assert report["reclaimable"] == [] and report["reclaimed"] == []
    assert len(colab.exec_argv) == 1
    assert saved == []
    # The verb's exit code carries the channel failure.
    colab2 = ScriptedColab([("timeout",)])
    reclaim2, _saved2 = load_reclaim(tmp_path, colab2, store)
    assert reclaim2.reclaim_content(SESSION) == 1

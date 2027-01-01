import importlib.util
"""The no-checkpoint finalize (collector cure): a
branch-route finalize whose reader state carries no
checkpoint — or no reader state at all — finalizes on
the faces that stand, with the checkpoint's absence
named on the results stamp. Never a crash, never a
silent green.

The convicted construction: the foreground poll loop
assigns a failed poll's None into its state before it
branches on it, so a deadline exit after a failed poll
hands finalize_run a reader state of None; the branch
leg delegated to finalize_results_branch, whose verdict
read rode the guarded form ((reader_state or {})) while
its checkpoint read called reader_state.get directly —
AttributeError, the launcher dead, the record left
polling (specimen: gate-a-20260101T000001Z,
whose daemon log carries the traceback). A payload that
never wrote a checkpoint reaches the same leg with the
checkpoint key at None by the reader's own construction.

The pins: a None reader state and a checkpoint-None
reader state each finalize without raising against a
verified origin push, closing complete with checkpoint
"absent" named on the results stamp; with nothing
standing on origin the same states close failed,
results-push-failed, the absence still named; an
unreadable origin holds in the standing collection-hold
form with the absence named; and the checkpoint-present
path finalizes exactly as before, no absence stamped.

The runner modules load against a stub foundation
rooted in a tmp dir, test_results_branch's loader shape;
git acts run against a local bare repo standing as
origin, the run's tree pushed with plain git.
"""

import hashlib
import json
import os
import subprocess as sp
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

STARTED = "2026-12-09T12:00:00+00:00"
BRANCH = "results/results-program"
RUN_ID = "job-20261209T120000Z"
FILES = {"counts.json": b'{"a": 1}'}


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def load_pkg(tmp: Path):
    """The finalize leg's modules under one stub package
    rooted at tmp: foundation (REPO/RUNS in tmp, a colab
    """
    package = types.ModuleType("runner_finalize_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_finalize_unit"] = package
    # The results payload leg scans against the
    # provisioned denylists, fail-closed: every specimen
    deny_dir = tmp / "denylist-state"
    deny_dir.mkdir(parents=True, exist_ok=True)
    (deny_dir / "denylist.txt").write_text("# fixture denylist\nbanned-fixture-token\n")
    os.environ["VENUE_DENYLIST_DIR"] = str(deny_dir)
    foundation = types.ModuleType("runner_finalize_unit.foundation")
    foundation.REPO = tmp
    foundation.RUNS = tmp / "runs"
    foundation.RUNS_DB = tmp / "runs.db"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.JOBS = tmp / "jobs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = lambda *a, **kw: types.SimpleNamespace(stdout="", returncode=0)
    sys.modules["runner_finalize_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    mods = {"foundation": foundation}
    for name in ("outcome", "records", "results_verify"):
        mods[name] = load_module(f"runner_finalize_unit.{name}", REPO / "sync" / "runner" / f"{name}.py", register=True)
    return mods


def _git(cwd, *args):
    r = sp.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


def _bare_origin(tmp: Path) -> Path:
    """A local bare repo standing as origin."""
    seed = tmp / "seed"
    seed.mkdir(parents=True, exist_ok=True)
    _git(seed, "init", "-q")
    (seed / "seed.txt").write_text("seed\n")
    _git(seed, "add", ".")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed")
    origin = tmp / "origin.git"
    sp.run(["git", "clone", "-q", "--bare", str(seed), str(origin)], check=True)
    return origin


def _push_run(tmp: Path, origin: Path, run_id: str, files: dict) -> str:
    """Land a run's results tree on the results branch
    with plain git — <run_id>/ files beside a
    """
    work = tmp / f"push-{run_id}"
    sp.run(["git", "clone", "-q", str(origin), str(work)], check=True)
    _git(work, "checkout", "-q", "-B", BRANCH)
    out_dir = work / run_id
    out_dir.mkdir(parents=True)
    entries = []
    for name, data in files.items():
        (out_dir / name).write_bytes(data)
        entries.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    (out_dir / "result-manifest.json").write_text(json.dumps({"files": entries}))
    _git(work, "add", ".")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", f"results {run_id}")
    _git(work, "push", "-q", "origin", BRANCH)
    return sp.run(["git", "ls-remote", str(origin), f"refs/heads/{BRANCH}"], capture_output=True, text=True).stdout.split()[0]


def _stamped_rec(origin: Path, run_id: str) -> dict:
    return {
        "run_id": run_id,
        "job": "job",
        "state": "polling",
        "started_at": STARTED,
        "results": {
            "route": "branch",
            "repo": "results-repo",
            "branch": BRANCH,
            "source": "program-default",
            "clone_url": str(origin),
            "push_spec": {"clone_url": str(origin), "branch": BRANCH, "outputs": ["counts.json"]},
        },
    }


def test_none_reader_state_finalizes_on_the_branch_face(tmp_path):
    """THE CONVICTED CONSTRUCTION: reader_state is None —
    the foreground loop's deadline exit after a failed
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    tip = _push_run(tmp_path, origin, RUN_ID, FILES)
    rec = _stamped_rec(origin, RUN_ID)
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", None, "")
    assert rc == 0
    assert result["state"] == "complete"
    assert rec["state"] == "complete"
    assert rec["results"]["checkpoint"] == "absent"
    assert rec["results"]["commit"] == tip
    assert result["pulled"] == [{"path": "counts.json", "bytes": 8, "sha256": hashlib.sha256(b'{"a": 1}').hexdigest(), "route": "branch"}]
    store = sys.modules["runner_finalize_unit.records_store"].Store(
        tmp_path / "runs.db")
    on_disk = store.read(RUN_ID)
    assert on_disk["state"] == "complete" and on_disk["results"]["checkpoint"] == "absent"


def test_checkpoint_none_finalizes_without_raising(tmp_path):
    """The commissioned case: a reader state whose
    checkpoint key holds None explicitly (the reader's
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    tip = _push_run(tmp_path, origin, RUN_ID, FILES)
    rec = _stamped_rec(origin, RUN_ID)
    state = {"checkpoint": None, "exit_stamp": None, "results_push": None}
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", state, "")
    assert rc == 0
    assert result["state"] == "complete"
    assert rec["results"]["checkpoint"] == "absent"
    assert rec["results"]["commit"] == tip


def test_no_checkpoint_with_nothing_on_origin_fails_named(tmp_path):
    """No silent green: with no checkpoint and no results
    standing on origin, the finalize closes failed,
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    rec = _stamped_rec(origin, RUN_ID)
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", None, "")
    assert rc == 1
    assert result["state"] == "failed"
    assert rec["state"] == "failed"
    assert rec["error"].startswith("results-push-failed:")
    assert rec["results"]["checkpoint"] == "absent"


def test_no_checkpoint_holds_on_unreadable_origin(tmp_path):
    """An origin that cannot be read holds the record in
    the standing collection-hold form — non-terminal,
    """
    mods = load_pkg(tmp_path)
    rec = _stamped_rec(tmp_path / "no-such-origin.git", RUN_ID)
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", None, "")
    assert rc == 3
    assert result["state"] == "collecting"
    assert rec["state"] == "polling"
    assert rec["collection_pending"] == ["counts.json"]
    assert rec["results"]["checkpoint"] == "absent"
    assert "verify_error" in rec["results"]


def test_checkpoint_present_path_unchanged(tmp_path):
    """The control: a checkpoint carrying its exit_code
    and a standing push verdict finalize exactly as
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    tip = _push_run(tmp_path, origin, RUN_ID, FILES)
    rec = _stamped_rec(origin, RUN_ID)
    state = {
        "checkpoint": {"exit_code": 0},
        "exit_stamp": 0,
        "results_push": {"ok": True, "branch": BRANCH},
    }
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", state, "")
    assert rc == 0
    assert result["state"] == "complete"
    assert rec["results"]["commit"] == tip
    assert rec["results"]["push"]["ok"] is True
    assert "checkpoint" not in rec["results"]


def test_completion_without_a_push_verdict_holds_for_the_push(tmp_path):
    """The race (defect 1): the payload's completion
    stands (checkpoint exit_code 0) but the wrapper's
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    rec = _stamped_rec(origin, RUN_ID)
    state = {"checkpoint": {"exit_code": 0}, "exit_stamp": None, "results_push": None}
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", state, "")
    assert rc == 3
    assert result["state"] == "collecting"
    assert rec["state"] == "polling"
    assert rec["collection_pending"] == ["counts.json"]
    assert "push_pending" in rec["results"]
    tip = _push_run(tmp_path, origin, RUN_ID, FILES)
    state2 = {"checkpoint": {"exit_code": 0}, "exit_stamp": 0, "results_push": {"ok": True, "branch": BRANCH}}
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", state2, "")
    assert rc == 0
    assert result["state"] == "complete"
    assert rec["results"]["commit"] == tip
    assert "push_pending" not in rec["results"]
    assert "collection_pending" not in rec


def test_declared_output_the_payload_never_wrote_is_missing_not_push_failed(tmp_path):
    """The shortfall partition: the push landed and
    its verdict reads ok, carrying one of two declared
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    _push_run(tmp_path, origin, RUN_ID, FILES)
    rec = _stamped_rec(origin, RUN_ID)
    state = {"checkpoint": {"exit_code": 0}, "exit_stamp": 0, "results_push": {"ok": True, "branch": BRANCH}}
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json", "absent.txt"]}, "sess", "job-out-x", state, "")
    assert rc == 0
    assert result["state"] == "complete"
    assert result["missing_outputs"] == ["absent.txt"]
    assert rec["missing_outputs"] == ["absent.txt"]
    assert [e["path"] for e in result["pulled"]] == ["counts.json"]


def test_live_pass_without_a_completion_face_holds_for_the_push(tmp_path):
    """A live reader pass carrying no completion face at
    all (no checkpoint, no exit stamp, no push verdict)
    while the branch stands missing: the push may still
    be in flight, so the finalize holds at collecting
    instead of terminalizing the run results-push-failed.
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    rec = _stamped_rec(origin, RUN_ID)
    state = {"checkpoint": None, "exit_stamp": None, "results_push": None}
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", state, "")
    assert rc == 3
    assert result["state"] == "collecting"
    assert rec["state"] == "polling"
    assert rec["collection_pending"] == ["counts.json"]
    assert rec["results"]["checkpoint"] == "absent"


def test_live_pass_without_a_completion_face_closes_when_the_hold_is_declined(tmp_path):
    """The same face with the hold declined closes failed,
    named results-push-failed — the bound, not the race,
    is what terminalizes.
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    rec = _stamped_rec(origin, RUN_ID)
    state = {"checkpoint": None, "exit_stamp": None, "results_push": None}
    rc, result = mods["results_verify"].finalize_results_branch(rec, {"outputs": ["counts.json"]}, "sess", "job-out-x", state, "", hold=False)
    assert rc == 1
    assert result["state"] == "failed"
    assert rec["error"].startswith("results-push-failed:")

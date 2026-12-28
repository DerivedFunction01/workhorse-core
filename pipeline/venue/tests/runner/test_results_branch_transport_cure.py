"""The results-branch transport cure (owner commission):
publish-time hygiene and settle-time retirement, pinned
by leg.

- the publisher relativizes text outputs before the
  push: the venue's absolute run paths (which embed
  the repo name the origin audit bans) land as a
  stable placeholder, the manifest hashes the staged
  bytes, and the payload's own files are never
  rewritten;
- the publisher's census backstop: when the run's
  destination binds the denylist leg, the staged
  outputs scan against the provisioned list standing
  on the session before the push may land — a hit
  refuses the push naming the file and the list,
  never the literal, and a binding leg with no list
  standing refuses fail-closed;
- the settle: a payload-failed run's collection face
  settles too — the origin verification runs on that
  path, stamping verified (or push-failed on the
  results stamp, the payload's error untouched);
- the settle-time retirement: a branch whose every
  naming record is terminal, settled, and consumed
  retires in the settle act; an unconsumed run or the
  plant-key branch stands untouched.
"""

import json
import os
from contextlib import contextmanager
from pathlib import Path

from results_branch_support import BRANCH, _bare_origin, _branch_files, _heads, _push, _stamped_rec, load_pkg, plant_rec

import pytest


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


@contextmanager
def _env(name, value):
    old = os.environ.get(name)
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = old


def test_publisher_relativizes_text_outputs(tmp_path):
    """A log naming its own absolute paths publishes
    with the venue prefixes replaced by the stable
    placeholder; the manifest on the branch hashes the
    staged bytes (so settle verification still
    verifies), and the payload's own file on the
    session is byte-identical to what it wrote."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path, branches=("master",))
    work = tmp_path / "session"
    work.mkdir()
    out_dir = work / "job-out-run-a"
    log = f"gate ran in {out_dir} on session root {work}\nsee {out_dir}/check.log for the tree\n".encode()
    verdict = _push(mods, origin, work, "run-a", {"check.log": log})
    assert verdict["ok"] is True, verdict
    landed = _branch_files(origin, tmp_path)
    staged = landed["run-a/check.log"]
    assert b"<venue-workdir>" in staged
    assert str(out_dir).encode() not in staged and str(work).encode() not in staged
    manifest = json.loads(landed["run-a/result-manifest.json"])
    import hashlib

    entry = manifest["files"][0]
    assert entry["sha256"] == hashlib.sha256(staged).hexdigest()
    assert entry["bytes"] == len(staged)
    assert (out_dir / "check.log").read_bytes() == log


def test_publisher_census_refuses_a_banned_output(tmp_path):
    """With the leg bound and a provisioned list
    standing on the session, an output carrying a
    banned literal does not land: the verdict names
    the file and the list, never the literal, and no
    branch is created on origin."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path, branches=("master",))
    work = tmp_path / "session"
    work.mkdir()
    deny = tmp_path / "planted-denylist.txt"
    deny.write_text("# planted fixture\nbanned-fixture-token\n")
    with _env("STARTER_DENYLIST_FILE", str(deny)):
        verdict = _push(
            mods,
            origin,
            work,
            "run-a",
            {"check.log": b"the log mentions banned-fixture-token in passing\n"},
            spec_extra={"denylist_binds": True},
        )
    assert verdict["ok"] is False
    assert "check.log" in verdict["error"] and "denylist.txt" in verdict["error"]
    assert "banned-fixture-token" not in verdict["error"]
    assert BRANCH not in _heads(origin)


def test_publisher_census_fail_closed_without_a_list(tmp_path):
    """A binding leg with no provisioned list standing
    on the session refuses the push unscanned — the
    workhorse form — rather than landing unexamined."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path, branches=("master",))
    work = tmp_path / "session"
    work.mkdir()
    with _env("STARTER_DENYLIST_FILE", None):
        verdict = _push(
            mods,
            origin,
            work,
            "run-a",
            {"check.log": b"an innocent log\n"},
            spec_extra={"denylist_binds": True},
        )
    assert verdict["ok"] is False
    assert "does not land unscanned" in verdict["error"]
    assert BRANCH not in _heads(origin)


def test_publisher_census_reads_the_gated_tree_plant(tmp_path):
    """The branch-gate geometry (workhorse specimens
    branch-gate-goals-face-20261217T153105Z and
    siblings): the provisioned lists stand in the
    gated tree the payload cloned (out_dir/work/tree),
    the env names nothing, and no plant stands at the
    session root — the cwd-relative resolution read
    the session root alone and every push failed
    closed on "no provisioned list stands on the
    session" after its checks had run. Cured: the
    census prices the gated tree's state beside the
    session root's — a banned output is refused
    naming the list, and a clean output lands."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path, branches=("master",))
    work = tmp_path / "session"
    work.mkdir()
    tree_state = work / "job-out-run-a" / "work" / "tree" / "pipeline" / "platform" / "state"
    tree_state.mkdir(parents=True)
    (tree_state / "denylist.txt").write_text("# planted fixture\nbanned-fixture-token\n")
    with _env("STARTER_DENYLIST_FILE", None):
        verdict = _push(
            mods,
            origin,
            work,
            "run-a",
            {"check.log": b"the log mentions banned-fixture-token in passing\n"},
            spec_extra={"denylist_binds": True},
        )
    assert verdict["ok"] is False
    assert "check.log" in verdict["error"] and "denylist.txt" in verdict["error"]
    assert "banned-fixture-token" not in verdict["error"]
    assert BRANCH not in _heads(origin)
    with _env("STARTER_DENYLIST_FILE", None):
        verdict = _push(
            mods,
            origin,
            work,
            "run-a",
            {"check.log": b"an innocent log\n"},
            spec_extra={"denylist_binds": True},
        )
    assert verdict["ok"] is True, verdict
    assert BRANCH in _heads(origin)


def test_publisher_census_unbound_leg_pushes(tmp_path):
    """Without the binding flag the census leg does not
    stand in the push's way — the leg binds by
    destination, and a foreign destination's payload is
    its own repo's law."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path, branches=("master",))
    work = tmp_path / "session"
    work.mkdir()
    verdict = _push(mods, origin, work, "run-a", {"check.log": b"a log\n"})
    assert verdict["ok"] is True, verdict
    assert BRANCH in _heads(origin)


def test_payload_failed_settle_stamps_the_verified_face(tmp_path):
    """A payload that exits red still gets its
    collection face settled: the origin verification
    runs on the payload-failed path, the results stamp
    gains verified_at + commit, and the record's error
    stays the payload's."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path, branches=("master",))
    work = tmp_path / "session"
    work.mkdir()
    run_id = "job-20261208T110000Z"
    verdict = _push(mods, origin, work, run_id, {"counts.json": b'{"a": 1}'})
    assert verdict["ok"] is True, verdict
    rec = _stamped_rec(origin, run_id)
    job = {"outputs": ["counts.json"]}
    state = {
        "checkpoint": {"exit_code": 1},
        "exit_stamp": 1,
        "results_push": {"ok": True, "branch": BRANCH, "commit": verdict["commit"], "files": verdict["files"]},
    }
    rc, result = mods["results_verify"].finalize_results_branch(rec, job, "sess", "job-out-x", state, "")
    assert rc == 1 and result["state"] == "failed"
    assert rec["error"] == "job payload exited 1"
    stamp = rec["results"]
    assert stamp.get("verified_at") is not None
    assert stamp.get("commit") == verdict["commit"]


def test_payload_failed_settle_stamps_push_failed_on_the_stamp(tmp_path):
    """When the verification refuses a payload-failed
    run's push (here the payload denylist leg, on the
    fixture list the package provisions), the refusal
    lands on the results stamp as push_outcome —
    the record's error stays the payload's — and the
    lifecycle reads the face as settled."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path, branches=("master",))
    work = tmp_path / "session"
    work.mkdir()
    run_id = "job-20261208T110000Z"
    verdict = _push(mods, origin, work, run_id, {"counts.json": b"banned-fixture-token"})
    assert verdict["ok"] is True, verdict
    rec = _stamped_rec(origin, run_id)
    job = {"outputs": ["counts.json"]}
    state = {
        "checkpoint": {"exit_code": 1},
        "exit_stamp": 1,
        "results_push": {"ok": True, "branch": BRANCH, "commit": verdict["commit"], "files": verdict["files"]},
    }
    rc, _result = mods["results_verify"].finalize_results_branch(rec, job, "sess", "job-out-x", state, "")
    assert rc == 1
    assert rec["error"] == "job payload exited 1"
    stamp = rec["results"]
    assert stamp.get("push_outcome") == "push-failed"
    assert "counts.json" in (stamp.get("push_error") or "")
    assert mods["results_lifecycle"]._settled_epoch(rec) is not None


def _write_record(tmp_path: Path, rec: dict) -> None:
    plant_rec(tmp_path, rec)


def _settle_rec(origin: Path, run_id: str, *, consumed: bool = True, branch: str = BRANCH) -> dict:
    rec = {
        "run_id": run_id,
        "state": "complete",
        "finished_at": "2026-12-08T11:05:00+00:00",
        "results": {
            "route": "branch",
            "repo": "results-repo",
            "branch": branch,
            "clone_url": str(origin),
            "verified_at": "2026-12-08T11:05:00+00:00",
        },
    }
    if consumed:
        rec["collected_at"] = "2026-12-08T11:06:00+00:00"
        rec["closure_note"] = "delivered"
    return rec


def test_settle_retirement_deletes_a_consumed_branch(tmp_path):
    """Every record naming the branch terminal, settled,
    and consumed: the settle act deletes the branch
    from origin and returns the finding."""
    mods = load_pkg(tmp_path)
    lifecycle = mods["results_lifecycle"]
    origin = _bare_origin(tmp_path, branches=("master", BRANCH))
    rec = _settle_rec(origin, "r1")
    _write_record(tmp_path, rec)
    _write_record(tmp_path, _settle_rec(origin, "r2"))
    finding = lifecycle.retire_branch_at_settle(rec)
    assert finding is not None and finding["action"] == "retired"
    assert sorted(finding["runs"]) == ["r1", "r2"]
    assert BRANCH not in _heads(origin)


def test_settle_retirement_stands_behind_an_unconsumed_run(tmp_path):
    """One unconsumed run on the branch: the act does
    not fire and the branch stands — the unconsumed
    run's consumer may still fetch from it."""
    mods = load_pkg(tmp_path)
    lifecycle = mods["results_lifecycle"]
    origin = _bare_origin(tmp_path, branches=("master", BRANCH))
    rec = _settle_rec(origin, "r1")
    _write_record(tmp_path, rec)
    _write_record(tmp_path, _settle_rec(origin, "r2", consumed=False))
    assert lifecycle.retire_branch_at_settle(rec) is None
    assert BRANCH in _heads(origin)


def test_settle_retirement_never_touches_the_plant_key_branch(tmp_path):
    """results/plant-github-key stands with its prior
    ruled reason — out of the settle act's scope even
    when every record naming it is consumed."""
    mods = load_pkg(tmp_path)
    lifecycle = mods["results_lifecycle"]
    origin = _bare_origin(tmp_path, branches=("master", "results/plant-github-key"))
    rec = _settle_rec(origin, "r1", branch="results/plant-github-key")
    _write_record(tmp_path, rec)
    assert lifecycle.retire_branch_at_settle(rec) is None
    assert "results/plant-github-key" in _heads(origin)


def test_settle_retirement_on_an_already_absent_branch_retires(tmp_path):
    """The branch already gone from origin (deleted at
    settle, or by an earlier pass): the delete's
    ref-does-not-exist answer is the act's desired end
    state, so the finding reads retired, not
    retire-failed — the due set drains instead of
    re-issuing the same delete every cadence."""
    mods = load_pkg(tmp_path)
    lifecycle = mods["results_lifecycle"]
    origin = _bare_origin(tmp_path, branches=("master",))
    rec = _settle_rec(origin, "r1")
    _write_record(tmp_path, rec)
    _write_record(tmp_path, _settle_rec(origin, "r2"))
    finding = lifecycle.retire_branch_at_settle(rec)
    assert finding is not None and finding["action"] == "retired"
    assert "error" not in finding
    action, error = lifecycle._delete_branch(str(origin), BRANCH)
    assert (action, error) == ("retired", None)

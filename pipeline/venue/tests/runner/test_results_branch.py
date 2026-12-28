"""The results-branch form (owner ruling): a
run's declared outputs return on a dedicated branch of
the job's home repo, pushed venue-side to origin, and the
collector verifies the push from origin instead of
pulling through the retired colab channel.

The pins, by leg:

- the job face: the declaration's shape verdicts, the
  branch name's well-formedness, the default chain
  (declared, else the caller program's registry default,
  else a named refusal — a new fire never takes the pull
  form silently), and the branch cap read against origin
  at fire time (a standing branch is the grouped share
  and passes at any count; a new branch past the cap
  refuses).
- the branch-only declaration: the standing tracked
  form names a branch alone; its repo resolves from the
  job's home in the untracked registry (an entry's local
  path on this checkout, else its clone URL on the
  checkout's origin), whoever fires the job — and a
  branch-only declaration whose home does not resolve
  refuses named, never falling through to a program
  default carrying a different branch.
- the denylist legs: a manifest whose results face
  carries a provisioned banned literal refuses at fire
  time, and a results payload carrying one reads
  push-failed at verification and never lands — both
  legs bound only when the results destination is this
  checkout's own repo, both named by file and list, never
  by the literal; an unprovisioned payload scan refuses
  fail-closed.
- the venue side: the launch stamp wrapper's push source
  (reap.RESULTS_PUSH_SOURCE, exec'd here exactly as the
  wrapper carries it) lands a run's outputs under
  <run_id>/ beside its result-manifest.json, and a second
  run's push accumulates beside the first, never over it.
  The push source carries the plant's ssh wiring
  explicitly — the planted key and the pinned
  known-hosts resolved from the plant's own standing
  form (a candidate home's recorded global config
  naming the pair, or the pair standing in a candidate
  home's .ssh; the candidates are the process home,
  the process user's passwd home, then every passwd
  home), one GIT_SSH_COMMAND set in its prologue — and
  a missing half fails named, before any network step.
- the collector: settle verification against a fake
  origin (a local bare repo) — verified with the branch
  and commit named; a tampered file reads push-failed
  naming the file; a push verdict of failure is the run's
  terminal face, results-push-failed with its cause.
- the transition pins: a pre-ruling fired record (no
  results stamp — the pre-ruling fired exception class)
  collects under the pull it was fired in; a post-landing
  fire without a declaration stamps the program default
  branch, route "branch", never the pull route; a fire
  whose manifest declares the pull route (results
  {route: "pull"}) stamps route "pull" with no push
  spec and collects under the pull on its own
  declaration.
- the lifecycle: a branch retires only when every record
  naming it is terminal with its results face settled,
  past the grace.
- the fire/settle wiring: the heads leg's ls-remote, the
  collector's origin reads, and the retirement push each
  carry the machine's git ssh wiring explicitly (the
  workspace key home's machine key file and pinned
  hosts file, one GIT_SSH_COMMAND per module
  seam) — the firing/settling process's ambient git
  config is not the contract — and a missing half fails
  named in the leg's own vocabulary: the fire refuses,
  the collection holds unverifiable, the retirement
  stands retire-failed. A local-path remote needs no
  wiring and rides bare.

The runner modules load against a stub foundation rooted
in a tmp dir, test_claims' loader shape; git acts run
against local bare repos in tmp dirs.
"""

import hashlib
import json
import subprocess as sp
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent

from results_branch_support import _bare_origin, _branch_files, _git, _heads, _push, _stamped_rec, load_pkg, plant_rec, read_rec  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


STARTED = "2026-12-08T11:00:00+00:00"
BRANCH = "results/results-program"
REGISTRY = {
    "repos": {},
    "results_defaults": {"results-program": {"repo": "results-repo", "branch": BRANCH}},
}


# --- The job face -------------------------------------------------------


def test_branch_name_and_declaration_shapes(tmp_path):
    """Branch names follow git's ref rules reduced to the
    checkable subset; the declaration carries a registry
    key and a branch, both non-empty strings; a local
    manifest's declaration refuses named (the form is the
    Colab form)."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    assert form.branch_name_error(BRANCH) is None
    assert form.branch_name_error("results/x.y-z_1") is None
    for bad in ("", "results//x", "results/../x", "results/x/", "results/x.", "results/x.lock", ".hidden/x", "has space", None, 7):
        assert form.branch_name_error(bad) is not None, bad
    assert form.results_error({"venue": "colab", "results": {"repo": "results-repo", "branch": BRANCH}}) is None
    assert form.results_error({"venue": "colab"}) is None
    # The standing tracked form is branch-only: the repo
    # resolves from the job's home in the untracked
    # registry, so no tracked manifest names a key.
    assert form.results_error({"venue": "colab", "results": {"branch": BRANCH}}) is None
    assert "missing its branch field" in form.results_error({"venue": "colab", "results": {"repo": "results-repo"}})
    assert "must be an object" in form.results_error({"venue": "colab", "results": BRANCH})
    local_err = form.results_error({"venue": "local", "results": {"repo": "results-repo", "branch": BRANCH}})
    assert "the Colab form" in local_err
    assert form.parse_results({"results": {"repo": "r", "branch": "b"}}) == {"repo": "r", "branch": "b"}
    assert form.parse_results({"results": {"branch": "b"}}) == {"repo": None, "branch": "b"}
    assert form.parse_results({"results": {"repo": "r"}}) is None
    assert form.parse_results({}) is None


def test_declared_pull_form(tmp_path):
    """The declared-pull form (the plant commission): a
    manifest may declare the pull route
    itself — results {route: "pull"}, no branch, no repo —
    and then nothing is published for the run. The form
    parses, resolves on its face (no home, no default),
    passes the fire verdict without touching the registry
    or origin, and stamps route "pull" with no push_spec,
    so the launch stamp carries no venue-side publisher
    and the collector takes the standing pull. A route
    standing beside a branch/repo, or naming anything but
    "pull", refuses named."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    job = {"venue": "colab", "results": {"route": "pull"}}
    assert form.results_error(job) is None
    assert form.parse_results(job) == {"route": "pull"}
    decl, source = form.resolve_results(job, "panel", REGISTRY)
    assert decl == {"route": "pull"} and source == "declared"
    # A declared pull wins over a program default standing
    # for the caller, and resolves with no home at all.
    decl, source = form.resolve_results(job, "results-program:lane-02", REGISTRY, home_repo=None)
    assert decl == {"route": "pull"} and source == "declared"

    class ExplodingRegistry:
        @staticmethod
        def load_local_registry(_root):
            raise AssertionError("the declared-pull fire verdict reads no registry")

    assert form.results_fire_error(job, "panel", repo=tmp_path, repo_registry=ExplodingRegistry) is None
    rec = {"run_id": "pull-run"}
    form.stamp_results_pull(rec, source)
    assert rec["results"] == {"route": "pull", "source": "declared"}
    assert form.results_route(rec) == "pull"
    both = {"venue": "colab", "results": {"route": "pull", "branch": BRANCH}}
    assert "name one form" in form.results_error(both)
    assert form.parse_results(both) is None
    assert "must be \"pull\"" in form.results_error({"venue": "colab", "results": {"route": "branch", "branch": BRANCH}})
    assert "must be \"pull\"" in form.results_error({"venue": "colab", "results": {"route": 7}})


def test_cap_verdict_and_grouped_share(tmp_path):
    """A branch already standing is the grouped share and
    passes at any head count; a new branch refuses past
    the cap, naming it; below the cap it passes. Two jobs
    naming the same branch resolve to the one declaration
    — the share is one branch, not one per job."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    heads = [f"b{i}" for i in range(form.RESULTS_HEAD_CAP)]
    assert form.branch_cap_error(BRANCH, heads + [BRANCH]) is None
    err = form.branch_cap_error(BRANCH, heads)
    assert "past the branch cap" in err and str(form.RESULTS_HEAD_CAP) in err
    assert form.branch_cap_error(BRANCH, heads[:-2]) is None
    job_a = {"venue": "colab", "results": {"repo": "results-repo", "branch": BRANCH}}
    job_b = {"venue": "colab", "results": {"repo": "results-repo", "branch": BRANCH}}
    decl_a, src_a = form.resolve_results(job_a, "results-program:lane-02", REGISTRY)
    decl_b, src_b = form.resolve_results(job_b, "results-program:lane-13", REGISTRY)
    assert decl_a == decl_b == {"repo": "results-repo", "branch": BRANCH}
    assert (src_a, src_b) == ("declared", "declared")


def test_program_default_resolution_and_stamp(tmp_path):
    """TRANSITION PIN (post-landing side): a fire without a
    declaration resolves the caller program's registry
    default and stamps route "branch" with it — the stamp
    writes only the branch form, never a pull route. A
    caller with no default standing resolves nothing."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    job = {"venue": "colab", "outputs": ["counts.json"]}
    decl, source = form.resolve_results(job, "results-program:lane-02", REGISTRY)
    assert decl == {"repo": "results-repo", "branch": BRANCH}
    assert source == "program-default"
    rec = {"run_id": "job-20261208T110000Z"}
    form.stamp_results(rec, job, decl, source, "git@example.invalid:program/repo.git")
    assert rec["results"]["route"] == "branch"
    assert rec["results"]["branch"] == BRANCH
    assert rec["results"]["source"] == "program-default"
    assert rec["results"]["push_spec"]["outputs"] == ["counts.json"]
    assert form.results_route(rec) == "branch"
    decl, source = form.resolve_results(job, "other-program:lane-01", REGISTRY)
    assert decl is None and source is None
    decl, _ = form.resolve_results({"venue": "local"}, "results-program:lane-02", REGISTRY)
    assert decl is None


def test_fire_verdict_against_fake_origin(tmp_path):
    """The composed fire-time verdict: declared and
    defaulted fires pass against a standing branch read
    from origin; an undeclared fire with no default
    refuses, naming the retired pull form; a branch that
    would crowd the cap refuses."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    origin = _bare_origin(tmp_path, branches=("master", BRANCH))
    entry = {"clone_url": str(origin), "local_path": str(tmp_path), "dest": "results-repo", "venv": ".venv", "init": {"argv": ["init_venv.py"]}}

    class FakeRegistry:
        @staticmethod
        def load_local_registry(_root):
            return {"repos": {"results-repo": entry}, "results_defaults": dict(REGISTRY["results_defaults"])}

        @staticmethod
        def get_entry(registry, repo_id=None):
            if repo_id not in registry["repos"]:
                raise ValueError(f"registry: repo {repo_id!r} is not registered")
            return repo_id, registry["repos"][repo_id]

    declared = {"venue": "colab", "results": {"repo": "results-repo", "branch": BRANCH}}
    assert form.results_fire_error(declared, "results-program:lane-02", repo=tmp_path, repo_registry=FakeRegistry) is None
    undeclared = {"venue": "colab"}
    assert form.results_fire_error(undeclared, "results-program:lane-02", repo=tmp_path, repo_registry=FakeRegistry) is None
    err = form.results_fire_error(undeclared, "other-program:lane-01", repo=tmp_path, repo_registry=FakeRegistry)
    assert "declares no results branch" in err and "the pull form is never taken undeclared" in err
    heads = _heads(origin)
    form.origin_heads = lambda _url: (heads + [f"x{i}" for i in range(form.RESULTS_HEAD_CAP)], None)
    err = form.results_fire_error({"venue": "colab", "results": {"repo": "results-repo", "branch": "results/other"}}, "results-program:lane-02", repo=tmp_path, repo_registry=FakeRegistry)
    assert "past the branch cap" in err


def test_fire_verdict_fails_closed_without_origin_read(tmp_path):
    """The origin-heads leg reads the branch's standing by
    a bare git ls-remote, which rides the firing process's
    git ssh wiring; without a readable origin the leg
    fails CLOSED — a named refusal, never a guessed
    placement, never a silent pass. The fire-environment
    requirement rides with it: a fire process carries the
    machine's git ssh wiring or its results verdict
    refuses."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    heads, err = form.origin_heads(str(tmp_path / "no-such-repo.git"))
    assert heads is None and err is not None
    entry = {"clone_url": str(tmp_path / "no-such-repo.git"), "local_path": str(tmp_path), "dest": "results-repo", "venv": ".venv", "init": {"argv": ["init_venv.py"]}}

    class FakeRegistry:
        @staticmethod
        def load_local_registry(_root):
            return {"repos": {"results-repo": entry}, "results_defaults": dict(REGISTRY["results_defaults"])}

        @staticmethod
        def get_entry(registry, repo_id=None):
            return repo_id, registry["repos"][repo_id]

    declared = {"venue": "colab", "results": {"repo": "results-repo", "branch": BRANCH}}
    verdict = form.results_fire_error(declared, "results-program:lane-02", repo=tmp_path, repo_registry=FakeRegistry)
    assert verdict is not None
    assert "could not be verified" in verdict and "refuses rather than guess" in verdict


# --- The venue side -----------------------------------------------------


def test_venue_push_layout_and_accumulation(tmp_path):
    """The push lands a run's outputs under <run_id>/
    beside a result-manifest.json whose entries verify on
    size and SHA-256; a second run's push accumulates
    beside the first, its files intact; each out dir
    carries its push verdict with the commit named."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    files_a = {"counts.json": b'{"a": 1}', "hits.parquet": b"PAR1" + b"x" * 64}
    verdict_a = _push(mods, origin, work, "job-20261208T110000Z", files_a)
    assert verdict_a["ok"] is True and verdict_a["commit"]
    files_b = {"counts.json": b'{"b": 2}'}
    verdict_b = _push(mods, origin, work, "job-20261208T120000Z", files_b)
    assert verdict_b["ok"] is True and verdict_b["commit"] != verdict_a["commit"]
    tree = _branch_files(origin, tmp_path)
    for run_id, files in (("job-20261208T110000Z", files_a), ("job-20261208T120000Z", files_b)):
        for name, data in files.items():
            assert tree[f"{run_id}/{name}"] == data
        manifest = json.loads(tree[f"{run_id}/result-manifest.json"])
        by_path = {e["path"]: e for e in manifest["files"]}
        for name, data in files.items():
            assert by_path[name]["bytes"] == len(data)
            assert by_path[name]["sha256"] == hashlib.sha256(data).hexdigest()
    on_disk = json.loads((work / "job-out-job-20261208T110000Z" / "results-push.json").read_text())
    assert on_disk["ok"] is True and on_disk["commit"] == verdict_a["commit"]


def test_push_source_carries_plant_ssh_wiring(tmp_path):
    """The push source carries its ssh wiring explicitly,
    in the plant's own form (plant_github_key.sh): the
    planted key and the pinned known-hosts resolved from
    the plant's standing form — the candidate homes (the
    process home, the process user's passwd home, then
    every passwd home) and the recorded-config read —
    with GIT_SSH_COMMAND set exactly once in the
    prologue. Coverage is structural: the source holds
    exactly one subprocess seam and one git argv head, so
    every git invocation (ls-remote, fetch, push, and the
    local plumbing) inherits the env the prologue sets,
    and the set stands ahead of the first git call."""
    mods = load_pkg(tmp_path)
    source = mods["reap"].RESULTS_PUSH_SOURCE
    assert "id_venue" in source and "known_hosts_venue" in source
    assert "expanduser" in source
    assert "getpwuid" in source and "getpwall" in source
    assert source.count('os.environ["GIT_SSH_COMMAND"]') == 1
    assert "IdentitiesOnly=yes" in source
    assert "UserKnownHostsFile=" in source
    assert "StrictHostKeyChecking=yes" in source
    wired = source.index('os.environ["GIT_SSH_COMMAND"]')
    assert wired < source.index('["ls-remote"')
    assert wired < source.index('["fetch"')
    assert wired < source.index('["push"')
    assert wired < source.index('_git("init"')
    assert source.count("subprocess.run") == 1
    assert source.count('"git"') == 1


def test_push_preflight_names_missing_wiring(tmp_path, monkeypatch):
    """A session missing a half of the plant's wiring
    fails the push before any network step, with the
    absent file named in the verdict's error — never a
    raw ssh failure — and nothing lands on the branch.
    Each half is named in turn: no key names the key; a
    key without the pinned hosts names the hosts. The
    passwd database is stubbed empty so the fixture home
    is the only candidate home the resolution consults —
    the specimen's session carries no other home."""
    import pwd

    monkeypatch.setattr(pwd, "getpwall", lambda: [])

    def _no_pwuid(uid):
        raise KeyError(uid)

    monkeypatch.setattr(pwd, "getpwuid", _no_pwuid)
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    verdict = _push(mods, origin, work, "job-20261208T110000Z", {"counts.json": b"{}"}, wiring="none")
    assert verdict["ok"] is False
    assert "results push ssh wiring missing" in verdict["error"]
    assert "id_venue" in verdict["error"]
    assert BRANCH not in _heads(origin)
    verdict = _push(mods, origin, work, "job-20261208T120000Z", {"counts.json": b"{}"}, wiring="key-only")
    assert verdict["ok"] is False
    assert "results push ssh wiring missing" in verdict["error"]
    assert "known_hosts_venue" in verdict["error"]
    assert BRANCH not in _heads(origin)


# --- The collector ------------------------------------------------------


def test_settle_verification_against_fake_origin(tmp_path):
    """Settle verifies the push from origin: the branch
    tip carries the run's manifest and files, verified on
    size and SHA-256, the commit named. A file tampered
    on the branch after the push reads push-failed,
    naming the file."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    run_id = "job-20261208T110000Z"
    _push(mods, origin, work, run_id, {"counts.json": b'{"a": 1}'})
    rec = _stamped_rec(origin, run_id)
    outcome = mods["results_verify"].verify_results(rec, ["counts.json"])
    assert outcome["outcome"] == "verified"
    assert outcome["files"] == [{"path": "counts.json", "bytes": 8, "sha256": hashlib.sha256(b'{"a": 1}').hexdigest(), "route": "branch"}]
    tip = sp.run(["git", "ls-remote", str(origin), f"refs/heads/{BRANCH}"], capture_output=True, text=True).stdout.split()[0]
    assert outcome["commit"] == tip
    # Tamper: a new tip whose counts.json no longer
    # matches the manifest the run pushed.
    rogue = tmp_path / "rogue"
    sp.run(["git", "clone", "-q", "--branch", BRANCH, str(origin), str(rogue)], check=True)
    (rogue / run_id / "counts.json").write_bytes(b'{"a": 999}')
    _git(rogue, "add", ".")
    _git(rogue, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "tamper")
    _git(rogue, "push", "-q", "origin", BRANCH)
    outcome = mods["results_verify"].verify_results(rec, ["counts.json"])
    assert outcome["outcome"] == "push-failed"
    assert "counts.json" in outcome["error"]


def test_push_failure_is_the_terminal_face(tmp_path):
    """A push verdict of failure on a green payload closes
    the run failed, named results-push-failed with the
    push's own cause — never a silent miss, never a
    fallback to the pull form in the same run."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    rec = _stamped_rec(origin, "job-20261208T110000Z")
    job = {"outputs": ["counts.json"]}
    state = {
        "checkpoint": {"exit_code": 0},
        "exit_stamp": 0,
        "results_push": {"ok": False, "branch": BRANCH, "error": "push rejected: non-fast-forward"},
    }
    rc, result = mods["results_verify"].finalize_results_branch(rec, job, "sess", "job-out-x", state, "")
    assert rc == 1
    assert result["state"] == "failed"
    assert rec["state"] == "failed"
    assert rec["error"] == "results-push-failed: push rejected: non-fast-forward"
    assert rec["results"]["push"]["ok"] is False


# --- The transition pins --------------------------------------------------


def test_pre_ruling_record_collects_by_pull(tmp_path):
    """TRANSITION PIN (pre-ruling side): a record with no
    results stamp — the pre-ruling fired exception class —
    finalizes through the standing pull, its entries
    carrying the pull's route. The class is keyed on the
    fired face: the stamp's absence."""
    payload = b'{"counts": true}'
    runs = tmp_path / "runs"

    def colab_stub(*args, **kw):
        if args and args[0] == "download":
            Path(args[-1]).write_bytes(payload)
            return types.SimpleNamespace(stdout="", returncode=0)
        return types.SimpleNamespace(stdout="", returncode=0)

    mods = load_pkg(tmp_path, colab=colab_stub)
    form = mods["results_form"]
    assert form.PRE_RULING_FIRED_CLASS == "pre-ruling fired"
    rec = {"run_id": "job-20261208T110000Z", "job": "job", "state": "polling", "started_at": STARTED}
    assert form.results_route(rec) == "pull"
    job = {"outputs": ["counts.json"]}
    state = {
        "checkpoint": {"exit_code": 0},
        "exit_stamp": 0,
        "outputs": {"counts.json": {"size": len(payload), "mtime": 1.0}},
        "results_push": None,
    }
    rc, result = mods["pull"].finalize_run(rec, job, "sess", "job-out-x", state, "")
    assert rc == 0
    assert result["state"] == "complete"
    assert rec["state"] == "complete"
    assert result["pulled"] == [{"path": "counts.json", "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "route": "single"}]
    on_disk = read_rec(tmp_path, "job-20261208T110000Z")
    assert on_disk["state"] == "complete"


# --- The lifecycle --------------------------------------------------------


def test_retirement_due(tmp_path):
    """A branch retires when every record naming it is
    terminal with its results face settled, past the
    grace; a live record, a fresh verification, or an
    unsettled face each hold it standing."""
    mods = load_pkg(tmp_path)
    lifecycle = mods["results_lifecycle"]
    now_epoch = datetime(2026, 12, 10, tzinfo=timezone.utc).timestamp()
    old = "2026-12-08T11:00:00+00:00"

    def rec(run_id, **over):
        base = {
            "run_id": run_id,
            "state": "complete",
            "results": {"route": "branch", "repo": "results-repo", "branch": BRANCH, "clone_url": "u", "verified_at": old},
        }
        base.update(over)
        return base

    due = lifecycle.retirement_due([rec("r1"), rec("r2")], now_epoch=now_epoch, grace_s=3600)
    assert len(due) == 1 and due[0]["branch"] == BRANCH and due[0]["runs"] == ["r1", "r2"]
    assert lifecycle.retirement_due([rec("r1"), rec("r2", state="polling")], now_epoch=now_epoch, grace_s=3600) == []
    fresh = rec("r2")
    fresh["results"] = {**fresh["results"], "verified_at": "2026-12-10T10:30:00+00:00"}
    assert lifecycle.retirement_due([rec("r1"), fresh], now_epoch=now_epoch, grace_s=3600) == []
    unsettled = rec("r2")
    unsettled["results"] = {"route": "branch", "repo": "results-repo", "branch": BRANCH, "clone_url": "u"}
    assert lifecycle.retirement_due([rec("r1"), unsettled], now_epoch=now_epoch, grace_s=3600) == []
    failed_push = rec("r2", state="failed", error="results-push-failed: push rejected")
    failed_push["results"] = {"route": "branch", "repo": "results-repo", "branch": BRANCH, "clone_url": "u"}
    failed_push["finished_at"] = old
    due = lifecycle.retirement_due([rec("r1"), failed_push], now_epoch=now_epoch, grace_s=3600)
    assert len(due) == 1
    # The excluded branch is never due, however settled
    # and aged its records stand: the cadence pass honors
    # the same exclusion the settle-time act carries.
    excluded = rec("r3")
    excluded["results"] = {**excluded["results"], "branch": "results/plant-github-key"}
    assert lifecycle.retirement_due([excluded], now_epoch=now_epoch, grace_s=3600) == []


# --- The fire/settle wiring pins ------------------------------------------

SSH_URL = "git@github.com:example/results-repo.git"


def _key_home(tmp: Path, *, key=True, hosts=True) -> Path:
    """A stand-in machine key home under tmp: dummy key
    and pinned hosts files, either plantable alone (the
    missing-half specimens) — each combination in its own
    home, so no call inherits an earlier call's half.
    Dummy contents — an ssh-form read against a stubbed
    subprocess never invokes ssh, and the pre-flight
    specimens never reach one."""
    home = tmp / f"key-home-k{int(key)}h{int(hosts)}"
    home.mkdir(parents=True, exist_ok=True)
    if key:
        (home / "id_machine").write_text("dummy key\n")
    if hosts:
        (home / "known_hosts_machine").write_text("dummy hosts\n")
    return home


def _env(name, value):
    """An env var set for a block, restored after — the
    file's own save/restore form (see _push's HOME)."""
    import os
    from contextlib import contextmanager

    @contextmanager
    def _set():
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

    return _set()


def test_fire_heads_leg_carries_ssh_wiring(tmp_path):
    """The fire leg's ls-remote carries the machine's git
    ssh wiring explicitly, as built: the argv is the bare
    read it always was, and the environment it rides
    carries one GIT_SSH_COMMAND naming the key home's
    machine key and pinned hosts, IdentitiesOnly, strict
    checking — never the firing process's ambient git
    config (an agent shell carries the wiring there; the
    scheduler server process does not, and the bare read
    died on host-key verification in its environment)."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    home = _key_home(tmp_path)
    calls = []

    class _Completed:
        stdout = "abc123\trefs/heads/" + BRANCH + "\n"
        stderr = ""
        returncode = 0

    def fake_run(argv, **kw):
        calls.append((argv, kw))
        return _Completed()

    real_subprocess = form.subprocess
    form.subprocess = types.SimpleNamespace(run=fake_run, TimeoutExpired=real_subprocess.TimeoutExpired)
    try:
        with _env("VENUE_GIT_KEY_HOME", str(home)):
            heads, err = form.origin_heads(SSH_URL)
    finally:
        form.subprocess = real_subprocess
    assert err is None and heads == [BRANCH]
    argv, kw = calls[0]
    assert argv == ["git", "ls-remote", "--heads", SSH_URL]
    command = kw["env"]["GIT_SSH_COMMAND"]
    assert f"-i {home / 'id_machine'}" in command
    assert "IdentitiesOnly=yes" in command
    assert f"UserKnownHostsFile={home / 'known_hosts_machine'}" in command
    assert "StrictHostKeyChecking=yes" in command


def test_fire_heads_leg_names_missing_wiring(tmp_path):
    """An ssh-form read whose wiring half is absent fails
    NAMED — the absent file, in the fire verdict's own
    composition — before any subprocess runs: not a raw
    ssh error, not a silent pass on ambient wiring. Each
    half names itself."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]

    def forbidden_run(argv, **kw):
        raise AssertionError("no git call may run without its wiring")

    real_subprocess = form.subprocess
    form.subprocess = types.SimpleNamespace(run=forbidden_run, TimeoutExpired=real_subprocess.TimeoutExpired)
    try:
        with _env("VENUE_GIT_KEY_HOME", str(_key_home(tmp_path, key=False))):
            heads, err = form.origin_heads(SSH_URL)
        assert heads is None and "git ssh wiring does not stand" in err and "id_machine" in err
        with _env("VENUE_GIT_KEY_HOME", str(_key_home(tmp_path, hosts=False))):
            heads, err = form.origin_heads(SSH_URL)
        assert heads is None and "git ssh wiring does not stand" in err and "known_hosts_machine" in err
    finally:
        form.subprocess = real_subprocess
    entry = {"clone_url": SSH_URL, "local_path": str(tmp_path), "dest": "results-repo", "venv": ".venv", "init": {"argv": ["init_venv.py"]}}

    class FakeRegistry:
        @staticmethod
        def load_local_registry(_root):
            return {"repos": {"results-repo": entry}, "results_defaults": dict(REGISTRY["results_defaults"])}

        @staticmethod
        def get_entry(registry, repo_id=None):
            return repo_id, registry["repos"][repo_id]

    declared = {"venue": "colab", "results": {"repo": "results-repo", "branch": BRANCH}}
    with _env("VENUE_GIT_KEY_HOME", str(_key_home(tmp_path, key=False))):
        verdict = form.results_fire_error(declared, "results-program:lane-02", repo=tmp_path, repo_registry=FakeRegistry)
    assert verdict is not None
    assert "could not be verified" in verdict and "git ssh wiring does not stand" in verdict and "refuses rather than guess" in verdict


def test_settle_env_carries_ssh_wiring(tmp_path):
    """The settle leg's seam: one environment built from
    the key home rides every git call verify_results
    makes — the command names the machine key and the
    pinned hosts, IdentitiesOnly, strict checking. A
    local-path remote needs no wiring and builds none."""
    mods = load_pkg(tmp_path)
    verify = mods["results_verify"]
    home = _key_home(tmp_path)
    with _env("VENUE_GIT_KEY_HOME", str(home)):
        env, err = verify._git_env(SSH_URL)
    assert err is None and env is not None
    command = env["GIT_SSH_COMMAND"]
    assert f"-i {home / 'id_machine'}" in command
    assert "IdentitiesOnly=yes" in command
    assert f"UserKnownHostsFile={home / 'known_hosts_machine'}" in command
    assert "StrictHostKeyChecking=yes" in command
    env, err = verify._git_env(str(tmp_path / "origin.git"))
    assert env is None and err is None


def test_settle_verification_holds_on_missing_wiring(tmp_path):
    """A settle whose origin read lacks its wiring reads
    unverifiable with the absence named — the collection
    hold in finalize's standing form — never a push
    verdict on evidence the settle could not read, and
    never a raw ssh error as the face."""
    mods = load_pkg(tmp_path)
    verify = mods["results_verify"]
    home = _key_home(tmp_path, hosts=False)
    rec = {"run_id": "job-20261208T110000Z", "results": {"branch": BRANCH, "clone_url": SSH_URL}}
    with _env("VENUE_GIT_KEY_HOME", str(home)):
        outcome = verify.verify_results(rec, ["counts.json"])
    assert outcome["outcome"] == "unverifiable"
    assert "git ssh wiring does not stand" in outcome["error"] and "known_hosts_machine" in outcome["error"]


def test_retirement_act_names_missing_wiring(tmp_path):
    """The retirement act rides the actuation surface's
    process, whose ambient wiring is no more the contract
    than the fire's: a due branch against an ssh-form
    origin with a wiring half absent stands retire-failed
    with the absence named — a finding, never a raised
    pass, never a raw ssh error."""
    mods = load_pkg(tmp_path)
    lifecycle = mods["results_lifecycle"]
    rec = {
        "run_id": "r1",
        "state": "complete",
        "results": {"route": "branch", "repo": "results-repo", "branch": BRANCH, "clone_url": SSH_URL, "verified_at": "2026-12-01T00:00:00+00:00"},
    }
    plant_rec(tmp_path, rec)
    home = _key_home(tmp_path, key=False, hosts=False)
    with _env("VENUE_GIT_KEY_HOME", str(home)), _env("VENUE_RESULTS_RETIRE_GRACE_S", "0"):
        findings = lifecycle.retire_due_branches()
    assert len(findings) == 1 and findings[0]["branch"] == BRANCH
    assert findings[0]["action"] == "retire-failed"
    assert "git ssh wiring does not stand" in findings[0]["error"] and "id_machine" in findings[0]["error"]


def test_preclaim_caller_resolution(tmp_path):
    """THE PRE-CLAIM CALLER CURE: the daemonize
    pre-claim resolves the results program default
    against the caller the attached pass resolves —
    the invocation's --caller flag, else the
    manifest's own caller key, else the environment's
    VENUE_CALLER. A daemonized fire whose manifest
    names a registered program's caller no longer
    refuses for the invoker's silence (the
    run-20261101-0001 specimen: the
    manifest carried caller results-program and the
    fire refused until --caller repeated it); an
    explicitly named caller governs exactly as
    before, never silently overridden by the
    manifest's; no caller anywhere still refuses in
    the standing vocabulary, as does a caller whose
    program stands no default."""
    mods = load_pkg(tmp_path)
    preclaim = mods["results_preclaim"]
    origin = _bare_origin(tmp_path, branches=("master", BRANCH))
    entry = {"clone_url": str(origin), "local_path": str(tmp_path), "dest": "results-repo", "venv": ".venv", "init": {"argv": ["init_venv.py"]}}

    class FakeRegistry:
        @staticmethod
        def load_local_registry(_root):
            return {"repos": {"results-repo": entry}, "results_defaults": dict(REGISTRY["results_defaults"])}

        @staticmethod
        def get_entry(registry, repo_id=None):
            if repo_id not in registry["repos"]:
                raise ValueError(f"registry: repo {repo_id!r} is not registered")
            return repo_id, registry["repos"][repo_id]

    mods["foundation"].repo_registry = FakeRegistry
    job = {"venue": "colab", "caller": "results-program"}
    args = ["run-20261101-0001", "--daemonize"]
    with _env("VENUE_CALLER", None):
        # (a) the manifest's caller, no invocation
        # caller: the program default resolves.
        assert preclaim.results_preclaim_error(job, args, None, repo=tmp_path) is None
        # (b) an explicitly named caller governs: it
        # refuses on the named (unregistered) program
        # even though the manifest's caller is
        # registered, and resolves on the named
        # registered caller over a caller-less
        # manifest, exactly as before the cure.
        err = preclaim.results_preclaim_error(job, ["run-20261101-0001", "--daemonize", "--caller", "other-program:lane-01"], None, repo=tmp_path)
        assert "declares no results branch" in err and "other-program" in err
        assert preclaim.results_preclaim_error({"venue": "colab"}, ["job-name", "--caller", "results-program:lane-02"], None, repo=tmp_path) is None
        # (c) no caller anywhere: the standing refusal.
        err = preclaim.results_preclaim_error({"venue": "colab"}, args, None, repo=tmp_path)
        assert "declares no results branch" in err and "the pull form is never taken undeclared" in err
        # (d) the manifest's caller names a program
        # with no default standing: the standing
        # refusal, naming that program.
        err = preclaim.results_preclaim_error({"venue": "colab", "caller": "other-program:lane-01"}, args, None, repo=tmp_path)
        assert "declares no results branch" in err and "other-program" in err
    # The environment seam stands behind the
    # manifest's key, as the attached pass reads it.
    with _env("VENUE_CALLER", "results-program:lane-02"):
        assert preclaim.results_preclaim_error({"venue": "colab"}, args, None, repo=tmp_path) is None

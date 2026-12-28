"""The branch-only declaration and the denylist legs
(the fixture-sanitization commission): the
standing tracked results form names a branch alone —
its repo resolves from the job's home in the untracked
registry, so no tracked manifest ever names a registry
key — and the two denylist legs (a results face
carrying a banned literal refuses at fire time; a
banned payload reads push-failed at verification and
never lands) ride the gate's one matcher over the
provisioned lists, bound only when the results
destination is this checkout's own repo: the legs
guard this repo's origin, and a foreign program's
manifest (its required caller attribution included)
and payload are its own repo's gate's law.

Split from test_results_branch along the file's seam:
that file stands near the cap, and these specimens
land here rather than grow it. The loader, the fake
origin builders, and the env helper are
test_results_branch's / results_branch_support's,
shared by import (the suite's own cross-test form).
"""

from results_branch_support import _bare_origin, _git, _push, _stamped_rec
from test_results_branch import BRANCH, REGISTRY, _env, load_pkg

import pytest


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def test_branch_only_resolution_against_home(tmp_path):
    """A branch-only declaration resolves its repo from
    the job's home — the registry key the fire leg
    resolved from untracked material — with source
    "declared-home", whoever the caller is; with no home
    resolved it resolves nothing, never a program
    default carrying a different branch (the default
    below names the same branch and still must not be
    taken: the declaration's silence on the repo is the
    home's to answer, not the caller's program's)."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    job = {"venue": "colab", "results": {"branch": BRANCH}}
    decl, source = form.resolve_results(job, "other-program:lane-01", REGISTRY, home_repo="results-repo")
    assert decl == {"repo": "results-repo", "branch": BRANCH}
    assert source == "declared-home"
    decl, source = form.resolve_results(job, "results-program:lane-02", REGISTRY)
    assert decl is None and source is None


def test_home_repo_key_resolution(tmp_path):
    """The home resolves from untracked material alone:
    an entry whose local path is this checkout wins;
    else the entry whose clone URL names the checkout's
    origin; else nothing — no tracked name is consulted
    in any leg."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    origin = _bare_origin(tmp_path)
    venue_root = tmp_path / "pipeline" / "venue"
    entry = {"clone_url": str(origin), "local_path": str(tmp_path), "dest": "d", "venv": ".venv", "init": {"argv": ["x"]}}
    registry = {"repos": {"results-repo": entry}}
    assert form.home_repo_key(venue_root, registry) == "results-repo"
    # The origin leg: the local path names another tree,
    # the checkout's origin names the entry's clone URL.
    co = tmp_path / "co2"
    co.mkdir()
    _git(co, "init", "-q")
    _git(co, "remote", "add", "origin", str(origin))
    entry2 = {"clone_url": str(origin), "local_path": str(tmp_path / "nowhere"), "dest": "d", "venv": ".venv", "init": {"argv": ["x"]}}
    assert form.home_repo_key(co / "pipeline" / "venue", {"repos": {"results-repo": entry2}}) == "results-repo"
    # No leg names the checkout: nothing resolves.
    entry3 = {"clone_url": str(tmp_path / "other.git"), "local_path": str(tmp_path / "nowhere"), "dest": "d", "venv": ".venv", "init": {"argv": ["x"]}}
    assert form.home_repo_key(venue_root, {"repos": {"results-repo": entry3}}) is None


def test_fire_verdict_branch_only(tmp_path):
    """The composed fire verdict on a branch-only
    declaration: with the home standing in the registry
    the fire passes against the home repo's origin; with
    no home resolving, the fire refuses naming the home
    resolution — it does not fall through to the caller
    program's default, which stands in this registry."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    origin = _bare_origin(tmp_path, branches=("master", BRANCH))
    venue_root = tmp_path / "pipeline" / "venue"
    venue_root.mkdir(parents=True)
    entry = {"clone_url": str(origin), "local_path": str(tmp_path), "dest": "results-repo", "venv": ".venv", "init": {"argv": ["init_venv.py"]}}

    class FakeRegistry:
        _entry = entry

        @staticmethod
        def load_local_registry(_root):
            return {"repos": {"results-repo": FakeRegistry._entry}, "results_defaults": dict(REGISTRY["results_defaults"])}

        @staticmethod
        def get_entry(registry, repo_id=None):
            if repo_id not in registry["repos"]:
                raise ValueError(f"registry: repo {repo_id!r} is not registered")
            return repo_id, registry["repos"][repo_id]

    job = {"venue": "colab", "results": {"branch": BRANCH}}
    assert form.results_fire_error(job, "other-program:lane-01", repo=venue_root, repo_registry=FakeRegistry) is None
    FakeRegistry._entry = {**entry, "local_path": str(tmp_path / "nowhere"), "clone_url": str(tmp_path / "other.git")}
    err = form.results_fire_error(job, "results-program:lane-02", repo=venue_root, repo_registry=FakeRegistry)
    assert "home repo does not resolve" in err and BRANCH in err


def test_manifest_denylist_refuses_at_fire(tmp_path):
    """A results face carrying a provisioned banned
    literal refuses at fire time, named by the list —
    the literal itself never enters the refusal. The
    fixture list is the support harness's (a fictional
    literal); the literal rides an output name, as the
    exposure rode the results declaration, and the
    destination is this checkout's own repo, so the
    leg binds."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    origin = _bare_origin(tmp_path, branches=("master", BRANCH))
    venue_root = tmp_path / "pipeline" / "venue"
    venue_root.mkdir(parents=True)
    entry = {"clone_url": str(origin), "local_path": str(tmp_path), "dest": "results-repo", "venv": ".venv", "init": {"argv": ["init_venv.py"]}}

    class FakeRegistry:
        @staticmethod
        def load_local_registry(_root):
            return {"repos": {"results-repo": entry}, "results_defaults": dict(REGISTRY["results_defaults"])}

        @staticmethod
        def get_entry(registry, repo_id=None):
            return repo_id, registry["repos"][repo_id]

    job = {"venue": "colab", "outputs": ["banned-fixture-token.json"], "results": {"repo": "results-repo", "branch": BRANCH}}
    err = form.results_fire_error(job, "results-program:lane-02", repo=venue_root, repo_registry=FakeRegistry)
    assert "manifest denylist" in err and "denylist.txt" in err
    assert "banned-fixture-token" not in err


def test_manifest_denylist_scope(tmp_path):
    """The fire leg's two scopes: the SURFACE — a banned
    literal in the job's substance (the caller
    attribution every program's manifest must carry,
    the job's name) does not refuse a fire whose results
    face is clean; and the DESTINATION — a results face
    carrying the literal bound for a FOREIGN repo's
    origin does not refuse either, because this repo's
    lists are not that repo's law. Both fires pass the
    composed verdict entire."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    origin = _bare_origin(tmp_path, branches=("master", BRANCH))
    other_origin = _bare_origin(tmp_path / "otherhome", branches=("master", BRANCH))
    venue_root = tmp_path / "pipeline" / "venue"
    venue_root.mkdir(parents=True)
    home_entry = {"clone_url": str(origin), "local_path": str(tmp_path), "dest": "results-repo", "venv": ".venv", "init": {"argv": ["init_venv.py"]}}
    other_entry = {"clone_url": str(other_origin), "local_path": str(tmp_path / "elsewhere"), "dest": "other-repo", "venv": ".venv", "init": {"argv": ["init_venv.py"]}}

    class FakeRegistry:
        @staticmethod
        def load_local_registry(_root):
            return {"repos": {"results-repo": home_entry, "other-repo": other_entry}, "results_defaults": {}}

        @staticmethod
        def get_entry(registry, repo_id=None):
            return repo_id, registry["repos"][repo_id]

    substance = {"venue": "colab", "name": "banned-fixture-token-job", "caller": "banned-fixture-token-program:lane-01", "outputs": ["counts.json"], "results": {"repo": "results-repo", "branch": BRANCH}}
    assert form.results_fire_error(substance, "results-program:lane-02", repo=venue_root, repo_registry=FakeRegistry) is None
    foreign = {"venue": "colab", "outputs": ["banned-fixture-token.json"], "results": {"repo": "other-repo", "branch": BRANCH}}
    assert form.results_fire_error(foreign, "other-program:lane-01", repo=venue_root, repo_registry=FakeRegistry) is None


def test_manifest_denylist_scans_authored_face(tmp_path):
    """The scan surface is the AUTHORED face, never the
    resolved declaration: here the home repo's registry
    KEY is itself the fixture-banned literal, and a
    branch-only job resolving home still fires — the
    resolved key is the machinery's runtime data (the
    record it stamps is untracked state), while the
    authored face (the branch as written, the output
    names) is clean."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    origin = _bare_origin(tmp_path, branches=("master", BRANCH))
    venue_root = tmp_path / "pipeline" / "venue"
    venue_root.mkdir(parents=True)
    entry = {"clone_url": str(origin), "local_path": str(tmp_path), "dest": "d", "venv": ".venv", "init": {"argv": ["x"]}}

    class FakeRegistry:
        @staticmethod
        def load_local_registry(_root):
            return {"repos": {"banned-fixture-token": entry}, "results_defaults": {}}

        @staticmethod
        def get_entry(registry, repo_id=None):
            return repo_id, registry["repos"][repo_id]

    job = {"venue": "colab", "outputs": ["counts.json"], "results": {"branch": BRANCH}}
    assert form.results_fire_error(job, "any-program:lane-01", repo=venue_root, repo_registry=FakeRegistry) is None


def test_payload_denylist_at_verification(tmp_path):
    """A payload carrying a provisioned banned literal
    verifies on size and SHA, then reads push-failed at
    the denylist leg and never lands — named by file and
    list, never by the literal. With no list provisioned
    the scan refuses fail-closed on the same face."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    run_id = "job-20261208T110000Z"
    _push(mods, origin, work, run_id, {"counts.json": b'{"note": "BANNED-Fixture-Token"}'})
    rec = _stamped_rec(origin, run_id)
    outcome = mods["results_verify"].verify_results(rec, ["counts.json"])
    assert outcome["outcome"] == "push-failed"
    assert "counts.json" in outcome["error"] and "denylist.txt" in outcome["error"]
    assert "carries a literal banned" in outcome["error"]
    assert "banned-fixture-token" not in outcome["error"].casefold()
    with _env("VENUE_DENYLIST_DIR", None):
        outcome = mods["results_verify"].verify_results(rec, ["counts.json"])
    assert outcome["outcome"] == "push-failed"
    assert "no denylist is provisioned" in outcome["error"]


def test_payload_denylist_destination_binding(tmp_path):
    """The payload leg binds by destination: with the
    registry seam standing, a banned payload bound for a
    FOREIGN repo's origin verifies — this repo's lists
    are not that repo's law — while the same payload
    stamped for this checkout's own repo reads
    push-failed at the leg. (With no seam standing the
    leg binds by default, the face the specimen above
    pins.)"""
    import types

    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    run_id = "job-20261208T110000Z"
    _push(mods, origin, work, run_id, {"counts.json": b'{"note": "BANNED-Fixture-Token"}'})
    rec = _stamped_rec(origin, run_id)
    checkout = tmp_path.parent.parent
    entry = {"clone_url": str(origin), "local_path": str(checkout), "dest": "d", "venv": ".venv", "init": {"argv": ["x"]}}

    def seam(repos):
        return types.SimpleNamespace(load_local_registry=lambda _root: {"repos": repos})

    mods["foundation"].repo_registry = seam({"home-repo": entry})
    outcome = mods["results_verify"].verify_results(rec, ["counts.json"])
    assert outcome["outcome"] == "verified"
    mods["foundation"].repo_registry = seam({"results-repo": entry})
    outcome = mods["results_verify"].verify_results(rec, ["counts.json"])
    assert outcome["outcome"] == "push-failed"
    assert "carries a literal banned" in outcome["error"]

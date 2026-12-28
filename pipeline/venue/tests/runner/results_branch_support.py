"""Shared helpers for the results-branch specimens:
the stub-package loader, the fake-origin builders, the
wrapper push drive, and the stamped record. Split from
test_results_branch for the file cap; that file and its
sibling specimens import these names here."""

import os
import subprocess as sp
import sys
import types
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-08T11:00:00+00:00"
BRANCH = "results/results-program"


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def load_pkg(tmp: Path, *, colab=None):
    """The runner modules the form spans, under one stub
    package rooted at tmp: foundation (REPO/RUNS/JOBS in
    tmp, a colab stub, a transfer stub), then records,
    results_form, reap, output_names, pull,
    results_verify, results_lifecycle, manifest_shape,
    results_preclaim."""
    package = types.ModuleType("runner_results_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_results_unit"] = package
    # The results payload leg scans against the
    # provisioned denylists, fail-closed: every specimen
    # package stands a provisioned fixture list (a
    # fictional literal no clean payload carries) and
    # points the seam at it, so a verified close is a
    # scanned close. Specimens of the unprovisioned face
    # clear the seam themselves.
    deny_dir = tmp / "denylist-state"
    deny_dir.mkdir(parents=True, exist_ok=True)
    (deny_dir / "denylist.txt").write_text("# fixture denylist\nbanned-fixture-token\n")
    os.environ["VENUE_DENYLIST_DIR"] = str(deny_dir)
    foundation = types.ModuleType("runner_results_unit.foundation")
    foundation.REPO = tmp
    foundation.RUNS = tmp / "runs"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.RUNS_DB = tmp / "runs.db"
    foundation.JOBS = tmp / "jobs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = colab or (lambda *a, **kw: types.SimpleNamespace(stdout="", returncode=0))
    foundation.transfer = types.SimpleNamespace(
        chunked_download=lambda *a, **kw: {"ok": False},
        chunked_upload=lambda *a, **kw: {"ok": False},
    )
    sys.modules["runner_results_unit.foundation"] = foundation
    mods = {"foundation": foundation}
    for name in ("records", "results_form", "reap", "output_names", "pull", "results_verify", "results_lifecycle", "manifest_shape", "results_preclaim"):
        mods[name] = load_module(f"runner_results_unit.{name}", REPO / "sync" / "runner" / f"{name}.py", register=True)
    return mods


def store_for(tmp: Path):
    """The record store over tmp's runs database."""
    return sys.modules["runner_results_unit.records_store"].Store(tmp / "runs.db")


def plant_rec(tmp: Path, rec: dict) -> None:
    store_for(tmp).append_with_outbox(rec)


def read_rec(tmp: Path, run_id: str):
    return store_for(tmp).read(run_id)


def _git(cwd, *args):
    r = sp.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


def _bare_origin(tmp: Path, branches=("master",)) -> Path:
    """A local bare repo standing as origin, with the
    named branches standing on it."""
    seed = tmp / "seed"
    seed.mkdir(parents=True, exist_ok=True)
    _git(seed, "init", "-q")
    (seed / "seed.txt").write_text("seed\n")
    _git(seed, "add", ".")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed")
    origin = tmp / "origin.git"
    sp.run(["git", "clone", "-q", "--bare", str(seed), str(origin)], check=True)
    for branch in branches:
        if branch != "master":
            _git(seed, "branch", branch)
            _git(seed, "push", "-q", str(origin), branch)
    return origin


def _heads(origin: Path) -> list:
    r = sp.run(["git", "ls-remote", "--heads", str(origin)], capture_output=True, text=True)
    assert r.returncode == 0
    return [line.split("refs/heads/")[1] for line in r.stdout.splitlines()]


def _push(mods, origin: Path, work: Path, run_id: str, files: dict, wiring: str = "full", spec_extra: dict | None = None) -> dict:
    """Run the wrapper's push source exactly as the
    wrapper carries it, in a tmp session root. The push
    carries the plant's ssh wiring explicitly, so the
    specimen stands a fake session home under the work
    dir and points HOME at it: "full" plants both files
    (dummy contents — a local-path origin never invokes
    ssh), "key-only" plants the key alone, "none" plants
    neither."""
    import os

    out_dir = work / f"job-out-{run_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out_dir / name).write_bytes(data)
    home = work / f"home-{run_id}"
    ssh_dir = home / ".ssh"
    ssh_dir.mkdir(parents=True, exist_ok=True)
    if wiring in ("full", "key-only"):
        (ssh_dir / "id_venue").write_text("dummy key\n")
    if wiring == "full":
        (ssh_dir / "known_hosts_venue").write_text("dummy hosts\n")
    namespace: dict = {}
    exec(mods["reap"].RESULTS_PUSH_SOURCE, namespace)
    spec = {
        "clone_url": str(origin),
        "branch": BRANCH,
        "run_id": run_id,
        "outputs": list(files),
        "out_dir": str(out_dir),
    }
    if spec_extra:
        spec.update(spec_extra)
    cwd = Path.cwd()
    old_home = os.environ.get("HOME")
    try:
        os.environ["HOME"] = str(home)
        os.chdir(work)
        verdict = namespace["_results_push"](spec)
    finally:
        if old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old_home
        os.chdir(cwd)
    return verdict


def _branch_files(origin: Path, tmp: Path) -> dict:
    """The results branch's tree, read back from origin:
    {path: bytes}."""
    read = tmp / "readback"
    sp.run(["git", "clone", "-q", "--branch", BRANCH, str(origin), str(read)], check=True)
    return {str(p.relative_to(read)): p.read_bytes() for p in sorted(read.rglob("*")) if p.is_file() and ".git" not in p.parts}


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

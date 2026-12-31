"""The results push's out-dir resolution (the
path-resolution cure, proof fires
run-20261101-0001 and
"""

import hashlib
import json
import types
from pathlib import Path

from test_results_branch import BRANCH, _bare_origin, _branch_files, _heads, load_pkg
from test_results_branch_plant import _push_homes

import pytest


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _push_bare(mods, origin: Path, work: Path, run_id: str, files: dict, *, home: Path, monkeypatch) -> dict:
    """Run the push source in the wrapper's own
    geometry: the process stands in the session root
    """
    import os
    import pwd

    monkeypatch.setattr(pwd, "getpwall", lambda: [types.SimpleNamespace(pw_dir=str(home))])
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: types.SimpleNamespace(pw_dir=str(home)))
    out_dir = work / f"job-out-{run_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out_dir / name).write_bytes(data)
    namespace: dict = {}
    exec(mods["reap"].RESULTS_PUSH_SOURCE, namespace)
    spec = {
        "clone_url": str(origin),
        "branch": BRANCH,
        "run_id": run_id,
        "outputs": list(files),
        "out_dir": out_dir.name,
    }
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


def test_push_bare_out_dir_resolves_against_session_root(tmp_path, monkeypatch):
    """The conviction's geometry, cured: the wrapper's
    bare out-dir name, the process standing in the
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    home = work / "home-session"
    ssh_dir = home / ".ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "id_venue").write_text("dummy key\n")
    (ssh_dir / "known_hosts_venue").write_text("dummy hosts\n")
    run_id = "job-20261208T190453Z"
    data = b"results-branch proof, results-program, fired 2026-12-08\n"
    verdict = _push_bare(mods, origin, work, run_id, {"proof.txt": data}, home=home, monkeypatch=monkeypatch)
    assert verdict["ok"] is True and verdict["commit"]
    assert verdict["files"] == [{"path": "proof.txt", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}]
    scratch = work / "runs" / run_id / "results-push"
    assert scratch.is_dir()
    assert not (scratch / f"job-out-{run_id}").exists()
    tree = _branch_files(origin, tmp_path)
    assert tree[f"{run_id}/proof.txt"] == data
    manifest = json.loads(tree[f"{run_id}/result-manifest.json"])
    assert manifest["files"] == verdict["files"]
    on_disk = json.loads((work / f"job-out-{run_id}" / "results-push.json").read_text())
    assert on_disk["ok"] is True and on_disk["commit"] == verdict["commit"]


def test_push_bare_out_dir_preflight_face_unchanged(tmp_path, monkeypatch):
    """The cure does not move the pre-flight face: with
    no plant standing in the only candidate home, the
    """
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    home = work / "home-session"
    home.mkdir()
    bare = _push_bare(mods, origin, work, "job-20261208T140000Z", {"counts.json": b"{}"}, home=home, monkeypatch=monkeypatch)
    absolute = _push_homes(mods, origin, work, "job-20261208T150000Z", {"counts.json": b"{}"}, ambient=home, passwd_homes=[home], monkeypatch=monkeypatch)
    assert bare["ok"] is False and absolute["ok"] is False
    assert bare["error"] == absolute["error"]
    assert "results push ssh wiring missing: %s does not stand on the session (the plant-github-key plant installs it)" % (home / ".ssh" / "id_venue") in bare["error"]
    assert BRANCH not in _heads(origin)

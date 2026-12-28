"""The results push's out-dir resolution (the
path-resolution cure, proof fires
run-20261101-0001 and
run-20261101-0001T190453Z):
the launch stamp wrapper hands _results_push the out
dir as its bare name under the session root — the
wrapper process's working directory, the root its own
reap scope joins the same name against — and the
push's Python legs resolve the name there (the
verdict's files face hashed the payload's real
outputs on both fires), while its git legs run with
the scratch dir (runs/<run_id>/results-push) as their
working directory, where the bare name does not
resolve: hash-object's fatal open on the bare path
was the terminal face of both fires, the plant
healthy and the payload's outputs standing. The cure
resolves the name against the root once, at the
push's head, so every leg names the same directory;
an absolute out_dir — the form every other caller
passes — is untouched.

The specimens exec reap.RESULTS_PUSH_SOURCE exactly
as the wrapper carries it, in the wrapper's own
geometry: the process stands in the session root, the
out dir stands under it, and the spec carries the
bare name build_launch_stamp emits. The loader and
the origin helpers are test_results_branch's, shared
by import (the suite's own cross-test form). Split
from test_results_branch along the file's seam: that
file stands past the cap, and these specimens land
here rather than grow it. Named, not rewritten: the
standing helpers (_push in test_results_branch,
_push_homes in test_results_branch_plant) pass
str(out_dir) — an absolute path — so the standing
push specimens never reproduced the wrapper's
geometry; their fixtures stand as written, and this
file is the bare-name coverage they lacked.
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
    (work), the out dir stands under it, and the spec
    carries the bare name build_launch_stamp emits —
    never a path. The candidate-home census is stubbed
    to the session home alone, as in
    test_results_branch_plant, so the fixture home is
    the only home the prologue may consult."""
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
    session root, the push's git legs executing from
    the scratch dir under runs/<run_id>/ — where the
    bare name does not resolve, the fatal open of both
    proof fires. The push lands: the branch tree
    carries the output under <run_id>/ at the hash the
    verdict's own files face records, the manifest on
    the branch carries the same face, and the verdict
    stands in the out dir it names."""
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
    bare-name drive fails with the standing pre-flight
    text — byte-identical to the absolute drive's
    error on the same session face — before any
    network step, and nothing lands on the branch."""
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

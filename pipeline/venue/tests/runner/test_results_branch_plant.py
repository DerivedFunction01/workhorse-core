"""The results push's plant-standing resolution (the
plant-standing cure, proof fire
run-20261101-0001T175652Z): the
launch stamp wrapper's push prologue resolves the
plant's ssh pair from where the plant actually stands
on the session — a candidate home's recorded global
config (core.sshCommand naming the planted pair), or
the pair standing in a candidate home's .ssh — over
the candidate homes in order (the process home, the
process user's passwd home, then every passwd home),
never from the wrapper's ambient home alone, and never
from a foreign config naming a different key. A plant
standing in no home fails with the standing pre-flight
face, named, before any network step.

The specimens exec reap.RESULTS_PUSH_SOURCE exactly as
the wrapper carries it, with the candidate homes under
the specimen's control: HOME points at a fixture
ambient home and the passwd database is stubbed to the
fixture census. The loader and the origin helpers are
test_results_branch's, shared by import (the suite's
own cross-test form). Split from test_results_branch
along the file's seam: that file stands in the cap's
growth band, and the cure's specimens land here rather
than grow it past the cap.
"""

import types
from pathlib import Path

from test_results_branch import BRANCH, _bare_origin, _branch_files, _heads, load_pkg

import pytest


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _push_homes(mods, origin: Path, work: Path, run_id: str, files: dict, *, ambient: Path, passwd_homes: list, monkeypatch) -> dict:
    """Run the push source with the candidate homes under
    the specimen's control: HOME points at ambient (the
    wrapper process's own home), and the passwd database
    the prologue consults is stubbed — the process user's
    entry is passwd_homes[0] and the full census is
    passwd_homes, so the fixture homes are the only homes
    the resolution may consult."""
    import os
    import pwd

    monkeypatch.setattr(pwd, "getpwall", lambda: [types.SimpleNamespace(pw_dir=str(h)) for h in passwd_homes])
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: types.SimpleNamespace(pw_dir=str(passwd_homes[0])))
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
        "out_dir": str(out_dir),
    }
    cwd = Path.cwd()
    old_home = os.environ.get("HOME")
    try:
        os.environ["HOME"] = str(ambient)
        os.chdir(work)
        verdict = namespace["_results_push"](spec)
    finally:
        if old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old_home
        os.chdir(cwd)
    return verdict


def test_push_resolves_plant_in_non_expanduser_home(tmp_path, monkeypatch):
    """The resolution binds to the plant's standing form,
    not the wrapper's ambient home: the ambient home —
    also the process user's passwd home — carries no
    plant, the pair stands in a later passwd home's .ssh,
    and the push resolves on it and lands."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    ambient = work / "home-ambient"
    ambient.mkdir()
    planted = work / "home-planted"
    ssh_dir = planted / ".ssh"
    ssh_dir.mkdir(parents=True)
    (ssh_dir / "id_venue").write_text("dummy key\n")
    (ssh_dir / "known_hosts_venue").write_text("dummy hosts\n")
    verdict = _push_homes(mods, origin, work, "job-20261208T130000Z", {"counts.json": b"{}"}, ambient=ambient, passwd_homes=[ambient, planted], monkeypatch=monkeypatch)
    assert verdict["ok"] is True and verdict["commit"]
    tree = _branch_files(origin, tmp_path)
    assert tree["job-20261208T130000Z/counts.json"] == b"{}"


def test_push_resolves_plant_from_recorded_config(tmp_path, monkeypatch):
    """A candidate home's recorded global config governs:
    its core.sshCommand names the planted pair under a
    different root than the home's own .ssh (which stands
    empty), both named files stand, and the push resolves
    on the config's named paths and lands."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    ambient = work / "home-ambient"
    ambient.mkdir()
    cfg_home = work / "home-config"
    cfg_home.mkdir()
    keys = work / "home-keys"
    key_dir = keys / ".ssh"
    key_dir.mkdir(parents=True)
    (key_dir / "id_venue").write_text("dummy key\n")
    (key_dir / "known_hosts_venue").write_text("dummy hosts\n")
    (cfg_home / ".gitconfig").write_text(
        "[core]\n\tsshCommand = ssh -i %s -o UserKnownHostsFile=%s -o StrictHostKeyChecking=yes\n" % (key_dir / "id_venue", key_dir / "known_hosts_venue")
    )
    verdict = _push_homes(mods, origin, work, "job-20261208T130000Z", {"counts.json": b"{}"}, ambient=ambient, passwd_homes=[ambient, cfg_home], monkeypatch=monkeypatch)
    assert verdict["ok"] is True and verdict["commit"]
    tree = _branch_files(origin, tmp_path)
    assert tree["job-20261208T130000Z/counts.json"] == b"{}"


def test_push_foreign_config_is_not_the_plant(tmp_path, monkeypatch):
    """A recorded config naming a different key is not
    the plant: a candidate home's sshCommand names a
    foreign key (both of its files standing), the plant's
    own file names stand nowhere, and the push fails
    named on the plant's key — a foreign config never
    resolves the plant's wiring."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    ambient = work / "home-ambient"
    ambient.mkdir()
    foreign = work / "home-foreign"
    foreign_dir = foreign / ".ssh"
    foreign_dir.mkdir(parents=True)
    (foreign_dir / "id_machine").write_text("dummy key\n")
    (foreign_dir / "known_hosts_machine").write_text("dummy hosts\n")
    (foreign / ".gitconfig").write_text(
        "[core]\n\tsshCommand = ssh -i %s -o UserKnownHostsFile=%s -o StrictHostKeyChecking=yes\n" % (foreign_dir / "id_machine", foreign_dir / "known_hosts_machine")
    )
    verdict = _push_homes(mods, origin, work, "job-20261208T130000Z", {"counts.json": b"{}"}, ambient=ambient, passwd_homes=[ambient, foreign], monkeypatch=monkeypatch)
    assert verdict["ok"] is False
    assert "results push ssh wiring missing" in verdict["error"]
    assert "id_venue" in verdict["error"]
    assert BRANCH not in _heads(origin)


def test_push_plant_nowhere_fails_named(tmp_path, monkeypatch):
    """With the candidate census stubbed to the ambient
    home alone and no plant standing in it, the push
    fails with the pre-flight face entire — the missing
    path named under the ambient home, the plant named
    as its installer — and nothing lands on the branch."""
    mods = load_pkg(tmp_path)
    origin = _bare_origin(tmp_path)
    work = tmp_path / "session"
    work.mkdir()
    (work / "runs").mkdir()
    ambient = work / "home-ambient"
    ambient.mkdir()
    verdict = _push_homes(mods, origin, work, "job-20261208T130000Z", {"counts.json": b"{}"}, ambient=ambient, passwd_homes=[ambient], monkeypatch=monkeypatch)
    assert verdict["ok"] is False
    assert "results push ssh wiring missing: %s does not stand on the session (the plant-github-key plant installs it)" % (ambient / ".ssh" / "id_venue") in verdict["error"]
    assert BRANCH not in _heads(origin)

"""Lease unit tests: the session-root denylist plant on the
provisioning ensure — a fresh generation carries the lists
the results-push leg reads, once per generation.
"""

import json
from types import SimpleNamespace

from unit_harness import lease, repo  # noqa: F401


def _colab_stub(calls, *, fail_upload=False):
    def colab(*args, **kwargs):
        calls.append(args)
        if fail_upload and args[0] == "upload":
            return SimpleNamespace(returncode=1)
        return SimpleNamespace(returncode=0)

    return colab


def _plant_sources(repo):
    state = repo / "pipeline" / "platform" / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "denylist.txt").write_text("alpha\n")
    (state / "denylist.repo.txt").write_text("beta\n")
    return state


def test_denylist_plant_uploads_both_lists_and_stamps(repo, monkeypatch):
    monkeypatch.delenv("STARTER_DENYLIST_FILE", raising=False)
    _plant_sources(repo)
    calls = []
    out = lease.provisioning.ensure_denylist_plant(_colab_stub(calls), repo, "sess-deny-01")
    assert out == {"denylist": "planted"}
    uploads = [c for c in calls if c[0] == "upload"]
    assert [u[-1] for u in uploads] == [
        "/content/pipeline/platform/state/denylist.txt",
        "/content/pipeline/platform/state/denylist.repo.txt",
    ]
    stamp = json.loads((lease.var_dir(repo) / "provision-sess-deny-01.json").read_text())
    assert stamp["denylist"] == "planted"


def test_denylist_plant_is_once_per_generation(repo, monkeypatch):
    monkeypatch.delenv("STARTER_DENYLIST_FILE", raising=False)
    _plant_sources(repo)
    calls = []
    colab = _colab_stub(calls)
    lease.provisioning.ensure_denylist_plant(colab, repo, "sess-deny-02")
    calls.clear()
    out = lease.provisioning.ensure_denylist_plant(colab, repo, "sess-deny-02")
    assert out == {"denylist": "planted"}
    assert calls == []


def test_denylist_plant_without_sources_is_unprovisioned(repo, monkeypatch):
    monkeypatch.delenv("STARTER_DENYLIST_FILE", raising=False)
    calls = []
    out = lease.provisioning.ensure_denylist_plant(_colab_stub(calls), repo, "sess-deny-03")
    assert out == {"denylist": "unprovisioned"}
    assert calls == []


def test_denylist_plant_failure_windows_its_retry(repo, monkeypatch):
    monkeypatch.delenv("STARTER_DENYLIST_FILE", raising=False)
    _plant_sources(repo)
    calls = []
    out = lease.provisioning.ensure_denylist_plant(_colab_stub(calls, fail_upload=True), repo, "sess-deny-04")
    assert out["denylist"] == "launch-failed"
    calls.clear()
    out = lease.provisioning.ensure_denylist_plant(_colab_stub(calls), repo, "sess-deny-04")
    assert out == {"denylist": "pending"}
    assert calls == []

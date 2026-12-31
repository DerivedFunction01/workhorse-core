import importlib.util
"""Manifest schema unification (venue unification, W4):
the loader's canonical shape — timeout_s canonical with
the Colab `timeout` alias normalized and named, script /
uploads manifest-relative with per-adapter resolution
bases, venue stamped from the tree — and the full-tree
pin: every manifest in both adapter trees loads through
the unified loader (claims.load_manifest) into that
shape, with each entry resolving to the path its
pre-unification base named.
"""

import json
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

STARTED = "2026-11-29T05:48:15+00:00"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def load_shape():
    return load_module(
        "manifest_shape_unify_unit",
        REPO / "sync" / "runner" / "manifest_shape.py",
        register=True,
    )


def load_claims(runs: Path):
    """claims.py over a stub foundation rooted at the real
    venue tree (the test_manifest_load harness form), so
    load_manifest's normalization sees the real adapter
    trees."""
    package = types.ModuleType("runner_unify_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_unify_unit"] = package
    foundation = types.ModuleType("runner_unify_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STARTED
    foundation.epoch = lambda value: None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules["runner_unify_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_unify_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    return load_module("runner_unify_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)


def test_colab_alias_timeout_normalizes_and_is_named(tmp_path):
    shape = load_shape()
    manifest_dir = REPO / "adapters" / "colab" / "jobs" / "env-build"
    job = {
        "name": "env-build",
        "timeout": 3600,
        "script": "adapters/colab/snippets/channels/shell_job.py",
        "uploads": ["config/repos.json", "adapters/colab/snippets/jobs/env_build.sh"],
    }
    out = shape.normalize_manifest(job, manifest_dir=manifest_dir, venue_root=REPO)
    assert out["timeout_s"] == 3600
    # The alias key does not survive normalization: the
    # canonical dict carries the timeout once, under
    # timeout_s, and consumers read timeout_s_of().
    assert "timeout" not in out
    assert any("'timeout'" in note and "deprecated alias" in note for note in out["manifest_notes"])
    assert out["venue"] == "colab"
    assert out["script"] == "../../snippets/channels/shell_job.py"
    assert out["uploads"] == [
        "../../../../config/repos.json",
        "../../snippets/jobs/env_build.sh",
    ]
    # Canonical entries resolve to exactly the paths the
    # venue-root base named.
    assert shape.manifest_entry_path(out, out["script"], venue_root=REPO) == (
        REPO / "adapters/colab/snippets/channels/shell_job.py"
    )
    assert shape.manifest_entry_path(out, out["uploads"][0], venue_root=REPO) == (
        REPO / "config/repos.json"
    )


def test_local_shape_normalizes_uploads_only(tmp_path):
    shape = load_shape()
    manifest_dir = REPO / "adapters" / "local" / "jobs" / "smoke"
    job = {
        "timeout_s": 3600,
        "venue": "local",
        "script": "run.sh",
        "uploads": ["adapters/local/jobs/smoke/repo-url.txt"],
    }
    out = shape.normalize_manifest(job, manifest_dir=manifest_dir, venue_root=REPO)
    assert out["timeout_s"] == 3600
    assert "timeout" not in out
    # The local script was already manifest-relative: it
    # stands unchanged, and no alias note fires.
    assert out["script"] == "run.sh"
    assert not any("deprecated alias" in note for note in out.get("manifest_notes", []))
    assert out["uploads"] == ["repo-url.txt"]
    assert shape.manifest_entry_path(out, out["uploads"][0], venue_root=REPO) == (
        REPO / "adapters/local/jobs/smoke/repo-url.txt"
    )
    assert out["venue"] == "local"


def test_both_timeout_keys_timeout_s_governs(tmp_path):
    shape = load_shape()
    manifest_dir = REPO / "adapters" / "colab" / "jobs" / "smoke"
    job = {"timeout": 600, "timeout_s": 900, "script": "adapters/colab/snippets/jobs/heartbeat_job.py"}
    out = shape.normalize_manifest(job, manifest_dir=manifest_dir, venue_root=REPO)
    assert out["timeout_s"] == 900
    assert "timeout" not in out
    assert any("timeout_s is canonical" in note for note in out["manifest_notes"])


def test_mapped_uploads_entry_passes_through_unnormalized(tmp_path):
    shape = load_shape()
    manifest_dir = REPO / "adapters" / "colab" / "jobs" / "smoke"
    mapped = {"path": "var/x.sh", "dest": "x.sh"}
    job = {"timeout": 600, "script": "adapters/colab/snippets/jobs/heartbeat_job.py", "uploads": [mapped]}
    out = shape.normalize_manifest(job, manifest_dir=manifest_dir, venue_root=REPO)
    # The shape verdict owns the mapped entry; the
    # normalizer never masks it.
    assert out["uploads"] == [mapped]
    assert shape.manifest_shape_error(out) is not None


def test_every_manifest_in_both_trees_loads_through_the_unified_loader(tmp_path):
    claims = load_claims(tmp_path / "runs")
    shape = load_shape()
    seen = {"colab": 0, "local": 0}
    for kind in ("colab", "local"):
        for manifest_path in sorted(REPO.glob(f"adapters/{kind}/jobs/*/job.json")):
            raw = json.loads(manifest_path.read_text())
            # A census load, not a dispatch: the load's
            # dispatch guards (tracked divergence, unsealed
            # plaintext) are opted out by name, as the poll
            # verb opts out — this loop pins the unified
            # shape of every manifest, not its dispatch
            # discipline.
            job = claims.load_manifest(manifest_path, check_tracked_state=False)
            seen[kind] += 1
            # Venue: stamped from the tree, or the
            # manifest's own declaration.
            assert job.get("venue") == kind, manifest_path
            # Timeout: canonical whenever either key was
            # declared, carried once under timeout_s.
            if raw.get("timeout_s") is not None or raw.get("timeout") is not None:
                assert job["timeout_s"] == raw.get("timeout_s", raw.get("timeout")), manifest_path
                assert "timeout" not in job, manifest_path
            if raw.get("timeout") is not None and raw.get("timeout_s") is None:
                assert any(
                    "deprecated alias" in note for note in job.get("manifest_notes", [])
                ), manifest_path
            # Entries resolve to the paths their
            # pre-unification bases named: venue-root for
            # Colab's fields and local uploads, the
            # manifest dir for a local script.
            if isinstance(raw.get("script"), str):
                base = manifest_path.parent if kind == "local" else REPO
                assert shape.manifest_entry_path(job, job["script"], venue_root=REPO) == (
                    base / raw["script"]
                ), manifest_path
            for raw_entry, entry in zip(raw.get("uploads") or [], job.get("uploads") or []):
                if isinstance(raw_entry, str):
                    assert shape.manifest_entry_path(job, entry, venue_root=REPO) == (
                        REPO / raw_entry
                    ), manifest_path
    # Coverage floor, not an exact census: the trees now
    # also carry the lanes' untracked authoring population,
    # so the world's headcount is not this test's pin. The
    # pin is that both trees were walked and every manifest
    # in them loaded into the canonical shape above; the
    # floor is the standing tracked population the test was
    # authored against (8 colab + 5 local).
    assert seen["colab"] >= 8 and seen["local"] >= 5, seen

"""Cross-kind re-home (sync/runner/rehome.py): a binding
exists only as a venue_binding object carrying its reason;
the portable class is one shell script, no kind-bound fields."""

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

rehome = load_module("rehome_unit", REPO / "sync" / "runner" / "rehome.py")

_LOCAL_JOB = {
    "caller": "alpha",
    "outputs": ["gate.log"],
    "script": "run.sh",
    "shape": "local",
    "timeout_s": 1800,
    "uploads": ["var/pin.txt"],
    "venue": "local",
}


def test_binding_needs_a_reason():
    assert rehome.binding_reason(_LOCAL_JOB) is None
    assert rehome.binding_reason({**_LOCAL_JOB, "venue_binding": {"target": "local"}}) is None
    assert rehome.binding_reason({**_LOCAL_JOB, "venue_binding": {"reason": "needs the bench rig"}}) == "needs the bench rig"


def test_portable_class_excludes_kind_bound_forms():
    assert rehome.portable(_LOCAL_JOB) is True
    assert rehome.portable({**_LOCAL_JOB, "union": ["a"]}) is False
    assert rehome.portable({**_LOCAL_JOB, "envelope": {"a": 1}}) is False
    assert rehome.portable({"caller": "alpha"}) is False


def test_port_to_colab_carries_the_job(tmp_path):
    home = rehome.port_to_colab(tmp_path, _LOCAL_JOB, b"#!/bin/bash\necho hi\n", "job-rehomed-colab")
    manifest = json.loads((home / "job.json").read_text())
    assert manifest["name"] == "job-rehomed-colab"
    assert manifest["caller"] == "alpha"
    assert manifest["timeout_s"] == 1800
    assert manifest["outputs"] == ["gate.log"]
    assert manifest["uploads"] == ["adapters/colab/jobs/job-rehomed-colab/run.sh", "var/pin.txt"]
    assert (home / "run.sh").stat().st_mode & 0o444 == 0
    os.chmod(home / "run.sh", 0o644)
    assert (home / "run.sh").read_bytes() == b"#!/bin/bash\necho hi\n"


def test_ported_manifests_pass_their_formation_legs(tmp_path):
    """The trim specimen: the port overwrote the cured
    scratch manifest on every re-home with a pull route
    carrying no reason, and its own pre-claim refused
    the product. A ported manifest now passes the legs
    it will be judged by, on both directions."""
    results_form = load_module("results_form_unit", REPO / "sync" / "runner" / "results_form.py")
    home = rehome.port_to_colab(tmp_path, _LOCAL_JOB, b"#!/bin/bash\necho hi\n", "job-rehomed-colab")
    manifest = json.loads((home / "job.json").read_text())
    assert results_form.results_error(manifest) is None

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "lease.json").write_text(json.dumps(
        {"venue_shapes": {"local": [{"id": "local-x"}]}}))
    colab_job = {
        "caller": "beta", "outputs": ["gate.log"],
        "script": "adapters/colab/snippets/channels/shell_job.py",
        "timeout_s": 900, "uploads": [],
    }
    home = rehome.port_to_local(tmp_path, colab_job, b"#!/bin/bash\necho hi\n", "job-rehomed-local")
    manifest = json.loads((home / "job.json").read_text())
    assert manifest["shape"] == "local-x"


def test_port_to_colab_declares_a_footprint(tmp_path):
    manifest_form = load_module("manifest_form_unit", REPO / "sync" / "runner" / "manifest_form.py")
    home = rehome.port_to_colab(tmp_path, _LOCAL_JOB, b"#!/bin/bash\necho hi\n", "job-rehomed-colab")
    manifest = json.loads((home / "job.json").read_text())
    assert manifest["footprint"] == {"workers": 1}
    manifest_form.inject_form_defaults(manifest)
    assert manifest_form.form_error(manifest, "job-rehomed-colab") is None


def test_port_to_colab_carries_a_declared_footprint(tmp_path):
    job = {**_LOCAL_JOB, "footprint": {"workers": 4, "connections": 2, "threads_per_connection": 3}}
    home = rehome.port_to_colab(tmp_path, job, b"#!/bin/bash\necho hi\n", "job-rehomed-colab")
    manifest = json.loads((home / "job.json").read_text())
    assert manifest["footprint"] == {"workers": 4, "connections": 2, "threads_per_connection": 3}


def test_port_to_local_carries_the_job(tmp_path):
    colab_job = {
        "caller": "beta",
        "outputs": ["gate.log"],
        "script": "adapters/colab/snippets/channels/shell_job.py",
        "timeout_s": 900,
        "uploads": ["adapters/colab/jobs/job/run.sh", "var/pin.txt"],
    }
    home = rehome.port_to_local(tmp_path, colab_job, b"#!/bin/bash\necho hi\n", "job-rehomed-local")
    manifest = json.loads((home / "job.json").read_text())
    assert manifest["venue"] == "local" and manifest["shape"] == "local-compact"
    assert manifest["caller"] == "beta" and manifest["timeout_s"] == 900
    assert manifest["uploads"] == ["run.sh", "var/pin.txt"]
    assert (home / "run.sh").read_bytes() == b"#!/bin/bash\necho hi\n"


def test_scratch_name_names_the_receiving_kind():
    assert rehome.scratch_name("gate", "colab") == "gate-rehomed-colab"
    assert rehome.scratch_name("gate", "local") == "gate-rehomed-local"


def test_pinned_invocation_never_rehomes(tmp_path):
    repo = tmp_path
    home = repo / "adapters" / "colab" / "jobs" / "jobx"
    home.mkdir(parents=True)
    (home / "job.json").write_text(json.dumps(
        {**_LOCAL_JOB, "venue": "colab", "shape": "cpu-highram"}))
    for argv in (["jobx", "--caller", "alpha", "--session", "sess-1"],
                 ["jobx", "--caller", "alpha", "--target", "local-aux"]):
        rc = rehome.attempt(
            repo, "colab", argv,
            script_bytes=lambda job, home, kind: b"#!/bin/bash\n",
            seal_job=lambda scratch: 0)
        assert rc == 3
    assert not (repo / "adapters" / "local" / "jobs"
                / "jobx-rehomed-local").exists()

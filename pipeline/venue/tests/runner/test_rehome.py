"""Cross-kind re-home (sync/runner/rehome.py): the port
and its gates.

The pins: a binding exists only as a venue_binding
object carrying its reason; the portable class is one
shell script with declared uploads and outputs and no
kind-bound form fields; a port writes the receiving
kind's form carrying caller, uploads (the payload
script re-homing as the ported file), outputs and
timeout; the scratch name names the receiving kind.
"""

import json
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
    assert (home / "run.sh").read_bytes() == b"#!/bin/bash\necho hi\n"
    assert (home / "run.sh").stat().st_mode & 0o444 == 0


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
    assert manifest["venue"] == "local" and manifest["shape"] == "local"
    assert manifest["caller"] == "beta" and manifest["timeout_s"] == 900
    assert manifest["uploads"] == ["run.sh", "var/pin.txt"]
    assert (home / "run.sh").read_bytes() == b"#!/bin/bash\necho hi\n"


def test_scratch_name_names_the_receiving_kind():
    assert rehome.scratch_name("gate", "colab") == "gate-rehomed-colab"
    assert rehome.scratch_name("gate", "local") == "gate-rehomed-local"

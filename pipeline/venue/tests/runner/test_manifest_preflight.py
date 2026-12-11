"""Manifest v1 job-form preflight (manifest_shape's
form contract): the verdict matrix over fabricated
manifests.

Pins: a complete manifest clears; a missing footprint,
a footprint with no usable workers, a missing progress
contract, and a manifest with no timeout each refuse
with the defect named; the defaults that exist are
injected at admission (a footprint's pool fields, a
progress contract the job's own declarations already
evidence) and an injected form then clears; a
ratchet-listed legacy form stands exempt while its
entry stands, and a non-listed form gets no exemption.
Every job and script name in this file is fictional,
except the ratchet's own in-repo wrapper name, which
the list itself carries.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

ms = load_module("manifest_shape", REPO / "sync" / "runner" / "manifest_shape.py")
mf = load_module("manifest_form", REPO / "sync" / "runner" / "manifest_form.py")


def _complete():
    return {
        "script": "frobnicator.py",
        "footprint": {"workers": 4, "connections": 2, "threads_per_connection": 3},
        "progress": {"mode": "heartbeat", "file": "heartbeat.log"},
        "timeout_s": 900,
    }


def _admitted(job, name=None):
    mf.inject_form_defaults(job)
    return mf.form_error(job, name)


def test_complete_manifest_clears():
    assert _admitted(_complete(), "widget-gate") is None


def test_missing_footprint_refuses():
    job = _complete()
    del job["footprint"]
    refusal = _admitted(job, "widget-gate")
    assert refusal is not None and "footprint" in refusal


def test_footprint_without_usable_workers_refuses():
    job = _complete()
    job["footprint"] = {"workers": 0}
    refusal = _admitted(job, "widget-gate")
    assert refusal is not None and "workers" in refusal


def test_footprint_pool_fields_default_at_admission():
    job = _complete()
    job["footprint"] = {"workers": 2}
    notes = mf.inject_form_defaults(job)
    assert job["footprint"]["connections"] == 1
    assert job["footprint"]["threads_per_connection"] == 1
    assert any("connections" in n for n in notes)
    assert mf.form_error(job, "widget-gate") is None


def test_missing_progress_contract_refuses():
    job = _complete()
    del job["progress"]
    refusal = _admitted(job, "widget-gate")
    assert refusal is not None and "progress contract" in refusal


def test_progress_contract_derived_from_heartbeat_and_outputs():
    job = _complete()
    del job["progress"]
    job["heartbeat"] = "heartbeat.log"
    mf.inject_form_defaults(job)
    assert job["progress"]["mode"] == "heartbeat"
    assert mf.form_error(job, "widget-gate") is None

    job = _complete()
    del job["progress"]
    job["outputs"] = ["result.txt"]
    job["checkpoint_pull_seconds"] = 45
    mf.inject_form_defaults(job)
    assert job["progress"] == {"mode": "outputs", "pull_seconds": 45}
    assert mf.form_error(job, "widget-gate") is None


def test_no_timeout_refuses():
    job = _complete()
    del job["timeout_s"]
    refusal = _admitted(job, "widget-gate")
    assert refusal is not None and "no timeout" in refusal


def test_timeout_alias_counts_as_a_declaration():
    job = _complete()
    job["timeout"] = job.pop("timeout_s")
    assert _admitted(job, "widget-gate") is None


def test_ratchet_listed_legacy_form_stands_exempt():
    job = {"script": "colab-check"}
    assert mf.ratchet_match(job, "colab-check") is not None
    assert _admitted(job, "colab-check") is None


def test_unlisted_form_gets_no_exemption():
    job = {"script": "frobnicator.py"}
    assert mf.ratchet_match(job, "widget-gate") is None
    assert _admitted(job, "widget-gate") is not None


def test_ratchet_is_closed_data_with_named_defects():
    entries = mf.ratchet_entries()
    assert entries, "the ratchet list stands seeded beside the check"
    assert all(e.get("id") and e.get("defect") for e in entries)


def test_form_verdict_composes_into_the_preflight_pass():
    job = _complete()
    del job["footprint"]
    refusal = ms.preflight_error(job, form_error=mf.form_error(job, "widget-gate"))
    assert refusal is not None and "footprint" in refusal
    good = _complete()
    mf.inject_form_defaults(good)
    assert (
        ms.preflight_error(good, form_error=mf.form_error(good, "widget-gate")) is None
    )

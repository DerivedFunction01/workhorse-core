"""The venue adapter contract (sync/runner/adapter_contract.py):
shapes, vocabularies, and capability declarations — pure
definitions, no behavior.

The pins: the probe shape is today's bind_probe dict
exactly ({"live", "result", "detail"}), with route-blocked
a verdict of its own in the one vocabulary; the reading
shape is the local reader's dict ({"reading", ...}), with
an exit reading carrying its code or not existing at all;
capability declarations validate their vocabularies; the
protocol surface is checkable, and the base class refuses
every unimplemented leg loudly.
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

contract = load_module("adapter_contract_unit", REPO / "sync" / "runner" / "adapter_contract.py")


def test_probe_vocabulary_carries_route_blocked_distinct_from_busy():
    assert contract.PROBE_VERDICTS == ("ok", "busy", "failed", "route-blocked", "unknown")


def test_probe_result_shape_is_the_bind_probe_dict():
    probe = contract.ProbeResult(live=True, result="ok", detail="")
    assert probe.as_dict() == {"live": True, "result": "ok", "detail": ""}
    blocked = contract.ProbeResult(live=False, result="route-blocked",
                                   detail="approval outstanding for host")
    assert blocked.as_dict() == {"live": False, "result": "route-blocked",
                                 "detail": "approval outstanding for host"}
    assert contract.ProbeResult.from_dict(blocked.as_dict()) == blocked


def test_probe_result_refuses_a_verdict_outside_the_vocabulary():
    with pytest.raises(ValueError):
        contract.ProbeResult(live=False, result="wedged")


def test_reading_vocabularies_are_the_named_sets():
    assert contract.READING_KINDS == ("exit", "running", "absent", "unknown", "dead")
    assert contract.FOOTPRINT_VERDICTS == ("footprint", "absent", "unknown")
    assert contract.ALIVENESS_VERDICTS == ("present", "absent-confirmed", "unknown")


def test_exit_reading_shape_is_the_local_reader_dict():
    reading = contract.RunReading(kind="exit", exit_code=3,
                                  finished_at="2026-11-29T00:00:00+00:00",
                                  output_tail="boom\n")
    assert reading.as_dict() == {"reading": "exit", "exit_code": 3,
                                  "finished_at": "2026-11-29T00:00:00+00:00",
                                  "output_tail": "boom\n"}
    assert contract.RunReading.from_dict(reading.as_dict()) == reading


def test_exit_reading_without_a_code_is_not_a_reading():
    """A codeless exit is unknown, never a verdict."""
    with pytest.raises(ValueError):
        contract.RunReading(kind="exit")


def test_reading_from_dict_over_each_local_reader_form():
    assert contract.RunReading.from_dict({"reading": "running"}).kind == "running"
    assert contract.RunReading.from_dict({"reading": "absent"}).kind == "absent"
    assert contract.RunReading.from_dict({"reading": "unknown"}).kind == "unknown"
    assert contract.RunReading.from_dict({"reading": "dead"}).kind == "dead"
    with pytest.raises(ValueError):
        contract.RunReading(kind="vanished")


def test_capabilities_validate_their_vocabularies():
    local = contract.AdapterCapabilities(collect_is_noop=True, confirmation_reads=2,
                                         ending_semantics="record-only", resume_form="none")
    assert local.collect_is_noop and local.confirmation_reads == 2
    colab = contract.AdapterCapabilities(collect_is_noop=False, confirmation_reads=1,
                                         ending_semantics="stop-runtime", resume_form="flag")
    assert colab.ending_semantics == "stop-runtime" and colab.resume_form == "flag"
    with pytest.raises(ValueError):
        contract.AdapterCapabilities(collect_is_noop=False, confirmation_reads=1,
                                     ending_semantics="delete-account", resume_form="flag")
    with pytest.raises(ValueError):
        contract.AdapterCapabilities(collect_is_noop=False, confirmation_reads=1,
                                     ending_semantics="stop-runtime", resume_form="teleport")
    with pytest.raises(ValueError):
        contract.AdapterCapabilities(collect_is_noop=False, confirmation_reads=0,
                                     ending_semantics="stop-runtime", resume_form="flag")


def test_output_stat_discriminator_defaults_to_the_weaker_attribution():
    stat = contract.OutputStat(name="capture.jsonl", size=10, mtime=1.0)
    assert stat.discriminator is None


class _FullAdapter:
    name = "fake"
    capabilities = contract.AdapterCapabilities(
        collect_is_noop=False, confirmation_reads=1,
        ending_semantics="stop-runtime", resume_form="flag")

    def probe(self, target):
        return contract.ProbeResult(live=True, result="ok")

    def read_run(self, rec):
        return contract.RunReading(kind="unknown")

    def launch(self, rec, script, uploads):
        return contract.LaunchReceipt(run_id=rec["run_id"])

    def confirm_launch(self, rec):
        return "unknown"

    def stat_outputs(self, remote_out, names):
        return {}

    def stat_root(self, names):
        return {}

    def fetch(self, path, dest):
        return contract.FetchReceipt(path=path, dest=str(dest), bytes=0)

    def venue_alive(self, rec):
        return "unknown"

    def ensure_reachable(self, target):
        return contract.ProbeResult(live=False, result="unknown")

    def exec(self, target, script, timeout=None):
        return contract.ExecResult(returncode=None, timed_out=True)

    def put_file(self, target, local_path, remote_path):
        return contract.PutReceipt(remote_path=remote_path, bytes=0)

    def stop_run(self, rec, target=None):
        return {"stopped": False, "form": "none", "detail": ""}


def test_protocol_surface_checks_structurally():
    assert isinstance(_FullAdapter(), contract.VenueAdapter)

    class _Partial:
        name = "partial"
        capabilities = _FullAdapter.capabilities

        def probe(self, target):
            return contract.ProbeResult(live=False, result="unknown")

    assert not isinstance(_Partial(), contract.VenueAdapter)


def test_base_adapter_refuses_every_leg_loudly():
    base = contract.BaseVenueAdapter()
    with pytest.raises(NotImplementedError):
        base.probe(None)
    with pytest.raises(NotImplementedError):
        base.read_run({})
    with pytest.raises(NotImplementedError):
        base.venue_alive({})

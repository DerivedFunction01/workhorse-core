import importlib.util
"""The verify probe's phase sub-budget: a stall the
first probe round-trip shows is named at the phase
budget, not at two attempt bounds.

The specimens (machinery item 9): four launches died
at the upload leg's verify probe with the named face
"channel stall: upload of <file> exceeded its 600s
wall budget after 619–655s (phase: verify probe)" —
leg-2 T011731Z (shell_job.py, 6.5 KB), leg-2 T040252Z
(the manifest, proof-specimens.json, after five legs
including shell_job.py verified in seconds; 8,156,435 B
cumulative), t220's wrap.py, gate-specimens' window.
The mechanism: the probe's per-attempt subprocess bound
was 300 s, the file's 600 s wall budget was consulted
only between attempts, and one attempt's bound is half
the budget — so the check structurally could not fire
before attempt 1 (300 s) + backoff + attempt 2 (300 s)
had burned. The phase is file-independent (the same
channel had just completed the uploads, and five of
six legs' probes, in seconds) and per file (each
upload_one carries its own window), so a stall episode
opening mid-window priced ~620 s per remaining file.

The cure (upload_window.probe_phase_budget_s /
probe_attempt_timeout_s, consulted in launch.upload_one):
the probe phase carries its own sub-budget inside the
file's wall budget — each attempt's subprocess bound is
capped at the phase remainder, backoff is capped at the
remainder, and the phase budget is consulted between
attempts beside the file's, the stall named against the
budget that bound. A single attempt always runs (the
budget refuses retries, never attempts), a retry inside
the budget still lands, and a genuinely dead channel
still fails the launch with the named stall — at the
phase budget, fast.

These pins drive upload_one against a stub foundation
whose colab is scripted and records the timeout bound
of every exec: the fake's timeouts are instantaneous,
so the phase budget's binding is pinned on the bounds
handed to the funnel and, at budget zero (the standing
cure specimens' tool), on the between-attempts refusal.
"""

import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

SIZE = 2788


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class ScriptedColab:
    """Uploads always land; exec outcomes follow the
    script, and every exec's timeout bound is recorded —
    the observable the phase budget binds."""

    def __init__(self, script):
        self.script = list(script)
        self.exec_calls = 0
        self.upload_calls = 0
        self.exec_timeouts = []

    def __call__(self, *argv, timeout=None):
        if argv[0] == "upload":
            self.upload_calls += 1
            return subprocess.CompletedProcess(argv, 0, "", "")
        assert argv[0] == "exec", argv
        self.exec_calls += 1
        self.exec_timeouts.append(timeout)
        outcome = self.script.pop(0)
        if outcome[0] == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        if outcome[0] == "absent":
            body = json.dumps({"size": None, "sha256": None})
            return subprocess.CompletedProcess(argv, 0, body + "\n", "")
        if outcome[0] == "size":
            body = json.dumps({"size": outcome[1],
                               "sha256": hashlib.sha256(b"x" * outcome[1]).hexdigest()})
            return subprocess.CompletedProcess(argv, 0, body + "\n", "")
        raise AssertionError(outcome)


def _evict_package(pkg: str) -> None:
    for name in [k for k in sys.modules if k == pkg or k.startswith(pkg + ".")]:
        del sys.modules[name]


def load_launch(tmp_path, colab):
    _evict_package("runner_phase_unit")
    package = types.ModuleType("runner_phase_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_phase_unit"] = package
    foundation = types.ModuleType("runner_phase_unit.foundation")
    foundation.REPO = tmp_path
    foundation.PLATFORM_ARGV = tmp_path / "argv.py"
    foundation.colab = colab
    foundation.json_object_from_output = _json_object_from_output
    journal = []
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda repo, session, stage, ok, detail="": journal.append(
            {"stage": stage, "ok": ok, "detail": detail}))
    foundation.transfer = types.SimpleNamespace(
        chunked_upload=lambda *a, **k: {"ok": True})
    sys.modules["runner_phase_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    launch = load_module(
        "runner_phase_unit.launch", REPO / "sync" / "runner" / "launch.py", register=True)
    return launch, journal


@pytest.fixture(autouse=True)
def fast_probe(monkeypatch):
    monkeypatch.setenv("VENUE_RUN_PROBE_ATTEMPTS", "3")
    monkeypatch.setenv("VENUE_RUN_PROBE_BACKOFF_S", "0")


def make_src(tmp_path, name, size=SIZE):
    src = tmp_path / name
    src.write_bytes(b"x" * size)
    return src


def test_attempt_timeout_capped_at_the_phase_remainder(tmp_path, monkeypatch):
    """The base probe timeout is 300 s; the phase budget
    is 45 s: the attempt that runs carries a 45 s bound,
    not 300 — no single attempt can let the phase outlive
    its sub-budget by a whole attempt bound."""
    monkeypatch.setenv("VENUE_RUN_PROBE_TIMEOUT_S", "300")
    monkeypatch.setenv("VENUE_RUN_PROBE_BUDGET_S", "45")
    colab = ScriptedColab([("absent",), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, colab)
    assert launch.upload_one("sess", make_src(tmp_path, "wrap.py"), "wrap.py", "tag") is None
    assert len(colab.exec_timeouts) == 2
    assert all(44.0 < t <= 45.0 for t in colab.exec_timeouts)
    assert journal == [{"stage": "probe", "ok": True, "detail": "wrap.py"}]


def test_phase_exhaustion_refuses_retries_and_names_the_stall(tmp_path, monkeypatch):
    """t220's wrap.py shape, at phase budget zero: the
    first attempt times out and the phase budget —
    consulted between attempts — refuses the remaining
    two outright. The error is the named channel stall
    carrying the phase, after exactly one probe exec;
    before the cure this same script burned two full
    300 s bounds before the file budget could fire."""
    monkeypatch.setenv("VENUE_RUN_PROBE_BUDGET_S", "0")
    colab = ScriptedColab([("timeout",), ("timeout",), ("timeout",)])
    launch, journal = load_launch(tmp_path, colab)
    err = launch.upload_one("sess", make_src(tmp_path, "wrap.py"), "wrap.py", "tag")
    assert err is not None and err.startswith("channel stall:")
    assert "upload of wrap.py" in err and "(phase: verify probe)" in err
    assert colab.exec_calls == 1
    assert journal == [{"stage": "probe", "ok": False,
                        "detail": "wrap.py: verify probe channel stall"}]


def test_dead_channel_small_file_fails_fast_and_named(tmp_path, monkeypatch):
    """The honest dead-channel case, leg-2 T011731Z's
    shape: shell_job.py at 6,533 B — the file is small,
    its upload completed, and the channel is genuinely
    dead. The launch still fails, with the named stall
    and the file named — the cure removes the phase's
    ability to eat the budget, not the detection: one
    probe exec, not three bounds of burn."""
    monkeypatch.setenv("VENUE_RUN_PROBE_BUDGET_S", "0")
    colab = ScriptedColab([("timeout",), ("timeout",), ("timeout",)])
    launch, journal = load_launch(tmp_path, colab)
    src = make_src(tmp_path, "shell_job.py", size=6533)
    err = launch.upload_one("sess", src, "shell_job.py", "tag")
    assert err is not None and err.startswith("channel stall:")
    assert "upload of shell_job.py" in err and "(phase: verify probe)" in err
    assert colab.exec_calls == 1
    assert journal == [{"stage": "probe", "ok": False,
                        "detail": "shell_job.py: verify probe channel stall"}]


def test_manifest_leg_stalls_after_five_legs_verified(tmp_path, monkeypatch):
    """Leg-2 T040252Z's shape: five upload legs verify
    first-try on the same channel, then the manifest leg
    (proof-specimens.json) meets the stall. The phase is
    file-independent — the five stand landed, the sixth
    fails fast and named under its own phase budget
    (shrunk here at its turn; the budget is read per
    upload_one call)."""
    colab = ScriptedColab([("size", SIZE)] * 5 + [("timeout",)] * 3)
    launch, journal = load_launch(tmp_path, colab)
    for name in ("shell_job.py", "run.sh", "spec-a.json", "spec-b.json", "spec-c.json"):
        assert launch.upload_one("sess", make_src(tmp_path, name), name, "tag") is None
    monkeypatch.setenv("VENUE_RUN_PROBE_BUDGET_S", "0")
    err = launch.upload_one(
        "sess", make_src(tmp_path, "proof-specimens.json"), "proof-specimens.json", "tag")
    assert err is not None and err.startswith("channel stall:")
    assert "upload of proof-specimens.json" in err and "(phase: verify probe)" in err
    assert colab.exec_calls == 6  # five verified probes + one refused-after-first
    assert journal[-1] == {"stage": "probe", "ok": False,
                           "detail": "proof-specimens.json: verify probe channel stall"}


def test_retry_inside_the_phase_budget_still_lands(tmp_path):
    """A stall signature on the first attempt, a success
    on the second, inside the default phase budget: the
    upload verifies and proceeds — the sub-budget did
    not consume the retry discipline the probe's episodic
    stalls are priced for, and the retry's bound is the
    capped one."""
    colab = ScriptedColab([("absent",), ("timeout",), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, colab)
    assert launch.upload_one("sess", make_src(tmp_path, "wrap.py"), "wrap.py", "tag") is None
    assert colab.exec_calls == 3
    assert all(t <= 120.0 for t in colab.exec_timeouts)
    assert journal == [{"stage": "probe", "ok": True, "detail": "wrap.py"}]


def test_phase_budget_never_refuses_a_single_attempt(tmp_path, monkeypatch):
    """At phase budget zero, a probe that answers on its
    first attempt verifies normally: the budget refuses
    retries, never attempts — the chunked transfer's
    standing rule, carried into the probe phase."""
    monkeypatch.setenv("VENUE_RUN_PROBE_BUDGET_S", "0")
    colab = ScriptedColab([("absent",), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, colab)
    assert launch.upload_one("sess", make_src(tmp_path, "wrap.py"), "wrap.py", "tag") is None
    assert colab.exec_calls == 2
    assert journal == [{"stage": "probe", "ok": True, "detail": "wrap.py"}]

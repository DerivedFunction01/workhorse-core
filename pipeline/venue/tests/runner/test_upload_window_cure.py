"""The upload-window cure: wall budgets, per-file
progress stamps, the session stall gate, and the Colab
stale-starting settle.

The specimen: sixteen Colab launches sat in
starting / uploading for hours — the session's exec
channel stalled in an episode, each launch's retry
discipline multiplied the stall into hours of silent
burn (a chunked part upload alone priced at 3600 s × 3
attempts × a whole-transfer retry), the record stamped
nothing until the whole window completed, and no Colab
settle existed for a starting record whose launcher had
died with its window.

The pins, per leg: (a) upload_one's probe loop consults
its per-file wall budget between attempts and refuses
the remaining attempts with the named channel-stall
error; (b) chunked_upload's one budget spans its part
attempts, its verify attempts, and its whole-transfer
retry — a stall result short-circuits the retry, and a
healthy transfer still completes at budget zero (the
budget refuses retries, never single attempts);
(c) execute's window stamps upload_progress per landed
file, readable on the record before the next file
ships; the degraded gate refuses a clustered session
before any funnel call, waits and proceeds when the
signal clears or never clustered; (d) the sweep's Colab
stale-starting settle — its pins live in
test_colab_starting_settle.py, split along the
section's own seam when the heartbeat pins carried
this file over the size cap; (e) is the standing suites' own pin —
the healthy paths are byte-identical, proven by the
existing transfer/launch/execute tests staying green.
(f)–(h) the launch exec itself (leg 5, from lane 02's
solo specimens: two resumes died on "launch exec timed
out" inside one stall episode while the instance
answered probes in seconds): a timed-out bootstrap is
never re-fired blind — a fresh footprint read decides;
landed, the launch confirms with no second exec;
absent, exactly one re-fire inside the launch wall
budget; still absent, the named channel-stall failure.
(i) the window heartbeat: execute stamps the record's
launch_window_at before every funnel call the window
makes (its own execs, and — threaded as the helpers'
heartbeat — every call inside upload_one and kin), so
the stale-starting clock prices a live-but-slow window
by its last call and a dead one ages from it; the pins
here watch the beat land ahead of each funnel call at
the launch seam and on the record at each file's ship
moment in execute's window — the settle-side pins
(fresh / aged heartbeats deciding the sweep) ride
test_colab_starting_settle.py with leg (d).
"""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

DEST = "wrap.py"
SIZE = 2788
CONTENT = bytes(range(200))  # 4 parts at the test chunk size of 64


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


# --- (a) + the gate: upload_one against a scripted funnel -------------


class ScriptedColab:
    """Uploads always land; exec outcomes follow the
    script (test_upload_probe_retry's fake, restated)."""

    def __init__(self, script):
        self.script = list(script)
        self.exec_calls = 0
        self.upload_calls = 0

    def __call__(self, *argv, timeout=None):
        if argv[0] == "upload":
            self.upload_calls += 1
            return subprocess.CompletedProcess(argv, 0, "", "")
        assert argv[0] == "exec", argv
        self.exec_calls += 1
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
    """Drop a stub package and every submodule loaded
    under it: modules a loader pulls implicitly by import
    (launch's upload_window, sweep's starting_settle)
    cache in sys.modules across tests and would keep the
    FIRST test's stub bindings — each load starts clean."""
    for name in [k for k in sys.modules if k == pkg or k.startswith(pkg + ".")]:
        del sys.modules[name]


def load_launch(tmp_path, colab, stall_detail=None, chunked_upload=None):
    _evict_package("runner_uwc_launch_unit")
    package = types.ModuleType("runner_uwc_launch_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_uwc_launch_unit"] = package
    foundation = types.ModuleType("runner_uwc_launch_unit.foundation")
    foundation.REPO = tmp_path
    foundation.PLATFORM_ARGV = tmp_path / "argv.py"
    foundation.colab = colab
    foundation.json_object_from_output = _json_object_from_output
    journal = []
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda repo, session, stage, ok, detail="": journal.append(
            {"stage": stage, "ok": ok, "detail": detail}))
    transfer_ns = types.SimpleNamespace(
        chunked_upload=chunked_upload or (lambda *a, **k: {"ok": True}),
        HEALTH_FAILURE_CLUSTER=2)
    if stall_detail is not None:
        transfer_ns._session_stall_detail = stall_detail
    foundation.transfer = transfer_ns
    sys.modules["runner_uwc_launch_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    launch = load_module(
        "runner_uwc_launch_unit.launch", REPO / "sync" / "runner" / "launch.py", register=True)
    return launch, journal


@pytest.fixture(autouse=True)
def fast_window(monkeypatch):
    monkeypatch.setenv("VENUE_RUN_PROBE_ATTEMPTS", "3")
    monkeypatch.setenv("VENUE_RUN_PROBE_BACKOFF_S", "0")
    monkeypatch.setenv("VENUE_RUN_DEGRADED_WAIT_S", "0")


def make_src(tmp_path):
    src = tmp_path / "wrap.py"
    src.write_bytes(b"x" * SIZE)
    return src


def test_probe_budget_refuses_the_remaining_attempts(tmp_path, monkeypatch):
    """Budget zero: the first probe attempt times out, and
    the budget — consulted between attempts — refuses the
    second and third outright. The error is the named
    channel stall carrying the phase; exactly one probe
    exec was made; the journal keeps its one entry."""
    monkeypatch.setenv("VENUE_RUN_UPLOAD_BUDGET_S", "0")
    colab = ScriptedColab([("timeout",), ("timeout",), ("timeout",)])
    launch, journal = load_launch(tmp_path, colab)
    err = launch.upload_one("sess", make_src(tmp_path), DEST, "tag")
    assert err is not None and err.startswith("channel stall:")
    assert "(phase: verify probe)" in err
    assert colab.exec_calls == 1
    assert journal == [{"stage": "probe", "ok": False,
                        "detail": f"{DEST}: verify probe channel stall"}]


def test_chunked_stall_maps_to_the_named_error(tmp_path, monkeypatch):
    """A chunked transfer's stall verdict surfaces from
    upload_one as the named channel-stall error (phase:
    chunked upload) — the transfer's own wall budget
    (transfer.UPLOAD_BUDGET_S) is what priced the verdict;
    the window names it in its own form."""
    def chunked(session, src, slot, **kw):
        return {"ok": False, "channel_stall": True, "stage": "channel stall (upload part 0)",
                "elapsed_s": 1.0, "budget_s": 1200}

    colab = ScriptedColab([])
    launch, journal = load_launch(tmp_path, colab, chunked_upload=chunked)
    big = tmp_path / "big.bin"
    big.write_bytes(b"y" * (launch.UPLOAD_CHUNK_THRESHOLD_BYTES + 1))
    err = launch.upload_one("sess", big, "big.bin", "tag")
    assert err is not None and err.startswith("channel stall:")
    assert "(phase: chunked upload)" in err
    assert journal == [{"stage": "upload", "ok": False, "detail": "big.bin"}]


def test_degraded_cluster_refuses_before_any_funnel_call(tmp_path):
    """The gate: the journal reads degraded with a failure
    cluster standing after the wait — the upload refuses
    with the named error having made NO funnel call at
    all, and journals nothing (a refusal is not channel
    evidence)."""
    detail = lambda session: {"degraded": True, "fails_since_ok": 3}  # noqa: E731
    colab = ScriptedColab([("size", SIZE)])
    launch, journal = load_launch(tmp_path, colab, stall_detail=detail)
    err = launch.upload_one("sess", make_src(tmp_path), DEST, "tag")
    assert err is not None and err.startswith("channel stall:")
    assert "reads degraded" in err
    assert colab.upload_calls == 0 and colab.exec_calls == 0
    assert journal == []


def test_degraded_gate_proceeds_when_the_signal_clears(tmp_path):
    """Degraded on the first read, healthy on the re-read
    after the wait: the upload proceeds normally."""
    readings = iter([{"degraded": True, "fails_since_ok": 3},
                     {"degraded": False, "fails_since_ok": 0}])
    detail = lambda session: next(readings)  # noqa: E731
    colab = ScriptedColab([("absent",), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, colab, stall_detail=detail)
    assert launch.upload_one("sess", make_src(tmp_path), DEST, "tag") is None
    assert colab.upload_calls == 1 and colab.exec_calls == 2


def test_degraded_single_failure_leg_proceeds(tmp_path):
    """Degraded only by the lone-recent-failure leg (no
    cluster): the gate waits, re-reads, and proceeds —
    one transient failure never refuses a launch."""
    detail = lambda session: {"degraded": True, "fails_since_ok": 1}  # noqa: E731
    colab = ScriptedColab([("absent",), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, colab, stall_detail=detail)
    assert launch.upload_one("sess", make_src(tmp_path), DEST, "tag") is None
    assert colab.upload_calls == 1 and colab.exec_calls == 2


def test_upload_one_beats_before_each_funnel_call(tmp_path):
    """The window heartbeat at the launch seam: a beat
    lands immediately before every funnel call of a
    plain verified upload — the pre-probe exec, the
    plain upload, and the verify-probe exec — so the
    record's launch_window_at names the window's last
    call, never an older phase's stamp. The kill
    specimen landed inside the probe exec; the beat
    ahead of it is the stamp that prices that window's
    age."""
    events = []
    colab = ScriptedColab([("absent",), ("size", SIZE)])
    scripted = colab.__call__

    def recording(*argv, timeout=None):
        events.append(argv[0])
        return scripted(*argv, timeout=timeout)

    launch, _journal = load_launch(tmp_path, recording)
    beat = lambda: events.append("beat")  # noqa: E731
    assert launch.upload_one("sess", make_src(tmp_path), DEST, "tag", heartbeat=beat) is None
    assert events == ["beat", "exec", "beat", "upload", "beat", "exec"]


# --- (b): chunked_upload's one budget ---------------------------------


class StallColab:
    """The transfer fake, scripted by mode: "upload-stall"
    (every part upload times out), "verify-stall" (parts
    land; the reassemble exec times out), "healthy" (a
    minimal in-memory far side)."""

    def __init__(self, mode):
        self.mode = mode
        self.remote = {}
        self.upload_calls = 0
        self.reassemble_calls = 0

    def __call__(self, *args, timeout=3600):
        op = args[0]
        if op == "upload":
            self.upload_calls += 1
            if self.mode == "upload-stall":
                raise subprocess.TimeoutExpired(args, timeout)
            self.remote[args[4].removeprefix("/content/")] = Path(args[3]).read_bytes()
            return subprocess.CompletedProcess(args, 0, "", "")
        if op == "exec":
            code = Path(args[args.index("-f") + 1]).read_text()
            if "# transfer:part-hashes" in code:
                return subprocess.CompletedProcess(args, 0, "{}", "")
            if "# transfer:reassemble" in code:
                self.reassemble_calls += 1
                if self.mode == "verify-stall":
                    raise subprocess.TimeoutExpired(args, timeout)
                parts = json.loads(re.search(r"parts = (\[.*\])", code).group(1))
                out_name = re.search(r"open\(os\.path\.join\(BASE, '([^']+)'\), 'wb'\)", code).group(1)
                blob = b"".join(self.remote[p] for p in parts)
                self.remote[out_name] = blob
                return subprocess.CompletedProcess(
                    args, 0, json.dumps({"sha256": hashlib.sha256(blob).hexdigest()}), "")
            if "# transfer:cleanup" in code:
                return subprocess.CompletedProcess(args, 0, "{}", "")
            raise AssertionError(code[:80])
        raise AssertionError(op)


def xfer_harness(tmp_path, monkeypatch, mode, budget):
    spec = importlib.util.spec_from_file_location(
        "transfer_uwc_unit", REPO / "sync" / "transfer.py")
    xfer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(xfer)
    fake = StallColab(mode)
    monkeypatch.setattr(xfer, "REPO", tmp_path)
    monkeypatch.setattr(xfer, "CHUNK", 64)
    monkeypatch.setattr(xfer, "PART_BACKOFF_S", 0)
    monkeypatch.setattr(xfer, "colab", fake)
    monkeypatch.setattr(xfer, "UPLOAD_BUDGET_S", budget)
    local = tmp_path / "big.bin"
    local.write_bytes(CONTENT)
    return xfer, fake, local


def test_chunked_budget_bounds_part_retries(tmp_path, monkeypatch):
    """Every part upload times out at budget zero: the
    first attempt runs, its retries are refused, the
    result is the channel-stall verdict naming the part
    phase, and the whole-transfer retry never fires —
    exactly one upload call in total."""
    xfer, fake, local = xfer_harness(tmp_path, monkeypatch, "upload-stall", 0)
    r = xfer.chunked_upload("s", local, "big.bin")
    assert not r["ok"] and r["channel_stall"] is True
    assert r["stage"] == "channel stall (upload part 0)"
    assert fake.upload_calls == 1
    assert "whole_transfer_retry" not in r


def test_chunked_budget_bounds_verify_retries(tmp_path, monkeypatch):
    """Parts land; the verify exec times out at budget
    zero: one reassemble attempt, then the stall verdict
    naming the verify phase."""
    xfer, fake, local = xfer_harness(tmp_path, monkeypatch, "verify-stall", 0)
    r = xfer.chunked_upload("s", local, "big.bin")
    assert not r["ok"] and r["channel_stall"] is True
    assert r["stage"] == "channel stall (verify (reassemble))"
    assert fake.upload_calls == 4 and fake.reassemble_calls == 1


def test_chunked_budget_never_refuses_a_single_attempt(tmp_path, monkeypatch):
    """The healthy control at budget zero: every phase
    lands on its first attempt, so nothing consults the
    budget and the transfer completes — the budget
    refuses retries, not attempts."""
    xfer, fake, local = xfer_harness(tmp_path, monkeypatch, "healthy", 0)
    r = xfer.chunked_upload("s", local, "big.bin")
    assert r["ok"] and fake.remote["big.bin"] == CONTENT


# --- (c): execute's per-file progress stamps --------------------------

STARTED = "2026-12-02T00:00:00+00:00"
SESSION = "uwc-session"


class _StubLease:
    def append_launch_outcome(self, *a):
        pass

    def finish_job(self, *a):
        pass


def load_execute(repo_root: Path, calls: list):
    _evict_package("runner_uwc_exec_unit")
    package = types.ModuleType("runner_uwc_exec_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_uwc_exec_unit"] = package
    foundation = types.ModuleType("runner_uwc_exec_unit.foundation")
    foundation.REPO = repo_root
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "root_pid=4321\nlaunched\n", "")
    foundation.lease = _StubLease()
    foundation.mirror = lambda op: None
    foundation.now = lambda: STARTED
    foundation.json_object_from_output = _json_object_from_output
    foundation.transfer = types.SimpleNamespace(
        chunked_upload=lambda *a, **k: {"ok": True}, HEALTH_FAILURE_CLUSTER=2)
    sys.modules["runner_uwc_exec_unit.foundation"] = foundation
    saves = []

    def save_record(rec):
        saves.append(json.loads(json.dumps(rec)))

    def upload_one(session, src, dest_name, tag, remote_dir=None, heartbeat=None, batch=None):
        # The window's discipline, mirrored: the beat
        # lands before the file's funnel calls, so the
        # record as held at ship time already carries this
        # file's heartbeat.
        if heartbeat is not None:
            heartbeat()
        # The record as the window holds it at the moment
        # this file ships — the observable for the stamp
        # the PREVIOUS file landed.
        calls.append({"dest": dest_name, "rec": json.loads(json.dumps(_current_rec[0]))})
        return None

    _current_rec = [None]
    for leaf, attrs in (
        ("launch", {
            "UPLOAD_CHUNK_THRESHOLD_BYTES": 50 * 1024 * 1024,
            "build_launch_stamp": lambda remote_script, remote_out, job_args, run_id, results=None: "STAMP",
            "drive_branch_window": lambda *a, **k: None,
            "ensure_run_dir": lambda session, run_id, **k: None,
            "ensure_run_subdirs": lambda session, run_id, subdirs, **k: None,
            "rewrite_upload_args": lambda args, names, run_id: list(args),
            "run_upload_dir": lambda run_id: f"runs/{run_id}",
            "stamp_transport_span": lambda rec: None,
            "upload_one": upload_one,
            "upload_seed_files": lambda session, seed_ctx, run_id, **k: None,
        }),
        ("pull", {"finalize_run": lambda *a, **k: (0, {"state": "complete"}), "pull_outputs": lambda *a: None,
                 "results_route": lambda rec: "branch" if isinstance(rec.get("results"), dict) and rec["results"].get("route") == "branch" else "pull"}),
        ("reader", {
            "_absence_grace_s": lambda: 0,
            "_launch_age_s": lambda rec: 0,
            "read_reader": lambda session, reader, timeout: ({"job_pids": [4321]}, None),
            "register_poll_failure": lambda *a, **k: "ok",
            "write_reader": lambda run_id, remote_out, outputs: "reader",
        }),
        ("records", {
            "mark_terminal": lambda rec, state, **kw: rec.update(state=state),
            "save_record": save_record,
            # The collector's evidence save in miniature:
            # saves through the harness's own writer and
            # returns the record, as the real one does.
            "save_collector_evidence": lambda rec, caller=None: (save_record(rec), rec)[1],
            "stamp_evidence": lambda rec, leg, **kw: rec.update(evidence_leg=leg),
            "stamp_collector": lambda rec, caller: None,
            "stamp_consumption": lambda rec, note, **kw: False,
        }),
        ("warnings", {"name_warnings": lambda *a: None}),
    ):
        stub = types.ModuleType(f"runner_uwc_exec_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_uwc_exec_unit.{leaf}"] = stub
    execute_mod = load_module(
        "runner_uwc_exec_unit.execute", REPO / "sync" / "runner" / "execute.py", register=True)
    return execute_mod, saves, _current_rec


def test_window_stamps_progress_per_landed_file(tmp_path, capsys):
    """Two manifest uploads behind the runner script:
    when the second upload ships, the record already
    carries the first file's progress stamp (its name,
    the cumulative bytes, the stamp time) — a reader of
    the record alone can tell the window is alive and
    how far it got. The final record's stamp names the
    last file landed."""
    repo_root = tmp_path / "repo"
    (repo_root / "var").mkdir(parents=True)
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True)
    (job_dir / "payload.py").write_bytes(b"script-bytes")
    (job_dir / "a.bin").write_bytes(b"a" * 10)
    (job_dir / "b.bin").write_bytes(b"b" * 20)
    run_id = "uwc-job-20261202T000000Z"
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": ["a.bin", "b.bin"], "outputs": [], "args": [], "timeout_s": 60}
    rec = {"run_id": run_id, "job": "uwc-job", "state": "starting",
           "transport": {"kind": "bundle", "bytes_moved": 0}, "caller": "test-caller"}
    ctx = {"job_name": "uwc-job", "job": job, "run_id": run_id, "rec": rec,
           "session": SESSION, "shape": {}, "seed_ctx": None, "branch_ctx": None,
           "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
           "detach_flag": True, "use_lease": True}
    calls = []
    execute_mod, saves, current = load_execute(repo_root, calls)
    current[0] = rec
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    by_dest = {c["dest"]: c for c in calls}
    at_a = by_dest["a.bin"]["rec"]["upload_progress"]
    assert at_a["file"] == f"runs/{run_id}/payload.py"
    assert at_a["bytes_moved"] == len(b"script-bytes") and at_a["at"] == STARTED
    at_b = by_dest["b.bin"]["rec"]["upload_progress"]
    assert at_b["file"] == "a.bin"
    assert at_b["bytes_moved"] == len(b"script-bytes") + 10
    final = saves[-1]["upload_progress"]
    assert final["file"] == "b.bin"
    assert final["bytes_moved"] == len(b"script-bytes") + 10 + 20


def test_window_heartbeat_stamps_before_each_upload(tmp_path, capsys):
    """The heartbeat on execute's side of the seam: the
    beat is threaded into every upload the window makes,
    so at each file's ship moment the record already
    carries launch_window_at — stamped by that file's
    own beat, ahead of its funnel calls — and the final
    record keeps the stamp. A reader of the record alone
    prices the window's age from its last call."""
    repo_root = tmp_path / "repo"
    (repo_root / "var").mkdir(parents=True)
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True)
    (job_dir / "payload.py").write_bytes(b"script-bytes")
    (job_dir / "a.bin").write_bytes(b"a" * 10)
    run_id = "uwc-job-20261202T000100Z"
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": ["a.bin"], "outputs": [], "args": [], "timeout_s": 60}
    rec = {"run_id": run_id, "job": "uwc-job", "state": "starting",
           "transport": {"kind": "bundle", "bytes_moved": 0}, "caller": "test-caller"}
    ctx = {"job_name": "uwc-job", "job": job, "run_id": run_id, "rec": rec,
           "session": SESSION, "shape": {}, "seed_ctx": None, "branch_ctx": None,
           "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
           "detach_flag": True, "use_lease": True}
    calls = []
    execute_mod, saves, current = load_execute(repo_root, calls)
    current[0] = rec
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert calls, "the window shipped at least the runner script"
    for call in calls:
        assert call["rec"]["launch_window_at"] == STARTED
    assert saves[-1]["launch_window_at"] == STARTED


# --- (f)-(h): the launch exec's timeout discipline --------------------


def load_execute_launch(repo_root: Path, exec_outcomes: list, reader_states: list, calls: dict):
    _evict_package("runner_uwc_launch_unit")
    package = types.ModuleType("runner_uwc_launch_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_uwc_launch_unit"] = package
    foundation = types.ModuleType("runner_uwc_launch_unit.foundation")
    foundation.REPO = repo_root

    def colab(*a, **k):
        calls["exec"] = calls.get("exec", 0) + 1
        outcome = exec_outcomes.pop(0)
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(a, k.get("timeout"))
        return subprocess.CompletedProcess(a, 0, "root_pid=4321\nlaunched\n", "")

    foundation.colab = colab
    foundation.lease = _StubLease()
    foundation.mirror = lambda op: None
    foundation.now = lambda: STARTED
    foundation.json_object_from_output = _json_object_from_output
    foundation.transfer = types.SimpleNamespace(
        chunked_upload=lambda *a, **k: {"ok": True}, HEALTH_FAILURE_CLUSTER=2)
    sys.modules["runner_uwc_launch_unit.foundation"] = foundation

    def read_reader(session, reader, timeout):
        calls["read"] = calls.get("read", 0) + 1
        return reader_states.pop(0), None

    for leaf, attrs in (
        ("launch", {
            "UPLOAD_CHUNK_THRESHOLD_BYTES": 50 * 1024 * 1024,
            "build_launch_stamp": lambda remote_script, remote_out, job_args, run_id, results=None: "STAMP",
            "drive_branch_window": lambda *a, **k: None,
            "ensure_run_dir": lambda session, run_id, **k: None,
            "ensure_run_subdirs": lambda session, run_id, subdirs, **k: None,
            "rewrite_upload_args": lambda args, names, run_id: list(args),
            "run_upload_dir": lambda run_id: f"runs/{run_id}",
            "stamp_transport_span": lambda rec: None,
            "upload_one": lambda session, src, dest_name, tag, remote_dir=None, **k: None,
            "upload_seed_files": lambda session, seed_ctx, run_id, **k: None,
        }),
        ("pull", {"finalize_run": lambda *a, **k: (0, {"state": "complete"}), "pull_outputs": lambda *a: None,
                 "results_route": lambda rec: "branch" if isinstance(rec.get("results"), dict) and rec["results"].get("route") == "branch" else "pull"}),
        ("reader", {
            "_absence_grace_s": lambda: 0,
            "_launch_age_s": lambda rec: 0,
            "read_reader": read_reader,
            "register_poll_failure": lambda *a, **k: "ok",
            "write_reader": lambda run_id, remote_out, outputs: "reader",
        }),
        ("records", {
            "mark_terminal": lambda rec, state, **kw: rec.update(state=state, **kw),
            "save_record": lambda rec: None,
            "save_collector_evidence": lambda rec, caller=None: rec,
            "stamp_evidence": lambda rec, leg, **kw: rec.update(evidence_leg=leg),
            "stamp_collector": lambda rec, caller: None,
            "stamp_consumption": lambda rec, note, **kw: False,
        }),
        ("warnings", {"name_warnings": lambda *a: None}),
    ):
        stub = types.ModuleType(f"runner_uwc_launch_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_uwc_launch_unit.{leaf}"] = stub
    return load_module(
        "runner_uwc_launch_unit.execute", REPO / "sync" / "runner" / "execute.py", register=True)


def _launch_ctx(tmp_path, run_id):
    repo_root = tmp_path / "repo"
    (repo_root / "var").mkdir(parents=True, exist_ok=True)
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "payload.py").write_bytes(b"script-bytes")
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": [], "outputs": [], "args": [], "timeout_s": 60}
    rec = {"run_id": run_id, "job": "uwc-job", "state": "starting",
           "transport": {"kind": "bundle", "bytes_moved": 0}, "caller": "test-caller"}
    ctx = {"job_name": "uwc-job", "job": job, "run_id": run_id, "rec": rec,
           "session": SESSION, "shape": {}, "seed_ctx": None, "branch_ctx": None,
           "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
           "detach_flag": True, "use_lease": True}
    return repo_root, rec, ctx


def test_launch_timeout_with_footprint_confirms_without_refire(tmp_path, capsys):
    """(f) The bootstrap exec times out, but the fresh
    footprint read shows the spawn landed: the launch
    confirms on that reading, proceeds to polling, and
    no second exec ever fires."""
    run_id = "uwc-job-20261202T010000Z"
    repo_root, rec, ctx = _launch_ctx(tmp_path, run_id)
    calls = {}
    execute_mod = load_execute_launch(repo_root, ["timeout"], [{"job_pids": [4321]}], calls)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert calls["exec"] == 1 and calls["read"] == 1
    assert rec["state"] == "polling" and rec["launch_confirmed_at"] == STARTED
    assert "root_pid" not in rec  # the timed-out exec read no pid back


def test_launch_timeout_absent_footprint_refires_once(tmp_path, capsys):
    """(g) Timeout, footprint absent: exactly one
    re-fire. It lands, the fresh confirmation reads the
    footprint, and the run proceeds with its root pid."""
    run_id = "uwc-job-20261202T010100Z"
    repo_root, rec, ctx = _launch_ctx(tmp_path, run_id)
    calls = {}
    execute_mod = load_execute_launch(
        repo_root, ["timeout", "ok"], [{}, {"job_pids": [4321]}], calls)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert calls["exec"] == 2 and calls["read"] == 2
    assert rec["state"] == "polling" and rec["root_pid"] == 4321


def test_launch_timeout_absent_and_refire_timeout_fails_named(tmp_path, capsys):
    """(h) Timeout, absent, re-fire times out, still
    absent: the launch fails with the named channel-
    stall error — two execs, two reads, bounded."""
    run_id = "uwc-job-20261202T010200Z"
    repo_root, rec, ctx = _launch_ctx(tmp_path, run_id)
    calls = {}
    execute_mod = load_execute_launch(repo_root, ["timeout", "timeout"], [{}, {}], calls)
    assert execute_mod.execute(ctx) == 1
    capsys.readouterr()
    assert calls["exec"] == 2 and calls["read"] == 2
    assert rec["state"] == "failed"
    assert rec["error"].startswith("channel stall:")
    assert "(phase: launch exec)" in rec["error"]


def test_launch_timeout_with_budget_spent_never_refires(tmp_path, capsys, monkeypatch):
    """The budget's edge of (h): the wall budget is
    already spent when the first timeout's footprint
    reads absent — no re-fire is owed, and the launch
    fails with the named error after the one exec."""
    monkeypatch.setenv("VENUE_RUN_LAUNCH_BUDGET_S", "0")
    run_id = "uwc-job-20261202T010300Z"
    repo_root, rec, ctx = _launch_ctx(tmp_path, run_id)
    calls = {}
    execute_mod = load_execute_launch(repo_root, ["timeout"], [{}], calls)
    assert execute_mod.execute(ctx) == 1
    capsys.readouterr()
    assert calls["exec"] == 1 and calls["read"] == 1
    assert rec["state"] == "failed" and rec["error"].startswith("channel stall:")



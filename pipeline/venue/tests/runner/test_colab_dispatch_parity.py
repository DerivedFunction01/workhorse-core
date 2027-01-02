"""Batch B2: the Colab dispatch's parity ports (venue
parity census rows 1.19, 2.6, 2.8, 2.14).
Four local-leg features the Colab leg lacked:
"""

import importlib.util
import json
import os
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package, load_module  # noqa: E402

import pytest  # noqa: E402

STARTED = "2026-12-01T07:18:21+00:00"
SESSION = "b2-session"
JOB = "b2-job"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class StubLease:
    """The lease seams dispatch consults on the plain
    launch path: shape / caller resolution, the config's
    """

    def default_shape(self, repo):
        return "cpu-highram"

    def caller_claim_error(self, repo, flag=None, env=None):
        return None

    def resolve_caller(self, repo, flag=None, env=None):
        return flag or "test-caller"

    def load_config(self, repo):
        return {"enabled": True}

    def catalog_shapes(self, repo, colab):
        return {"cpu-highram": {"cores": 4}}

    def __init__(self):
        self.jobs = []
        self.finishes = []

    def touch_job(self, repo, run_id, session=None):
        if run_id not in self.jobs:
            self.jobs.append(run_id)

    def finish_job(self, repo, run_id, session=None):
        self.finishes.append(run_id)
        self.jobs = [j for j in self.jobs if j != run_id]

    def append_launch_outcome(self, repo, session, kind, ok, detail):
        pass


def _json_object_from_output(text):
    """The foundation's JSON-object read in miniature:
    the last line of the output that opens an object,
    """
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


def load_dispatch(repo_root: Path, execute_calls: list, session: str = SESSION):
    """dispatch + its real records / claims / entry /
    manifest / venue_actuate leaves under a stub package:
    """
    # Evict first: leaves a prior load pulled in implicitly
    # (held, placement, routecheck) cache across loads and
    evict_package("runner_b2_unit")
    package = types.ModuleType("runner_b2_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_b2_unit"] = package
    foundation = types.ModuleType("runner_b2_unit.foundation")
    foundation.REPO = repo_root
    foundation.RUNS = repo_root / "results" / "runs"
    foundation.RUNS_DB = repo_root / "results" / "runs.db"
    foundation.JOBS = repo_root / "adapters" / "colab" / "jobs"
    foundation.LOCAL_JOBS = repo_root / "adapters" / "local" / "jobs"
    foundation.TOKEN = repo_root / "token"
    foundation.VENUE = "colab"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", REPO / "env.py")
    foundation.env = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(foundation.env)
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "usage", "")
    foundation.colab_bin = lambda: Path("/bin/true")
    foundation.boot_id = lambda: "b2-boot"
    foundation.lease = StubLease()
    foundation.mirror = lambda op: None
    # The real foundation binds the real registry module
    # (foundation.repo_registry = _load.sync("repo_registry"));
    foundation.repo_registry = load_module(
        "repo_registry_b2", REPO / "sync" / "repo_registry.py")
    sys.modules["runner_b2_unit.foundation"] = foundation

    def acquire_session(rec, shape_id, caller, pin_session, window_floor_s, resume):
        return {"action": "adopted", "record": {"session": session}}

    def close_launch_failure(rec, error, leg):
        # The real helper's semantics over this harness's
        # real records leaf, resolved at call time (the
        records = sys.modules["runner_b2_unit.records"]
        records.mark_terminal(rec, "failed", error=error)
        records.stamp_consumption(
            rec,
            f"closed by venue-runner: launch failure delivered to caller "
            f"{rec.get('caller')} at dispatch; no payload ran "
            f"(outcome_class {rec.get('outcome_class') or 'launch'}; leg: {leg})",
            collector=rec.get("caller"))

    for leaf, attrs in (
        ("execute", {"execute": lambda ctx: execute_calls.append(ctx) or 0,
                     "close_launch_failure": close_launch_failure}),
        ("launch", {"build_seed_ctx": lambda *a: (None, None), "orphan_notes": lambda *a: [], "transport_setup": lambda rec, job, seed_ctx: ({"kind": "bundle"}, None, None)}),
        ("pull", {"normalize_manifest_outputs": lambda job: None}),
        ("replace", {"acquire_session": acquire_session, "record_pin": lambda rec: None}),
    ):
        stub = types.ModuleType(f"runner_b2_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_b2_unit.{leaf}"] = stub
    # The real leaves re-load and re-register on every call:
    # records and venue_actuate bind the stub foundation at
    for leaf in ("records", "manifest_shape", "venue_actuate", "entry_dispatch", "claims"):
        load_module(f"runner_b2_unit.{leaf}", REPO / "sync" / "runner" / f"{leaf}.py", register=True)
    return load_module("runner_b2_unit.dispatch", REPO / "sync" / "runner" / "dispatch.py", register=True)


def _plant_job(repo_root: Path):
    job_dir = repo_root / "adapters" / "colab" / "jobs" / JOB
    job_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"name": JOB, "venue": "colab",
                "script": f"adapters/colab/jobs/{JOB}/run.sh", "uploads": [],
                "shape": "cpu-highram", "timeout": 180,
                "footprint": {"workers": 1}, "heartbeat": "hb.txt",
                "results": {"route": "pull", "reason": "fixture: the parity specimens read their outputs back from the session"}}
    (job_dir / "job.json").write_text(json.dumps(manifest))
    (job_dir / "run.sh").write_text("#!/bin/sh\n")
    (repo_root / "token").write_text("x")


def _plant_state(var_dir: Path, key: str, state: dict):
    var_dir.mkdir(parents=True, exist_ok=True)
    (var_dir / f"venue-state-{key}.json").write_text(json.dumps(state))


def _state(state_name: str, sampled_at: str, venue: str = SESSION) -> dict:
    return {"venue": venue, "state": state_name, "pids_current": 64,
            "pids_capacity": 64, "sampled_at": sampled_at}


def _fresh() -> str:
    return datetime.now(timezone.utc).isoformat()


def _store(repo_root: Path):
    return sys.modules["runner_b2_unit.records_store"].Store(
        repo_root / "results" / "runs.db")


def _only_record(repo_root: Path) -> dict:
    records = list(_store(repo_root).iter_all())
    assert len(records) == 1, records
    return records[0]


def _launch(tmp_path, monkeypatch, execute_calls):
    repo_root = tmp_path / "repo"
    _plant_job(repo_root)
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "var"))
    monkeypatch.delenv("VENUE_RUN_SESSION", raising=False)
    monkeypatch.delenv("VENUE_CALLER", raising=False)
    monkeypatch.delenv("VENUE_RUN_DAEMON_CHILD", raising=False)
    dispatch = load_dispatch(repo_root, execute_calls)
    return dispatch, repo_root


# --- the launch parse: extra positionals and the channel face ---


def test_extra_positional_refuses_before_any_record(tmp_path, monkeypatch, capsys):
    """A session named positionally never pins: the old
    parse dropped the second positional and sampled
    """
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    rc = dispatch.launch([JOB, SESSION])
    assert rc == 2
    assert execute_calls == []
    err = capsys.readouterr().err
    assert "unexpected argument" in err and "--session" in err
    runs = repo_root / "results" / "runs"
    assert not runs.exists() or not list(runs.glob("*.json"))


def test_unrecognized_flag_refuses_instead_of_launching(tmp_path, monkeypatch, capsys):
    """An unrecognized flag fell into the positional list
    and the invocation launched anyway (T212618Z: a
    """
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    rc = dispatch.launch([JOB, "--help"])
    assert rc == 2
    assert execute_calls == []
    assert "unexpected argument" in capsys.readouterr().err
    runs = repo_root / "results" / "runs"
    assert not runs.exists() or not list(runs.glob("*.json"))


def test_unresolvable_channel_refuses_before_any_record(tmp_path, monkeypatch, capsys):
    """The foreground channel face: a launcher whose
    funnel binary does not resolve died mid-upload with
    """
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)

    def _no_bin():
        raise FileNotFoundError("google-colab-cli not found")

    sys.modules["runner_b2_unit.foundation"].colab_bin = _no_bin
    rc = dispatch.launch([JOB])
    assert rc == 2
    assert execute_calls == []
    assert "launch refused" in capsys.readouterr().err
    runs = repo_root / "results" / "runs"
    assert not runs.exists() or not list(runs.glob("*.json"))


# --- (1) the saturation disposition: the held park ---


def test_saturated_acquired_session_parks_held_before_the_launch_window(tmp_path, monkeypatch, capsys):
    """The acquired session's own state file reads fresh
    saturated: the launch parks before execute — the run
    """
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_state(tmp_path / "var", SESSION, _state("saturated", _fresh()))
    rc = dispatch.launch([JOB])
    assert rc == 0
    assert execute_calls == []
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "held"
    rec = _only_record(repo_root)
    assert rec["state"] == "held"
    assert rec["session"] is None
    hold = rec["hold"]
    assert hold["target"] == SESSION
    assert hold["face"] == "session"
    assert hold["state_key"] == SESSION
    assert hold["verdict"] == "saturated"
    assert hold["pids_current"] == 64 and hold["pids_capacity"] == 64
    assert hold["held_count"] == 1 and hold["attempts"] == 0
    assert hold["exit"] is None
    assert out["hold"] == hold
    lease = dispatch.lease
    assert lease.jobs == []
    assert lease.finishes == [rec["run_id"]]


def test_pinned_fire_holds_at_the_pre_birth_seam(tmp_path, monkeypatch, capsys):
    """A pinned fire whose pinned session's state file
    reads fresh saturated: the record is born held at
    """
    pin = "b2-pin"
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_state(tmp_path / "var", pin, _state("saturated", _fresh(), venue=pin))
    (tmp_path / "var" / f"liveness-{pin}.json").write_text(json.dumps({"open": {}}))
    rc = dispatch.launch([JOB, "--session", pin])
    assert rc == 0
    assert execute_calls == []
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "held"
    rec = _only_record(repo_root)
    assert rec["state"] == "held"
    assert rec.get("session") is None
    assert "lease_action" not in rec
    hold = rec["hold"]
    assert hold["target"] == pin
    assert hold["face"] == "session"
    assert hold["state_key"] == pin
    assert hold["verdict"] == "saturated"
    assert rec["placement"]["form"] == "pinned"
    assert rec["placement"]["verdict"] == "OK"


def test_unpinned_fire_holds_on_the_fleet_face(tmp_path, monkeypatch, capsys):
    """An unpinned fire while the fleet's state file
    reads fresh saturated: the record is born held on
    """
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_state(tmp_path / "var", "colab", _state("saturated", _fresh(), venue="colab"))
    rc = dispatch.launch([JOB])
    assert rc == 0
    assert execute_calls == []
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "held"
    rec = _only_record(repo_root)
    assert rec["state"] == "held"
    hold = rec["hold"]
    assert hold["target"] is None
    assert hold["face"] == "fleet"
    assert hold["state_key"] == "colab"
    assert hold["verdict"] == "saturated"
    assert rec["placement"]["form"] == "p2c"


def test_stale_fleet_file_admits(tmp_path, monkeypatch):
    """A saturated fleet file two hours stale: the
    surface's stale word is no verdict — the fire
    """
    execute_calls = []
    dispatch, _repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_state(tmp_path / "var", "colab",
                 _state("saturated", "2026-12-01T00:00:00+00:00", venue="colab"))
    assert dispatch.launch([JOB]) == 0
    assert len(execute_calls) == 1


def test_fresh_unsaturated_fleet_file_admits(tmp_path, monkeypatch):
    """A fresh fleet file below the watermark: the
    ordinary path stands unmoved at the pre-birth seam."""
    execute_calls = []
    dispatch, _repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_state(tmp_path / "var", "colab", _state("advancing", _fresh(), venue="colab"))
    assert dispatch.launch([JOB]) == 0
    assert len(execute_calls) == 1


def test_healthy_acquired_session_state_launches(tmp_path, monkeypatch):
    execute_calls = []
    dispatch, _repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_state(tmp_path / "var", SESSION, _state("advancing", _fresh()))
    assert dispatch.launch([JOB]) == 0
    assert len(execute_calls) == 1


def test_absent_or_stale_acquired_session_state_launches(tmp_path, monkeypatch):
    """No state file at all, and a saturated file two
    hours stale: the surface's silence and its stale word
    """
    execute_calls = []
    dispatch, _repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    assert dispatch.launch([JOB]) == 0
    assert len(execute_calls) == 1

    execute_calls2 = []
    dispatch2, _repo_root2 = _launch(tmp_path / "second", monkeypatch, execute_calls2)
    _plant_state(tmp_path / "second" / "var", SESSION,
                 _state("saturated", "2026-12-01T00:00:00+00:00"))
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "second" / "var"))
    assert dispatch2.launch([JOB]) == 0
    assert len(execute_calls2) == 1


# --- (1b) the held adoption (held-state plan, step 2) ---


def _plant_held_record(repo_root: Path, run_id: str, *, target=SESSION, state_key=SESSION):
    """A held record standing in the store, in the form
    step 1's park stamps: the hold block entire, no
    """
    runs = repo_root / "results" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    hold = {"target": target, "face": "session" if target else "fleet",
            "state_key": state_key, "verdict": "saturated",
            "pids_current": 64, "pids_capacity": 64, "sampled_at": STARTED,
            "held_at": STARTED, "held_count": 1, "attempts": 0,
            "last_read_at": STARTED,
            "last_reading": {"verdict": "saturated", "venue": target,
                             "pids_current": 64, "pids_capacity": 64,
                             "sampled_at": STARTED,
                             "memory_current_bytes": None,
                             "memory_max_bytes": None},
            "exit": None}
    rec = {"run_id": run_id, "job": JOB, "shape": "cpu-highram",
           "state": "held", "started_at": STARTED, "resumed": False,
           "venue": "colab", "caller": "test-caller", "session": None,
           "hold": hold}
    _store(runs.parents[1]).append_with_outbox(rec)
    return rec


# --- (2) the venue stamp at the birth construction ---


def test_birth_constructs_the_record_with_its_venue(tmp_path, monkeypatch):
    """The claim seam is replaced with a capture, so the
    dict asserted is the birth construction itself —
    """
    execute_calls = []
    dispatch, _repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    captured = {}

    def fake_claim(rec):
        captured.update(rec)
        return rec["run_id"]

    dispatch.claim_first_save = fake_claim
    assert dispatch.launch([JOB]) == 0
    assert captured["venue"] == "colab"


# --- execute: (3) the uploads stamp, (4) GATE_WORKERS ---


class FakeColab:
    """The launch exec's fake: captures the launcher's --env
    parameterization and answers the seed apply."""

    def __init__(self):
        self.launcher_envs = []

    def __call__(self, *argv, timeout=None):
        assert argv[0] == "exec", argv
        path = Path(argv[argv.index("-f") + 1])
        if path.name == "seed_apply.py":
            return subprocess.CompletedProcess(argv, 0, '{"applied": true, "tree": "tree123"}\n', "")
        envs = {}
        for i, token in enumerate(argv):
            if token == "--env":
                key, _, value = argv[i + 1].partition("=")
                envs[key] = value
        self.launcher_envs.append(envs)
        return subprocess.CompletedProcess(argv, 0, "root_pid=4321\nlaunched\n", "")


def load_execute(repo_root: Path, colab) -> tuple:
    evict_package("runner_b2_exec_unit")
    package = types.ModuleType("runner_b2_exec_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_b2_exec_unit"] = package
    foundation = types.ModuleType("runner_b2_exec_unit.foundation")
    foundation.REPO = repo_root
    foundation.JOBS = repo_root / "adapters" / "colab" / "jobs"
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", REPO / "env.py")
    foundation.env = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(foundation.env)
    foundation.colab = colab
    foundation.lease = StubLease()
    foundation.mirror = lambda op: None
    foundation.now = lambda: STARTED
    foundation.json_object_from_output = _json_object_from_output
    foundation.transfer = types.SimpleNamespace(
        chunked_upload=lambda *a, **k: {"ok": True}, HEALTH_FAILURE_CLUSTER=2)
    sys.modules["runner_b2_exec_unit.foundation"] = foundation
    saves = []

    def save_record(rec):
        saves.append(json.loads(json.dumps(rec)))

    for leaf, attrs in (
        ("launch", {
            "UPLOAD_CHUNK_THRESHOLD_BYTES": 50 * 1024 * 1024,
            "build_launch_stamp": lambda remote_script, remote_out, job_args, run_id, results=None, rendezvous=None: "STAMP",
            "drive_branch_window": lambda *a, **k: None,
            "ensure_run_dir": lambda session, run_id, **k: None,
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
            "read_reader": lambda session, reader, timeout: ({"job_pids": [4321]}, None),
            "register_poll_failure": lambda *a, **k: "ok",
            "write_reader": lambda run_id, remote_out, outputs: "reader",
        }),
        ("records", {
            "mark_terminal": lambda rec, state, **kw: rec.update(state=state),
            "save_record": save_record,
            "save_collector_evidence": lambda rec, caller=None: (save_record(rec), rec)[1],
            "stamp_evidence": lambda rec, leg, **kw: rec.update(evidence_leg=leg),
            "stamp_collector": lambda rec, caller: None,
            "stamp_consumption": lambda rec, note, **kw: False,
        }),
        ("warnings", {"name_warnings": lambda *a: None}),
    ):
        stub = types.ModuleType(f"runner_b2_exec_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_b2_exec_unit.{leaf}"] = stub
    execute_mod = load_module("runner_b2_exec_unit.execute", REPO / "sync" / "runner" / "execute.py", register=True)
    return execute_mod, saves


def _execute_ctx(tmp_path, share, seed_ctx=None):
    repo_root = tmp_path / "repo"
    (repo_root / "var").mkdir(parents=True, exist_ok=True)
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "payload.py").write_text("print('hi')\n")
    (job_dir / "data.bin").write_bytes(b"data")
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": ["data.bin"], "outputs": [], "args": [], "timeout": 60}
    rec = {"run_id": "b2-job-20261201T000000Z", "job": "b2-job", "state": "starting",
           "transport": {}, "share": share, "caller": "test-caller", "bundle_seed": {}}
    ctx = {"job_name": "b2-job", "job": job, "run_id": rec["run_id"], "rec": rec,
           "session": SESSION, "shape": {}, "seed_ctx": seed_ctx, "branch_ctx": None,
           "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
           "detach_flag": True, "use_lease": True}
    return repo_root, ctx, rec


def test_launch_stamps_uploads_and_carries_gate_workers(tmp_path, capsys):
    """One confirmed detached launch: the record's uploads
    are the window's shipped basenames in shipped order
    """
    colab = FakeColab()
    repo_root, ctx, _rec = _execute_ctx(
        tmp_path, {"workers": 3, "basis": "state", "free_fraction": 0.75})
    execute_mod, saves = load_execute(repo_root, colab)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    final = saves[-1]
    assert final["uploads"] == ["data.bin"]
    assert final["share"]["workers"] == 3
    assert len(colab.launcher_envs) == 1
    assert colab.launcher_envs[0]["VENUE_STAMP"] == "STAMP"
    assert colab.launcher_envs[0]["VENUE_GATE_WORKERS"] == "3"


def test_no_gate_workers_when_the_surface_did_not_size_the_share(tmp_path, capsys):
    """A share recorded without a state sizing (basis
    "no-state") stamps nothing into the environment —
    """
    colab = FakeColab()
    repo_root, ctx, _rec = _execute_ctx(
        tmp_path, {"workers": None, "basis": "no-state", "free_fraction": None})
    execute_mod, saves = load_execute(repo_root, colab)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert saves[-1]["uploads"] == ["data.bin"]
    assert "VENUE_GATE_WORKERS" not in colab.launcher_envs[0]


def test_seed_window_uploads_extend_the_stamp(tmp_path, capsys):
    """A seeded launch's stamp carries the seed window's
    files after the script and the manifest upload, in
    """
    colab = FakeColab()
    seed_ctx = {"bundle_path": tmp_path / "bundle.tar",
                "manifest": {"tree": "tree123"}, "dest": "dest", "clone_url": "unused"}
    repo_root, ctx, _rec = _execute_ctx(
        tmp_path, {"workers": None, "basis": "no-state", "free_fraction": None},
        seed_ctx=seed_ctx)
    execute_mod, saves = load_execute(repo_root, colab)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert saves[-1]["uploads"] == [
        "data.bin", "bundle.tar", "bundle.tar.manifest.json",
        "apply_bundle_remote.py", "argv.py"]

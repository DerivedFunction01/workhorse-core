"""Batch D: the Colab entry's parity ports (venue parity
census rows 1.8, 1.9, 1.10) plus the launch window's staged
uploads.

- Union dispatch (1.8): a Colab-tree union job validates
  through the local form's own payload rule, stages the
  generated constituents file (the payload plus the
  dispatching checkout's clone source) into the launch
  window's extra uploads, and stamps the constituents on
  the record as a local birth does. The collision and
  empty-origin refusals fire in the local shapes
  (local_union's own texts).
- Envelope (1.9): the shared composition
  (envelope_dispatch) accepts Colab constituents and the
  Colab launch leg (colab_envelope) births the one envelope
  record — venue "colab", constituents in order, the
  heartbeat declaration stamped — and hands the window a
  wrapper payload that drives the constituents in order.
  A mixed-venue envelope refuses in the composition's
  existing shape.
- Sealed jobs (1.10): a Colab-tree job standing in the
  sealed register opens in memory at dispatch through the
  shared leaf (local_seal.open_for_dispatch) and its opened
  bytes ship through the window in place of the on-disk
  script; the record stamps "sealed". A plaintext standing
  beside the register refuses, as does a hash mismatch.

The dispatch pins drive dispatch.launch against a stub
foundation with the real records / claims / manifest /
venue_actuate leaves and a stubbed acquire + execute (the
Batch B fixture form); the execute pins drive
execute.execute with stubbed launch / reader / pull leaves
and capture what the window ships. The daemonize pins
drive the pre-claim (claims.spawn_daemon, the standing
fire form) over the same forms: it settles the union and
sealed resolutions on the same evidence the attached
pass does — the invocation's union tokens, the sealed
register — while a plain manifest's pre-claim verdicts
stay the canonical resolution's.
"""

import importlib.util
import json
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package, load_module  # noqa: E402

STARTED = "2026-12-01T07:18:21+00:00"
SESSION = "bd-session"
JOB = "bd-job"
SHA_A = "a" * 40
SHA_B = "b" * 40


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class StubLease:
    """The lease seams the dispatch paths consult: shape /
    caller resolution, the config's lease switch, the shape
    catalog, and the job touch."""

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

    def touch_job(self, repo, run_id, session=None):
        pass

    def finish_job(self, repo, run_id, session=None):
        pass

    def append_launch_outcome(self, repo, session, kind, ok, detail):
        pass


def load_dispatch(repo_root: Path, execute_calls: list, session: str = SESSION):
    """dispatch + its real records / claims / entry /
    manifest / venue_actuate leaves under a stub package
    (the Batch B form). The execute stub also captures, at
    call time, the staged payload of a grouped envelope:
    the wrapper text and the extra uploads' bytes, which
    the leg's staging cleanup removes after the window
    returns."""
    package = types.ModuleType("runner_bd_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_bd_unit"] = package
    foundation = types.ModuleType("runner_bd_unit.foundation")
    foundation.REPO = repo_root
    foundation.RUNS = repo_root / "results" / "runs"
    foundation.JOBS = repo_root / "adapters" / "colab" / "jobs"
    foundation.LOCAL_JOBS = repo_root / "adapters" / "local" / "jobs"
    foundation.TOKEN = repo_root / "token"
    foundation.VENUE = "colab"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "usage", "")
    foundation.colab_bin = lambda: "/stub/bin/colab"
    foundation.boot_id = lambda: "bd-boot"
    foundation.lease = StubLease()
    foundation.mirror = lambda op: None
    # The real foundation binds the real registry module
    # (foundation.repo_registry = _load.sync("repo_registry"));
    # the stub binds the same module, loaded by path — a None
    # here reads as an unreadable registry at the fire legs.
    foundation.repo_registry = load_module(
        "repo_registry_bd", REPO / "sync" / "repo_registry.py")
    sys.modules["runner_bd_unit.foundation"] = foundation

    def acquire_session(rec, shape_id, caller, pin_session, window_floor_s, resume):
        return {"action": "adopted", "record": {"session": session}}

    def execute(ctx):
        capture = {"ctx": ctx}
        job = ctx["job"]
        manifest_dir = job.get("manifest_dir")
        if manifest_dir and (Path(manifest_dir) / "wrapper.py").exists():
            capture["wrapper"] = (Path(manifest_dir) / "wrapper.py").read_text()
        capture["extra_bytes"] = {
            dest: Path(src).read_bytes() for src, dest in ctx.get("extra_uploads") or []
        }
        execute_calls.append(capture)
        return 0

    def close_launch_failure(rec, error, leg):
        # The real helper's semantics over this harness's
        # real records leaf, resolved at call time (the
        # stub registers before records loads): the record
        # closes failed through mark_terminal and stamps
        # its consumption in the same act — the dispatch's
        # error return to its launching caller is the
        # delivery.
        records = sys.modules["runner_bd_unit.records"]
        records.mark_terminal(rec, "failed", error=error)
        records.stamp_consumption(
            rec,
            f"closed by venue-runner: launch failure delivered to caller "
            f"{rec.get('caller')} at dispatch; no payload ran "
            f"(outcome_class {rec.get('outcome_class') or 'launch'}; leg: {leg})",
            collector=rec.get("caller"))

    for leaf, attrs in (
        ("execute", {"execute": execute, "close_launch_failure": close_launch_failure}),
        ("launch", {"build_seed_ctx": lambda *a: (None, None), "orphan_notes": lambda *a: [], "transport_setup": lambda rec, job, seed_ctx: ({"kind": "bundle"}, None, None)}),
        ("pull", {"normalize_manifest_outputs": lambda job: None}),
        ("replace", {"acquire_session": acquire_session, "record_pin": lambda rec: None}),
    ):
        stub = types.ModuleType(f"runner_bd_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_bd_unit.{leaf}"] = stub
    for leaf in ("records", "manifest_shape", "venue_actuate", "entry_dispatch", "claims"):
        load_module(f"runner_bd_unit.{leaf}", REPO / "sync" / "runner" / f"{leaf}.py", register=True)
    return load_module("runner_bd_unit.dispatch", REPO / "sync" / "runner" / "dispatch.py", register=True)


def _launch(tmp_path, monkeypatch, execute_calls):
    repo_root = tmp_path / "repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    (repo_root / "token").write_text("x")
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(tmp_path / "var"))
    monkeypatch.delenv("VENUE_RUN_SESSION", raising=False)
    monkeypatch.delenv("VENUE_CALLER", raising=False)
    monkeypatch.delenv("VENUE_RUN_DAEMON_CHILD", raising=False)
    dispatch = load_dispatch(repo_root, execute_calls)
    return dispatch, repo_root


def _plant_job(repo_root: Path, name: str = JOB, manifest_over: dict | None = None, files: dict | None = None):
    job_dir = repo_root / "adapters" / "colab" / "jobs" / name
    job_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"name": name, "venue": "colab", "script": "run.py", "uploads": [],
                "shape": "cpu-highram", "timeout_s": 180, "footprint": {"workers": 1},
                "heartbeat": "hb.txt", "results": {"route": "pull"}}
    manifest.update(manifest_over or {})
    # A None override removes the key: an envelope
    # constituent plants with no results declaration (the
    # grouped form's results leg is not built — a results
    # declaration rides a solo fire only).
    for key, value in (manifest_over or {}).items():
        if value is None:
            manifest.pop(key, None)
    (job_dir / "job.json").write_text(json.dumps(manifest))
    (job_dir / "run.py").write_text("print('hi')\n")
    for fname, data in (files or {}).items():
        (job_dir / fname).write_bytes(data if isinstance(data, bytes) else data.encode())
    return job_dir


def _records(repo_root: Path) -> list:
    runs = repo_root / "results" / "runs"
    if not runs.is_dir():
        return []
    return [json.loads(p.read_text()) for p in sorted(runs.glob("*.json"))]


def _only_record(repo_root: Path) -> dict:
    records = _records(repo_root)
    assert len(records) == 1, records
    return records[0]


# --- (1) union dispatch on Colab ---


def test_colab_union_stages_constituents_and_stamps_the_record(tmp_path, monkeypatch):
    """A union fire on a Colab-tree job: the constituents
    payload (constituents in order, the check paths, the
    clone source) stages as the window's one extra upload
    under its generated name, and the record carries the
    constituents stamp a local birth carries."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root)
    monkeypatch.setattr(dispatch, "clone_src", lambda repo: "https://example.invalid/repo.git")
    rc = dispatch.launch([JOB, "--union", f"feat-a={SHA_A}", "--union", f"feat-b={SHA_B}",
                          "--check-path", "pipeline/venue", "--detach"])
    assert rc == 0
    assert len(execute_calls) == 1
    ctx = execute_calls[0]["ctx"]
    extra = ctx["extra_uploads"]
    assert [(dest) for _src, dest in extra] == ["constituents.json"]
    staged = json.loads(Path(extra[0][0]).read_text())
    assert staged["constituents"] == [{"branch": "feat-a", "sha": SHA_A},
                                      {"branch": "feat-b", "sha": SHA_B}]
    assert staged["check_paths"] == ["pipeline/venue"]
    assert staged["clone_src"] == "https://example.invalid/repo.git"
    rec = _only_record(repo_root)
    assert rec["constituents"] == [{"branch": "feat-a", "sha": SHA_A},
                                   {"branch": "feat-b", "sha": SHA_B}]
    assert rec["venue"] == "colab"


def test_colab_union_empty_origin_refuses_in_the_local_shape(tmp_path, monkeypatch, capsys):
    """The tmp repo is no git checkout: its origin reads
    empty and the staging refuses with the local form's
    own text, before any record birth or launch."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root)
    rc = dispatch.launch([JOB, "--union", f"feat-a={SHA_A}", "--union", f"feat-b={SHA_B}",
                          "--check-path", "pipeline/venue"])
    assert rc == 2
    assert "union dispatch needs the dispatching checkout's origin" in capsys.readouterr().err
    assert execute_calls == []
    assert _records(repo_root) == []


def test_colab_union_collision_refuses_in_the_local_shape(tmp_path, monkeypatch, capsys):
    """A manifest upload already claiming the generated
    file's basename refuses with local_union's collision
    text, before any record birth."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root, manifest_over={"uploads": ["constituents.json"]},
               files={"constituents.json": b"{}"})
    monkeypatch.setattr(dispatch, "clone_src", lambda repo: "https://example.invalid/repo.git")
    rc = dispatch.launch([JOB, "--union", f"feat-a={SHA_A}", "--union", f"feat-b={SHA_B}",
                          "--check-path", "pipeline/venue"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "declared upload constituents.json collides with the generated union file" in err
    assert execute_calls == []
    assert _records(repo_root) == []


def test_colab_union_validation_and_resume_refusals(tmp_path, monkeypatch, capsys):
    """The payload rule and the resume rule refuse in the
    local shapes: fewer than two constituents, and a union
    riding a resume."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root)
    rc = dispatch.launch([JOB, "--union", f"feat-a={SHA_A}", "--check-path", "pipeline/venue"])
    assert rc == 2
    assert "at least two --union BRANCH=SHA constituents" in capsys.readouterr().err
    rc = dispatch.launch([JOB, "--union", f"feat-a={SHA_A}", "--union", f"feat-b={SHA_B}",
                          "--check-path", "pipeline/venue", "--resume", "bd-job-20261201T000000Z"])
    assert rc == 2
    assert "--union does not ride a resume dispatch" in capsys.readouterr().err
    assert execute_calls == []
    assert _records(repo_root) == []


# --- (2) envelope on Colab ---

ENVELOPE_SPEC = {
    "shape": "cpu-highram",
    "venue": "colab",
    "capacity": {"cores": 4, "pids": 1024},
    "jobs": ["job-a", "job-b"],
    "heartbeat": "hb.txt",
    "heartbeat_max_age_s": 1200,
}


def _plant_envelope(repo_root: Path, spec: dict, job_b_over: dict | None = None):
    jobs = repo_root / "adapters" / "colab" / "jobs"
    _plant_job(repo_root, "job-a", manifest_over={"uploads": ["data.txt"], "args": ["/content/data.txt"], "results": None},
               files={"data.txt": b"payload-a"})
    _plant_job(repo_root, "job-b", manifest_over={"results": None, **(job_b_over or {})})
    env_dir = jobs / "test-env"
    env_dir.mkdir(parents=True, exist_ok=True)
    (env_dir / "envelope.json").write_text(json.dumps(spec))


def test_colab_envelope_composes_births_and_drives_in_order(tmp_path, monkeypatch):
    """The grouped launch: one envelope record (venue
    "colab", constituents in declaration order with their
    division stamps, the budget and the heartbeat
    declaration), and one window whose payload is the
    generated wrapper — the constituents' files staged
    under their per-job subdirs, the wrapper driving them
    in order."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_envelope(repo_root, ENVELOPE_SPEC)
    rc = dispatch.launch(["--envelope", "test-env", "--detach"])
    assert rc == 0
    assert len(execute_calls) == 1
    capture = execute_calls[0]
    ctx = capture["ctx"]
    assert ctx["job"]["script"] == "wrapper.py"
    assert ctx["detach_flag"] is True
    assert [dest for _src, dest in ctx["extra_uploads"]] == [
        "job-a/run.py", "job-a/data.txt", "job-b/run.py"]
    assert capture["extra_bytes"]["job-a/run.py"] == b"print('hi')\n"
    assert capture["extra_bytes"]["job-a/data.txt"] == b"payload-a"
    wrapper = capture["wrapper"]
    assert wrapper.index("job-a") < wrapper.index("job-b")
    assert "envelope_code" in wrapper
    rec = _only_record(repo_root)
    assert rec["venue"] == "colab"
    assert rec["envelope"] is True
    assert rec["birth_form"] == "envelope"
    assert isinstance(rec["birth_pid"], int)
    assert rec["job"] == "test-env"
    assert [c["job"] for c in rec["constituents"]] == ["job-a", "job-b"]
    assert rec["constituents"][0]["thread_share"] == 336
    assert rec["envelope_budget"] == 672
    assert rec["heartbeat"] == "hb.txt"
    assert rec["heartbeat_max_age_s"] == 1200
    # The leg's staging is this machine's copy only: it
    # drops when the window returns.
    assert not (repo_root / "var" / f"envelope-{rec['run_id']}").exists()


def test_colab_envelope_mixed_venue_refuses(tmp_path, monkeypatch, capsys):
    """A constituent naming the local venue inside a Colab
    envelope refuses in the composition's shape — an
    envelope is one launch on one venue — before any
    record birth or launch."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_envelope(repo_root, ENVELOPE_SPEC, job_b_over={"venue": "local"})
    rc = dispatch.launch(["--envelope", "test-env", "--detach"])
    assert rc == 2
    assert "is not the colab venue" in capsys.readouterr().err
    assert execute_calls == []
    assert _records(repo_root) == []


# --- (3) sealed jobs on Colab ---


def _sealed_module():
    spec = importlib.util.spec_from_file_location("venue_sealed_test", REPO / "sync" / "sealed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plant_sealed(repo_root: Path, name: str = "sealed-job", plaintext: bool = False, corrupt: bool = False):
    sealed = _sealed_module()
    job_dir = _plant_job(repo_root, name, manifest_over={"script": "run.py", "uploads": ["data.txt"]},
                         files={"data.txt": b"sealed-data"})
    script_bytes = b"print('sealed')\n"
    (job_dir / "run.py").write_bytes(script_bytes)
    key = sealed.load_key(repo_root) if (repo_root / "var").exists() else None
    if key is None:
        sealed.ensure_key(repo_root)
        key = sealed.load_key(repo_root)
    files = []
    for fname, data in (("run.py", script_bytes), ("data.txt", b"sealed-data")):
        blob = sealed.seal_bytes(key, data)
        if corrupt and fname == "run.py":
            blob = blob[:-1] + bytes([blob[-1] ^ 0xFF])
        (job_dir / f"{fname}.sealed").write_bytes(blob)
        files.append({"name": fname, "sha256": sealed.sha256_hex(data), "bytes": len(data)})
    if not plaintext:
        (job_dir / "run.py").unlink()
        (job_dir / "data.txt").unlink()
    register = {"jobs": [{"job": name, "sealed_at": STARTED, "evidence": "test", "files": files}]}
    sealed.save_register(repo_root, register)
    return script_bytes


def test_sealed_colab_dispatch_ships_opened_bytes_and_stamps_sealed(tmp_path, monkeypatch):
    """The dispatch opens the register's blobs in memory
    (hash-checked): the window's ctx carries the opened
    script bytes and the sealed upload's bytes, and the
    record stamps "sealed" as a local birth does. No
    plaintext stands in the job's tree."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    script_bytes = _plant_sealed(repo_root)
    rc = dispatch.launch(["sealed-job", "--detach"])
    assert rc == 0
    assert len(execute_calls) == 1
    ctx = execute_calls[0]["ctx"]
    assert ctx["script_bytes"] == script_bytes
    assert ctx["sealed_upload_bytes"] == {"data.txt": b"sealed-data"}
    rec = _only_record(repo_root)
    assert rec["sealed"] is True
    job_dir = repo_root / "adapters" / "colab" / "jobs" / "sealed-job"
    assert not (job_dir / "run.py").exists()
    assert not (job_dir / "data.txt").exists()


def test_sealed_script_declared_as_upload_ships_its_opened_bytes(tmp_path, monkeypatch):
    """The raceproof shape: a sealed job
    whose manifest declares the script itself among its
    uploads — the payload's run script invokes it from
    the run's upload directory. The dispatch's exclusion
    of the script name from the sealed upload bytes
    yielded unconditionally and starved the upload leg
    ("manifest upload missing locally: wrap.py" on a
    correctly sealed job): the exclusion now holds only
    where no declared upload names the script."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    sealed = _sealed_module()
    job_dir = _plant_job(repo_root, "sealed-script-job",
                         manifest_over={"script": "run.py", "uploads": ["run.py", "data.txt"]},
                         files={"data.txt": b"sealed-data"})
    script_bytes = b"print('sealed')\n"
    (job_dir / "run.py").write_bytes(script_bytes)
    sealed.ensure_key(repo_root)
    key = sealed.load_key(repo_root)
    files = []
    for fname, data in (("run.py", script_bytes), ("data.txt", b"sealed-data")):
        (job_dir / f"{fname}.sealed").write_bytes(sealed.seal_bytes(key, data))
        files.append({"name": fname, "sha256": sealed.sha256_hex(data), "bytes": len(data)})
    (job_dir / "run.py").unlink()
    (job_dir / "data.txt").unlink()
    register = {"jobs": [{"job": "sealed-script-job", "sealed_at": STARTED, "evidence": "test", "files": files}]}
    sealed.save_register(repo_root, register)
    rc = dispatch.launch(["sealed-script-job", "--detach"])
    assert rc == 0
    assert len(execute_calls) == 1
    ctx = execute_calls[0]["ctx"]
    assert ctx["script_bytes"] == script_bytes
    assert ctx["sealed_upload_bytes"] == {"run.py": script_bytes, "data.txt": b"sealed-data"}


def test_sealed_colab_plaintext_standing_refuses(tmp_path, monkeypatch, capsys):
    """Plaintext standing beside the register is the gate
    defect state: the shared leaf's refusal fires at
    dispatch, before any record birth or launch."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_sealed(repo_root, plaintext=True)
    rc = dispatch.launch(["sealed-job", "--detach"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "is sealed (sealed-register.json) but plaintext" in err
    assert "a sealed job is never dispatched from plaintext" in err
    assert execute_calls == []
    assert _records(repo_root) == []


def test_sealed_colab_corrupt_blob_refuses(tmp_path, monkeypatch, capsys):
    """A blob that no longer opens to the register's hash
    refuses at dispatch — the opened bytes are never
    shipped on a failed check."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_sealed(repo_root, corrupt=True)
    rc = dispatch.launch(["sealed-job", "--detach"])
    assert rc == 2
    assert execute_calls == []
    assert _records(repo_root) == []


# --- the launch window: extras, subdirs, sealed bytes ---


def load_execute(repo_root: Path, uploads: list, subdir_calls: list):
    package = types.ModuleType("runner_bd_exec_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_bd_exec_unit"] = package
    foundation = types.ModuleType("runner_bd_exec_unit.foundation")
    foundation.REPO = repo_root
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "root_pid=4321\nlaunched\n", "")
    foundation.lease = StubLease()
    foundation.mirror = lambda op: None
    foundation.now = lambda: STARTED
    foundation.json_object_from_output = _json_object_from_output
    foundation.transfer = types.SimpleNamespace(
        chunked_upload=lambda *a, **k: {"ok": True}, HEALTH_FAILURE_CLUSTER=2)
    sys.modules["runner_bd_exec_unit.foundation"] = foundation
    saves = []

    def save_record(rec):
        saves.append(json.loads(json.dumps(rec)))

    def save_collector_evidence(rec, caller=None):
        save_record(rec)
        return rec

    def upload_one(session, src, dest_name, tag, remote_dir=None, heartbeat=None, batch=None):
        uploads.append({"src_bytes": Path(src).read_bytes(), "dest": dest_name, "remote_dir": remote_dir})
        return None

    def ensure_run_subdirs(session, run_id, subdirs, heartbeat=None):
        subdir_calls.append((session, run_id, list(subdirs)))
        return None

    for leaf, attrs in (
        ("launch", {
            "UPLOAD_CHUNK_THRESHOLD_BYTES": 50 * 1024 * 1024,
            "build_launch_stamp": lambda remote_script, remote_out, job_args, run_id, results=None: "STAMP",
            "drive_branch_window": lambda *a, **k: None,
            "ensure_run_dir": lambda session, run_id, **k: None,
            "ensure_run_subdirs": ensure_run_subdirs,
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
            "save_collector_evidence": save_collector_evidence,
            "stamp_evidence": lambda rec, leg, **kw: rec.update(evidence_leg=leg),
            "stamp_collector": lambda rec, caller: None,
            "stamp_consumption": lambda rec, note, **kw: False,
        }),
        ("warnings", {"name_warnings": lambda *a: None}),
    ):
        stub = types.ModuleType(f"runner_bd_exec_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_bd_exec_unit.{leaf}"] = stub
    execute_mod = load_module("runner_bd_exec_unit.execute", REPO / "sync" / "runner" / "execute.py", register=True)
    return execute_mod, saves


def test_execute_ships_extras_subdirs_and_sealed_bytes(tmp_path, capsys):
    """One detached launch window: the sealed script and
    upload ship their OPENED bytes (not the on-disk files),
    the extra uploads ship under their dests with the
    per-job subdir created first, the uploads stamp carries
    every shipped name in order, the byte accounting sums
    what shipped, and no staged plaintext stands after."""
    repo_root = tmp_path / "repo"
    (repo_root / "var").mkdir(parents=True)
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True)
    (job_dir / "payload.py").write_bytes(b"on-disk-script")
    (job_dir / "data.bin").write_bytes(b"on-disk-data")
    union_file = tmp_path / "constituents.json"
    union_file.write_bytes(b"union-bytes")
    job_a_file = tmp_path / "job-a-run.py"
    job_a_file.write_bytes(b"job-a-script")
    run_id = "bd-job-20261201T000000Z"
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": ["data.bin"], "outputs": [], "args": [], "timeout_s": 60}
    rec = {"run_id": run_id, "job": "bd-job", "state": "starting",
           "transport": {}, "caller": "test-caller"}
    ctx = {"job_name": "bd-job", "job": job, "run_id": run_id, "rec": rec,
           "session": SESSION, "shape": {}, "seed_ctx": None, "branch_ctx": None,
           "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
           "detach_flag": True, "use_lease": True,
           "script_bytes": b"opened-script",
           "sealed_upload_bytes": {"data.bin": b"opened-data"},
           "extra_uploads": [(union_file, "constituents.json"), (job_a_file, "job-a/run.py")]}
    uploads, subdir_calls = [], []
    execute_mod, saves = load_execute(repo_root, uploads, subdir_calls)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    by_dest = {u["dest"]: u for u in uploads}
    assert by_dest[f"runs/{run_id}/payload.py"]["src_bytes"] == b"opened-script"
    assert by_dest["data.bin"]["src_bytes"] == b"opened-data"
    assert by_dest["constituents.json"]["src_bytes"] == b"union-bytes"
    assert by_dest["job-a/run.py"]["src_bytes"] == b"job-a-script"
    assert by_dest["job-a/run.py"]["remote_dir"] == f"runs/{run_id}"
    assert subdir_calls == [(SESSION, run_id, ["job-a"])]
    final = saves[-1]
    assert final["uploads"] == ["data.bin", "constituents.json", "job-a/run.py"]
    assert final["transport"]["bytes_moved"] == (
        len(b"opened-script") + len(b"opened-data") + len(b"union-bytes") + len(b"job-a-script"))
    staged = repo_root / "var" / f"staged-{run_id}"
    assert not (staged / "payload.py").exists()
    assert not (staged / "data.bin").exists()


# --- launch: the run-subdir create ---


class _ScriptedColab:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.exec_calls = 0

    def __call__(self, *argv, timeout=None):
        assert argv[0] == "exec", argv
        self.exec_calls += 1
        return self.outcomes.pop(0)


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


def load_launch(tmp_path, colab):
    evict_package("runner_bd_launch_unit")
    package = types.ModuleType("runner_bd_launch_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_bd_launch_unit"] = package
    foundation = types.ModuleType("runner_bd_launch_unit.foundation")
    foundation.REPO = tmp_path
    foundation.PLATFORM_ARGV = tmp_path / "argv.py"
    foundation.colab = colab
    foundation.json_object_from_output = _json_object_from_output
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda repo, session, stage, ok, detail="": None)
    foundation.transfer = types.SimpleNamespace(chunked_upload=lambda *a, **k: {"ok": True})
    sys.modules["runner_bd_launch_unit.foundation"] = foundation
    return load_module(
        "runner_bd_launch_unit.launch", REPO / "sync" / "runner" / "launch.py", register=True)


def test_ensure_run_subdirs_creates_every_subdir_in_one_exec(tmp_path, monkeypatch):
    """The grouped envelope's per-job dirs are created by
    the run dir's own discipline generalized: one exec,
    every subdir in the one script, idempotent."""
    monkeypatch.setenv("VENUE_RUN_DIR_BACKOFF_S", "0")
    colab = _ScriptedColab([subprocess.CompletedProcess([], 0, '{"ok": true}\n', "")])
    launch = load_launch(tmp_path, colab)
    assert launch.ensure_run_subdirs("sess", "run-9", ["job-a", "job-b"]) is None
    assert colab.exec_calls == 1
    script_text = (tmp_path / "var" / "run-subdirs-run-9.py").read_text()
    assert "runs/run-9/job-a" in script_text
    assert "runs/run-9/job-b" in script_text
    assert "exist_ok=True" in script_text
    colab2 = _ScriptedColab([subprocess.CompletedProcess([], 1, "", "PermissionError: denied\n")])
    launch2 = load_launch(tmp_path, colab2)
    err = launch2.ensure_run_subdirs("sess", "run-9", ["job-a"])
    assert err is not None and "runs/run-9/job-a" in err and "failed (rc 1)" in err
    assert colab2.exec_calls == 1


# --- (4) the daemonize pre-claim over the grouped/sealed forms ---
#
# The pre-claim (claims.spawn_daemon) validates the manifest
# before it claims, through the same pass the attached flow
# runs. The grouped (union) and sealed forms resolve their
# declared files manifest-locally at that pass (the re-base
# above); a pre-claim validating on the canonical resolution
# alone refused a daemonized fire of either form with the
# script-presence text, over files standing beside the
# manifest, before the child could reach the attached pass.
# These pins drive dispatch.launch's daemonize branch with
# the child's spawn faked at claims.subprocess (the
# daemonize-resolution form): the sealed and union fires
# claim and spawn, and a plain fire's pre-claim verdicts —
# the pass and the refusal — are the canonical ones,
# unchanged.

FAKE_PID = 424242


class _FakeProc:
    pid = FAKE_PID


def _daemonize(dispatch, monkeypatch, args):
    """Run the daemonize branch over args with the daemon
    child's spawn faked; returns (exit code, popen argv
    list). The claims leaf is the one load_dispatch loaded
    into the stub package."""
    claims = sys.modules["runner_bd_unit.claims"]
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append(argv)
        return _FakeProc()

    fake_subprocess = types.SimpleNamespace(
        Popen=fake_popen, STDOUT=subprocess.STDOUT, DEVNULL=subprocess.DEVNULL)
    monkeypatch.setattr(claims, "subprocess", fake_subprocess)
    rc = dispatch.launch([*args, "--daemonize"])
    return rc, calls


def test_sealed_colab_daemonize_passes_the_pre_claim(tmp_path, monkeypatch, capsys):
    """A daemonized sealed fire: the pre-claim reads the
    register, re-bases, and finds the script's blob beside
    the manifest — the claim lands (venue colab, the fake
    child's pid stamped) and the child spawns. Before the
    cure this refused at the pre-claim with the
    script-presence text and claimed nothing."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_sealed(repo_root)
    rc, calls = _daemonize(dispatch, monkeypatch, ["sealed-job"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "daemonized"
    rec = _only_record(repo_root)
    assert rec["run_id"] == out["run_id"]
    assert rec["state"] == "claiming"
    assert rec["venue"] == "colab"
    assert rec["daemon_child_pid"] == FAKE_PID
    assert len(calls) == 1
    assert execute_calls == []


def test_colab_union_daemonize_passes_the_pre_claim(tmp_path, monkeypatch, capsys):
    """A daemonized union fire: the invocation's own
    --union tokens are the pre-claim's evidence of the
    form — it re-bases on them and the job's beside-manifest
    script satisfies presence, so the claim lands and the
    child spawns with the union flags riding its argv."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root)
    rc, calls = _daemonize(dispatch, monkeypatch, [
        JOB, "--union", f"feat-a={SHA_A}", "--union", f"feat-b={SHA_B}",
        "--check-path", "pipeline/venue"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "daemonized"
    rec = _only_record(repo_root)
    assert rec["state"] == "claiming"
    assert rec["venue"] == "colab"
    assert len(calls) == 1
    assert "--union" in calls[0]
    assert execute_calls == []


def test_plain_colab_daemonize_pre_claim_unchanged(tmp_path, monkeypatch, capsys):
    """The plain half, passing: a production-form Colab
    manifest (its script named venue-root-relative, the
    file beside the manifest) daemonizes through the
    pre-claim exactly as before — no register entry, no
    union tokens, no re-base, the canonical resolution
    carries it."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root, "plain-job",
               manifest_over={"script": "adapters/colab/jobs/plain-job/run.py"})
    rc, calls = _daemonize(dispatch, monkeypatch, ["plain-job"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "daemonized"
    rec = _only_record(repo_root)
    assert rec["state"] == "claiming"
    assert rec["venue"] == "colab"
    assert len(calls) == 1
    assert execute_calls == []


def test_plain_colab_daemonize_missing_script_refuses_as_before(tmp_path, monkeypatch, capsys):
    """The plain half, refusing: a declared script that
    stands nowhere refuses at the pre-claim in the
    canonical text, with no claim written and no child
    spawned — the cure for the grouped/sealed forms does
    not soften a plain manifest's presence verdict."""
    dispatch, repo_root = _launch(tmp_path, monkeypatch, [])
    job_dir = _plant_job(repo_root, "ghost-job",
                         manifest_over={"script": "adapters/colab/jobs/ghost-job/run.py"})
    (job_dir / "run.py").unlink()
    rc, calls = _daemonize(dispatch, monkeypatch, ["ghost-job"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "daemonize pre-claim failed" in err
    assert "manifest script not found" in err
    assert calls == []
    assert _records(repo_root) == []

import importlib.util
"""The launch beat guard (the daemon-death cure): the
launch window's periodic witness writes — its heartbeat
restamp and the phase / progress / annotation stamps —
ride the unified writer through the /ops service, and a
transient service window (a serve restart, an occupied
route) raised the writer's WriterError out of the beat
and killed the launch daemon mid-window, in the upload
phase with no payload byte moved.

Pins: the guard's classification (only the /ops
client's two transport faces are transient — a refusal,
a verify failure, and a server-side io_error answer
propagate unchanged); the bounded in-beat retry (a
write failed across the bound stamps the record's
beat_failure face and the window continues — no spin,
no death); the face's clearing on the next successful
witness write; and, driven through execute over the
upload window's standing stub harness, the window
surviving a beat that exhausts its bound while its
load-bearing state=running save, failing on the same
transient face, still fails the launch exactly as
before the cure.
"""

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package as _evict_package  # noqa: E402
from module_loader import load_module  # noqa: E402

STARTED = "2026-12-02T00:00:00+00:00"
SESSION = "beat-session"
UNREACHABLE = "ops server unreachable — nothing was performed"
LOST = (
    "ops request sent but its response was lost — the "
    "outcome is unknown and the op may have performed; "
    "verify before repeating"
)


class FakeWriterError(Exception):
    """The platform writer's error contract (a name from
    its closed table, a detail), in the suite's own
    shape — the guard classifies by this face, never by
    class identity."""

    def __init__(self, name, detail=""):
        super().__init__(detail or name)
        self.name = name
        self.detail = detail or name


def _transient(detail=UNREACHABLE):
    return FakeWriterError("io_error", detail)


class ScriptedSave:
    """A record save over a scripted outcome queue: an
    exception outcome raises, anything else succeeds;
    an empty queue succeeds. Every call's handed-over
    record is snapshotted, raised or not — the bytes
    the writer was asked to land."""

    def __init__(self, outcomes=()):
        self.outcomes = list(outcomes)
        self.snapshots = []

    def __call__(self, rec):
        self.snapshots.append(json.loads(json.dumps(rec)))
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome


def _json_object_from_output(text):
    """The foundation's JSON-object read in miniature:
    the last line of the output that opens an object,
    parsed; no such line is a ValueError."""
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


def load_beat():
    _evict_package("runner_beat_unit")
    package = types.ModuleType("runner_beat_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_beat_unit"] = package
    foundation = types.ModuleType("runner_beat_unit.foundation")
    foundation.now = lambda: STARTED
    sys.modules["runner_beat_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    return load_module(
        "runner_beat_unit.beat", REPO / "sync" / "runner" / "beat.py", register=True
    )


def _beat(rec, save, logs):
    beat_mod = load_beat()
    return beat_mod.LaunchBeat(rec, save, lambda r, note: logs.append(note))


# --- the guard's classification and bound, at the leaf ---


def test_beat_rides_out_a_lost_response_and_clears(monkeypatch):
    monkeypatch.setenv("VENUE_BEAT_ATTEMPTS", "2")
    monkeypatch.setenv("VENUE_BEAT_RETRY_S", "0")
    rec = {"run_id": "beat-job-20261202T000000Z", "state": "starting"}
    logs = []
    save = ScriptedSave([_transient(LOST), None])
    beat = _beat(rec, save, logs)
    beat()
    # The lost response was retried inside the beat and
    # the retry landed: two save calls, the stamp
    # restamped, no failure face, nothing logged.
    assert len(save.snapshots) == 2
    assert rec["launch_window_at"] == STARTED
    assert "beat_failure" not in rec
    assert logs == []


def test_beat_bound_is_bounded_and_the_face_stands(monkeypatch):
    monkeypatch.setenv("VENUE_BEAT_ATTEMPTS", "2")
    monkeypatch.setenv("VENUE_BEAT_RETRY_S", "0")
    rec = {"run_id": "beat-job-20261202T000100Z", "state": "starting"}
    logs = []
    save = ScriptedSave([_transient()] * 8)
    beat = _beat(rec, save, logs)
    beat()
    beat()
    # Each beat costs exactly its bound — no spin — and
    # returns: the window continues on a stale face.
    assert len(save.snapshots) == 4
    assert rec["beat_failure"]["failures"] == 2
    assert rec["beat_failure"]["at"] == STARTED
    assert "ops server unreachable" in rec["beat_failure"]["error"]
    assert len(logs) == 2
    # The next successful witness write clears the face
    # and the count.
    save.outcomes = [None]
    beat.witness_save()
    assert "beat_failure" not in rec


def test_nontransient_writer_faces_propagate(monkeypatch):
    monkeypatch.setenv("VENUE_BEAT_ATTEMPTS", "2")
    monkeypatch.setenv("VENUE_BEAT_RETRY_S", "0")
    for err in (
        FakeWriterError("outside_scope", "path resolves outside the workspace"),
        FakeWriterError("verify_failed", "read-back mismatch"),
        FakeWriterError("io_error", "[Errno 28] No space left on device"),
    ):
        rec = {"run_id": "beat-job-20261202T000200Z", "state": "starting"}
        save = ScriptedSave([err])
        beat = _beat(rec, save, [])
        with pytest.raises(FakeWriterError) as caught:
            beat()
        # The same error, raised on the first attempt:
        # a real failure is neither retried nor swallowed.
        assert caught.value is err
        assert len(save.snapshots) == 1
        assert "beat_failure" not in rec


# --- the window itself, over the standing stub harness ---


class _StubLease:
    def __init__(self):
        self.finished = []

    def append_launch_outcome(self, *a):
        pass

    def finish_job(self, repo, run_id):
        self.finished.append(run_id)


def load_execute(repo_root: Path, save):
    _evict_package("runner_beat_exec_unit")
    package = types.ModuleType("runner_beat_exec_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_beat_exec_unit"] = package
    lease = _StubLease()
    foundation = types.ModuleType("runner_beat_exec_unit.foundation")
    foundation.REPO = repo_root
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(
        a, 0, "root_pid=4321\nlaunched\n", ""
    )
    foundation.lease = lease
    foundation.mirror = lambda op: None
    foundation.now = lambda: STARTED
    foundation.json_object_from_output = _json_object_from_output
    foundation.transfer = types.SimpleNamespace(
        chunked_upload=lambda *a, **k: {"ok": True}, HEALTH_FAILURE_CLUSTER=2)
    sys.modules["runner_beat_exec_unit.foundation"] = foundation

    def upload_one(session, src, dest_name, tag, remote_dir=None, heartbeat=None, batch=None):
        if heartbeat is not None:
            heartbeat()
        return None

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
            "save_record": save,
            # The collector's evidence save in miniature: the
            # real one merges against the standing record and
            # saves through the same writer, returning the
            # record — here, the harness's own save.
            "save_collector_evidence": lambda rec, caller=None: (save(rec), rec)[1],
            "stamp_evidence": lambda rec, leg, **kw: rec.update(evidence_leg=leg),
            "stamp_collector": lambda rec, caller: None,
            "stamp_consumption": lambda rec, note, **kw: False,
        }),
        ("warnings", {"name_warnings": lambda *a: None}),
    ):
        stub = types.ModuleType(f"runner_beat_exec_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_beat_exec_unit.{leaf}"] = stub
    execute_mod = load_module(
        "runner_beat_exec_unit.execute", REPO / "sync" / "runner" / "execute.py", register=True)
    return execute_mod, lease


def _drive(tmp_path, save):
    repo_root = tmp_path / "repo"
    (repo_root / "var").mkdir(parents=True)
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True)
    (job_dir / "payload.py").write_bytes(b"script-bytes")
    run_id = "beat-job-20261202T000300Z"
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": [], "outputs": [], "args": [], "timeout_s": 60}
    rec = {"run_id": run_id, "job": "beat-job", "state": "starting",
           "transport": {"kind": "bundle", "bytes_moved": 0}, "caller": "test-caller"}
    ctx = {"job_name": "beat-job", "job": job, "run_id": run_id, "rec": rec,
           "session": SESSION, "shape": {}, "seed_ctx": None, "branch_ctx": None,
           "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
           "detach_flag": True, "use_lease": True}
    execute_mod, lease = load_execute(repo_root, save)
    return execute_mod, lease, ctx, rec


def test_window_survives_a_beat_that_exhausts_its_bound(
    tmp_path, capsys, monkeypatch
):
    """The specimen case: the beat inside the script
    upload meets the unreachable window on both of its
    bounded tries. Pre-cure the WriterError unwound the
    launch and the daemon died in the upload phase;
    here the window completes its launch, the failure
    face rides exactly the one save that handed it over
    (the progress stamp that followed the dead beat),
    and no later save carries it."""
    monkeypatch.setenv("VENUE_BEAT_ATTEMPTS", "2")
    monkeypatch.setenv("VENUE_BEAT_RETRY_S", "0")
    save = ScriptedSave([None, _transient(), _transient()])
    execute_mod, _lease, ctx, rec = _drive(tmp_path, save)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    faced = [s for s in save.snapshots if "beat_failure" in s]
    assert len(faced) == 1
    assert faced[0]["beat_failure"]["failures"] == 1
    assert "ops server unreachable" in faced[0]["beat_failure"]["error"]
    assert "beat_failure" not in save.snapshots[-1]
    assert "beat_failure" not in rec
    # The beat still restamped ahead of the upload.
    assert save.snapshots[-1]["launch_window_at"] == STARTED


def test_load_bearing_save_failure_still_fails_the_launch(
    tmp_path, capsys, monkeypatch
):
    """The control: the state=running transition save
    is load-bearing and never rode the guard — failing
    it on the same transient face fails the launch
    exactly as before the cure (the error propagates
    out of execute, through the standing close-out)."""
    monkeypatch.setenv("VENUE_BEAT_ATTEMPTS", "2")
    monkeypatch.setenv("VENUE_BEAT_RETRY_S", "0")
    err = _transient()

    def save(rec):
        if rec.get("state") == "running":
            raise err

    execute_mod, lease, ctx, _rec = _drive(tmp_path, save)
    with pytest.raises(FakeWriterError) as caught:
        execute_mod.execute(ctx)
    capsys.readouterr()
    assert caught.value is err
    assert lease.finished == [ctx["run_id"]]

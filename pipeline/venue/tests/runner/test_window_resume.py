import importlib.util
"""Launch-window resume in place (stall packet item 4).

The pins: a resumed run re-enters its own upload window —
the run directory keyed by its run id — and skips the
legs the prior attempt already verified there, so the
re-fire lands as a delta instead of a full replay; the
evidence is the window's own (one probe walk of the run's
directory, every file's size and SHA-256, the verify
probe's model), read once at the window's first leg; a
leg is skipped only on an exact size-and-hash match; the
record carries the face (window_resume: the evidence
verdict and the skipped slots), and skipped legs move no
bytes twice. An unreadable or absent window falls back
to today's full form, named on the record, never a
launch failure. A fresh fire consults nothing: no
evidence read, no window_resume face, every leg shipped
exactly as before.

The leaf specimens drive window_resume against a scripted
colab; the execute specimens drive the window with the
leaf stubbed at its contract (the uwc harness's form), so
the wiring — which legs skip, what the accounting does —
is pinned where it lives.
"""

import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package, load_module  # noqa: E402

STARTED = "2026-12-02T00:00:00+00:00"
SESSION = "wr-session"


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- the leaf, against a scripted colab -------------------------------


class ScriptedColab:
    """Exec outcomes follow the script: ("stdout", text)
    returns text, ("timeout",) raises, ("fail", err)
    returns rc 1. Uploads are not this leaf's channel."""

    def __init__(self, script):
        self.script = list(script)
        self.exec_calls = 0

    def __call__(self, *argv, timeout=None):
        assert argv[0] == "exec", argv
        self.exec_calls += 1
        outcome = self.script.pop(0)
        if outcome[0] == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        if outcome[0] == "fail":
            return subprocess.CompletedProcess(argv, 1, "", outcome[1])
        if outcome[0] == "stdout":
            return subprocess.CompletedProcess(argv, 0, outcome[1], "")
        raise AssertionError(outcome)


def load_leaf(tmp_path, colab):
    evict_package("runner_wr_unit")
    package = types.ModuleType("runner_wr_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_wr_unit"] = package
    foundation = types.ModuleType("runner_wr_unit.foundation")
    foundation.REPO = tmp_path
    foundation.colab = colab
    foundation.json_object_from_output = _json_object_from_output
    foundation.now = lambda: STARTED
    foundation.transfer = types.SimpleNamespace(chunked_upload=lambda *a, **k: {"ok": True})
    sys.modules["runner_wr_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    return load_module(
        "runner_wr_unit.window_resume", REPO / "sync" / "runner" / "window_resume.py", register=True)


def test_read_window_evidence_parses_the_walk(tmp_path):
    files = {"runs/run-9/a.bin": {"size": 3, "sha256": "ab" * 32},
             "runs/run-9/sub/b.bin": {"size": 5, "sha256": "cd" * 32}}
    colab = ScriptedColab([("stdout", json.dumps({"window": True, "files": files}) + "\n")])
    leaf = load_leaf(tmp_path, colab)
    evidence = leaf.read_window_evidence("sess", "run-9")
    assert evidence == {"window": True, "files": files}
    assert colab.exec_calls == 1
    # The probe walks the run's own directory — the window
    # the resume re-enters — and hashes what stands there.
    probe = (tmp_path / "var" / "window-probe-run-9.py").read_text()
    assert "runs/run-9" in probe and "os.walk" in probe and "hashlib.sha256" in probe


def test_read_window_evidence_unreadable_reads_none(tmp_path):
    # A stall, a refusal, and noise are all the same face:
    # no evidence — the caller falls back to the full form.
    # The read never raises and never retries.
    for outcome in [("timeout",), ("fail", "boom"), ("stdout", "channel noise\n")]:
        colab = ScriptedColab([outcome])
        leaf = load_leaf(tmp_path, colab)
        assert leaf.read_window_evidence("sess", "run-9") is None
        assert colab.exec_calls == 1


def test_verified_slots_pure_compare():
    leaf = load_leaf(Path("/nonexistent-wr"), ScriptedColab([]))
    evidence = {"window": True, "files": {
        "runs/r/a": {"size": 3, "sha256": "aa"},
        "runs/r/b": {"size": 4, "sha256": "bb"},
        "runs/r/c": {"size": 5, "sha256": "cc"}}}
    expected = {"runs/r/a": (3, "aa"), "runs/r/b": (4, "XX"), "runs/r/d": (1, "dd")}
    # Exact match verifies; a size match with foreign
    # bytes does not; an absent slot does not.
    assert leaf.verified_slots(evidence, expected) == {"runs/r/a"}
    assert leaf.verified_slots(None, expected) == set()


class _Beat:
    def __init__(self):
        self.saves = 0

    def __call__(self):
        pass

    def witness_save(self):
        self.saves += 1


def _leaf_with_evidence(tmp_path, evidence):
    leaf = load_leaf(tmp_path, ScriptedColab([]))
    reads = []

    def fake_read(session, run_id, heartbeat=None):
        reads.append(run_id)
        return evidence

    leaf.read_window_evidence = fake_read
    return leaf, reads


def test_window_resume_skips_only_exact_matches(tmp_path):
    src = tmp_path / "a.bin"
    src.write_bytes(b"a" * 10)
    slot = "runs/run-9/a.bin"
    evidence = {"window": True, "files": {slot: {"size": 10, "sha256": _sha(b"a" * 10)}}}
    leaf, reads = _leaf_with_evidence(tmp_path, evidence)
    rec = {"run_id": "run-9", "transport": {"bytes_moved": 22}}
    beat = _Beat()
    logs = []
    face = leaf.WindowResume(rec, "sess", "run-9", beat, logs.append)
    assert face.skip_if_verified(slot, "a.bin", src) is True
    # The face is stamped, the slot named, the progress
    # stamp advanced with the bytes the prior attempt
    # already counted — unmoved by the skip.
    assert rec["window_resume"] == {"evidence": "read", "skipped": [slot]}
    assert rec["upload_progress"] == {"file": "a.bin", "bytes_moved": 22, "at": STARTED}
    assert logs and "already verified" in logs[0]
    # A size mismatch and a hash mismatch both ride the
    # standing upload; the evidence is read once for the
    # whole window, not per leg.
    big = tmp_path / "big.bin"
    big.write_bytes(b"b" * 11)
    assert face.skip_if_verified(slot, "big.bin", big) is False
    wrong = tmp_path / "wrong.bin"
    wrong.write_bytes(b"z" * 10)
    assert face.skip_if_verified(slot, "wrong.bin", wrong) is False
    assert face.skip_if_verified("runs/run-9/absent.bin", "absent.bin", src) is False
    assert reads == ["run-9"]


def test_window_resume_fallback_faces(tmp_path):
    src = tmp_path / "a.bin"
    src.write_bytes(b"a" * 10)
    slot = "runs/run-9/a.bin"
    # Unreadable evidence: the face names it and no leg
    # skips — the full form, never a failure.
    leaf, _reads = _leaf_with_evidence(tmp_path, None)
    rec = {"run_id": "run-9", "transport": {"bytes_moved": 0}}
    face = leaf.WindowResume(rec, "sess", "run-9", _Beat(), lambda note: None)
    assert face.skip_if_verified(slot, "a.bin", src) is False
    assert rec["window_resume"] == {"evidence": "unreadable", "skipped": []}
    # A window that does not stand: absent, the same form.
    leaf2, _reads2 = _leaf_with_evidence(tmp_path, {"window": False, "files": {}})
    rec2 = {"run_id": "run-9", "transport": {"bytes_moved": 0}}
    face2 = leaf2.WindowResume(rec2, "sess", "run-9", _Beat(), lambda note: None)
    assert face2.skip_if_verified(slot, "a.bin", src) is False
    assert rec2["window_resume"] == {"evidence": "absent", "skipped": []}


# --- execute's window, the leaf stubbed at its contract ---------------


class StubWindowResume:
    """The leaf's contract, scripted: the evidence is a
    {slot: (size, sha256)} map (or None for unreadable);
    a skip stamps the record exactly as the real face
    does. Constructions are recorded on the class so the
    fresh-fire pin can assert the face is never built."""

    constructed = []

    def __init__(self, rec, session, run_id, beat, log):
        StubWindowResume.constructed.append(run_id)
        self.rec = rec
        self.beat = beat
        self.log = log
        self._consulted = False

    def skip_if_verified(self, slot, name, src):
        if not self._consulted:
            self._consulted = True
            evidence = StubWindowResume.evidence
            face = "unreadable" if evidence is None else "read"
            self.rec["window_resume"] = {"evidence": face, "skipped": []}
            self.beat.witness_save()
        evidence = StubWindowResume.evidence
        if evidence is None:
            return False
        landed = evidence.get(slot)
        if landed is None:
            return False
        size, sha = landed
        if size != src.stat().st_size or sha != _sha(src.read_bytes()):
            return False
        self.rec["window_resume"]["skipped"].append(slot)
        self.rec["upload_progress"] = {
            "file": name,
            "bytes_moved": self.rec["transport"].get("bytes_moved", 0),
            "at": STARTED,
        }
        self.beat.witness_save()
        self.log(f"window resume: {name} already verified in the run's window — upload skipped")
        return True


def load_execute(repo_root: Path, calls: list):
    evict_package("runner_wr_exec_unit")
    package = types.ModuleType("runner_wr_exec_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_wr_exec_unit"] = package
    foundation = types.ModuleType("runner_wr_exec_unit.foundation")
    foundation.REPO = repo_root
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "root_pid=4321\nlaunched\n", "")
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda *a, **k: None, finish_job=lambda *a, **k: None)
    foundation.mirror = lambda op: None
    foundation.now = lambda: STARTED
    foundation.json_object_from_output = _json_object_from_output
    foundation.transfer = types.SimpleNamespace(
        chunked_upload=lambda *a, **k: {"ok": True}, HEALTH_FAILURE_CLUSTER=2)
    sys.modules["runner_wr_exec_unit.foundation"] = foundation
    saves = []

    def save_record(rec):
        saves.append(json.loads(json.dumps(rec)))

    def upload_one(session, src, dest_name, tag, remote_dir=None, heartbeat=None, batch=None):
        if heartbeat is not None:
            heartbeat()
        calls.append(dest_name)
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
        ("pull", {
            "finalize_run": lambda *a, **k: (0, {"state": "complete"}),
            "pull_outputs": lambda *a: None,
            "results_route": lambda *a, **k: None,
        }),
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
        ("window_resume", {"WindowResume": StubWindowResume}),
    ):
        stub = types.ModuleType(f"runner_wr_exec_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_wr_exec_unit.{leaf}"] = stub
    execute_mod = load_module(
        "runner_wr_exec_unit.execute", REPO / "sync" / "runner" / "execute.py", register=True)
    return execute_mod, saves


def _window_ctx(tmp_path, rec):
    repo_root = tmp_path / "repo"
    (repo_root / "var").mkdir(parents=True)
    job_dir = tmp_path / "job"
    job_dir.mkdir(parents=True)
    (job_dir / "payload.py").write_bytes(b"script-bytes")
    (job_dir / "a.bin").write_bytes(b"a" * 10)
    (job_dir / "b.bin").write_bytes(b"b" * 20)
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": ["a.bin", "b.bin"], "outputs": [], "args": [], "timeout_s": 60}
    return {"job_name": "wr-job", "job": job, "run_id": rec["run_id"], "rec": rec,
            "session": SESSION, "shape": {}, "seed_ctx": None, "branch_ctx": None,
            "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
            "detach_flag": True, "use_lease": True}


def _rec(run_id, **kw):
    rec = {"run_id": run_id, "job": "wr-job", "state": "starting",
           "transport": {"kind": "bundle", "bytes_moved": 0}, "caller": "test-caller"}
    rec.update(kw)
    return rec


def test_resumed_window_ships_only_the_unverified_remainder(tmp_path, capsys):
    """The item's specimen entire: the prior attempt
    landed the runner script and a.bin verified, then
    stalled on b.bin. The resume re-enters the window,
    skips both verified legs, and ships only b.bin —
    the re-fire is a delta. The skipped legs' bytes,
    already counted by the prior attempt, are not
    counted again; the record names the face and the
    skipped slots; the launch stamp still accounts
    every shipped file."""
    run_id = "wr-job-20261202T000000Z"
    rec = _rec(run_id, resumed=True)
    rec["transport"]["bytes_moved"] = len(b"script-bytes") + 10
    StubWindowResume.constructed = []
    StubWindowResume.evidence = {
        f"runs/{run_id}/payload.py": (len(b"script-bytes"), _sha(b"script-bytes")),
        f"runs/{run_id}/a.bin": (10, _sha(b"a" * 10)),
    }
    calls = []
    execute_mod, saves = load_execute(tmp_path / "repo", calls)
    ctx = _window_ctx(tmp_path, rec)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert calls == ["b.bin"]
    assert rec["window_resume"] == {
        "evidence": "read",
        "skipped": [f"runs/{run_id}/payload.py", f"runs/{run_id}/a.bin"],
    }
    assert rec["transport"]["bytes_moved"] == len(b"script-bytes") + 10 + 20
    assert saves[-1]["uploads"] == ["a.bin", "b.bin"]


def test_resumed_window_unreadable_evidence_replays_in_full(tmp_path, capsys):
    """No readable evidence: every leg ships, exactly
    today's form, and the record names the fallback —
    the fallback never fails the launch."""
    run_id = "wr-job-20261202T000100Z"
    rec = _rec(run_id, resumed=True)
    StubWindowResume.constructed = []
    StubWindowResume.evidence = None
    calls = []
    execute_mod, saves = load_execute(tmp_path / "repo", calls)
    ctx = _window_ctx(tmp_path, rec)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert calls == [f"runs/{run_id}/payload.py", "a.bin", "b.bin"]
    assert rec["window_resume"] == {"evidence": "unreadable", "skipped": []}
    assert rec["transport"]["bytes_moved"] == len(b"script-bytes") + 10 + 20


def test_fresh_window_consults_nothing(tmp_path, capsys):
    """A fresh fire's window creation is the ordinary
    path unmoved: the resume face is never constructed,
    no evidence is read, no window_resume face stands
    on the record, and every leg ships."""
    run_id = "wr-job-20261202T000200Z"
    rec = _rec(run_id)
    StubWindowResume.constructed = []
    StubWindowResume.evidence = {
        f"runs/{run_id}/payload.py": (len(b"script-bytes"), _sha(b"script-bytes"))}
    calls = []
    execute_mod, saves = load_execute(tmp_path / "repo", calls)
    ctx = _window_ctx(tmp_path, rec)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert StubWindowResume.constructed == []
    assert "window_resume" not in rec
    assert calls == [f"runs/{run_id}/payload.py", "a.bin", "b.bin"]
    assert rec["transport"]["bytes_moved"] == len(b"script-bytes") + 10 + 20

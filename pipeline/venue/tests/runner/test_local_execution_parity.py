import importlib.util
"""Batch C: local execution parity (venue-parity census
rows 3.5, 3.6, 3.3, 2.9, 1.5/3.9, and the entry routing
the ports ride).

Five ports, each pinned against the Colab form it mirrors:

- (0) Entry routing: --seed, --union, and --envelope no
  longer route by token. The job (or the envelope's own
  declaration) decides by the trees, in either token
  order; no evidence refuses venue-indeterminate.
- (1) Declared outputs: a local run's finalize pulls the
  manifest's declared outputs into results/<run_id>/ and
  stamps pull.py's field shapes (pulled entries with
  route "ssh", missing_outputs naming the absent). A
  missing output never bends the settle; no declared
  outputs, no pull attempted.
- (2) Checkpoint pulls: a job declaring
  checkpoint_pull_seconds takes interim pulls on the
  attach poll's cadence and stamps last_checkpoint_pull_at
  and last_checkpoint_units (from the run's heartbeat);
  an undeclared job's poll is untouched.
- (3) Named transport: a branch declaration drives a
  runner-owned clone whose echoed HEAD is asserted
  against the announced SHA (a mismatch refuses, never a
  fallback), and every birth stamps the transport form
  used — branch in launch.stamp_transport's shape,
  ssh-tree for the standing upload form.
- (4) Seed: a --seed local launch ships the Colab seed
  window's file set and runs the apply before the job's
  steps; the uploads stamp gains the seed file set.

The package pins drive the real leaves under a stub
foundation rooted in a tmp repo (the Batch B suite's
loader shape); the adapter is a scripted fake at the
leaves' own seams.
"""

import hashlib
import json
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

PKG = "runner_batchc_unit"

@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")

SHA = "a" * 40


def _now():
    return datetime.now(timezone.utc).isoformat()


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


class FakeAdapter:
    """The local adapter's seams the pull / transport /
    seed leaves read, scripted per test through the class
    attributes: files maps a run-dir name to its read
    verdict, exec replies in call order, and every call
    is recorded in order."""

    files = {}
    exec_replies = []
    instances = []

    def __init__(self, *args, **kwargs):
        self.calls = []
        FakeAdapter.instances.append(self)

    def resolve_target(self, rec):
        return {"host": "machine"}

    def read_file(self, rec, target, name):
        self.calls.append(("read_file", name))
        return FakeAdapter.files.get(name, {"status": "absent"})

    def exec(self, target, remote, timeout=90):
        self.calls.append(("exec", remote))
        reply = FakeAdapter.exec_replies.pop(0) if FakeAdapter.exec_replies else (0, "", "")
        code, out, err = reply
        return types.SimpleNamespace(returncode=code, stdout=out.encode(), stderr=err.encode())

    def put_file(self, target, remote_path, data):
        self.calls.append(("put_file", remote_path, data))
        return {"bytes": len(data)}


def _store(tmp_path):
    return sys.modules[f"{PKG}.records_store"].Store(
        tmp_path / "results" / "runs.db")


def _load(tmp_path, branch_ctx=None, seed_ctx=None):
    """The Batch C leaves under a stub package: foundation
    rooted at the tmp repo, a stub launch leaf carrying
    the branch/seed builders' seams, the real records /
    pull / local_adapter / local_pull / local_transport /
    local_seed / manifest_shape leaves."""
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = tmp_path / "results" / "runs"
    foundation.RUNS_DB = tmp_path / "results" / "runs.db"
    foundation.JOBS = tmp_path / "adapters" / "colab" / "jobs"
    foundation.LOCAL_JOBS = tmp_path / "adapters" / "local" / "jobs"
    foundation.VENUE = "colab"
    foundation.now = _now
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: (Path(path).parent.mkdir(parents=True, exist_ok=True), Path(path).write_bytes(data))[1]
    foundation.colab = lambda *a, **k: None
    foundation.transfer = types.SimpleNamespace()
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    launch = types.ModuleType(f"{PKG}.launch")
    launch.resolve_branch_ctx = branch_ctx or (lambda transport, seed_ctx: (None, {"clone_url": "git@example.invalid:example/repo.git", "dest": "tree"}))
    launch.build_seed_ctx = seed_ctx or (lambda extra_args, rec: ("no seed builder in this fixture", None))
    argv_path = tmp_path / "argv.py"
    argv_path.write_text("# argv fixture\n")
    launch.PLATFORM_ARGV = argv_path
    sys.modules[f"{PKG}.launch"] = launch
    leaves = {}
    for leaf in ("outcome", "records", "pull", "local_adapter", "local_pull", "local_transport", "local_seed", "manifest_shape"):
        leaves[leaf] = load_module(f"{PKG}.{leaf}", REPO / "sync" / "runner" / f"{leaf}.py", register=True)
    leaves["foundation"] = foundation
    leaves["launch"] = launch
    return leaves


def _job(tmp_path, name, manifest):
    job_dir = tmp_path / "adapters" / "local" / "jobs" / name
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.json").write_text(json.dumps(manifest))
    return job_dir


@pytest.fixture(autouse=True)
def _reset_adapter():
    FakeAdapter.files = {}
    FakeAdapter.exec_replies = []
    FakeAdapter.instances = []
    yield


# -- (0) entry routing ------------------------------------

entry_dispatch = load_module("entry_dispatch_batchc", REPO / "sync" / "runner" / "entry_dispatch.py")


def _route_seams(tmp_path, local_jobs=(), colab_jobs=(), envelopes=()):
    trees = {}
    for kind, names in (("local", local_jobs), ("colab", colab_jobs)):
        root = tmp_path / f"{kind}_jobs"
        for name in names:
            (root / name).mkdir(parents=True, exist_ok=True)
            (root / name / "job.json").write_text(json.dumps({"job": name}))
        trees[kind] = root
    for kind, name in envelopes:
        env_dir = trees[kind] / name
        env_dir.mkdir(parents=True, exist_ok=True)
        (env_dir / "envelope.json").write_text(json.dumps({"shape": "s", "jobs": []}))
    return {"local_jobs": trees["local"], "colab_jobs": trees["colab"],
            "runs": tmp_path / "runs", "load_run_record": lambda key: None}


def test_seed_and_union_route_by_job_kind_in_both_orders(tmp_path):
    seams = _route_seams(tmp_path, local_jobs=("loc-job",), colab_jobs=("col-job",))
    assert entry_dispatch.classify(["loc-job", "--seed"], seams) == "local"
    assert entry_dispatch.classify(["--seed", "loc-job"], seams) == "local"
    assert entry_dispatch.classify(["col-job", "--seed"], seams) == "colab"
    assert entry_dispatch.classify(["--seed", "col-job"], seams) == "colab"
    union = ["--union", "b1=" + SHA, "--union", "b2=" + SHA, "--check-path", "pkg"]
    assert entry_dispatch.classify(["loc-job"] + union, seams) == "local"
    assert entry_dispatch.classify(union + ["loc-job"], seams) == "local"
    assert entry_dispatch.classify(["col-job"] + union, seams) == "colab"
    assert entry_dispatch.classify(union + ["col-job"], seams) == "colab"


def test_envelope_routes_by_its_declarations_tree_in_both_orders(tmp_path):
    seams = _route_seams(tmp_path, envelopes=(("local", "env-l"), ("colab", "env-c")))
    assert entry_dispatch.classify(["--envelope", "env-l"], seams) == "local"
    assert entry_dispatch.classify(["--envelope=env-l"], seams) == "local"
    assert entry_dispatch.classify(["--envelope", "env-c"], seams) == "colab"
    assert entry_dispatch.classify(["--envelope=env-c", "--detach"], seams) == "colab"


def test_kind_flags_with_no_evidence_refuse_indeterminate(tmp_path):
    seams = _route_seams(tmp_path, local_jobs=("loc-job",))
    with pytest.raises(entry_dispatch.VenueIndeterminate):
        entry_dispatch.classify(["ghost", "--seed"], seams)
    with pytest.raises(entry_dispatch.VenueIndeterminate):
        entry_dispatch.classify(["--seed"], seams)
    with pytest.raises(entry_dispatch.VenueIndeterminate):
        entry_dispatch.classify(["--envelope", "ghost"], seams)


# -- (1) declared outputs at finalize ----------------------

def test_finalize_pulls_declared_outputs_in_the_colab_shapes(tmp_path, monkeypatch):
    leaves = _load(tmp_path)
    _job(tmp_path, "pull-job", {"script": "run.sh", "outputs": ["result.json", {"local": "table.csv", "session": "x"}]})
    payload = b'{"rows": 3}'
    FakeAdapter.files = {
        "result.json": {"status": "ok", "data": payload},
        "table.csv": {"status": "absent"},
    }
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    rec = {"run_id": "pull-job-20261201T000000Z", "job": "pull-job", "venue": "local", "state": "complete"}
    assert leaves["local_pull"].finalize_pull(rec) is True
    landed = tmp_path / "results" / rec["run_id"] / "result.json"
    assert landed.read_bytes() == payload
    assert rec["pulled"] == [{
        "path": "result.json", "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(), "route": "ssh",
    }]
    # The absent declared output is named, and the settle
    # it rides is untouched.
    assert rec["missing_outputs"] == ["table.csv"]
    assert rec["state"] == "complete"
    saved = _store(tmp_path).read(rec["run_id"])
    assert saved["missing_outputs"] == ["table.csv"]


def test_finalize_records_an_unreadable_channel_without_a_verdict_change(tmp_path, monkeypatch):
    leaves = _load(tmp_path)
    _job(tmp_path, "pull-job", {"script": "run.sh", "outputs": ["result.json"]})
    FakeAdapter.files = {"result.json": {"status": "unknown", "error": "the channel did not answer"}}
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    rec = {"run_id": "pull-job-20261201T000000Z", "job": "pull-job", "venue": "local", "state": "failed", "exit_code": 3}
    assert leaves["local_pull"].finalize_pull(rec) is True
    assert "pulled" not in rec
    assert rec["missing_outputs"] == ["result.json"]
    assert "the channel did not answer" in rec["pull_failures"]["result.json"]
    assert rec["state"] == "failed" and rec["exit_code"] == 3


def test_finalize_without_declared_outputs_attempts_no_pull(tmp_path, monkeypatch):
    leaves = _load(tmp_path)
    _job(tmp_path, "plain-job", {"script": "run.sh"})
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    rec = {"run_id": "plain-job-20261201T000000Z", "job": "plain-job", "venue": "local", "state": "complete"}
    assert leaves["local_pull"].finalize_pull(rec) is False
    assert FakeAdapter.instances == []
    assert "pulled" not in rec and "missing_outputs" not in rec
    colab_rec = {"run_id": "x-1", "job": "plain-job", "venue": "colab", "state": "complete"}
    assert leaves["local_pull"].finalize_pull(colab_rec) is False


def test_finalize_local_record_pulls_on_the_settle_path(tmp_path, monkeypatch):
    """The wiring pin: records.finalize_local_record — the
    settle the local reconcile and the attach both reach —
    lands the declared outputs as it finalizes."""
    leaves = _load(tmp_path)
    _job(tmp_path, "pull-job", {"script": "run.sh", "outputs": ["out.txt"]})
    FakeAdapter.files = {"out.txt": {"status": "ok", "data": b"done\n"}}
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    rec = {"run_id": "pull-job-20261201T000000Z", "job": "pull-job", "venue": "local", "state": "running"}
    reading = {"exit_code": 0, "output_tail": "", "finished_at": "2026-12-01T01:00:00+00:00"}
    state = leaves["records"].finalize_local_record(rec, reading)
    assert state == "complete"
    assert (tmp_path / "results" / rec["run_id"] / "out.txt").read_bytes() == b"done\n"
    assert rec["pulled"][0]["path"] == "out.txt"


# -- (2) checkpoint pulls ----------------------------------

def test_checkpoint_pull_on_the_attach_cadence(tmp_path, monkeypatch):
    leaves = _load(tmp_path)
    _job(tmp_path, "cp-job", {"script": "run.sh", "outputs": ["partial.json"], "checkpoint_pull_seconds": 300})
    FakeAdapter.files = {
        "partial.json": {"status": "ok", "data": b"half"},
        "heartbeat.json": {"status": "ok", "data": json.dumps({"completed_units": 42}).encode()},
    }
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    seams = {"repo": tmp_path, "venue": object()}
    rec = {"run_id": "cp-job-20261201T000000Z", "job": "cp-job", "venue": "local",
           "state": "running", "heartbeat": "heartbeat.json"}
    assert leaves["local_pull"].checkpoint_pull(rec, {"host": "m"}, seams) is True
    assert (tmp_path / "results" / rec["run_id"] / "partial.json").read_bytes() == b"half"
    assert rec["last_checkpoint_units"] == 42
    assert rec["last_checkpoint_pull_at"]
    # Inside the cadence the next poll pulls nothing.
    FakeAdapter.files = {}
    assert leaves["local_pull"].checkpoint_pull(rec, {"host": "m"}, seams) is False


def test_checkpoint_pull_needs_the_declaration(tmp_path, monkeypatch):
    leaves = _load(tmp_path)
    _job(tmp_path, "plain-job", {"script": "run.sh", "outputs": ["o.txt"]})
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    seams = {"repo": tmp_path, "venue": object()}
    rec = {"run_id": "plain-job-20261201T000000Z", "job": "plain-job", "venue": "local", "state": "running"}
    assert leaves["local_pull"].checkpoint_pull(rec, {"host": "m"}, seams) is False
    assert FakeAdapter.instances == []
    assert "last_checkpoint_pull_at" not in rec


def test_attach_poll_reaches_the_checkpoint_seam_only_off_exit():
    """The poll wiring pin, at the leaf's own seams: a
    non-exit reading on a running record invokes the
    checkpoint seam; an exit reading finalizes instead
    (the finalize's pull is the authoritative one)."""
    attach = load_module("local_attach_batchc", REPO / "sync" / "runner" / "local_attach.py")
    calls = []

    class _Venue:
        def read_run_state(self, repo, rec, target=None):
            return {"reading": "live", "exit_code": None}

    seams = {
        "repo": REPO, "venue": _Venue(), "load_run_record": lambda key: None,
        "mark_terminal": lambda rec, state, **kw: None, "now": _now,
        "finalize_local_record": lambda rec, reading: "complete",
        "checkpoint_pull": lambda rec, target, s: calls.append(rec["run_id"]) or True,
    }
    rec = {"run_id": "cp-job-20261201T000000Z", "job": "cp-job", "venue": "local", "state": "running"}
    assert attach.poll(rec, {"host": "m"}, seams) == {"state": "running"}
    assert calls == [rec["run_id"]]


# -- (1b) binary landings, and pull failures on the face ---

_BINARY = bytes(range(256)) * 64 + b"\x1f\x8b\x00\xff\xfe"


def _refusing_writer(path, data):
    """The production writer seam's shape, which the stub
    foundation's plain write_bytes hid from the finalize
    tests above: foundation.staged_write rides the /ops
    service, whose write protocol carries text only, so
    non-UTF-8 content is refused (the platform ops
    client's own refusal) while text state writes land."""
    data.decode("utf-8")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)


def _production_writer(leaves, monkeypatch):
    """Install the refusing writer at the leaves that bind
    staged_write, so a test's pull legs run under the
    production writer's terms: text records save, binary
    artifacts refuse. local_pull's binding is patched
    raising=False — the cured leaf binds no staged_write
    at all, and the patch then simply has nothing to
    refuse."""
    monkeypatch.setattr(leaves["foundation"], "staged_write", _refusing_writer)
    monkeypatch.setattr(leaves["local_pull"], "staged_write", _refusing_writer, raising=False)


def test_finalize_lands_a_binary_output_sha_identical(tmp_path, monkeypatch):
    """The specimen shape: a --wait-class finalize whose
    declared capture is binary (a captures.tar.gz). Under
    the production writer the old landing died on the
    refusal inside the finalize's swallow and the record
    read complete with nothing landed and nothing named;
    the cured landing moves the bytes itself and records
    the entry."""
    leaves = _load(tmp_path)
    _production_writer(leaves, monkeypatch)
    _job(tmp_path, "bin-job", {"script": "run.sh", "outputs": ["captures.tar.gz"]})
    FakeAdapter.files = {"captures.tar.gz": {"status": "ok", "data": _BINARY}}
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    rec = {"run_id": "bin-job-20261201T000000Z", "job": "bin-job", "venue": "local", "state": "complete"}
    assert leaves["local_pull"].finalize_pull(rec) is True
    landed = tmp_path / "results" / rec["run_id"] / "captures.tar.gz"
    assert landed.read_bytes() == _BINARY
    assert rec["pulled"] == [{
        "path": "captures.tar.gz", "bytes": len(_BINARY),
        "sha256": hashlib.sha256(_BINARY).hexdigest(), "route": "ssh",
    }]
    assert "missing_outputs" not in rec
    assert "last_pull_error" not in rec
    saved = _store(tmp_path).read(rec["run_id"])
    assert saved["pulled"] == rec["pulled"]


def test_finalize_local_record_lands_binary_on_the_settle_path(tmp_path, monkeypatch):
    """The full settle specimen: finalize_local_record
    terminalizes the record and pulls on the same pass —
    with a binary capture the terminal record carries the
    pulled entry (and so earns its consumption stamp),
    where the old form stamped neither."""
    leaves = _load(tmp_path)
    _production_writer(leaves, monkeypatch)
    _job(tmp_path, "bin-job", {"script": "run.sh", "outputs": ["captures.tar.gz"]})
    FakeAdapter.files = {"captures.tar.gz": {"status": "ok", "data": _BINARY}}
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    rec = {"run_id": "bin-job-20261201T000000Z", "job": "bin-job", "venue": "local", "state": "running"}
    reading = {"exit_code": 0, "output_tail": "", "finished_at": "2026-12-01T01:00:00+00:00"}
    assert leaves["records"].finalize_local_record(rec, reading) == "complete"
    assert (tmp_path / "results" / rec["run_id"] / "captures.tar.gz").read_bytes() == _BINARY
    assert rec["pulled"][0]["sha256"] == hashlib.sha256(_BINARY).hexdigest()
    assert rec.get("collected_at"), "a landed pull is consumption evidence; the stamp must land"


def test_finalize_stamps_a_failed_landing_on_the_record_face(tmp_path, monkeypatch):
    """A landing route that fails for one name: the
    failure is stamped per name (pull_failures +
    last_pull_error), the name joins missing_outputs, the
    sibling output still lands, and the saved record
    carries all of it — a pull that did not happen never
    reads as success."""
    leaves = _load(tmp_path)
    _job(tmp_path, "mix-job", {"script": "run.sh", "outputs": ["good.bin", "bad.bin"]})
    FakeAdapter.files = {
        "good.bin": {"status": "ok", "data": _BINARY},
        "bad.bin": {"status": "ok", "data": _BINARY},
    }
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    real_land = leaves["local_pull"]._land_output

    def flaky_land(dest, data, entry):
        if dest.name == "bad.bin":
            raise OSError("no space left on device")
        return real_land(dest, data, entry)

    monkeypatch.setattr(leaves["local_pull"], "_land_output", flaky_land)
    rec = {"run_id": "mix-job-20261201T000000Z", "job": "mix-job", "venue": "local", "state": "complete"}
    assert leaves["local_pull"].finalize_pull(rec) is True
    assert (tmp_path / "results" / rec["run_id"] / "good.bin").read_bytes() == _BINARY
    assert [e["path"] for e in rec["pulled"]] == ["good.bin"]
    assert rec["missing_outputs"] == ["bad.bin"]
    assert "no space left on device" in rec["pull_failures"]["bad.bin"]
    assert "bad.bin" in rec["last_pull_error"]
    assert rec["state"] == "complete"
    saved = _store(tmp_path).read(rec["run_id"])
    assert saved["missing_outputs"] == ["bad.bin"]
    assert "no space left on device" in saved["pull_failures"]["bad.bin"]


def test_finalize_stamps_a_leg_failure_and_still_accounts(tmp_path, monkeypatch):
    """A failure anywhere inside the pull leg — not just
    the landing — lands on the record's face and the
    declared-vs-pulled accounting still runs and saves:
    the hosting finalize's swallow is a backstop, not
    the only account."""
    leaves = _load(tmp_path)
    _job(tmp_path, "pull-job", {"script": "run.sh", "outputs": ["result.json"]})
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)

    def exploded(rec, job, adapter, target):
        raise RuntimeError("adapter exploded")

    monkeypatch.setattr(leaves["local_pull"], "pull_local_outputs", exploded)
    rec = {"run_id": "pull-job-20261201T000000Z", "job": "pull-job", "venue": "local", "state": "complete"}
    assert leaves["local_pull"].finalize_pull(rec) is True
    assert "adapter exploded" in rec["last_pull_error"]
    assert rec["missing_outputs"] == ["result.json"]
    assert "pulled" not in rec
    saved = _store(tmp_path).read(rec["run_id"])
    assert "adapter exploded" in saved["last_pull_error"]
    assert saved["missing_outputs"] == ["result.json"]


def test_checkpoint_pull_lands_a_binary_output(tmp_path, monkeypatch):
    leaves = _load(tmp_path)
    _production_writer(leaves, monkeypatch)
    _job(tmp_path, "cp-bin", {"script": "run.sh", "outputs": ["partial.tar.gz"], "checkpoint_pull_seconds": 300})
    FakeAdapter.files = {"partial.tar.gz": {"status": "ok", "data": _BINARY}}
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)
    seams = {"repo": tmp_path, "venue": object()}
    rec = {"run_id": "cp-bin-20261201T000000Z", "job": "cp-bin", "venue": "local", "state": "running"}
    assert leaves["local_pull"].checkpoint_pull(rec, {"host": "m"}, seams) is True
    landed = tmp_path / "results" / rec["run_id"] / "partial.tar.gz"
    assert landed.read_bytes() == _BINARY
    assert rec["pulled"][0]["sha256"] == hashlib.sha256(_BINARY).hexdigest()
    assert rec["last_checkpoint_pull_at"]


def test_checkpoint_pull_stamps_a_failed_landing_on_the_record(tmp_path, monkeypatch):
    """The checkpoint leg's failed landing is carried on
    the record the cadence save writes — not swallowed by
    the poll that rides it."""
    leaves = _load(tmp_path)
    _job(tmp_path, "cp-bin", {"script": "run.sh", "outputs": ["partial.tar.gz"], "checkpoint_pull_seconds": 300})
    FakeAdapter.files = {"partial.tar.gz": {"status": "ok", "data": _BINARY}}
    monkeypatch.setattr(leaves["local_adapter"], "LocalAdapter", FakeAdapter)

    def dead_land(dest, data, entry):
        raise OSError("channel write refused")

    monkeypatch.setattr(leaves["local_pull"], "_land_output", dead_land)
    seams = {"repo": tmp_path, "venue": object()}
    rec = {"run_id": "cp-bin-20261201T000000Z", "job": "cp-bin", "venue": "local", "state": "running"}
    assert leaves["local_pull"].checkpoint_pull(rec, {"host": "m"}, seams) is True
    assert "pulled" not in rec
    assert "channel write refused" in rec["pull_failures"]["partial.tar.gz"]
    saved = _store(tmp_path).read(rec["run_id"])
    assert "channel write refused" in saved["pull_failures"]["partial.tar.gz"]
    assert "pulled" not in saved


# -- (3) named transport -----------------------------------

def test_transport_stamps_name_the_form_used(tmp_path):
    leaves = _load(tmp_path)
    stamp = leaves["local_transport"].stamp_for
    assert stamp(None) == {"kind": "ssh-tree", "bytes_moved": 0}
    assert stamp({"kind": "ssh-tree"}) == {"kind": "ssh-tree", "bytes_moved": 0}
    decl = {"kind": "branch", "repo": "example", "branch": "lane/x", "sha": SHA}
    assert stamp(decl) == {**decl, "bytes_moved": 0, "fetch_bytes": None}
    shape = leaves["manifest_shape"]
    assert shape.parse_local_transport({"transport": decl}) == decl
    assert shape.parse_local_transport({"transport": {"kind": "ssh-tree"}}) == {"kind": "ssh-tree"}
    assert shape.parse_local_transport({}) is None
    assert shape.transport_error({"transport": {"kind": "ssh-tree"}}) is None
    assert "ssh-tree" in shape.transport_error({"transport": {"kind": "carrier-pigeon"}})


def test_birth_stamps_the_transport_form(tmp_path):
    birth = load_module("local_birth_batchc", REPO / "sync" / "runner" / "local_birth.py")
    shape = load_module("manifest_shape_batchc", REPO / "sync" / "runner" / "manifest_shape.py")
    saved = []
    seams = {
        "claims": types.SimpleNamespace(adopt=lambda run_id, shape_id: None),
        "manifest_shape": shape,
        "venue_actuate": types.SimpleNamespace(share_for=lambda state, cores, now_epoch=None, gate_class=False, live_workers=0, known_exact=False: {"workers": 1}),
        "save_record": saved.append,
        "claim_first_save": lambda rec: saved.append(rec) or rec["run_id"],
        "now": _now, "environ": {}, "epoch": lambda: 0.0,
    }
    ctx = {"resume_id": None, "resume_rec": None, "target_pin": None, "session": "local-fixture",
           "shape_id": "local", "caller": "test", "acquired_record": {}, "uploads": [],
           "transport": {"kind": "branch", "repo": "example", "branch": "lane/x", "sha": SHA, "bytes_moved": 0, "fetch_bytes": None},
           "shard_stamp": None, "seal_entry": None, "union_payload": None,
           "venue_state": None, "shape_entry": None}
    rec, _run_id = birth.birth_record("branch-job", {"script": "run.sh"}, ctx, seams)
    assert rec["transport"]["kind"] == "branch"
    assert rec["transport"]["sha"] == SHA


def test_birth_declares_the_local_form(tmp_path):
    """A fresh local birth declares its birth form on
    the record the claim saves, so the record's birth
    face reads "local" — never the claim's foreground
    default, which belongs to the attached dispatch's
    births alone."""
    birth = load_module("local_birth_form", REPO / "sync" / "runner" / "local_birth.py")
    shape = load_module("manifest_shape_form", REPO / "sync" / "runner" / "manifest_shape.py")
    saved = []
    seams = {
        "claims": types.SimpleNamespace(adopt=lambda run_id, shape_id: None),
        "manifest_shape": shape,
        "venue_actuate": types.SimpleNamespace(share_for=lambda state, cores, now_epoch=None, gate_class=False, live_workers=0, known_exact=False: {"workers": 1}),
        "save_record": saved.append,
        "claim_first_save": lambda rec: saved.append(rec) or rec["run_id"],
        "now": _now, "environ": {}, "epoch": lambda: 0.0,
    }
    ctx = {"resume_id": None, "resume_rec": None, "target_pin": None, "session": "local-fixture",
           "shape_id": "local", "caller": "test", "acquired_record": {}, "uploads": [],
           "transport": None, "shard_stamp": None, "seal_entry": None, "union_payload": None,
           "venue_state": None, "shape_entry": None}
    rec, _run_id = birth.birth_record("plain-job", {"script": "run.sh"}, ctx, seams)
    assert rec["birth_form"] == "local"
    assert saved[-1]["birth_form"] == "local"


def test_branch_drive_clones_and_asserts_the_tip(tmp_path):
    leaves = _load(tmp_path)
    substrate = tmp_path / "sync" / "base_clone.sh"
    substrate.parent.mkdir(parents=True)
    substrate.write_bytes(b"#!/usr/bin/env bash\n# substrate fixture\n")
    FakeAdapter.exec_replies = [(0, "", ""), (0, f"base clone at {SHA}\n", "")]
    adapter = FakeAdapter()
    decl = {"kind": "branch", "repo": "example", "branch": "lane/x", "sha": SHA}
    rec = {"run_id": "branch-job-20261201T000000Z", "job": "branch-job", "venue": "local",
           "transport": {"kind": "branch", "repo": "example", "branch": "lane/x", "sha": SHA, "bytes_moved": 0, "fetch_bytes": None}}
    assert leaves["local_transport"].drive_branch(rec, decl, {"host": "m"}, adapter) is None
    kinds = [call[0] for call in adapter.calls]
    assert kinds == ["exec", "put_file", "exec"]
    assert adapter.calls[1][1].endswith("/base_clone.sh")
    clone_cmd = adapter.calls[2][1]
    assert "base_clone.sh" in clone_cmd and "lane/x" in clone_cmd and SHA in clone_cmd
    assert rec["transport"]["head"] == SHA and rec["transport"]["dest"] == "tree"
    assert rec["transport"]["bytes_moved"] == substrate.stat().st_size


def test_branch_drive_refuses_a_mismatched_tip(tmp_path):
    leaves = _load(tmp_path)
    substrate = tmp_path / "sync" / "base_clone.sh"
    substrate.parent.mkdir(parents=True)
    substrate.write_bytes(b"substrate")
    FakeAdapter.exec_replies = [(0, "", ""), (0, "base clone at " + "b" * 40 + "\n", "")]
    adapter = FakeAdapter()
    decl = {"kind": "branch", "repo": "example", "branch": "lane/x", "sha": SHA}
    rec = {"run_id": "branch-job-20261201T000000Z", "job": "branch-job", "venue": "local",
           "transport": {"kind": "branch", "repo": "example", "branch": "lane/x", "sha": SHA, "bytes_moved": 0, "fetch_bytes": None}}
    error = leaves["local_transport"].drive_branch(rec, decl, {"host": "m"}, adapter)
    assert error is not None and "!=" in error
    assert "head" not in rec["transport"]


# -- (4) seed ----------------------------------------------

def test_seed_stage_ships_the_file_set_and_applies_before_launch(tmp_path):
    leaves = _load(tmp_path)
    apply_src = tmp_path / "sync" / "apply_bundle_remote.py"
    apply_src.parent.mkdir(parents=True)
    apply_src.write_text("# apply fixture\n")
    bundle = tmp_path / "snap.bundle"
    bundle.write_bytes(b"bundle-bytes")
    Path(str(bundle) + ".manifest.json").write_text(json.dumps({"tree": "tree999", "bytes": len(b"bundle-bytes")}))
    seed_ctx = {"bundle_path": bundle, "manifest": {"tree": "tree999", "bytes": len(b"bundle-bytes")},
                "dest": "seedtree", "clone_url": "git@example.invalid:example/repo.git",
                "git_identity": {"name": "Test Runner", "email": "runner@example.invalid"}}
    applied = json.dumps({"applied": True, "git_identity": {"planted": True}})
    FakeAdapter.exec_replies = [(0, "", ""), (0, f"seed tree999 landed\n{applied}\n", "")]
    adapter = FakeAdapter()
    rec = {"run_id": "seed-job-20261201T000000Z", "job": "seed-job", "venue": "local",
           "uploads": ["data.bin"], "transport": {"kind": "ssh-tree", "bytes_moved": 0},
           "bundle_seed": {"tree": "tree999"}}
    assert leaves["local_seed"].stage(rec, {"host": "m"}, seed_ctx, adapter) is None
    kinds = [call[0] for call in adapter.calls]
    assert kinds == ["exec", "put_file", "put_file", "put_file", "put_file", "exec"]
    shipped = [call[1].rsplit("/", 1)[-1] for call in adapter.calls if call[0] == "put_file"]
    assert shipped == ["snap.bundle", "snap.bundle.manifest.json", "apply_bundle_remote.py", "argv.py"]
    apply_cmd = adapter.calls[-1][1]
    assert "apply_bundle_remote.py" in apply_cmd and "seedtree" in apply_cmd
    assert "--origin-url" in apply_cmd and "--user-name" in apply_cmd
    # The uploads stamp gains the seed file set, after the
    # manifest uploads — the Colab stamp rule.
    assert rec["uploads"] == ["data.bin", "snap.bundle", "snap.bundle.manifest.json", "apply_bundle_remote.py", "argv.py"]
    assert rec["transport"]["bytes_moved"] == len(b"bundle-bytes")
    # The apply's git-identity readback rides beside the
    # intended pair, execute.py's stamp.
    assert rec["bundle_seed"]["git_identity_result"] == {"planted": True}


def test_seed_stage_refuses_an_unverified_apply(tmp_path):
    leaves = _load(tmp_path)
    apply_src = tmp_path / "sync" / "apply_bundle_remote.py"
    apply_src.parent.mkdir(parents=True)
    apply_src.write_text("# apply fixture\n")
    bundle = tmp_path / "snap.bundle"
    bundle.write_bytes(b"bundle-bytes")
    Path(str(bundle) + ".manifest.json").write_text(json.dumps({"tree": "tree999", "bytes": 12}))
    seed_ctx = {"bundle_path": bundle, "manifest": {"tree": "tree999", "bytes": 12},
                "dest": "seedtree", "clone_url": "git@example.invalid:example/repo.git", "git_identity": None}
    FakeAdapter.exec_replies = [(0, "", ""), (0, "nothing applied here\n", "")]
    adapter = FakeAdapter()
    rec = {"run_id": "seed-job-20261201T000000Z", "job": "seed-job", "venue": "local",
           "uploads": [], "transport": {"kind": "ssh-tree", "bytes_moved": 0}}
    error = leaves["local_seed"].stage(rec, {"host": "m"}, seed_ctx, adapter)
    assert error is not None and "did not verify" in error
    assert rec["uploads"] == []


def test_prelaunch_orders_seed_before_launch_and_splits_its_args():
    prelaunch = load_module("local_prelaunch_batchc", REPO / "sync" / "runner" / "local_prelaunch.py")
    argv, extra = prelaunch.split_seed_args(["job", "--seed", "--", "--repo", "example"])
    assert argv == ["job", "--seed"] and extra == ["--repo", "example"]
    argv, extra = prelaunch.split_seed_args(["job", "--", "--seed"])
    assert argv == ["job", "--", "--seed"] and extra == []
    assert prelaunch.transport_conflict("j", True, None, {"kind": "branch"}) is not None
    assert prelaunch.transport_conflict("j", True, "run-1", {"kind": "branch"}) is None
    assert prelaunch.transport_conflict("j", True, None, {"kind": "ssh-tree"}) is None
    order = []
    seams = {
        "drive_branch": lambda rec, decl, target, adapter: order.append("branch") or None,
        "build_seed": lambda extra_args, rec: (None, {"ctx": True}),
        "stage_seed": lambda rec, target, ctx, adapter: order.append("seed") or None,
        "make_adapter": lambda: object(),
    }
    facts = {"transport_decl": {"kind": "ssh-tree"}, "seed": True, "seed_extra_args": [],
             "resume_rec": None, "resume_id": None, "target": {}}
    assert prelaunch.run_prelaunch({}, facts, seams) is None
    assert order == ["seed"]
    facts = {"transport_decl": {"kind": "branch"}, "seed": False, "seed_extra_args": [],
             "resume_rec": None, "resume_id": None, "target": {}}
    assert prelaunch.run_prelaunch({}, facts, seams) is None
    assert order == ["seed", "branch"]

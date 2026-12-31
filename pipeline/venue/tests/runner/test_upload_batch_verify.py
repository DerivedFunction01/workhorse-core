import importlib.util
"""The launch window's batched verify (stall packet
item 3).

The specimen class: the plain path verified every leg
with its own probe exec — item 2's form spends two per
leg (the probe-before-upload read and the post-upload
verify) — and the verify probe is the launch window's
convicted stall site (44 of 47 channel-stall errors in
lane 02's counts battery carried phase "verify probe").
A window of nine plain legs spent eighteen probe execs
on a channel whose stalls multiply by exec count.

The fork's other half — folding plain legs under the
chunked transfer wholesale — is refused on the
transfer's own numbers (three execs per leg at any
part count, plus a local part copy and a far-side
reassemble rewrite, against the plain path's two probe
execs), so the decided form is the split items 1 and 2
already imply: legs over the plain threshold and legs
declared route: transfer ride the transfer (its
part-hash probe already reads every part in one exec);
plain legs batch here. A fresh window's probe exec
count is two — one batched pre read, one batched post
read — however many plain legs it carries.

The pins: the leaf's reads and compare; upload_one
driven through one face over a multi-leg window (the
exec count is the pin); a leg whose batched reading
mismatches uploading under its own retry discipline
and verifying at the post read; the standing faces at
the post read; both fallbacks (an unanswered pre read
abstains to the per-leg form entire; an unanswered
post read falls back to per-leg verifies, so no leg is
left unverified); an unpriced leg riding the standing
form beside batched legs; the threshold boundary (a
leg at exactly the threshold rides the plain batch, a
leg one byte over rides the transfer unconsulted); the
pricing exclusions; and execute's wiring — the face
built on a fresh window only, threaded to the legs,
and finished before the seed and branch windows, its
error failing the launch.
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
from module_loader import evict_package, load_module  # noqa: E402


STARTED = "2026-12-02T00:00:00+00:00"
SESSION = "batch-session"
TAG = "run-1"
THRESHOLD = 50 * 1024 * 1024


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _reading(data: bytes):
    return {"size": len(data), "sha256": _sha(data)}


ABSENT = {"size": None, "sha256": None}


# --- the funnel: uploads and execs on scripted scripts -----------------


class BatchFunnel:
    """Upload outcomes follow the upload script (item
    2's form: ok / timeout / rc). Exec outcomes follow
    the exec script, whose entries name their channel:
    ("batch", {slot: reading}) answers a batched read,
    ("probe", reading) answers a per-leg probe, and
    ("timeout",) raises on either. The staged script's
    name is asserted against the entry's channel, so a
    per-leg probe where a batched read belongs (or the
    reverse) fails the pin instead of answering it."""

    def __init__(self, upload_script, exec_script):
        self.upload_script = list(upload_script)
        self.exec_script = list(exec_script)
        self.upload_calls = 0
        self.exec_calls = 0
        self.batch_exec_calls = 0

    def __call__(self, *argv, timeout=None):
        if argv[0] == "upload":
            self.upload_calls += 1
            outcome = self.upload_script.pop(0)
            if outcome[0] == "timeout":
                raise subprocess.TimeoutExpired(argv, timeout)
            if outcome[0] == "rc":
                return subprocess.CompletedProcess(argv, outcome[1], "", "boom")
            assert outcome[0] == "ok", outcome
            return subprocess.CompletedProcess(argv, 0, "", "")
        assert argv[0] == "exec", argv
        self.exec_calls += 1
        outcome = self.exec_script.pop(0)
        if outcome[0] == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        script = Path(argv[argv.index("-f") + 1]).name
        if outcome[0] == "batch":
            assert "batch" in script, script
            self.batch_exec_calls += 1
            return subprocess.CompletedProcess(argv, 0, json.dumps(outcome[1]) + "\n", "")
        assert outcome[0] == "probe", outcome
        assert "batch" not in script, script
        return subprocess.CompletedProcess(argv, 0, json.dumps(outcome[1]) + "\n", "")


def load_launch_and_batch(tmp_path, funnel, transfer_calls=None):
    evict_package("runner_batch_unit")
    package = types.ModuleType("runner_batch_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_batch_unit"] = package
    foundation = types.ModuleType("runner_batch_unit.foundation")
    foundation.REPO = tmp_path
    foundation.PLATFORM_ARGV = tmp_path / "argv.py"
    foundation.colab = funnel
    foundation.json_object_from_output = _json_object_from_output
    journal = []
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda repo, session, stage, ok, detail="": journal.append(
            {"stage": stage, "ok": ok, "detail": detail}))

    def chunked_upload(*a, **k):
        if transfer_calls is not None:
            transfer_calls.append((a, k))
        return {"ok": True}

    foundation.transfer = types.SimpleNamespace(chunked_upload=chunked_upload)
    sys.modules["runner_batch_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    launch = load_module(
        "runner_batch_unit.launch", REPO / "sync" / "runner" / "launch.py", register=True)
    batch = load_module(
        "runner_batch_unit.upload_batch", REPO / "sync" / "runner" / "upload_batch.py", register=True)
    return launch, batch, journal


@pytest.fixture(autouse=True)
def fast_disciplines(monkeypatch):
    monkeypatch.setenv("VENUE_RUN_PROBE_ATTEMPTS", "3")
    monkeypatch.setenv("VENUE_RUN_PROBE_BACKOFF_S", "0")
    monkeypatch.setenv("VENUE_RUN_UPLOAD_ATTEMPTS", "3")
    monkeypatch.setenv("VENUE_RUN_UPLOAD_BACKOFF_S", "0")


def make_leg(tmp_path, name, data):
    src = tmp_path / name
    src.write_bytes(data)
    slot = f"runs/{TAG}/{name}"
    return src, slot, (name, len(data), _sha(data))


def drive_window(launch, batch, funnel, legs):
    """Ship every leg through upload_one under one face
    and finish the window, as execute does."""
    face = batch.WindowBatch(SESSION, TAG, {slot: spec for _src, slot, spec in legs})
    errors = []
    for src, _slot, spec in legs:
        err = launch.upload_one(SESSION, src, spec[0], TAG, remote_dir=f"runs/{TAG}", batch=face)
        errors.append(err)
    return face, errors


# --- the leaf's reads and compare ---------------------------------------


class ScriptedColab:
    """Exec outcomes only, item 4's leaf form:
    ("stdout", text) / ("timeout",) / ("fail", err)."""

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
    evict_package("runner_batch_leaf")
    package = types.ModuleType("runner_batch_leaf")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_batch_leaf"] = package
    foundation = types.ModuleType("runner_batch_leaf.foundation")
    foundation.REPO = tmp_path
    foundation.colab = colab
    foundation.json_object_from_output = _json_object_from_output
    # The transfer seam in the stub form production names:
    # no _session_stall_detail read, so the launch-health
    # gate reads no signal from it; the cluster bound is
    # the real transfer's.
    foundation.transfer = types.SimpleNamespace(HEALTH_FAILURE_CLUSTER=2)
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda *a, **k: None)
    sys.modules["runner_batch_leaf.foundation"] = foundation
    return load_module(
        "runner_batch_leaf.upload_batch", REPO / "sync" / "runner" / "upload_batch.py", register=True)


def test_read_slots_parses_and_names_its_slots(tmp_path):
    readings = {"runs/run-1/a.py": _reading(b"a" * 10), "runs/run-1/b.py": ABSENT}
    colab = ScriptedColab([("stdout", json.dumps(readings) + "\n")])
    leaf = load_leaf(tmp_path, colab)
    assert leaf.read_slots("sess", "run-1", "pre", ["runs/run-1/a.py", "runs/run-1/b.py"]) == readings
    assert colab.exec_calls == 1
    # The staged script names the window, the phase, and
    # every slot it reads — one exec for the whole set.
    script = (tmp_path / "var" / "upload-probe-run-1-batch-pre.py").read_text()
    assert "runs/run-1/a.py" in script and "runs/run-1/b.py" in script
    assert "hashlib.sha256" in script


def test_read_slots_unanswered_reads_none(tmp_path):
    # A stall, a refusal, and noise are the same face:
    # no evidence. One attempt, never a retry, never an
    # error — the caller falls back.
    for outcome in [("timeout",), ("fail", "boom"), ("stdout", "channel noise\n")]:
        colab = ScriptedColab([outcome])
        leaf = load_leaf(tmp_path, colab)
        assert leaf.read_slots("sess", "run-1", "post", ["runs/run-1/a.py"]) is None
        assert colab.exec_calls == 1


def test_matches_is_the_probes_own_compare():
    leaf = load_leaf(Path("/nonexistent-batch"), ScriptedColab([]))
    data = b"x" * 42
    assert leaf._matches(_reading(data), 42, _sha(data)) is True
    # A size match with foreign bytes is not verified.
    assert leaf._matches({"size": 42, "sha256": _sha(b"y" * 42)}, 42, _sha(data)) is False
    assert leaf._matches(ABSENT, 42, _sha(data)) is False
    assert leaf._matches(None, 42, _sha(data)) is False


# --- upload_one through one face: the exec count is the pin -------------


def test_window_of_three_legs_spends_two_probe_execs(tmp_path):
    """The item's specimen entire: three plain legs ship
    under one face — one batched pre read, three uploads,
    one batched post read. Two probe execs for the
    window; the per-leg form spends six. Each leg
    journals its probe verdict once, at the post read."""
    legs = [make_leg(tmp_path, "a.py", b"a" * 100),
            make_leg(tmp_path, "b.py", b"b" * 200),
            make_leg(tmp_path, "c.py", b"c" * 300)]
    pre = {slot: ABSENT for _src, slot, _spec in legs}
    post = {slot: _reading(src.read_bytes()) for src, slot, _spec in legs}
    funnel = BatchFunnel([("ok",)] * 3, [("batch", pre), ("batch", post)])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel)
    face, errors = drive_window(launch, batch, funnel, legs)
    assert errors == [None] * 3
    assert face.finish() is None
    assert funnel.exec_calls == 2 and funnel.batch_exec_calls == 2
    assert funnel.upload_calls == 3
    assert journal == [{"stage": "probe", "ok": True, "detail": name}
                       for name in ("a.py", "b.py", "c.py")]


def test_leg_already_verified_skips_inside_the_batch(tmp_path):
    """The batched pre read finds b.py's slot holding its
    verified bytes: item 2's skip, on the batched
    reading — no byte moves for b.py, the journal names
    the skip, and the window still spends two execs."""
    legs = [make_leg(tmp_path, "a.py", b"a" * 100),
            make_leg(tmp_path, "b.py", b"b" * 200),
            make_leg(tmp_path, "c.py", b"c" * 300)]
    pre = {slot: ABSENT for _src, slot, _spec in legs}
    pre[legs[1][1]] = _reading(b"b" * 200)
    post = {legs[0][1]: _reading(b"a" * 100), legs[2][1]: _reading(b"c" * 300)}
    funnel = BatchFunnel([("ok",)] * 2, [("batch", pre), ("batch", post)])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel)
    face, errors = drive_window(launch, batch, funnel, legs)
    assert errors == [None] * 3
    assert face.finish() is None
    assert funnel.upload_calls == 2 and funnel.exec_calls == 2
    assert journal == [
        {"stage": "probe", "ok": True,
         "detail": "b.py: upload skipped — the slot already holds the verified bytes"},
        {"stage": "probe", "ok": True, "detail": "a.py"},
        {"stage": "probe", "ok": True, "detail": "c.py"},
    ]


def test_pre_mismatch_leg_uploads_under_its_own_retry_discipline(tmp_path):
    """A leg whose batched pre reading mismatches still
    uploads under its own discipline: the transient
    timeout retries inside the budget and lands, and
    the leg verifies at the batched post read — it is
    not failed on the pre reading, and its verify is
    not a per-leg probe."""
    legs = [make_leg(tmp_path, "a.py", b"a" * 100)]
    slot = legs[0][1]
    pre = {slot: {"size": 100, "sha256": _sha(b"z" * 100)}}
    post = {slot: _reading(b"a" * 100)}
    funnel = BatchFunnel([("timeout",), ("ok",)], [("batch", pre), ("batch", post)])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel)
    face, errors = drive_window(launch, batch, funnel, legs)
    assert errors == [None]
    assert face.finish() is None
    assert funnel.upload_calls == 2 and funnel.exec_calls == 2
    assert journal == [{"stage": "probe", "ok": True, "detail": "a.py"}]


def test_post_mismatch_fails_finish_with_the_standing_faces(tmp_path):
    """A leg whose batched post reading carries foreign
    bytes fails the window at finish() with the per-leg
    form's own error string, its journal entry False —
    and the window's other legs journal their true
    verdicts beside it."""
    legs = [make_leg(tmp_path, "a.py", b"a" * 100),
            make_leg(tmp_path, "c.py", b"c" * 300)]
    pre = {slot: ABSENT for _src, slot, _spec in legs}
    foreign = _sha(b"z" * 300)
    post = {legs[0][1]: _reading(b"a" * 100),
            legs[1][1]: {"size": 300, "sha256": foreign}}
    funnel = BatchFunnel([("ok",)] * 2, [("batch", pre), ("batch", post)])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel)
    face, errors = drive_window(launch, batch, funnel, legs)
    assert errors == [None] * 2
    err = face.finish()
    assert err == (f"upload verify: c.py landed with sha256 {foreign}, "
                   f"expected {_sha(b'c' * 300)} — the slot holds foreign bytes")
    assert journal == [{"stage": "probe", "ok": True, "detail": "a.py"},
                       {"stage": "probe", "ok": False, "detail": "c.py"}]


def test_post_size_mismatch_names_the_landed_size(tmp_path):
    """The size face of the same rule: the error names
    the landed size against the expected, exactly as
    the per-leg probe's does."""
    legs = [make_leg(tmp_path, "a.py", b"a" * 100)]
    slot = legs[0][1]
    funnel = BatchFunnel([("ok",)], [("batch", {slot: ABSENT}),
                                      ("batch", {slot: {"size": 90, "sha256": _sha(b"a" * 90)}})])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel)
    face, errors = drive_window(launch, batch, funnel, legs)
    assert errors == [None]
    assert face.finish() == "upload verify: a.py landed at 90 bytes, expected 100"
    assert journal == [{"stage": "probe", "ok": False, "detail": "a.py"}]


def test_pre_read_stall_abstains_to_the_per_leg_form(tmp_path):
    """The batched pre read stalls: the face abstains
    and the leg rides item 2's form entire — its own
    pre-probe, its upload, its own post verify. The
    failed batched read costs one exec and fails
    nothing."""
    legs = [make_leg(tmp_path, "a.py", b"a" * 100)]
    funnel = BatchFunnel(
        [("ok",)],
        [("timeout",), ("probe", ABSENT), ("probe", _reading(b"a" * 100))])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel)
    face, errors = drive_window(launch, batch, funnel, legs)
    assert errors == [None]
    assert face.finish() is None
    assert funnel.exec_calls == 3 and funnel.batch_exec_calls == 0
    assert funnel.upload_calls == 1
    assert journal == [{"stage": "probe", "ok": True, "detail": "a.py"}]


def test_post_read_stall_falls_back_to_per_leg_verifies(tmp_path):
    """The batched post read stalls: no deferred leg is
    left unverified — each falls back to its own
    probe_slot verify under the standing discipline,
    and the window completes on those verdicts."""
    legs = [make_leg(tmp_path, "a.py", b"a" * 100),
            make_leg(tmp_path, "b.py", b"b" * 200)]
    pre = {slot: ABSENT for _src, slot, _spec in legs}
    funnel = BatchFunnel(
        [("ok",)] * 2,
        [("batch", pre), ("timeout",),
         ("probe", _reading(b"a" * 100)), ("probe", _reading(b"b" * 200))])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel)
    face, errors = drive_window(launch, batch, funnel, legs)
    assert errors == [None] * 2
    assert face.finish() is None
    assert funnel.exec_calls == 4 and funnel.batch_exec_calls == 1
    assert journal == [{"stage": "probe", "ok": True, "detail": "a.py"},
                       {"stage": "probe", "ok": True, "detail": "b.py"}]


def test_unpriced_leg_rides_the_standing_form_beside_batched_legs(tmp_path):
    """A leg the face did not price is never consulted:
    driven with the face in hand, it runs the per-leg
    form (its own two probes) while the priced leg
    batches around it."""
    priced = make_leg(tmp_path, "a.py", b"a" * 100)
    unpriced = make_leg(tmp_path, "u.py", b"u" * 50)
    funnel = BatchFunnel(
        [("ok",), ("ok",)],
        [("batch", {priced[1]: ABSENT}),
         ("probe", ABSENT), ("probe", _reading(b"u" * 50)),
         ("batch", {priced[1]: _reading(b"a" * 100)})])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel)
    face = batch.WindowBatch(SESSION, TAG, {priced[1]: priced[2]})
    assert launch.upload_one(SESSION, priced[0], "a.py", TAG, remote_dir=f"runs/{TAG}", batch=face) is None
    assert launch.upload_one(SESSION, unpriced[0], "u.py", TAG, remote_dir=f"runs/{TAG}", batch=face) is None
    assert face.finish() is None
    assert funnel.exec_calls == 4 and funnel.batch_exec_calls == 2
    assert funnel.upload_calls == 2


def test_threshold_boundary_leg(tmp_path):
    """The split's boundary is the standing threshold:
    a leg at exactly 50 MiB rides the plain path and
    batches; a leg one byte over rides the chunked
    transfer inside upload_one, and the face is never
    consulted for it — no probe exec at all."""
    at = tmp_path / "at.bin"
    at.write_bytes(b"a" * THRESHOLD)
    over = tmp_path / "over.bin"
    over.write_bytes(b"o" * (THRESHOLD + 1))
    at_slot = f"runs/{TAG}/at.bin"
    over_slot = f"runs/{TAG}/over.bin"
    transfer_calls = []
    funnel = BatchFunnel(
        [("ok",)],
        [("batch", {at_slot: ABSENT}), ("batch", {at_slot: _reading(b"a" * THRESHOLD)})])
    launch, batch, journal = load_launch_and_batch(tmp_path, funnel, transfer_calls)
    face = batch.WindowBatch(SESSION, TAG, {
        at_slot: ("at.bin", THRESHOLD, _sha(b"a" * THRESHOLD)),
        over_slot: ("over.bin", THRESHOLD + 1, _sha(b"o" * (THRESHOLD + 1)))})
    assert launch.upload_one(SESSION, at, "at.bin", TAG, remote_dir=f"runs/{TAG}", batch=face) is None
    assert launch.upload_one(SESSION, over, "over.bin", TAG, remote_dir=f"runs/{TAG}", batch=face) is None
    assert face.finish() is None
    assert len(transfer_calls) == 1
    assert funnel.exec_calls == 2 and funnel.upload_calls == 1
    # The journal order is the production face's: the
    # transfer leg journals its upload outcome as it lands,
    # while the batched leg's probe outcome journals at the
    # face's post read (finish) — the deferred verify's
    # outcome is not known, or journaled, before then.
    assert journal == [{"stage": "upload", "ok": True, "detail": "over.bin"},
                       {"stage": "probe", "ok": True, "detail": "at.bin"}]


# --- window_batch: the pricing and its exclusions ------------------------


def load_leaf_with_pricing(tmp_path, colab, clone_names):
    """The leaf with its call-time pricing helpers
    stubbed at their contracts (manifest entries resolve
    against the job's manifest dir; the payload sources
    are the scripted clone set)."""
    leaf = load_leaf(tmp_path, colab)
    shape = types.ModuleType("runner_batch_leaf.manifest_shape")
    shape.manifest_entry_path = lambda job, entry, venue_root=None: Path(job["manifest_dir"]) / entry
    sys.modules["runner_batch_leaf.manifest_shape"] = shape
    clone = types.ModuleType("runner_batch_leaf.payload_clone")
    clone.parse_payload_sources = lambda job: {name: {} for name in clone_names}
    sys.modules["runner_batch_leaf.payload_clone"] = clone
    return leaf


def test_window_batch_prices_only_the_legs_it_can_stand_behind(tmp_path):
    """The priced set is execute's upload_one leg set
    minus the exclusions: a payload-clone leg (never
    reaches upload_one), a sealed-byte leg (its shipped
    bytes are not the on-disk file's), a leg over the
    chunk threshold (rides the transfer), and a leg
    whose source does not stand (execute's own failure
    names it). What remains: the script, the plain
    manifest leg, and the staged extra — each priced at
    its slot with its size and hash."""
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "payload.py").write_bytes(b"script-bytes")
    (job_dir / "a.bin").write_bytes(b"a" * 10)
    (job_dir / "clone.bin").write_bytes(b"c" * 10)
    (job_dir / "sealed.bin").write_bytes(b"s" * 10)
    big = job_dir / "big.bin"
    big.write_bytes(b"")
    with open(big, "r+b") as fh:
        fh.truncate(THRESHOLD + 1)
    extra = tmp_path / "x.bin"
    extra.write_bytes(b"x" * 7)
    job = {"script": "payload.py", "manifest_dir": str(job_dir),
           "uploads": ["a.bin", "clone.bin", "sealed.bin", "big.bin", "missing.bin"]}
    ctx = {"sealed_upload_bytes": {"sealed.bin": b"register-bytes"},
           "extra_uploads": [(extra, "sub/x.bin")]}
    leaf = load_leaf_with_pricing(tmp_path, ScriptedColab([]), {"clone.bin"})
    face = leaf.window_batch(SESSION, job, ctx, job_dir / "payload.py",
                             "runs/run-1/payload.py", "run-1", THRESHOLD)
    assert face is not None
    assert set(face.legs) == {"runs/run-1/payload.py", "runs/run-1/a.bin", "runs/run-1/sub/x.bin"}
    assert face.legs["runs/run-1/a.bin"] == ("a.bin", 10, _sha(b"a" * 10))
    assert face.legs["runs/run-1/payload.py"] == (
        "runs/run-1/payload.py", len(b"script-bytes"), _sha(b"script-bytes"))


def test_window_batch_with_no_priceable_leg_is_none(tmp_path):
    """A window whose only manifest leg rides the
    payload clone carries no batch face at all — the
    window runs exactly as before."""
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "clone.bin").write_bytes(b"c" * 10)
    job = {"script": "payload.py", "manifest_dir": str(job_dir), "uploads": ["clone.bin"]}
    leaf = load_leaf_with_pricing(tmp_path, ScriptedColab([]), {"clone.bin"})
    assert leaf.window_batch(SESSION, job, {}, None, "runs/run-1/payload.py",
                             "run-1", THRESHOLD) is None


# --- execute's wiring, the leaf stubbed at its contract ------------------


class StubBatchFace:
    constructed = []
    finish_result = None

    def __init__(self, run_id):
        StubBatchFace.constructed.append(run_id)
        self.run_id = run_id
        self.finish_calls = 0

    def finish(self, heartbeat=None):
        self.finish_calls += 1
        return StubBatchFace.finish_result


class StubWindowResume:
    constructed = []

    def __init__(self, rec, session, run_id, beat, log):
        StubWindowResume.constructed.append(run_id)

    def skip_if_verified(self, slot, name, src):
        return False


def load_execute(repo_root: Path, calls: list):
    evict_package("runner_batch_exec_unit")
    package = types.ModuleType("runner_batch_exec_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_batch_exec_unit"] = package
    foundation = types.ModuleType("runner_batch_exec_unit.foundation")
    foundation.REPO = repo_root
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "root_pid=4321\nlaunched\n", "")
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda *a, **k: None, finish_job=lambda *a, **k: None)
    foundation.mirror = lambda op: None
    foundation.now = lambda: STARTED
    sys.modules["runner_batch_exec_unit.foundation"] = foundation
    saves = []

    def save_record(rec):
        saves.append(json.loads(json.dumps(rec)))

    def upload_one(session, src, dest_name, tag, remote_dir=None, heartbeat=None, batch=None):
        if heartbeat is not None:
            heartbeat()
        calls.append((dest_name, batch))
        return None

    def window_batch(session, job, ctx, script_src, remote_script, run_id, threshold, heartbeat=None):
        return StubBatchFace(run_id)

    for leaf, attrs in (
        ("launch", {
            "build_launch_stamp": lambda remote_script, remote_out, job_args, run_id, results=None: "STAMP",
            "drive_branch_window": lambda *a, **k: None,
            "ensure_run_dir": lambda session, run_id, **k: None,
            "ensure_run_subdirs": lambda session, run_id, subdirs, **k: None,
            "rewrite_upload_args": lambda args, names, run_id: list(args),
            "run_upload_dir": lambda run_id: f"runs/{run_id}",
            "stamp_transport_span": lambda rec: None,
            "upload_one": upload_one,
            "upload_seed_files": lambda session, seed_ctx, run_id, **k: None,
            "UPLOAD_CHUNK_THRESHOLD_BYTES": THRESHOLD,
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
            # The collector's evidence save in miniature:
            # saves through the harness's own writer and
            # returns the record, as the real one does.
            "save_collector_evidence": lambda rec, caller=None: (save_record(rec), rec)[1],
            "stamp_evidence": lambda rec, leg, **kw: rec.update(evidence_leg=leg),
            "stamp_collector": lambda rec, caller: None,
            "stamp_consumption": lambda rec, note, **kw: False,
        }),
        ("warnings", {"name_warnings": lambda *a: None}),
        ("window_resume", {"WindowResume": StubWindowResume}),
        ("upload_batch", {"window_batch": window_batch}),
    ):
        stub = types.ModuleType(f"runner_batch_exec_unit.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"runner_batch_exec_unit.{leaf}"] = stub
    execute_mod = load_module(
        "runner_batch_exec_unit.execute", REPO / "sync" / "runner" / "execute.py", register=True)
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
    return {"job_name": "batch-job", "job": job, "run_id": rec["run_id"], "rec": rec,
            "session": SESSION, "shape": {}, "seed_ctx": None, "branch_ctx": None,
            "transport": {"kind": "bundle"}, "usage_before": "", "extra_args": [],
            "detach_flag": True, "use_lease": True}


def _rec(run_id, **kw):
    rec = {"run_id": run_id, "job": "batch-job", "state": "starting",
           "transport": {"kind": "bundle", "bytes_moved": 0}, "caller": "test-caller"}
    rec.update(kw)
    return rec


def test_fresh_window_builds_the_batch_threads_it_and_finishes(tmp_path, capsys):
    """A fresh window builds the face once, threads it
    to every upload_one leg, and finishes it inside the
    window — the batched post read is the window's
    verify, and the launch proceeds on its verdict."""
    run_id = "batch-job-20261202T000000Z"
    rec = _rec(run_id)
    StubBatchFace.constructed = []
    StubBatchFace.finish_result = None
    StubWindowResume.constructed = []
    calls = []
    execute_mod, _saves = load_execute(tmp_path / "repo", calls)
    ctx = _window_ctx(tmp_path, rec)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert StubBatchFace.constructed == [run_id]
    assert [name for name, _batch in calls] == [f"runs/{run_id}/payload.py", "a.bin", "b.bin"]
    faces = {id(batch) for _name, batch in calls}
    assert len(faces) == 1
    face = calls[0][1]
    assert isinstance(face, StubBatchFace) and face.finish_calls == 1


def test_finish_error_fails_the_window_before_launch(tmp_path, capsys):
    """The batched post read's verdict is the window's:
    a finish error fails the launch pre-launch with the
    standing verify error, and no launch is attempted
    on unverified legs."""
    run_id = "batch-job-20261202T000100Z"
    rec = _rec(run_id)
    StubBatchFace.constructed = []
    StubBatchFace.finish_result = "upload verify: a.bin landed at 9 bytes, expected 10"
    calls = []
    execute_mod, _saves = load_execute(tmp_path / "repo", calls)
    ctx = _window_ctx(tmp_path, rec)
    assert execute_mod.execute(ctx) != 0
    capsys.readouterr()
    assert rec["state"] != "complete"


def test_resumed_window_builds_no_batch(tmp_path, capsys):
    """A resumed window abstains entire: item 4's resume
    face owns its evidence, the batch face is never
    built, and the legs ride upload_one with no batch
    in hand."""
    run_id = "batch-job-20261202T000200Z"
    rec = _rec(run_id, resumed=True)
    StubBatchFace.constructed = []
    StubBatchFace.finish_result = None
    StubWindowResume.constructed = []
    calls = []
    execute_mod, _saves = load_execute(tmp_path / "repo", calls)
    ctx = _window_ctx(tmp_path, rec)
    assert execute_mod.execute(ctx) == 0
    capsys.readouterr()
    assert StubWindowResume.constructed == [run_id]
    assert StubBatchFace.constructed == []
    assert all(batch is None for _name, batch in calls)
    assert len(calls) == 3

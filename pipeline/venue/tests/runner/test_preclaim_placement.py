import importlib.util
"""The daemonize pre-claim's placement composition
(claims.spawn_daemon over placement_preclaim): the
fire's placement face settled before the claim is
written.

The deaths this cures: a daemonize fire whose named
target verdicts refusal-grade met the refusal in its
child, standing over the record the parent had already
written — the record stranded in "claiming" past its
deadline, unadopted and unsettled, the refusal living
only in the child's daemon log (lane 02's six sqlproof
fires on one STALE target; gate2's T054556Z on the same
form). These pins drive claims.py against the same stub
foundation as test_claims.py, with the fleet faces
standing in a tmp var dir (the VENUE_RUNNER_VAR seam
dispatch itself reads): a refusal-grade target refuses
at the parent — no record written, no child spawned,
the refusal store face standing — and an OK target, a
busy target, and an unnamed fire proceed untouched.

The machinery-chosen half (the run-acquire-failover
line): an unnamed Colab fire's child machinery-chooses
its session (placement.choose_face) and stamps the
choice at birth with no refusal priced, so a chosen
session standing refusal-grade at fire time was
discovered over the born record (lane 02's T050621Z:
the chosen session's lease window ending between the
sampler's face and the bind, its lineage rolling in
the same act). The parent now composes the choice by
the machinery's own form and prices the chosen session
through the same refusal, before the mint: the pins
below stand a composed choice naming the STALE target
(the choice seam stubbed to the machinery's own stamp,
composed while the target's evidence read eligible —
the face moved before the verdict read, the
specimen's class) and the parent refuses on the real
verdict face; a choice over the real faces naming an
admitting session proceeds; a choice that cannot be
composed, and a load face with no eligible session,
proceed untouched — the pre-claim never invents a
refusal; and a fire whose kind is not the Colab form
composes no choice at all.
"""

import json
import sys
import types
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

STARTED = "2026-12-09T04:05:00+00:00"
MANIFEST = {
    "name": "job",
    "uploads": [],
    "script": "adapters/colab/snippets/channels/shell_job.py",
    "outputs": ["verdicts.json"],
    "timeout_s": 60,
    "footprint": {"workers": 1},
    "heartbeat": "hb.txt",
    "results": {"route": "pull"},
}
STALE_TARGET = "fable-fern-11"
OK_TARGET = "fable-fern-12"
BUSY_TARGET = "fable-fern-13"
UNKNOWN_TARGET = "fable-fern-14"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def _store(runs):
    return sys.modules[
        "runner_preclaim_placement_unit.records_store"].Store(
        runs.parent / "runs.db")


def load_claims(runs: Path):
    package = types.ModuleType("runner_preclaim_placement_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_preclaim_placement_unit"] = package
    foundation = types.ModuleType("runner_preclaim_placement_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STARTED
    foundation.epoch = lambda value: None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.boot_id = lambda: "test-boot"
    foundation.colab_bin = lambda: "/stub/bin/colab"
    foundation.lease = types.SimpleNamespace(
        load_config=lambda repo: {},
        resolve_caller=lambda repo, flag=None, env=None: flag if flag is not None else env)
    sys.modules["runner_preclaim_placement_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_preclaim_placement_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    return load_module("runner_preclaim_placement_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)


def fleet(tmp_path, monkeypatch):
    """The fleet faces in a tmp var dir, read through the
    VENUE_RUNNER_VAR seam: the STALE target carries an
    open episode, the OK and BUSY targets fresh faces
    with no findings (the BUSY target's live tree stands
    as a run record in the runs dir, written by its
    specimen), and the UNKNOWN target has no face at
    all. No session pin rides the environment."""
    var = tmp_path / "var"
    var.mkdir()
    (var / f"liveness-{STALE_TARGET}.json").write_text(json.dumps(
        {"open": {"pulse-failing": {"since": "2026-12-09T03:58:00+00:00",
                                    "detail": "last pulse result 'failed'"}}}))
    (var / f"liveness-{OK_TARGET}.json").write_text(json.dumps({"open": {}}))
    (var / f"liveness-{BUSY_TARGET}.json").write_text(json.dumps({"open": {}}))
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(var))
    monkeypatch.delenv("VENUE_RUN_SESSION", raising=False)
    return var


def manifest(tmp_path):
    path = tmp_path / "job.json"
    path.write_text(json.dumps(MANIFEST))
    return path


def fake_child(claims):
    """The daemon child faked, everything else real (the
    form suite's form): returns (patcher, spawned), the
    venue-run argv list the parent handed its child."""
    child = mock.Mock()
    child.pid = 4242
    real_popen = claims.subprocess.Popen
    spawned = []

    def fake_popen(argv, *args, **kwargs):
        if any(str(a).endswith("venue-run") for a in argv):
            spawned.append(argv)
            return child
        return real_popen(argv, *args, **kwargs)

    return mock.patch.object(claims.subprocess, "Popen", fake_popen), spawned


def test_spawn_daemon_refuses_a_stale_pinned_target_before_claiming(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    patcher, spawned = fake_child(claims)
    with patcher:
        try:
            claims.spawn_daemon("job", ["job", "--session", STALE_TARGET], manifest(tmp_path))
        except ValueError as exc:
            refusal = str(exc)
        else:
            raise AssertionError("expected the placement refusal")
    # The refusal is dispatch's own line entire: the
    # verdict, the episode it read, and the live
    # alternative the same face names.
    assert refusal.startswith(f"placement refused: {STALE_TARGET} verdicts STALE")
    assert "open episode pulse-failing" in refusal
    assert f"live alternative: {OK_TARGET}" in refusal
    # No child spawned, and no record written: the claim
    # the child would have stranded on was never born.
    # (Pre-cure this fire proceeded at the parent and its
    # record stranded in "claiming".)
    assert spawned == []
    assert not runs.exists() or list(runs.glob("*.json")) == []
    # The refusal store face stands, as dispatch's leg
    # writes it: the verdict entire beside the records.
    # A refusal is not a run record, so the store's
    # subdirectory is its home. The stub foundation
    # carries no lease seam, so the entry's caller
    # stands None.
    entries = list((runs / "refusals").glob("*.json"))
    assert len(entries) == 1
    entry = json.loads(entries[0].read_text())
    assert entry["kind"] == "placement-refusal"
    assert entry["job"] == "job"
    assert entry["caller"] is None
    assert entry["target"] == STALE_TARGET
    assert entry["verdict"] == "STALE"
    assert entry["refusal"] == refusal


def test_spawn_daemon_refuses_an_unknown_pinned_target_before_claiming(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    patcher, spawned = fake_child(claims)
    with patcher:
        try:
            claims.spawn_daemon("job", ["job", "--session", UNKNOWN_TARGET], manifest(tmp_path))
        except ValueError as exc:
            refusal = str(exc)
        else:
            raise AssertionError("expected the placement refusal")
    # UNKNOWN is the refusal set's other half: no evidence
    # either way refuses on the same terms as STALE.
    assert refusal.startswith(f"placement refused: {UNKNOWN_TARGET} verdicts UNKNOWN")
    assert spawned == []
    assert not runs.exists() or list(runs.glob("*.json")) == []
    entries = list((runs / "refusals").glob("*.json"))
    assert len(entries) == 1
    assert json.loads(entries[0].read_text())["verdict"] == "UNKNOWN"


def test_spawn_daemon_proceeds_on_an_ok_pinned_target(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    patcher, spawned = fake_child(claims)
    with patcher:
        claimed, _log_path = claims.spawn_daemon(
            "job", ["job", "--session", OK_TARGET], manifest(tmp_path))
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    assert rec["run_id"] == claimed
    assert rec["state"] == "claiming"
    assert rec["daemon_child_pid"] == 4242
    # The parent stamps no placement block: the
    # composition is a birth gate, and the child's own
    # leg stamps the block at its birth, as before.
    assert "placement" not in rec
    assert not (runs / "refusals").exists()


def test_spawn_daemon_proceeds_on_a_busy_target(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    var = fleet(tmp_path, monkeypatch)
    # The busy target's live tree: a non-terminal record
    # naming the session, fresh on disk.
    runs.mkdir(parents=True)
    _store(runs).append_with_outbox(
        {"run_id": "job-20260101T000000Z", "job": "job",
         "state": "polling", "session": BUSY_TARGET,
         "started_at": "2026-01-01T00:00:00+00:00",
         "last_evidence_at": "2026-01-01T00:00:00+00:00"})
    patcher, spawned = fake_child(claims)
    with patcher:
        claimed, _log_path = claims.spawn_daemon(
            "job", ["job", "--session", BUSY_TARGET], manifest(tmp_path))
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    assert rec["state"] == "claiming"
    assert not (runs / "refusals").exists()
    # The face the leg composes for a busy target, read
    # direct: the sampler face composes OK at the leg's
    # read — BUSY is never refusal-grade at this leg, so
    # no refusal rides the face.
    placement = load_module(
        "runner_preclaim_placement_unit.placement",
        REPO / "sync" / "runner" / "placement.py", register=True)
    block, refusal = placement.fire_face(BUSY_TARGET, var_dir=var, runs_dir=runs)
    assert refusal is None
    assert block["verdict"] == "OK"
    assert "no open findings" in block["evidence"]


def test_spawn_daemon_proceeds_unnamed_untouched(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    patcher, spawned = fake_child(claims)
    with patcher:
        claimed, _log_path = claims.spawn_daemon("job", ["job"], manifest(tmp_path))
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    # The standing birth entire: the unnamed form runs
    # no leg, so the parent's composition leaves the
    # claim exactly as it stood before the cure.
    assert rec["state"] == "claiming"
    assert rec["claim_by"] == "daemonize-parent"
    assert rec["birth_form"] == "daemonize"
    assert rec["daemon_child_pid"] == 4242
    assert rec["daemon_boot_id"] == "test-boot"
    assert "placement" not in rec
    assert not (runs / "refusals").exists()


def test_spawn_daemon_repeat_override_reaches_the_parent_gate(tmp_path, monkeypatch):
    """The daemonize form's inert override (lane 02's d1
    re-fire specimen): --repeat-override reached only the
    child's dispatch gate, which a convicted fire never lives
    to see — the parent's pre-claim gate called dispatch_gate
    with no override reason and refused, and the fire
    proceeded only on a journaled store grant. The parent now
    forwards the presented reason: without the flag the
    convicted fire refuses at the parent (no claim, no
    child); with it, the gate admits and the claim proceeds."""
    import pytest

    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    repeatcheck = load_module(
        "runner_preclaim_placement_unit.repeatcheck",
        REPO / "sync" / "runner" / "repeatcheck.py", register=True)
    calls = []

    def fake_gate(job_name, job, **kwargs):
        calls.append(kwargs.get("override_reason"))
        if kwargs.get("override_reason") is None:
            return {"verdict": "CONVICTED"}, None, "repeat-failure refusal: fictional conviction"
        return {"verdict": "OVERRIDE"}, {"reason": kwargs["override_reason"]}, None

    monkeypatch.setattr(repeatcheck, "dispatch_gate", fake_gate)
    patcher, spawned = fake_child(claims)
    with patcher:
        with pytest.raises(ValueError, match="repeat-failure refusal"):
            claims.spawn_daemon("job", ["job"], manifest(tmp_path))
        assert calls == [None]
        assert spawned == []
        claimed, _log_path = claims.spawn_daemon(
            "job", ["job", "--repeat-override", "row_segments cure landed"], manifest(tmp_path))
    assert calls == [None, "row_segments cure landed"]
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    assert rec["state"] == "claiming"


def load_placement():
    """The placement leaf loaded under the suite's stub
    package, registered so the pre-claim's call-time
    seam read (from . import placement) returns this
    same module object — the object a specimen patches
    is the object the composition prices through."""
    return load_module(
        "runner_preclaim_placement_unit.placement",
        REPO / "sync" / "runner" / "placement.py", register=True)


def counting_choice(placement_mod):
    """The machinery's own choose_face wrapped in a
    counting delegate: returns (patcher, calls), each
    call's kwargs recorded, the real choice composed."""
    real = placement_mod.choose_face
    calls = []

    def delegate(**kwargs):
        calls.append(kwargs)
        return real(**kwargs)

    return mock.patch.object(placement_mod, "choose_face", delegate), calls


def composed_choice_naming(session, sampled, tree="job"):
    """A choice face in placement.choose_face's own
    stamp form, composed by the machinery over the load
    face as it stood when the named session's evidence
    read eligible."""
    loads = {name: 0 for name in sampled}
    basis = "power-of-two-choices: less loaded of two sampled"
    return {
        "form": "p2c", "target": None, "verdict": None,
        "evidence": (f"{basis}: sampled {', '.join(sampled)} with loads "
                     f"{loads}; chose {session}"),
        "resolved": session, "session": None,
        "choice": {"session": session, "sampled": list(sampled),
                   "loads": loads, "basis": basis,
                   "spread_cap": 3, "tree": tree},
    }


def test_spawn_daemon_refuses_a_machinery_chosen_refusal_grade_session(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    placement = load_placement()
    # The choice seam stands in for the machinery's own
    # composition over the load face as it stood when
    # the STALE target's evidence read eligible (an
    # idle, load-free session on the sampler's face);
    # the face moved before the parent's verdict read —
    # the target's liveness file now carries its open
    # episode entire, the lineage-rolling specimen's
    # shape compressed into the suite. The verdict read
    # itself is the real face over the real fleet.
    choice = composed_choice_naming(STALE_TARGET, [STALE_TARGET, OK_TARGET])
    patcher_choice = mock.patch.object(
        placement, "choose_face", lambda **kwargs: choice)
    patcher, spawned = fake_child(claims)
    with patcher_choice, patcher:
        try:
            claims.spawn_daemon("job", ["job"], manifest(tmp_path), venue="colab")
        except ValueError as exc:
            refusal = str(exc)
        else:
            raise AssertionError("expected the placement refusal")
    # The refusal is the leg's own line for the chosen
    # session, entire: the verdict, the episode it read,
    # and the live alternative the same face names.
    assert refusal.startswith(f"placement refused: {STALE_TARGET} verdicts STALE")
    assert "open episode pulse-failing" in refusal
    assert "live alternative:" in refusal
    # No child spawned, and no record written: the
    # claim the child would have stranded on was never
    # born. (Pre-cure this fire proceeded at the parent
    # and the refusal was discovered over its record.)
    assert spawned == []
    assert not runs.exists() or list(runs.glob("*.json")) == []
    # The refusal store face stands, as the leg writes
    # it: the chosen session's verdict entire beside
    # the records, the entry's caller None on the stub
    # foundation, as on the named form.
    entries = list((runs / "refusals").glob("*.json"))
    assert len(entries) == 1
    entry = json.loads(entries[0].read_text())
    assert entry["kind"] == "placement-refusal"
    assert entry["job"] == "job"
    assert entry["caller"] is None
    assert entry["target"] == STALE_TARGET
    assert entry["verdict"] == "STALE"
    assert entry["refusal"] == refusal


def test_spawn_daemon_proceeds_on_a_machinery_chosen_admitting_session(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    placement = load_placement()
    patcher_choice, calls = counting_choice(placement)
    patcher, spawned = fake_child(claims)
    with patcher_choice, patcher:
        claimed, _log_path = claims.spawn_daemon(
            "job", ["job"], manifest(tmp_path), venue="colab")
    # The composition ran at the parent, on the child's
    # own terms: the machinery's choice form over the
    # fleet faces, the job's tree its argument. The
    # eligible face (the OK and busy targets) admits
    # either sample, so the fire proceeds.
    assert len(calls) == 1
    assert calls[0]["tree"] == "job"
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    assert rec["state"] == "claiming"
    # The parent stamps no placement block on this form
    # either: the composition is a birth gate, and the
    # child's own leg stamps the choice at its birth.
    assert "placement" not in rec
    assert not (runs / "refusals").exists()


def test_spawn_daemon_proceeds_when_the_choice_cannot_be_composed(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    placement = load_placement()

    def uncomposable(**kwargs):
        raise RuntimeError("the load face does not stand")

    patcher_choice = mock.patch.object(placement, "choose_face", uncomposable)
    patcher, spawned = fake_child(claims)
    with patcher_choice, patcher:
        claimed, _log_path = claims.spawn_daemon(
            "job", ["job"], manifest(tmp_path), venue="colab")
    # The fallback, as named on the code's face: the
    # pre-claim never invents a refusal, so the fire
    # proceeds to the child untouched — its own
    # composition is the standing read.
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    assert rec["state"] == "claiming"
    assert not (runs / "refusals").exists()


def test_spawn_daemon_proceeds_when_no_session_is_eligible(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    # A load face with no eligible session: the one
    # standing face verdicts STALE, and no other
    # evidence stands. The machinery's choice composes
    # and chooses nothing.
    var = tmp_path / "var"
    var.mkdir()
    (var / f"liveness-{STALE_TARGET}.json").write_text(json.dumps(
        {"open": {"pulse-failing": {"since": "2026-12-09T03:58:00+00:00",
                                    "detail": "last pulse result 'failed'"}}}))
    monkeypatch.setenv("VENUE_RUNNER_VAR", str(var))
    monkeypatch.delenv("VENUE_RUN_SESSION", raising=False)
    patcher, spawned = fake_child(claims)
    with patcher:
        claimed, _log_path = claims.spawn_daemon(
            "job", ["job"], manifest(tmp_path), venue="colab")
    # A choice of nothing is not a verdict on a
    # session: the fire proceeds unpinned, the child's
    # standing form — no refusal is composed and no
    # store face is written.
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    assert rec["state"] == "claiming"
    assert not (runs / "refusals").exists()


def test_spawn_daemon_composes_no_choice_off_the_colab_kind(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    placement = load_placement()
    patcher_choice, calls = counting_choice(placement)
    # A local fire's unnamed face runs no leg in its
    # child (its birth reads fire_face's no-leg-ran
    # face), so the parent composes no choice for it:
    # pricing the Colab choice here would refuse or
    # admit a fire on a session its child never binds.
    patcher, spawned = fake_child(claims)
    with patcher_choice, patcher:
        claimed, _log_path = claims.spawn_daemon(
            "job", ["job"], manifest(tmp_path), venue="local")
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    assert rec["state"] == "claiming"
    assert calls == []
    assert not (runs / "refusals").exists()


def test_spawn_daemon_reads_no_pin_past_the_job_args_break(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    fleet(tmp_path, monkeypatch)
    patcher, spawned = fake_child(claims)
    with patcher:
        # A --session token in the job's own argv (after
        # --) is not the runner's pin: the child reads
        # none there, so the parent composes none — the
        # STALE face standing for that name does not
        # refuse this unnamed fire.
        claimed, _log_path = claims.spawn_daemon(
            "job", ["job", "--", "--session", STALE_TARGET], manifest(tmp_path))
    assert len(spawned) == 1
    rec = _store(runs).read(claimed)
    assert rec["state"] == "claiming"
    assert not (runs / "refusals").exists()

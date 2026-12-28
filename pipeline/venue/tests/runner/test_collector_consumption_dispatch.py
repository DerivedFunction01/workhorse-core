"""Collector consumption stamps, third formation —
the dispatch front end's failure legs, split from
test_collector_consumption.py along the formation seam:
the parent suite carries the primitive and the first
two formations' pins; this sibling carries the third
formation's (dispatch's seed / branch / refusal legs
and the grouped envelope's branch / acquire legs, each
closing through execute.close_launch_failure).
"""

import importlib.util
import json
import os
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

import pytest  # noqa: E402

# The real env home, loaded by path: the production
# foundation binds env the same way.
def _real_env():
    spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", REPO / "env.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


START = datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc)


def _now_factory():
    ticks = [0]

    def _now():
        ticks[0] += 1
        return (START + timedelta(seconds=7 * ticks[0])).isoformat()

    return _now


def _store(runs: Path):
    return sys.modules[f"{PKG3}.records_store"].Store(runs.parent / "runs.db")


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


# --- the third formation: the dispatch front end's failure legs --------
#
# The dispatch front end (dispatch.launch) and the grouped
# envelope's Colab leg (colab_envelope.launch_grouped) held
# the same failed-launch class one layer earlier than the
# launch window: the seed build, the branch transport
# setup, the lease-path refusals, the acquire / admission /
# saturation verdicts terminalized the claimed record with
# a bare update + save — no outbox event, no consumption
# stamp. Their delivery is the dispatch's own return: the
# printed failed JSON and the exit code the launching
# caller reads in the same act (stamp_consumption's own
# named form, a dispatch handing its launch failure to the
# launching caller), so each leg now closes through
# execute.close_launch_failure — mark_terminal plus the
# stamp — keeping its own print and exit code verbatim.
# The pins below drive five of the legs (dispatch seed,
# dispatch branch, a dispatch refusal leg, envelope branch,
# envelope acquire verdict) through the real records leaf
# and the real helper, with the front end's other seams
# stubbed in this file's stub-package shape.

PKG3 = "runner_consumption_dispatch"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


class _Lease3:
    local_venue = None

    def __init__(self):
        self.config = {"enabled": True}

    def load_config(self, repo):
        return self.config

    def default_shape(self, repo):
        return "cpu"

    def caller_claim_error(self, repo, flag=None, env=None):
        return None

    def resolve_caller(self, repo, flag=None, env=None):
        return "workhorse"

    def catalog_shapes(self, repo, colab):
        return {"cpu": {"cores": 4}}

    def touch_job(self, repo, run_id, session=None):
        pass

    def finish_job(self, repo, run_id, session=None):
        pass

    def live_sessions(self, colab, repo):
        return None

    def enforce_session_admission(self, repo, *a, **k):
        return None

    def _session_shape_args(self, shape):
        return []

    def append_launch_outcome(self, *a, **k):
        pass


class _ManifestUnreadable(Exception):
    def __init__(self, message="", missing=False):
        super().__init__(message)
        self.missing = missing


def _load_dispatch_package(tmp_path):
    """The dispatch front end under a stub package in this
    file's shape: the REAL records, execute, dispatch and
    colab_envelope leaves over a tmp-rooted stub foundation,
    with the front end's remaining siblings stubbed (their
    failure legs armed per test through monkeypatched
    module attributes, in the local-dispatch pin's form)."""
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    os.environ["VENUE_RUNNER_VAR"] = str(tmp_path / "var")
    package = types.ModuleType(PKG3)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG3] = package
    lease = _Lease3()
    foundation = types.ModuleType(f"{PKG3}.foundation")
    foundation.REPO = tmp_path
    foundation.RUNS = runs
    foundation.RUNS_DB = tmp_path / "runs.db"
    foundation.env = _real_env()
    foundation.VENUE = "test-venue"
    foundation.now = _now_factory()
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.colab = lambda *a, **k: subprocess.CompletedProcess(a, 0, "usage ok", "")
    foundation.colab_bin = lambda: "/stub/bin/colab"
    foundation.lease = lease
    foundation.TOKEN = tmp_path / "token"
    foundation.TOKEN.write_text("x")
    foundation.JOBS = tmp_path / "colab-jobs"
    foundation.LOCAL_JOBS = tmp_path / "local-jobs"
    foundation.mirror = lambda *a, **k: None
    foundation.repo_registry = types.SimpleNamespace(
        load_local_registry=lambda repo: {"repos": {}},
        get_entry=lambda registry, repo_id=None: ("fixture-repo", {"clone_url": "fixture-url"}),
    )
    foundation.json_object_from_output = lambda text: None
    foundation.transfer = None
    sys.modules[f"{PKG3}.foundation"] = foundation
    siblings = {
        "launch": {
            "UPLOAD_CHUNK_THRESHOLD_BYTES": 50 * 1024 * 1024,
            "build_launch_stamp": lambda *a: "STAMP",
            "build_seed_ctx": lambda extra_args, rec: (None, {"seeded": True}),
            "drive_branch_window": lambda *a, **k: None,
            "ensure_run_dir": lambda session, run_id, **k: None,
            "ensure_run_subdirs": lambda session, run_id, subdirs, **k: None,
            "orphan_notes": lambda shape_id, shape: [],
            "rewrite_upload_args": lambda args, names, run_id: list(args),
            "run_upload_dir": lambda run_id: f"runs/{run_id}",
            "stamp_transport_span": lambda rec: None,
            "transport_setup": lambda rec, job, seed_ctx: ({"kind": "bundle"}, None, None),
            "upload_one": lambda *a, **k: None,
            "upload_seed_files": lambda session, seed_ctx, run_id, **k: None,
        },
        "manifest_shape": {
            "form_local_entries": lambda *a, **k: None,
            "heartbeat_max_age_of": lambda job: None,
            "heartbeat_of": lambda job: None,
            "manifest_base": lambda job, repo: repo,
            "manifest_entry_path": lambda job, entry, venue_root=None: Path("/nonexistent/run.py"),
            "parse_transport": lambda job: None,
            "pin_resolution_error": lambda *a, **k: None,
            "preflight_error": lambda *a, **k: None,
            "script_field_error": lambda job: None,
            "script_verdict_for": lambda job: None,
            "seal_entry_for": lambda *a, **k: None,
            "sealed_module": lambda: object(),
            "staged_uploads": lambda *a, **k: [],
            "timeout_s_of": lambda job: 60,
        },
        "pull": {"finalize_run": lambda *a, **k: (0, {"state": "complete"}),
                 "normalize_manifest_outputs": lambda job: None,
                 "pull_outputs": lambda *a: None,
                 "results_route": lambda rec: "branch" if isinstance(rec.get("results"), dict) and rec["results"].get("route") == "branch" else "pull"},
        "reader": {
            "_absence_grace_s": lambda: 0,
            "_launch_age_s": lambda rec: 0,
            "read_reader": lambda session, reader, timeout: ({"job_pids": [1]}, None),
            "register_poll_failure": lambda *a, **k: "ok",
            "write_reader": lambda run_id, remote_out, outputs: "reader",
        },
        "warnings": {"name_warnings": lambda *a: None},
        "claims": {
            "JobDiverged": type("JobDiverged", (Exception,), {}),
            "JobUnsealed": type("JobUnsealed", (Exception,), {}),
            "ManifestUnreadable": _ManifestUnreadable,
            "adopt": lambda run_id, shape_id: None,
            "attach_verdict": lambda rec: None,
            "load_manifest": lambda path: {},
            "option_like_refusal": lambda job_name, resume: None,
            "spawn_daemon": lambda *a, **k: (None, None),
            "stamp_takeover": lambda rec: None,
        },
        "entry_dispatch": {"resolve_job": lambda name, trees: (None, None),
                           "VenueIndeterminate": type("VenueIndeterminate", (Exception,), {})},
        "local_seal": {"open_for_dispatch": lambda *a, **k: {"error": None, "script_bytes": b"", "sealed_bytes": {}}},
        "local_union": {
            "clone_src": lambda repo: None,
            "stage_constituents": lambda *a, **k: None,
            "union_payload": lambda values, paths: None,
        },
        "replace": {
            "acquire_session": lambda *a: {"action": "adopted", "record": {"session": "sess-1"}},
            "record_pin": lambda rec: None,
        },
        "venue_actuate": {
            "load_state": lambda var_dir, key: None,
            "saturation_refusal": lambda state, now_epoch=None: None,
            "share_for": lambda state, cores, now_epoch=None, gate_class=False, live_workers=0, known_exact=False: None,
            "divided_share": lambda state, cores, now_epoch=None, gate_class=False, runs_dir=None, session=None, exclude_run_id=None: None,
        },
        "envelope": {},
    }
    for leaf, attrs in siblings.items():
        stub = types.ModuleType(f"{PKG3}.{leaf}")
        for name, value in attrs.items():
            setattr(stub, name, value)
        sys.modules[f"{PKG3}.{leaf}"] = stub
    mods = {"lease": lease}
    for name in ("records", "execute", "dispatch", "colab_envelope"):
        mods[name] = load_module(f"{PKG3}.{name}", REPO / "sync" / "runner" / f"{name}.py", register=True)
    return mods


def _arm_dispatch(monkeypatch, dispatch):
    """The front end's standing seams for a plain solo
    dispatch in the pins below: a clean manifest, a clean
    preflight, no seal, no saturation."""
    monkeypatch.setattr(dispatch, "load_manifest", lambda path: {
        "script": "run.py", "caller": "workhorse", "shape": "cpu", "timeout_s": 60})
    monkeypatch.setattr(dispatch, "_venue_load_state", lambda var_dir, key: None)
    monkeypatch.setattr(dispatch, "_hold_reading", lambda var_dir, pin_session, now_epoch=None: None)
    monkeypatch.setattr(dispatch, "_held_reading", lambda state, now_epoch=None: None)
    monkeypatch.setattr(dispatch, "_venue_divided_share", lambda state, cores, now_epoch=None, gate_class=False, runs_dir=None, session=None, exclude_run_id=None: None)


def _assert_dispatch_close(tmp_path, run_id, leg, error):
    """The converted dispatch leg's close, read off disk:
    terminal through mark_terminal (its outbox stamp on the
    record, the run-terminal event in the outbox), the
    error verbatim, and the consumption pair naming the
    leg and the caller the dispatch delivered to."""
    rec = _read(tmp_path / "runs", run_id)
    assert rec["state"] == "failed"
    assert rec["error"] == error, "the leg's error text changed in the conversion"
    assert rec["terminal_event_state"] == "failed", "the leg bypassed mark_terminal"
    assert rec["collected_at"], "the leg never stamped consumption"
    assert f"leg: {leg}" in rec["closure_note"]
    assert "no payload ran" in rec["closure_note"]
    assert "delivered to caller workhorse at dispatch" in rec["closure_note"]
    events = _store(tmp_path / "runs").outbox_after(0)
    assert any(
        e["kind"] == "run-terminal" and e["detail"]["run_id"] == run_id
        for e in events), "no run-terminal outbox event for the failed dispatch"


def test_dispatch_seed_failure_stamps(tmp_path, monkeypatch, capsys):
    mods = _load_dispatch_package(tmp_path)
    dispatch = mods["dispatch"]
    _arm_dispatch(monkeypatch, dispatch)
    monkeypatch.setattr(dispatch, "build_seed_ctx",
                        lambda extra_args, rec: ("seed build exploded: no such repo", None))
    assert dispatch.launch(["smokejob", "--seed", "--caller", "workhorse"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "failed" and out["error"] == "seed build exploded: no such repo"
    _assert_dispatch_close(tmp_path, out["run_id"], "bundle seed", "seed build exploded: no such repo")


def test_dispatch_branch_failure_stamps(tmp_path, monkeypatch, capsys):
    mods = _load_dispatch_package(tmp_path)
    dispatch = mods["dispatch"]
    _arm_dispatch(monkeypatch, dispatch)
    monkeypatch.setattr(dispatch, "transport_setup",
                        lambda rec, job, seed_ctx: (None, "branch transport exploded: sha mismatch", None))
    assert dispatch.launch(["smokejob", "--caller", "workhorse"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "failed" and out["error"] == "branch transport exploded: sha mismatch"
    _assert_dispatch_close(tmp_path, out["run_id"], "branch transport", "branch transport exploded: sha mismatch")


def test_dispatch_detach_refusal_stamps(tmp_path, monkeypatch, capsys):
    """A refusal leg: --detach on the lease-disabled
    fallback. The refusal keeps its exit 2 and its print;
    the claimed record closes through the helper instead
    of the bare write."""
    mods = _load_dispatch_package(tmp_path)
    dispatch = mods["dispatch"]
    mods["lease"].config = {"enabled": False}
    _arm_dispatch(monkeypatch, dispatch)
    assert dispatch.launch(["smokejob", "--detach", "--caller", "workhorse"]) == 2
    out = json.loads(capsys.readouterr().out)
    error = "--detach requires the lease path (lease.enabled); the fallback per-job session dies with the poller"
    assert out["state"] == "failed" and out["error"] == error
    _assert_dispatch_close(tmp_path, out["run_id"], "--detach lease-path refusal", error)


def test_envelope_branch_failure_stamps(tmp_path, monkeypatch, capsys):
    mods = _load_dispatch_package(tmp_path)
    envelope = mods["colab_envelope"]
    monkeypatch.setattr(envelope, "transport_setup",
                        lambda rec, job, seed_ctx: (None, "envelope branch exploded: bad sha", None))
    facts = {"name": "envjob", "spec": {}, "shape_id": "cpu", "caller": "workhorse",
             "timeout_s": 60, "constituents": [], "budget": None, "fraction": None,
             "detach": False, "pin_session": None}
    assert envelope.launch_grouped(facts, []) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "failed" and out["error"] == "envelope branch exploded: bad sha"
    _assert_dispatch_close(tmp_path, out["run_id"], "branch transport", "envelope branch exploded: bad sha")


def test_envelope_acquire_verdict_stamps(tmp_path, monkeypatch, capsys):
    """The envelope's acquire verdict: the record's error
    is the verdict's JSON exactly as the bare leg wrote
    it, the print keeps its lease shape, and the close
    rides the helper."""
    mods = _load_dispatch_package(tmp_path)
    envelope = mods["colab_envelope"]
    got = {"action": "refused-budget", "detail": "cap reached"}
    monkeypatch.setattr(envelope, "acquire_session", lambda *a: got)
    facts = {"name": "envjob", "spec": {}, "shape_id": "cpu", "caller": "workhorse",
             "timeout_s": 60, "constituents": [], "budget": None, "fraction": None,
             "detach": False, "pin_session": None}
    assert envelope.launch_grouped(facts, []) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "failed" and out["lease"] == got
    _assert_dispatch_close(tmp_path, out["run_id"], "session acquire", json.dumps(got)[:300])

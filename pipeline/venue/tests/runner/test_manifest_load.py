import importlib.util
"""The manifest load (claims.load_manifest): bounded
re-reads over empty or torn observations, and a named
refusal on exhaustion.

The deaths this cures: daemon children died at the
manifest load with a raw JSONDecodeError — the file read
empty (several gate manifests were later found standing
at 0 bytes, their creating writes lost before the fire) —
and the runs read launch-lost. These pins drive claims.py
against the same stub foundation as test_claims.py: the
load rides a write landing mid-retries, a durably empty or
unparseable manifest raises ManifestUnreadable naming the
path and the face, a missing manifest raises it flagged
missing, and the daemonize parent's validation refuses
before any claim is written.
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

STARTED = "2026-11-24T05:48:15+00:00"
VALID = {"name": "job", "uploads": []}


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


def load_claims(runs: Path):
    package = types.ModuleType("runner_manifest_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_manifest_unit"] = package
    foundation = types.ModuleType("runner_manifest_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STARTED
    foundation.epoch = lambda value: None
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.lease = types.SimpleNamespace(
        load_config=lambda repo: {},
        # The caller claim's resolution (flag else env);
        # the fixture registry validates nothing away.
        resolve_caller=lambda repo, flag=None, env=None: flag if flag is not None else env,
    )
    foundation.colab_bin = lambda: "/stub/bin/colab"
    sys.modules["runner_manifest_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_manifest_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    return load_module("runner_manifest_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)


def _attempts():
    # The read-attempts constant lives in claims_manifest
    # since the claims decomposition; claims loads it as a
    # submodule, registered under the package name.
    return sys.modules["runner_manifest_unit.claims_manifest"].MANIFEST_READ_ATTEMPTS


def no_sleep(claims):
    """Zero the ladder for the duration of a test: returns
    the sleep-call counter the retry loop accumulates
    (attempts = sleeps + 1)."""
    calls = []
    return mock.patch.object(claims.time, "sleep", lambda s: calls.append(s)), calls


def test_load_manifest_reads_a_standing_manifest(tmp_path):
    claims = load_claims(tmp_path / "runs")
    path = tmp_path / "job.json"
    path.write_text(json.dumps(VALID))
    assert claims.load_manifest(path) == VALID


def test_load_manifest_rides_a_landing_write(tmp_path):
    claims = load_claims(tmp_path / "runs")
    path = tmp_path / "job.json"
    path.write_text("")
    landed = []

    def landing_sleep(_seconds):
        # The write lands while the reader backs off: the
        # next read observes the complete manifest.
        path.write_text(json.dumps(VALID))
        landed.append(True)

    with mock.patch.object(claims.time, "sleep", landing_sleep):
        assert claims.load_manifest(path) == VALID
    assert landed == [True]


def test_load_manifest_durably_empty_raises_named(tmp_path):
    claims = load_claims(tmp_path / "runs")
    path = tmp_path / "job.json"
    path.write_text("")
    patcher, sleeps = no_sleep(claims)
    with patcher:
        try:
            claims.load_manifest(path)
        except claims.ManifestUnreadable as exc:
            assert not exc.missing
            assert exc.face == "empty"
            assert str(path) in str(exc)
        else:
            raise AssertionError("expected ManifestUnreadable")
    assert len(sleeps) == _attempts() - 1


def test_load_manifest_missing_raises_flagged_missing(tmp_path):
    claims = load_claims(tmp_path / "runs")
    path = tmp_path / "absent.json"
    patcher, sleeps = no_sleep(claims)
    with patcher:
        try:
            claims.load_manifest(path)
        except claims.ManifestUnreadable as exc:
            assert exc.missing
            assert str(path) in str(exc)
        else:
            raise AssertionError("expected ManifestUnreadable")
    assert len(sleeps) == _attempts() - 1


def test_load_manifest_unparseable_raises_named(tmp_path):
    claims = load_claims(tmp_path / "runs")
    path = tmp_path / "job.json"
    path.write_text("not json{")
    patcher, _sleeps = no_sleep(claims)
    with patcher:
        try:
            claims.load_manifest(path)
        except claims.ManifestUnreadable as exc:
            assert not exc.missing
            assert exc.face.startswith("unparseable")
        else:
            raise AssertionError("expected ManifestUnreadable")


def test_spawn_daemon_refuses_a_shape_invalid_manifest_before_claiming(tmp_path):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    path = tmp_path / "job.json"
    path.write_text(json.dumps({"name": "job", "uploads": [{"path": "var/x.sh", "dest": "x.sh"}]}))
    try:
        claims.spawn_daemon("job", ["job"], path)
    except ValueError as exc:
        # The refusal names the field and the offending entry,
        # in the attached flow's own words.
        assert "manifest uploads entry is not a string" in str(exc)
        assert "'dest': 'x.sh'" in str(exc)
    else:
        raise AssertionError("expected the shape refusal")
    # As with the unreadable case: no claim, no record — the
    # refusal precedes the claim, so nothing stands to read
    # as a launched-then-lost run.
    store = sys.modules["runner_manifest_unit.records_store"].Store(
        runs.parent / "runs.db")
    assert list(store.iter_all()) == []


def test_spawn_daemon_refuses_a_form_invalid_manifest_before_claiming(tmp_path):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    path = tmp_path / "job.json"
    # Shape-valid, but the job-form contract refuses it:
    # no footprint is declared and no default exists for
    # the footprint itself. The attached pass refuses this
    # manifest at its own preflight — the daemonize parent
    # must refuse it on the same verdict, before claiming,
    # instead of its child discovering the refusal standing
    # over an already-born record (the claim-seam deaths:
    # the record stood in "claiming", its child dead on
    # this verdict in its daemon log).
    path.write_text(json.dumps({
        "name": "job",
        "uploads": [],
        "script": "adapters/colab/snippets/channels/shell_job.py",
        "outputs": ["verdicts.json"],
        "timeout_s": 60,
    }))
    try:
        claims.spawn_daemon("job", ["job"], path)
    except ValueError as exc:
        assert "manifest footprint is missing its declaration" in str(exc)
    else:
        raise AssertionError("expected the form refusal")
    # As with the shape case: no claim, no record — the
    # refusal precedes the claim, so nothing stands to read
    # as a launched-then-lost run.
    store = sys.modules["runner_manifest_unit.records_store"].Store(
        runs.parent / "runs.db")
    assert list(store.iter_all()) == []


def test_spawn_daemon_admits_once_form_defaults_are_injected(tmp_path):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    foundation = sys.modules["runner_manifest_unit.foundation"]
    foundation.boot_id = lambda: "test-boot"
    path = tmp_path / "job.json"
    # The footprint declares its workers and names neither
    # pool field, and the progress contract stands only as
    # the declared outputs: both faces exist only after
    # inject_form_defaults runs. A parent that computed the
    # form verdict without injecting first would refuse
    # this manifest; the attached pass admits it.
    path.write_text(json.dumps({
        "name": "job",
        "uploads": [],
        "script": "adapters/colab/snippets/channels/shell_job.py",
        "footprint": {"workers": 2},
        "outputs": ["verdicts.json"],
        "timeout_s": 60,
    }))
    child = mock.Mock()
    child.pid = 4242
    real_popen = claims.subprocess.Popen
    spawned = []

    def fake_popen(argv, *args, **kwargs):
        # Only the daemon child is faked; the pre-claim's
        # own subprocess reads (the results pin's git read)
        # ride the real Popen.
        if any(str(a).endswith("venue-run") for a in argv):
            spawned.append(argv)
            return child
        return real_popen(argv, *args, **kwargs)

    with mock.patch.object(claims.subprocess, "Popen", fake_popen):
        claimed, _log_path = claims.spawn_daemon("job", ["job"], path)
    assert len(spawned) == 1
    store = sys.modules["runner_manifest_unit.records_store"].Store(
        runs.parent / "runs.db")
    records = list(store.iter_all())
    assert len(records) == 1
    assert records[0]["run_id"] == claimed


def test_spawn_daemon_refuses_an_unreadable_manifest_before_claiming(tmp_path):
    runs = tmp_path / "runs"
    claims = load_claims(runs)
    path = tmp_path / "job.json"
    path.write_text("")
    patcher, _sleeps = no_sleep(claims)
    with patcher:
        try:
            claims.spawn_daemon("job", ["job"], path)
        except claims.ManifestUnreadable:
            pass
        else:
            raise AssertionError("expected ManifestUnreadable")
    # No claim was written and no child was spawned: the
    # refusal precedes the claim, so no record exists to
    # read as launch-lost.
    store = sys.modules["runner_manifest_unit.records_store"].Store(
        runs.parent / "runs.db")
    assert list(store.iter_all()) == []

"""A refused reader exec names its refusal.

read_reader's contract: a readable poll returns the
state; a timeout and an unparseable answer are the
no-evidence classes. A reader exec the channel REFUSES
(nonzero exit, the reason on stderr) was collapsed into
the unparseable class — the record's poll face read "no
readable state" and the refusal's content was discarded,
so a launch or poll facing a refusing channel could not
distinguish the refusal from garbage output. The pins:
a refused exec returns the refusal error carrying the
stderr content; the clean and garbage classes stand
unchanged.
"""

import importlib.util
import json
import subprocess
import sys
import types
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

NOW = "2027-01-01T12:00:00+00:00"
PKG = "runner_reader_refusal_unit"


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class _LeaseStub:
    _REAP_READ_ATTEMPTS = 2
    _REAP_READ_TIMEOUT_S = 45

    def session_state(self, colab, session, diag=None, attempts=None, timeout=None):
        return "unknown"


def load_reader(tmp: Path, colab):
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = tmp
    foundation.RUNS = tmp / "runs"
    foundation.RUNS_DB = tmp / "runs.db"
    foundation.RUNS.mkdir(parents=True, exist_ok=True)
    foundation.JOBS = tmp / "jobs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: NOW
    foundation.epoch = _epoch
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.colab = colab
    foundation.json_object_from_output = _json_object_from_output
    foundation.lease = _LeaseStub()
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    for name in ("outcome", "records", "reader"):
        load_module(f"{PKG}.{name}", REPO / "sync" / "runner" / f"{name}.py", register=True)
    return sys.modules[f"{PKG}.reader"]


def _completed(stdout="", stderr="", returncode=0):
    return types.SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


def test_refused_exec_names_the_refusal(tmp_path):
    reader = load_reader(tmp_path, lambda *a, **kw: _completed(stderr="flaky wrapper: reader refused", returncode=1))
    rex = reader.write_reader("run-1", "runs/run-1/out", [])
    state, error = reader.read_reader("sess-1", rex, 30)
    assert state is None
    assert "refused (rc 1)" in error
    assert "reader refused" in error


def test_clean_exec_returns_the_state(tmp_path):
    payload = json.dumps({"checkpoint": {"exit_code": 0}, "job_pids": []})
    reader = load_reader(tmp_path, lambda *a, **kw: _completed(stdout=payload))
    rex = reader.write_reader("run-1", "runs/run-1/out", [])
    state, error = reader.read_reader("sess-1", rex, 30)
    assert error is None
    assert state["checkpoint"] == {"exit_code": 0}


def test_garbage_exec_keeps_the_no_state_class(tmp_path):
    reader = load_reader(tmp_path, lambda *a, **kw: _completed(stdout="not json at all"))
    rex = reader.write_reader("run-1", "runs/run-1/out", [])
    state, error = reader.read_reader("sess-1", rex, 30)
    assert state is None
    assert "no readable state" in error


def test_timeout_keeps_the_timeout_class(tmp_path):
    def _timeout(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="colab", timeout=30)

    reader = load_reader(tmp_path, _timeout)
    rex = reader.write_reader("run-1", "runs/run-1/out", [])
    state, error = reader.read_reader("sess-1", rex, 30)
    assert state is None
    assert "timed out" in error

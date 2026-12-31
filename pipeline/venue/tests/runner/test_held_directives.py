import importlib.util
"""The held directives (held-state plan, step 4):
held.resume_outcome's re-placement and terminal-bound
faces — the two directives step 2 left unbuilt,
refusing named until now.

Dummy-first, in the stub-foundation form of
test_claims.py: held.py loads against a stub
foundation rooted in a tmp dir, the records are
hand-built in held.compose_hold's shape, and the
fleet faces are fixture files (venue-state faces for
the fire-time re-read, liveness faces for
routecheck's verdicts). No live venue, no SSH, no
real session is ever touched. Fictional sessions
throughout.
"""

import json
import sys
import time
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package, load_module  # noqa: E402

import pytest  # noqa: E402

PKG = "runner_held_unit"


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")
BASE = "job-20261201T000000Z"
STAMP = "2026-12-01T00:10:00+00:00"
SAMPLED = "2026-12-01T00:00:00+00:00"


def load_held(runs: Path):
    evict_package(PKG)
    package = types.ModuleType(PKG)
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules[PKG] = package
    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.now = lambda: STAMP

    def _epoch(value):
        # The production foundation's epoch, mirrored: a
        # served stamp -> epoch seconds, a missing or
        # malformed stamp -> None (an honest unknown).
        try:
            return datetime.fromisoformat(str(value)).timestamp()
        except (TypeError, ValueError):
            return None

    foundation.epoch = _epoch
    foundation.VENUE = "test-venue"
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    return load_module(
        f"{PKG}.held", REPO / "sync" / "runner" / "held.py",
        register=True,
    )


def held_record():
    """A held record in the shape the seams leave:
    born of a pinned fire, parked post-acquire — the
    pin request standing, the placement block pinned,
    the session field cleared."""
    return {
        "run_id": BASE,
        "job": "job",
        "caller": "lane-a",
        "state": "held",
        "session": None,
        "session_pin": "violet",
        "placement": {
            "form": "pinned",
            "target": "violet",
            "verdict": "OK",
            "evidence": "fixture face",
            "resolved": "violet",
            "session": None,
        },
        "hold": {
            "target": "violet",
            "face": "session",
            "state_key": "violet",
            "verdict": "saturated",
            "pids_current": 90,
            "pids_capacity": 100,
            "sampled_at": SAMPLED,
            "held_at": "2026-12-01T00:00:00+00:00",
            "held_count": 1,
            "attempts": 0,
            "last_read_at": "2026-12-01T00:00:00+00:00",
            "last_reading": {
                "verdict": "saturated",
                "venue": "violet",
                "pids_current": 90,
                "pids_capacity": 100,
                "sampled_at": SAMPLED,
                "memory_current_bytes": None,
                "memory_max_bytes": None,
            },
            "exit": None,
        },
    }


def write_state(var: Path, key, state, *, pids_current=90):
    """A venue-state face sampled now, so the
    fire-time re-read prices it fresh."""
    (var / f"venue-state-{key}.json").write_text(
        json.dumps(
            {
                "venue": key,
                "state": state,
                "sampled_at": datetime.now(timezone.utc).isoformat(),
                "pids_current": pids_current,
                "pids_capacity": 100,
                "jobs": [],
            }
        )
    )


def write_liveness(var: Path, name, body):
    (var / f"liveness-{name}.json").write_text(json.dumps(body))


def _store(runs):
    return sys.modules[f"{PKG}.records_store"].Store(runs.parent / "runs.db")


def seed(tmp_path):
    runs = tmp_path / "runs"
    var = tmp_path / "var"
    runs.mkdir()
    var.mkdir()
    rec = held_record()
    held = load_held(runs)
    _store(runs).append_with_outbox(rec)
    return held, runs, var, rec


def saved(runs):
    return _store(runs).read(BASE)


def outcome(held, rec, var, *, child, directive):
    return held.resume_outcome(
        rec, var, child=child, directive=directive,
        now_epoch=time.time(), read_at=STAMP,
    )


def test_replace_proceeds_unpinned_and_restamps_the_placement_block(tmp_path):
    held, runs, var, rec = seed(tmp_path)
    write_state(var, "violet", "saturated")
    # The target's route verdict is refusal-grade and
    # another session reads OK: the re-placement
    # proceeds on the alternative.
    write_liveness(var, "violet", {"open": {"wedged": {
        "since": SAMPLED, "detail": "tree wedged"}}})
    write_liveness(var, "indigo", {})
    kind, payload = outcome(held, rec, var, child=True, directive="replace")
    assert kind == "proceed"
    # The pin is dropped entire: the placement block
    # re-stamped in the unnamed form, the earlier
    # invocation's pin request cleared.
    assert payload["placement"]["form"] == "unnamed"
    assert payload["placement"]["target"] is None
    assert payload["placement"]["session"] is None
    assert "session_pin" not in payload
    # The hold closes re-placement, its session named
    # where the launch binds; the target stands as the
    # hold's history.
    assert payload["hold"]["exit"] == {
        "via": "re-placement", "at": STAMP}
    assert payload["hold"]["target"] == "violet"


def test_replace_with_no_admitting_session_reholds_and_counts(tmp_path):
    held, runs, var, rec = seed(tmp_path)
    write_state(var, "violet", "saturated")
    # No liveness face anywhere: every verdict is
    # UNKNOWN and no alternative stands.
    kind, payload = outcome(held, rec, var, child=True, directive="replace")
    assert kind == "reheld"
    assert payload["state"] == "held"
    record = saved(runs)
    assert record["state"] == "held"
    assert record["hold"]["held_count"] == 2
    assert record["hold"]["attempts"] == 1
    assert record["hold"]["exit"] is None


def test_replace_over_a_drained_target_and_an_empty_fleet_counts_the_attempt(tmp_path):
    held, runs, var, rec = seed(tmp_path)
    write_state(var, "violet", "advancing", pids_current=3)
    kind, _payload = outcome(held, rec, var, child=True, directive="replace")
    assert kind == "reheld"
    record = saved(runs)
    # No re-hold composes over a drained reading: the
    # standing block counts the attempt alone.
    assert record["hold"]["held_count"] == 1
    assert record["hold"]["attempts"] == 1
    assert record["hold"]["exit"] is None
    assert record["hold"]["last_read_at"] == STAMP
    assert record["hold"]["last_reading"]["verdict"] == "advancing"


def test_terminal_closes_the_hold_on_the_refusal_over_the_last_reading(tmp_path):
    held, runs, var, rec = seed(tmp_path)
    kind, payload = outcome(held, rec, var, child=True, directive="terminal")
    assert kind == "terminal"
    assert payload == (
        "venue violet is saturated "
        f"(venue-state: pids 90/100 at {SAMPLED}) "
        "— new fires refuse until the table drains "
        "below the watermark"
    )
    record = saved(runs)
    assert record["hold"]["exit"] == {
        "via": "terminal-bound", "at": STAMP}
    # The terminal close itself is dispatch's standing
    # close: this composition stamps the exit and names
    # the error, and the record still stands held here.
    assert record["state"] == "held"


def test_an_unbuilt_directive_refuses_named_and_leaves_the_record_untouched(tmp_path):
    held, runs, var, rec = seed(tmp_path)
    before = _store(runs).read(BASE)
    kind, payload = outcome(held, rec, var, child=True, directive="bogus")
    assert kind == "refuse"
    assert payload == (
        "held exit directive 'bogus' is not built "
        "— the record stands held"
    )
    assert _store(runs).read(BASE) == before


def test_a_callers_own_resume_reads_no_directive(tmp_path):
    held, runs, var, rec = seed(tmp_path)
    write_state(var, "violet", "advancing", pids_current=3)
    # A stray directive in a caller's env is not the
    # driver's seam: the resume takes the standing
    # exit-D form on its own reading.
    kind, payload = outcome(held, rec, var, child=False, directive="terminal")
    assert kind == "proceed"
    assert payload["hold"]["exit"] == {"via": "resume", "at": STAMP}


def test_admit_still_reholds_on_a_saturating_reading(tmp_path):
    held, runs, var, rec = seed(tmp_path)
    write_state(var, "violet", "saturated")
    kind, payload = outcome(held, rec, var, child=True, directive=None)
    assert kind == "reheld"
    assert payload["state"] == "held"
    record = saved(runs)
    assert record["hold"]["held_count"] == 2
    assert record["hold"]["attempts"] == 1
    assert record["hold"]["exit"] is None

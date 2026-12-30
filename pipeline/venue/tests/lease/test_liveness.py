"""Session liveness: the checker (bin/venue-liveness) and the
derived scheduler entries (sync/liveness_entry.py).

The checker is driven as a subprocess against a fixture repo
so the tests exercise the shipped script end to end: local
fixtures for the lease record, the CLI binding, and the
approval-gate state, with every path seam pointed at the
fixture via the environment (the isolate-tests-from-live-
state rule: nothing here may touch the real registry, the
real binding, or the real gate state).
"""
import json
import os
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
RUNNER = REPO / "sync" / "runner"
CHECKER = REPO / "bin" / "venue-liveness"

sys.path.insert(0, str(REPO / "tests" / "fixtures"))
import env_fixtures  # noqa: E402
import repo_fixture  # noqa: E402
from module_loader import load_module  # noqa: E402

sys.path.insert(0, str(REPO / "sync"))
import liveness_entry as le  # noqa: E402

SESSION = "lilac-reef-93"
HOST = "8080-m-hm-test-aaaa.prod.r.tunnel.invalid"

_STORE_MOD = None


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _store_module():
    """The runner's records_store under one stub
    package (the store suites' form)."""
    global _STORE_MOD
    if _STORE_MOD is not None:
        return _STORE_MOD
    pkg_name = "liveness_unit_store"
    package = types.ModuleType(pkg_name)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg_name] = package
    foundation = types.ModuleType(f"{pkg_name}.foundation")
    foundation.REPO = RUNNER
    foundation.RUNS = RUNNER / "runs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: "2026-12-01T00:00:00+00:00"
    foundation.epoch = _epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg_name}.foundation"] = foundation
    for name in ("records_face", "records_shards",
                 "records_history", "records_store"):
        load_module(f"{pkg_name}.{name}", RUNNER / f"{name}.py",
                    register=True)
    _STORE_MOD = sys.modules[f"{pkg_name}.records_store"]
    return _STORE_MOD


def _seed_run(root, record):
    """One run record in the fixture's runs database,
    through the store."""
    (root / "results").mkdir(parents=True, exist_ok=True)
    store = _store_module().Store(root / "results" / "runs.db")
    store.append_with_outbox(record)


def iso(dt):
    return dt.isoformat()


def now():
    return datetime.now(timezone.utc)


class Fixture:
    def __init__(self, tmp_path):
        self.root = tmp_path / "runner"
        (self.root / "var").mkdir(parents=True)
        self.jobs = tmp_path / "jobs"
        self.jobs.mkdir()
        self.bindings = tmp_path / "sessions.json"
        self.gate = tmp_path / "gate.json"
        self.env = {
            **os.environ,
            "VENUE_LIVENESS_JOBS_DIR": str(self.jobs),
            "VENUE_LIVENESS_BINDINGS": str(self.bindings),
            "VENUE_LIVENESS_GATE_STATE": str(self.gate),
            "VENUE_RUNNER_VAR": str(self.root / "var"),
        }

    def record(self, **over):
        rec = {
            "session": SESSION,
            "caller": "secforms",
            "shape": "cpu-highram",
            "host": HOST,
            "acquired_at": iso(now() - timedelta(hours=1)),
            "deadline": iso(now() + timedelta(hours=5)),
            "last_pulse_at": iso(now() - timedelta(minutes=5)),
            "last_pulse_result": "ok",
            "jobs": [],
        }
        rec.update(over)
        (self.root / "var" / f"lease-{SESSION}.json").write_text(json.dumps(rec))
        return rec

    def bind(self, host=HOST):
        self.bindings.write_text(json.dumps({SESSION: {"url": f"https://{host}/"}}))

    def gate_state(self, **over):
        meta = {"blocked": True, "contact_ok": False, "first_seen": iso(now() - timedelta(minutes=10)), "blocked_since": iso(now() - timedelta(minutes=9)), "last_probe": None}
        meta.update(over)
        self.gate.write_text(json.dumps({"hosts": {HOST: meta}}))

    def run(self, *args):
        return subprocess.run(
            [sys.executable, str(CHECKER), *args],
            capture_output=True, text=True, env=self.env, timeout=60,
        )

    def state(self):
        return json.loads((self.root / "var" / f"liveness-{SESSION}.json").read_text())


def healthy(tmp_path):
    fx = Fixture(tmp_path)
    fx.record()
    fx.bind()
    fx.gate_state(contact_ok=True, blocked=False)
    return fx


def test_healthy_is_silent(tmp_path):
    fx = healthy(tmp_path)
    r = fx.run(SESSION)
    assert r.returncode == 0, r.stderr
    assert r.stdout == ""
    assert fx.state()["open"] == {}


def test_gone_session_self_disarms(tmp_path):
    fx = healthy(tmp_path)
    entry = fx.jobs / f"venue-liveness-{SESSION}.yaml"
    entry.write_text(le.render_entry(SESSION))
    (fx.root / "var" / f"lease-{SESSION}.json").unlink()
    r = fx.run(SESSION)
    assert r.returncode == 0
    assert not entry.exists(), "leaked entry must delete itself"
    assert not (fx.root / "var" / f"liveness-{SESSION}.json").exists()


def test_binding_missing_speaks_once(tmp_path):
    fx = healthy(tmp_path)
    fx.bindings.write_text("{}")
    r1 = fx.run(SESSION)
    assert r1.returncode == 3 and "binding-missing" in r1.stdout
    r2 = fx.run(SESSION)
    assert r2.returncode == 0 and r2.stdout == "", "a persisting finding must not re-speak"


def test_binding_damaged_speaks_once_and_clears(tmp_path):
    fx = healthy(tmp_path)
    damaged = {"state": "damaged", "at": iso(now()), "detail": "restore-failed"}
    (fx.root / "var" / "binding-state.json").write_text(json.dumps(damaged))
    r1 = fx.run(SESSION)
    assert r1.returncode == 3 and "binding-damaged" in r1.stdout
    assert "binding-damaged" in fx.state()["open"]
    r2 = fx.run(SESSION)
    assert r2.returncode == 0 and r2.stdout == "", "a persisting finding must not re-speak"
    (fx.root / "var" / "binding-state.json").write_text(json.dumps({"state": "ok", "at": iso(now()), "detail": "restored"}))
    r3 = fx.run(SESSION)
    assert r3.returncode == 3 and "cleared" in r3.stdout
    assert fx.state()["open"] == {}


def _local_fx(tmp_path, with_target=True):
    """A local-venue record: no CLI binding exists for it by
    nature — its binding is the configured SSH target in the
    lease config under the fixture root."""
    fx = Fixture(tmp_path)
    fx.record(venue="local", host=None, shape="local")
    fx.gate_state(contact_ok=True, blocked=False)
    if with_target:
        cfg_dir = fx.root / "config"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "lease.json").write_text(json.dumps({
            "venue_targets": {"local": {"host": "127.0.0.1", "port": 2222, "user": "agent", "session": SESSION}},
            "venue_shapes": {"local": [{"id": "local", "label": "Local machine"}]},
        }))
    return fx


def test_local_record_binds_through_its_target(tmp_path):
    fx = _local_fx(tmp_path)
    r = fx.run(SESSION)
    assert r.returncode == 0, r.stderr
    assert fx.state()["open"] == {}


def test_local_record_without_a_target_is_binding_missing(tmp_path):
    fx = _local_fx(tmp_path, with_target=False)
    r = fx.run(SESSION)
    assert r.returncode == 3 and "binding-missing" in r.stdout
    assert "no local target" in fx.state()["open"]["binding-missing"]["detail"]


def _venue_state(fx, key, **over):
    """A venue-state file in the mechanism's shape, fresh at
    write time unless the caller backdates sampled_at."""
    state = {
        "venue": key,
        "state": "saturated",
        "sampled_at": iso(now()),
        "pids_current": 1000,
        "pids_capacity": 1024,
        "jobs": [],
    }
    state.update(over)
    (fx.root / "var" / f"venue-state-{key}.json").write_text(json.dumps(state))
    return state


def test_venue_saturated_speaks_once(tmp_path):
    fx = healthy(tmp_path)
    _venue_state(fx, "colab")
    r1 = fx.run(SESSION)
    assert r1.returncode == 3 and "saturated-standing" in r1.stdout
    r2 = fx.run(SESSION)
    assert r2.returncode == 0 and r2.stdout == "", "a persisting finding must not re-speak"


def test_venue_idle_speaks_idle_capacity(tmp_path):
    fx = healthy(tmp_path)
    _venue_state(fx, "colab", state="idle", pids_current=3)
    r = fx.run(SESSION)
    assert r.returncode == 3 and "idle-capacity" in r.stdout


def test_venue_stale_state_is_no_finding(tmp_path):
    fx = healthy(tmp_path)
    _venue_state(fx, "colab", sampled_at=iso(now() - timedelta(hours=2)))
    r = fx.run(SESSION)
    assert r.returncode == 0, r.stdout
    assert fx.state()["open"] == {}


def test_venue_wedged_killed_speaks_for_the_reaped_run(tmp_path):
    fx = healthy(tmp_path)
    run_id = "gatejob-20261126T190000Z"
    _seed_run(fx.root, {
        "run_id": run_id, "job": "gatejob", "caller": "lane-a", "state": "failed",
        "reaped": {"reason": "wedged", "exit_code": 143},
    })
    _venue_state(fx, "colab", state="wedged", pids_current=40, jobs=[{
        "run_id": run_id, "caller": "lane-a", "root_pid": 4242,
        "tree_alive": False, "cpu_s": 120.0, "cpu_delta_s": 0.0, "verdict": "gone",
    }])
    r = fx.run(SESSION)
    assert r.returncode == 3 and f"wedged-killed:{run_id}" in r.stdout


def _reaped_run(fx, run_id, session=SESSION, state="complete"):
    """A run record in the s09 shape: terminal on its own
    completion, carrying the actuator's permanent reap
    stamp and naming its session, as production records
    do."""
    _seed_run(fx.root, {
        "run_id": run_id, "job": "countsjob", "caller": "lane-a",
        "session": session, "state": state,
        "reaped": {"reason": "wedged", "exit_code": 0},
    })


def _second_session(fx, other):
    """A second healthy lease record and binding under
    another session name, so a checker pass can run for a
    session that does not own the reaped run."""
    rec = {
        "session": other, "caller": "secforms", "shape": "cpu-highram",
        "host": HOST,
        "acquired_at": iso(now() - timedelta(hours=1)),
        "deadline": iso(now() + timedelta(hours=5)),
        "last_pulse_at": iso(now() - timedelta(minutes=5)),
        "last_pulse_result": "ok",
        "jobs": [],
    }
    (fx.root / "var" / f"lease-{other}.json").write_text(json.dumps(rec))
    bindings = json.loads(fx.bindings.read_text())
    bindings[other] = {"url": f"https://{HOST}/"}
    fx.bindings.write_text(json.dumps(bindings))


def test_venue_wedged_killed_fleet_file_speaks_only_for_the_owning_session(tmp_path):
    fx = healthy(tmp_path)
    other = "amber-fjord-12"
    _second_session(fx, other)
    run_id = "countsjob-20261201T010000Z"
    _reaped_run(fx, run_id)
    _venue_state(fx, "colab", state="advancing", pids_current=3, jobs=[{
        "run_id": run_id, "caller": "lane-a", "root_pid": 4242,
        "tree_alive": False, "cpu_s": 774.0, "cpu_delta_s": 0.0, "verdict": "gone",
    }])
    r_foreign = fx.run(other)
    assert r_foreign.returncode == 0, r_foreign.stdout
    foreign = json.loads((fx.root / "var" / f"liveness-{other}.json").read_text())
    assert f"wedged-killed:{run_id}" not in foreign["open"]
    r_own = fx.run(SESSION)
    assert r_own.returncode == 3 and f"wedged-killed:{run_id}" in r_own.stdout
    assert f"wedged-killed:{run_id}" in fx.state()["open"]


def test_venue_wedged_killed_in_the_sessions_own_file_speaks(tmp_path):
    fx = healthy(tmp_path)
    run_id = "countsjob-20261201T020000Z"
    _reaped_run(fx, run_id, state="failed")
    _venue_state(fx, SESSION, state="advancing", pids_current=3, jobs=[{
        "run_id": run_id, "caller": "lane-a", "root_pid": 4242,
        "tree_alive": False, "cpu_s": 120.0, "cpu_delta_s": 0.0, "verdict": "gone",
    }])
    r = fx.run(SESSION)
    assert r.returncode == 3 and f"wedged-killed:{run_id}" in r.stdout


def test_local_venue_state_reads_the_targets_file(tmp_path):
    fx = _local_fx(tmp_path)
    _venue_state(fx, "local")
    r = fx.run(SESSION)
    assert r.returncode == 3 and "saturated-standing" in r.stdout


# Synthetic budgets in the disk pins: the figures are the
# test's own, never an instance's real budget.
def _disk_block(state="warn", **over):
    block = {
        "root_used_gb": 11.0,
        "workspace_used_gb": 1.0,
        "warn_gb": 10,
        "stop_gb": 12,
        "state": state,
    }
    block.update(over)
    return block


def test_venue_disk_warn_speaks(tmp_path):
    fx = _local_fx(tmp_path)
    _venue_state(fx, "local", state="advancing", pids_current=40, disk=_disk_block())
    r = fx.run(SESSION)
    assert r.returncode == 3 and "disk-warn:local" in r.stdout
    assert "disk-warn:local" in fx.state()["open"]


def test_venue_disk_stop_speaks(tmp_path):
    fx = _local_fx(tmp_path)
    _venue_state(
        fx, "local", state="advancing", pids_current=40,
        disk=_disk_block(state="stop", root_used_gb=12.5),
    )
    r = fx.run(SESSION)
    assert r.returncode == 3 and "disk-stop:local" in r.stdout


def test_venue_disk_ok_is_no_finding(tmp_path):
    fx = _local_fx(tmp_path)
    _venue_state(
        fx, "local", state="advancing", pids_current=40,
        disk=_disk_block(state="ok", root_used_gb=4.0),
    )
    r = fx.run(SESSION)
    assert r.returncode == 0, r.stdout
    assert fx.state()["open"] == {}


def test_venue_unreachable_carried_disk_reading_speaks_disk_last(tmp_path):
    fx = _local_fx(tmp_path)
    _venue_state(
        fx, "local", state="unreachable", pids_current=None, pids_capacity=None,
        disk=_disk_block(disk_sampled_at=iso(now() - timedelta(minutes=30))),
    )
    r = fx.run(SESSION)
    assert r.returncode == 3 and "disk-last:local" in r.stdout
    assert "last disk reading 11.0 GB of stop budget 12 GB" in r.stdout


def test_venue_unreachable_carried_ok_reading_is_no_disk_finding(tmp_path):
    fx = _local_fx(tmp_path)
    _venue_state(
        fx, "local", state="unreachable", pids_current=None, pids_capacity=None,
        disk=_disk_block(state="ok", root_used_gb=4.0,
                         disk_sampled_at=iso(now() - timedelta(minutes=30))),
    )
    r = fx.run(SESSION)
    assert r.returncode == 0, r.stdout
    assert "disk-" not in r.stdout


def _fwd_state(**over):
    """A forwarder state record in the shape
    local_compute_fwd.py writes: every credential source
    failing, a streak open for twenty minutes."""
    failing = {"last_outcome": "proxy-407", "last_at": iso(now() - timedelta(minutes=20)), "attempts": 4, "failures": 4}
    state = {
        "target": "10.0.0.9:22",
        "listen_port": 2222,
        "started_at": iso(now() - timedelta(hours=1)),
        "sources": {
            "last_good": dict(failing),
            "launch": dict(failing, last_outcome="connect-error"),
            "pin_file": dict(failing),
        },
        "last_outcome": "failed",
        "last_at": iso(now() - timedelta(minutes=20)),
        "consecutive_failures": 12,
        "failing_since": iso(now() - timedelta(minutes=20)),
        "previous_instance": None,
    }
    state.update(over)
    return state


def _fwd_fx(tmp_path, state):
    """A local record whose target is a forwarder — the lease
    config names fwd_pin/fwd_dest — with the forwarder's
    state file beside the pin (or none, when state is None).
    The pulse is failing, as it is whenever the tunnel is
    dark."""
    fx = Fixture(tmp_path)
    fx.record(venue="local", host=None, shape="local", last_pulse_result="failed")
    fx.gate_state(contact_ok=True, blocked=False)
    pin = fx.root / "fwd-pin.env"
    pin.write_text("HTTPS_PROXY=http://x:x@proxy.invalid\n")
    cfg_dir = fx.root / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "lease.json").write_text(json.dumps({
        "venue_targets": {"local": {
            "host": "127.0.0.1", "port": 2222, "user": "agent", "session": SESSION,
            "fwd_pin": str(pin), "fwd_dest": ["10.0.0.9", 22],
        }},
        "venue_shapes": {"local": [{"id": "local", "label": "Local machine"}]},
    }))
    if state is not None:
        Path(str(pin) + ".state.json").write_text(json.dumps(state))
    return fx


def test_forwarder_exhaustion_replaces_pulse_failing(tmp_path):
    fx = _fwd_fx(tmp_path, _fwd_state())
    r = fx.run(SESSION)
    assert r.returncode == 3 and "forwarder-credential-exhaustion" in r.stdout
    open_now = fx.state()["open"]
    assert "forwarder-credential-exhaustion" in open_now
    assert "pulse-failing" not in open_now
    r2 = fx.run(SESSION)
    assert r2.returncode == 0 and r2.stdout == "", "a persisting finding must not re-speak"


def test_forwarder_connect_error_only_streak_is_not_exhaustion(tmp_path):
    """Every attempted source failing on connect-error
    alone — the destination closed, no credential ever
    refused (no proxy-407 anywhere in the streak) — is
    not credential exhaustion: the bare pulse-failing
    stands and the destination's own class carries the
    route fact. Specimen: a local target off for days,
    its forwarder's streak re-tripping the exhaustion
    window after every pin restock, each restock only
    resetting the streak's clock."""
    state = _fwd_state()
    for entry in state["sources"].values():
        entry["last_outcome"] = "connect-error"
    fx = _fwd_fx(tmp_path, state)
    r = fx.run(SESSION)
    assert r.returncode == 3 and "pulse-failing" in r.stdout
    assert "forwarder-credential-exhaustion" not in r.stdout
    assert "forwarder-credential-exhaustion" not in fx.state()["open"]


def test_forwarder_recent_established_clears_the_pulse_finding(tmp_path):
    state = _fwd_state(
        last_outcome="established",
        last_at=iso(now() - timedelta(minutes=2)),
        consecutive_failures=0,
        failing_since=None,
    )
    fx = _fwd_fx(tmp_path, state)
    r = fx.run(SESSION)
    assert r.returncode == 0, r.stdout + r.stderr
    assert fx.state()["open"] == {}


def test_forwarder_fresh_streak_is_not_yet_exhaustion(tmp_path):
    state = _fwd_state(
        last_at=iso(now() - timedelta(minutes=2)),
        consecutive_failures=2,
        failing_since=iso(now() - timedelta(minutes=2)),
    )
    fx = _fwd_fx(tmp_path, state)
    r = fx.run(SESSION)
    assert r.returncode == 3 and "pulse-failing" in r.stdout
    assert "forwarder-credential-exhaustion" not in r.stdout
    assert "forwarder-credential-exhaustion" not in fx.state()["open"]


def test_local_pulse_failing_stands_without_a_forwarder_state(tmp_path):
    fx = _fwd_fx(tmp_path, None)
    r = fx.run(SESSION)
    assert r.returncode == 3 and "pulse-failing" in r.stdout
    assert "forwarder-credential-exhaustion" not in r.stdout


def test_host_divergence(tmp_path):
    fx = healthy(tmp_path)
    fx.bind(host="8080-m-hm-test-zzzz.prod.r.tunnel.invalid")
    r = fx.run(SESSION)
    assert r.returncode == 3 and "host-divergence" in r.stdout


def test_deadline_overdue(tmp_path):
    fx = healthy(tmp_path)
    fx.record(deadline=iso(now() - timedelta(minutes=30)))
    r = fx.run(SESSION)
    assert r.returncode == 3 and "deadline-overdue" in r.stdout


def test_pulse_failing_and_stale(tmp_path):
    fx = healthy(tmp_path)
    fx.record(last_pulse_result="failed")
    r = fx.run(SESSION)
    assert r.returncode == 3 and "pulse-failing" in r.stdout
    fx2 = healthy(tmp_path / "b")
    fx2.record(last_pulse_at=iso(now() - timedelta(hours=2)))
    r2 = fx2.run(SESSION)
    assert r2.returncode == 3 and "pulse-stale" in r2.stdout


def test_tonight_shape_approval_escalates_once_per_episode(tmp_path):
    """The lilac specimen: gate blocked with a card recorded
    pending, pulse failing, jobs empty. The approval finding
    stays unspoken below the threshold, escalates exactly
    once past it, and the mechanical pulse finding speaks on
    its own first sight."""
    fx = Fixture(tmp_path)
    fx.record(last_pulse_result="failed", jobs=[])
    fx.bind()
    fx.gate_state(first_seen=iso(now() - timedelta(minutes=10)))
    r = fx.run(SESSION)
    assert r.returncode == 3 and "pulse-failing" in r.stdout
    assert "approval-outstanding" not in r.stdout, "below threshold: no escalation yet"
    # The blockage ages past the 30-minute threshold, with
    # the gate state recording a card pending for the host.
    fx.gate_state(first_seen=iso(now() - timedelta(minutes=40)),
                  blocked_since=iso(now() - timedelta(minutes=39)),
                  card_pending_since=iso(now() - timedelta(minutes=39)))
    r = fx.run(SESSION)
    assert r.returncode == 3 and "approval-outstanding" in r.stdout
    assert "contact-unlatched" not in r.stdout
    # Next ping: the episode is spent, the pulse finding is old.
    r = fx.run(SESSION)
    assert r.returncode == 0 and r.stdout == ""
    # Approval lands: contact proves, everything clears, once.
    fx.record(last_pulse_result="ok")
    fx.gate_state(contact_ok=True, blocked=False)
    r = fx.run(SESSION)
    assert r.returncode == 3 and "cleared" in r.stdout
    r = fx.run(SESSION)
    assert r.returncode == 0 and r.stdout == ""


def test_unlatched_without_a_card_is_machinery_state(tmp_path):
    """Gate blocked past the threshold with NO card recorded
    pending: the face is the latch, not an approval. The
    contact-unlatched finding speaks once as an ordinary
    finding, carries no escalation episode, and clears when
    contact proves."""
    fx = Fixture(tmp_path)
    fx.record(jobs=[])
    fx.bind()
    fx.gate_state(first_seen=iso(now() - timedelta(minutes=40)),
                  blocked_since=iso(now() - timedelta(minutes=39)))
    r = fx.run(SESSION)
    assert r.returncode == 3 and "contact-unlatched" in r.stdout
    assert "approval-outstanding" not in r.stdout
    st = fx.state()
    assert "contact-unlatched" in st["open"]
    assert "approval-outstanding" not in st["open"]
    assert st["approval_episodes"] == {}, "the latch kind carries no escalation episode"
    r = fx.run(SESSION)
    assert r.returncode == 0 and r.stdout == "", "a persisting finding must not re-speak"
    fx.gate_state(contact_ok=True, blocked=False)
    r = fx.run(SESSION)
    assert r.returncode == 3 and "cleared" in r.stdout
    assert fx.state()["open"] == {}


def test_a_spent_approval_episode_rereads_as_the_latch(tmp_path):
    """A state file carrying an escalated approval episode,
    over gate state that records no card pending: the next
    pass re-reads the blockage as the latch, speaks it once,
    and forgets the stale episode."""
    fx = Fixture(tmp_path)
    fx.record(jobs=[])
    fx.bind()
    fx.gate_state(first_seen=iso(now() - timedelta(minutes=40)),
                  blocked_since=iso(now() - timedelta(minutes=39)),
                  card_pending_since=iso(now() - timedelta(minutes=39)))
    r = fx.run(SESSION)
    assert r.returncode == 3 and "approval-outstanding" in r.stdout
    assert fx.state()["approval_episodes"] != {}
    # The gate state no longer records a card for the host
    # (gate_state rewrites the host meta entire).
    fx.gate_state(first_seen=iso(now() - timedelta(minutes=40)),
                  blocked_since=iso(now() - timedelta(minutes=39)))
    r = fx.run(SESSION)
    assert r.returncode == 3 and "contact-unlatched" in r.stdout
    st = fx.state()
    assert "contact-unlatched" in st["open"]
    assert "approval-outstanding" not in st["open"]
    assert st["approval_episodes"] == {}, "the stale episode is forgotten"


def test_proven_contact_opens_neither_gate_kind(tmp_path):
    """Contact proven, however old the first sight: neither
    the approval kind nor the latch kind opens."""
    fx = Fixture(tmp_path)
    fx.record()
    fx.bind()
    fx.gate_state(contact_ok=True, blocked=False,
                  first_seen=iso(now() - timedelta(minutes=40)))
    r = fx.run(SESSION)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "approval-outstanding" not in r.stdout
    assert "contact-unlatched" not in r.stdout
    assert fx.state()["open"] == {}


def lease_cli_env(tmp_path):
    """The test_lease_fake harness shape: scratch HOME with a
    fake token, the fake CLI, a scratch var — plus the jobs
    seam pointed at a scratch registry so the lifecycle arms
    and disarms entries the test can inspect."""
    env = env_fixtures.lease_env(tmp_path)
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    env["VENUE_LIVENESS_JOBS_DIR"] = str(jobs)
    return env, jobs


def run_lease_cli(env, *args):
    r = subprocess.run([sys.executable, str(Path(env["TEST_REPO_ROOT"]) / "bin" / "venue-lease"), *args],
                       capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


def test_render_entry_shape():
    text = le.render_entry(SESSION)
    assert f"id: venue-liveness-{SESSION}" in text
    assert "every: 15m" in text
    assert "escalate_body: bodies/venue-liveness.md" in text
    # Amendment 3 (target registry format): the migration field
    # family does not exist — presence through the writer path
    # is admission, so the render carries no migrated stamp.
    assert "migrated" not in text
    assert "${REPO}/../venue/bin/venue-liveness" in text
    assert SESSION in text


def test_lease_lifecycle_arms_and_disarms(tmp_path):
    """Step 2's verify: acquire writes the session's entry via
    the record writers, release removes it — no seam calls in
    the test, the lifecycle itself does it."""
    env, jobs = lease_cli_env(tmp_path)
    out = run_lease_cli(env, "acquire", "--shape", "cpu")
    session = out["record"]["session"]
    entry = jobs / f"venue-liveness-{session}.yaml"
    assert entry.exists(), "acquire must arm the liveness entry"
    assert f"venue-liveness-{session}" in entry.read_text()
    run_lease_cli(env, "release")
    assert not entry.exists(), "release must retire the liveness entry"

    text = le.render_entry(SESSION)
    assert f"id: venue-liveness-{SESSION}" in text
    assert "every: 15m" in text
    assert "escalate_body: bodies/venue-liveness.md" in text
    assert SESSION in text


def test_arming_waits_for_the_escalate_body(tmp_path, monkeypatch):
    """Default-resolution arming refuses while the entry's
    shared escalate body is absent from the pipeline's
    scheduling tree: an entry pointing at a missing body fails
    registry validation, so the body lands first or nothing
    arms. (S5: default resolution is tree-relative — the
    pipeline's own scheduling registry beside the venue tree —
    so the fixture lays out a miniature pipeline tree and
    points the module's installed-repo root at it.)"""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("VENUE_LIVENESS_JOBS_DIR", raising=False)
    venue_root = tmp_path / "pipeline" / "venue"
    venue_root.mkdir(parents=True)
    monkeypatch.setattr(le, "_MODULE_REPO", venue_root)
    jobs = tmp_path / "pipeline" / "scheduling" / "jobs"
    jobs.mkdir(parents=True)
    rec = {"session": "body-guard-00"}
    assert le.sync_for_record(venue_root, rec) == "unavailable"
    body = tmp_path / "pipeline" / "scheduling" / "bodies" / "venue-liveness.md"
    body.parent.mkdir(parents=True)
    body.write_text("# body\n")
    assert le.sync_for_record(venue_root, rec) == "written"
    assert (jobs / "venue-liveness-body-guard-00.yaml").exists()


def test_sync_and_reconcile(tmp_path):
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    repo = tmp_path / "runner"
    (repo / "var").mkdir(parents=True)
    os.environ["VENUE_LIVENESS_JOBS_DIR"] = str(jobs)
    try:
        rec = {"session": SESSION, "caller": "secforms"}
        assert le.sync_for_record(repo, rec) == "written"
        assert le.sync_for_record(repo, rec) == "present", "refresh must not churn identical content"
        orphan = jobs / "venue-liveness-ghost-00.yaml"
        orphan.write_text(le.render_entry("ghost-00"))
        out = le.reconcile(repo, [rec])
        assert out["removed"] == ["ghost-00"] and not orphan.exists()
        assert le.remove_for_session(repo, SESSION) == "removed"
        assert not (jobs / f"venue-liveness-{SESSION}.yaml").exists()
        out = le.reconcile(repo, [rec])
        assert out["armed"] == [SESSION], "reconcile re-arms a live session whose entry was deleted"
    finally:
        del os.environ["VENUE_LIVENESS_JOBS_DIR"]


def test_busy_pulse_is_a_live_verdict(tmp_path):
    """kernel_pulse reads a local timeout as busy because the
    kernel is already executing — the activity the pulse
    exists to prove, and the verdict the bind probe binds
    on. A busy pulse is life: no pulse-failing finding
    opens, however long the session keeps working."""
    fx = healthy(tmp_path)
    fx.record(last_pulse_result="busy", jobs=["some-run"])
    r = fx.run(SESSION)
    assert r.returncode == 0, r.stderr
    assert r.stdout == ""
    assert fx.state()["open"] == {}


def test_busy_pulse_clears_a_standing_episode(tmp_path):
    """An episode opened by a failed pulse resolves on the
    busy verdict that follows it: the checker speaks the
    all-clear once and the open set empties, so consumers
    of the open set (route-check first) stop reading the
    working session as down."""
    fx = healthy(tmp_path)
    fx.record(last_pulse_result="failed")
    r = fx.run(SESSION)
    assert r.returncode == 3 and "pulse-failing" in r.stdout
    fx.record(last_pulse_result="busy")
    r = fx.run(SESSION)
    assert r.returncode == 3 and "cleared" in r.stdout
    assert fx.state()["open"] == {}


def test_busy_pulse_with_a_stale_stamp_still_speaks(tmp_path):
    """Busy is a verdict, not a freshness waiver: when the
    pulses themselves stop, the stale-stamp finding stands
    in place of the failure finding."""
    fx = healthy(tmp_path)
    fx.record(last_pulse_result="busy", last_pulse_at=iso(now() - timedelta(hours=2)))
    r = fx.run(SESSION)
    assert r.returncode == 3 and "pulse-stale" in r.stdout
    assert "pulse-failing" not in r.stdout

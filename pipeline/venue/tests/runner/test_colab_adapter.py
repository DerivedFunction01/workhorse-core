import importlib.util
"""The Colab adapter (sync/runner/colab_adapter.py, venue
unification W2): the contract's verdict vocabulary over the
existing legs, driven against stub legs under a scratch repo.

The pins:
- probe: a "busy" bind probe whose session carries an open
  episode — approval-outstanding or contact-unlatched, in
  its liveness file, or in the approval-gate state keyed by
  the lease record's host (approval wording only when the
  gate meta carries card_pending_since; a closed latch
  with no card recorded reads contact-unlatched) —
  reads route-blocked with the episode named, never busy
  (the rowan-cliff-37 specimen: dispatches died while every
  probe said "kernel executing"). A busy probe with no
  episode stands as busy; ok/failed pass through untouched.
- read_run: the reader's outcomes map to the contract's
  RunReading — exit_stamp to exit with the payload's code,
  a footprint (pids / checkpoint / log tail) to running, a
  readable no-footprint pass to absent, an unreadable pass
  and a record with nothing to read to unknown.
- venue_alive: live-list membership is present; an
  unreadable list is unknown; an absence inside the
  confirmation window is unknown and only a stamp aged past
  ABSENT_CONFIRM_S is absent-confirmed.
- stat/fetch: the reader-stat leg maps through, an
  unreadable stat pass is None, and a single-route fetch
  certifies only a landed file of the stated size.
"""

import json
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

PKG = "colab_adapter_unit"
SESSION = "rowan-cliff-37"
HOST = "8080-m-hm-euw4c0-29cgqytyuj6ja-c.europe-west4.prod.r.tunnel.invalid"


class _FakeColab:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, timeout=18000):
        self.calls.append(args)
        if args and args[0] == "download":
            dest = Path(args[-1])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"payload-bytes")
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.CompletedProcess(args, 0, "", "")


class _LeaseFoundation:
    absent_confirm_s = staticmethod(lambda: 900)

    @staticmethod
    def var_dir(repo):
        return Path(repo) / "var"


class _Lease:
    """The lease package's surface the adapter reads, with
    per-test programmable legs."""

    foundation = _LeaseFoundation()
    # The lease package re-exports the absence rule at its
    # own level (sync/lease/__init__), as it does absent_since.
    absent_confirm_s = staticmethod(_LeaseFoundation.absent_confirm_s)

    def __init__(self):
        self.probe_verdict = {"live": True, "result": "ok", "detail": ""}
        self.live = []
        self.absent_stamp = None

    def bind_probe(self, colab, repo, session):
        return dict(self.probe_verdict)

    def live_sessions(self, colab, repo):
        return self.live

    def absent_since(self, repo, session):
        return self.absent_stamp


class _Reader:
    def __init__(self):
        self.state = None
        self.error = None
        self.written = []
        self.sessions = []

    def write_reader(self, run_id, remote_out, outputs):
        self.written.append((run_id, remote_out, list(outputs)))
        return Path("/nonexistent/read.py")

    def read_reader(self, session, reader_path, poll_timeout):
        self.sessions.append(session)
        return self.state, self.error


class _Pull:
    SINGLE_FILE_CEILING_BYTES = 50 * 1024 * 1024

    def __init__(self):
        self.root_entries = []

    def misplaced_outputs(self, session, missing, started_epoch=None):
        return list(self.root_entries)


class _Transfer:
    def __init__(self):
        self.uploads = []
        self.downloads = []

    def chunked_upload(self, session, local, remote_name, progress=None, staging_token=None):
        self.uploads.append((session, Path(local), remote_name))
        return {"ok": True, "bytes": Path(local).stat().st_size, "sha256": "deadbeef"}

    def chunked_download(self, session, remote_name, dest, progress=None):
        self.downloads.append((session, remote_name, Path(dest)))
        return {"ok": True, "bytes": 7, "sha256": "cafe"}

    def _exec_file(self, session, code, timeout=600):
        return subprocess.CompletedProcess(["exec"], 0, "ran", "")


def _load_adapter(tmp_path):
    """Load colab_adapter under a stub package rooted at a
    scratch repo; returns (adapter, legs) with the legs
    """
    package = types.ModuleType(PKG)
    package.__path__ = []
    sys.modules[PKG] = package

    lease = _Lease()
    reader = _Reader()
    pull = _Pull()
    transfer = _Transfer()
    fake_colab = _FakeColab()

    foundation = types.ModuleType(f"{PKG}.foundation")
    foundation.REPO = tmp_path
    foundation.colab = fake_colab
    foundation.lease = lease
    foundation.transfer = transfer
    sys.modules[f"{PKG}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod

    reader_mod = types.ModuleType(f"{PKG}.reader")
    reader_mod.write_reader = reader.write_reader
    reader_mod.read_reader = reader.read_reader
    sys.modules[f"{PKG}.reader"] = reader_mod

    pull_mod = types.ModuleType(f"{PKG}.pull")
    pull_mod.SINGLE_FILE_CEILING_BYTES = pull.SINGLE_FILE_CEILING_BYTES
    pull_mod.misplaced_outputs = pull.misplaced_outputs
    sys.modules[f"{PKG}.pull"] = pull_mod

    load_module(f"{PKG}.adapter_contract", REPO / "sync" / "runner" / "adapter_contract.py", register=True)
    module = load_module(f"{PKG}.colab_adapter", REPO / "sync" / "runner" / "colab_adapter.py", register=True)
    adapter = module.ColabAdapter()
    legs = types.SimpleNamespace(lease=lease, reader=reader, pull=pull, transfer=transfer, colab=fake_colab)
    return adapter, legs


def _busy(legs):
    legs.lease.probe_verdict = {"live": True, "result": "busy", "detail": "probe exec timed out locally; kernel executing"}


def _plant_liveness(tmp_path, open_eps):
    var = tmp_path / "var"
    var.mkdir(parents=True, exist_ok=True)
    (var / f"liveness-{SESSION}.json").write_text(json.dumps({"open": open_eps}))


def _plant_lease(tmp_path, host=HOST):
    var = tmp_path / "var"
    var.mkdir(parents=True, exist_ok=True)
    (var / f"lease-{SESSION}.json").write_text(json.dumps({"session": SESSION, "host": host}))


# ---------------------------------------------------- probe


def test_probe_ok_passes_through(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    assert adapter.probe(SESSION).as_dict() == {"live": True, "result": "ok", "detail": ""}


def test_probe_busy_without_episode_stays_busy(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    _busy(legs)
    out = adapter.probe(SESSION)
    assert out.result == "busy"
    assert out.live is True


def test_probe_busy_with_liveness_episode_is_route_blocked(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    _busy(legs)
    _plant_liveness(tmp_path, {
        "approval-outstanding": {
            "since": "2026-11-29T09:47:55+00:00",
            "detail": f"approval outstanding for host {HOST} for 4019s (session {SESSION}, caller specimen-lane); episode {HOST}|2026-11-29T09:47:55+00:00",
        }
    })
    out = adapter.probe(SESSION)
    assert out.result == "route-blocked"
    assert out.live is False
    assert "approval-outstanding" in out.detail
    assert HOST in out.detail


def test_probe_busy_with_gate_state_episode_is_route_blocked(tmp_path, monkeypatch):
    adapter, legs = _load_adapter(tmp_path)
    _busy(legs)
    _plant_lease(tmp_path)
    gate = tmp_path / "gate.json"
    gate.write_text(json.dumps({"hosts": {HOST: {"contact_ok": False, "first_seen": "2026-11-29T09:47:55+00:00"}}}))
    monkeypatch.setenv("VENUE_LIVENESS_GATE_STATE", str(gate))
    out = adapter.probe({"session": SESSION})
    assert out.result == "route-blocked"
    assert out.live is False
    assert HOST in out.detail
    assert out.detail == (
        f"contact-unlatched: contact latch unproven for host {HOST} (session {SESSION}); "
        "the latch opens on an ok kernel pulse stamp or the gate's hourly probe pass; "
        f"episode {HOST}|2026-11-29T09:47:55+00:00"
    )


def test_probe_busy_with_gate_state_card_pending_is_route_blocked(tmp_path, monkeypatch):
    adapter, legs = _load_adapter(tmp_path)
    _busy(legs)
    _plant_lease(tmp_path)
    gate = tmp_path / "gate.json"
    gate.write_text(json.dumps({"hosts": {HOST: {"contact_ok": False, "first_seen": "2026-11-29T09:47:55+00:00", "card_pending_since": "2026-11-29T10:00:00+00:00"}}}))
    monkeypatch.setenv("VENUE_LIVENESS_GATE_STATE", str(gate))
    out = adapter.probe({"session": SESSION})
    assert out.result == "route-blocked"
    assert out.live is False
    assert HOST in out.detail
    assert out.detail == (
        f"approval-outstanding: approval outstanding for host {HOST} (session {SESSION}); "
        f"episode {HOST}|2026-11-29T09:47:55+00:00"
    )


def test_probe_busy_with_liveness_contact_unlatched_is_route_blocked(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    _busy(legs)
    _plant_liveness(tmp_path, {
        "contact-unlatched": {
            "since": "2026-11-29T09:47:55+00:00",
            "detail": f"contact latch unproven for host {HOST} for 4019s (session {SESSION}, caller specimen-lane)",
        }
    })
    out = adapter.probe(SESSION)
    assert out.result == "route-blocked"
    assert out.live is False
    assert out.detail == (
        f"contact-unlatched: contact latch unproven for host {HOST} for 4019s "
        f"(session {SESSION}, caller specimen-lane)"
    )


def test_probe_busy_with_liveness_contact_unlatched_since_only(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    _busy(legs)
    _plant_liveness(tmp_path, {"contact-unlatched": {"since": "2026-11-29T09:47:55+00:00"}})
    out = adapter.probe(SESSION)
    assert out.result == "route-blocked"
    assert out.live is False
    assert out.detail == f"contact-unlatched episode open since 2026-11-29T09:47:55+00:00 (session {SESSION})"


def test_probe_busy_with_liveness_contact_unlatched_non_dict(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    _busy(legs)
    _plant_liveness(tmp_path, {"contact-unlatched": "latch unproven"})
    out = adapter.probe(SESSION)
    assert out.result == "route-blocked"
    assert out.live is False
    assert out.detail == "contact-unlatched: latch unproven"


def test_probe_gate_contact_ok_stays_busy(tmp_path, monkeypatch):
    adapter, legs = _load_adapter(tmp_path)
    _busy(legs)
    _plant_lease(tmp_path)
    gate = tmp_path / "gate.json"
    gate.write_text(json.dumps({"hosts": {HOST: {"contact_ok": True, "first_seen": "2026-11-29T09:47:55+00:00"}}}))
    monkeypatch.setenv("VENUE_LIVENESS_GATE_STATE", str(gate))
    assert adapter.probe(SESSION).result == "busy"


def test_probe_failed_is_not_relabelled(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.lease.probe_verdict = {"live": False, "result": "failed", "detail": "channel refused"}
    _plant_liveness(tmp_path, {"approval-outstanding": {"since": "2026-11-29T09:47:55+00:00", "detail": "approval outstanding"}})
    out = adapter.probe(SESSION)
    assert out.result == "failed"
    assert out.live is False


# ---------------------------------------------------- read_run


def _rec():
    return {"run_id": "run-1", "session": SESSION, "remote_out": "out-run-1"}


def _state(**kw):
    base = {"checkpoint": None, "heartbeat_tail": [], "job_log_tail": [], "exit_stamp": None, "job_pids": [], "outputs": {}}
    base.update(kw)
    return base


def test_read_run_exit(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = _state(exit_stamp=0, job_log_tail=["done", "RC=0"])
    out = adapter.read_run(_rec())
    assert out.kind == "exit"
    assert out.exit_code == 0
    assert out.output_tail == "done\nRC=0"


def test_read_run_exit_nonzero(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = _state(exit_stamp=7)
    out = adapter.read_run(_rec())
    assert out.kind == "exit"
    assert out.exit_code == 7


def test_read_run_running_from_pids(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = _state(job_pids=["4321"])
    out = adapter.read_run(_rec())
    assert out.kind == "running"


def test_read_run_running_from_checkpoint(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = _state(checkpoint={"units": 3})
    assert adapter.read_run(_rec()).kind == "running"


def test_read_run_absent_on_readable_no_footprint(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = _state()
    assert adapter.read_run(_rec()).kind == "absent"


def test_read_run_unknown_on_unreadable_pass(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = None
    legs.reader.error = "checkpoint poll timed out at 2026-11-29T10:00:00+00:00"
    out = adapter.read_run(_rec())
    assert out.kind == "unknown"


def test_read_run_unknown_without_remote_out(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    out = adapter.read_run({"run_id": "run-2", "session": SESSION})
    assert out.kind == "unknown"
    assert legs.reader.written == []


def test_read_run_keys_on_launch_session(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = _state(exit_stamp=0)
    rec = {"run_id": "run-3", "session": "other-1", "launch_session": SESSION, "remote_out": "out-run-3"}
    adapter.read_run(rec)
    assert legs.reader.sessions == [SESSION]


# ---------------------------------------------------- venue_alive


def test_venue_alive_present(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.lease.live = [{"session": SESSION, "endpoint": None, "shape_class": None}]
    assert adapter.venue_alive(_rec()) == "present"


def test_venue_alive_unreadable_list_is_unknown(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.lease.live = None
    assert adapter.venue_alive(_rec()) == "unknown"


def test_venue_alive_absent_inside_window_is_unknown(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.lease.live = [{"session": "other-1"}]
    legs.lease.absent_stamp = datetime.now(timezone.utc) - timedelta(seconds=100)
    assert adapter.venue_alive(_rec()) == "unknown"


def test_venue_alive_absent_unstamped_is_unknown(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.lease.live = [{"session": "other-1"}]
    legs.lease.absent_stamp = None
    assert adapter.venue_alive(_rec()) == "unknown"


def test_venue_alive_absent_confirmed_past_window(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.lease.live = [{"session": "other-1"}]
    legs.lease.absent_stamp = datetime.now(timezone.utc) - timedelta(seconds=1000)
    assert adapter.venue_alive(_rec()) == "absent-confirmed"
    assert adapter.aliveness_reading(_rec())["absent_since"] is not None


# ---------------------------------------------------- stat / fetch


def test_stat_outputs_maps_reader_stats(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = _state(outputs={"a.json": {"size": 3, "mtime": 1.5}, "b.json": None})
    out = adapter.stat_outputs(SESSION, "out-run-1", ["a.json", "b.json"])
    assert out == {"a.json": {"size": 3, "mtime": 1.5}, "b.json": None}


def test_stat_outputs_unreadable_is_none(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.reader.state = None
    legs.reader.error = "no readable state"
    assert adapter.stat_outputs(SESSION, "out-run-1", ["a.json"]) is None


def test_stat_root_wraps_misplaced_probe(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    legs.pull.root_entries = [{"name": "a.json", "path": "/content/a.json", "bytes": 3, "mtime": 1.5, "fresh": True}]
    out = adapter.stat_root(SESSION, ["a.json"], started_epoch=1.0)
    assert out[0]["path"] == "/content/a.json"
    assert out[0]["fresh"] is True


def test_fetch_single_route_verifies_landed_size(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    dest = tmp_path / "out" / "a.json"
    out = adapter.fetch(SESSION, "out-run-1/a.json", dest, size=len(b"payload-bytes"))
    assert out["ok"] is True
    assert out["route"] == "single"
    assert out["bytes"] == len(b"payload-bytes")
    assert out["sha256"]


def test_fetch_single_route_rejects_short_landing(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    dest = tmp_path / "out" / "a.json"
    out = adapter.fetch(SESSION, "out-run-1/a.json", dest, size=9999)
    assert out["ok"] is False
    assert "9999" in out["error"]


def test_put_file_wraps_chunked_upload(tmp_path):
    adapter, legs = _load_adapter(tmp_path)
    src = tmp_path / "seed.bin"
    src.write_bytes(b"seed")
    out = adapter.put_file(SESSION, src, "seed.bin", staging_token="run-1")
    assert out["ok"] is True
    assert out["route"] == "chunked"
    assert legs.transfer.uploads[0][2] == "seed.bin"

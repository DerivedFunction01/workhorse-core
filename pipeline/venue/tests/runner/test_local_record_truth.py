import importlib.util
"""Local record truth (launch-path plan, Step 2a): the
sweep reconciles local-venue records against their
container, never the Colab census.

The defect's shape: a local run's session ("local-fixture")
never appears in the Colab live list, so the census branch
orphaned every local run by construction — the specimens
are specimen-u1-gate-local-20261124T171326Z and
specimen-probe3-local-20261124T171607Z, whose run
dirs completed with exit files (17:16Z / 17:20Z) while
their records froze at "running" and flipped to "orphaned"
at 17:35:41Z carrying neither exit code nor completion
time. Under the cure both finalize from their exit files
in one sweep pass, with the exit code and the exit file's
mtime as the completion time — and the census condition
that orphaned them (session absent from a readable live
list) is present in every specimen below.

The negative halves pin the bounds: an absent run dir
orphans past the record's own timeout_s — or, for a
launch-confirmed record whose evidence has gone stale,
in the pass that confirms the absence on a second read
(the vanishing class: the d1g7 run tree deleted mid-run
by the venue trim, its record frozen at "running" while
the collector visited); a dead reading (container
standing, root process gone, no exit file — the OOM-kill
form) settles failed on its confirming read; a live run
dir freshens evidence without finalizing, and an
unreadable container reconciles nothing. These pins drive
sweep.py against a stub foundation rooted in a tmp dir,
test_stale_running_rescue's loader shape, with the lease
stub carrying a scripted local_venue reader.
"""

import json
import os
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent

import pytest  # noqa: E402

@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")

sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

NOW = "2026-11-24T17:40:00+00:00"


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class _LeaseFoundation:
    ABSENT_CONFIRM_S = 900

    def clear_absent_stamp(self, repo, session):
        pass

    def absent_since(self, repo, session):
        return None

    def stamp_absent(self, repo, session, since, at):
        pass


class _LocalVenue:
    def __init__(self, readings):
        self._readings = readings

    def read_run_state(self, repo, rec, target=None):
        value = self._readings[rec["run_id"]]
        if isinstance(value, list):
            # A scripted sequence: each read takes the
            # next reading; the last one repeats.
            if len(value) > 1:
                return value.pop(0)
            return value[0]
        return value


class _Lease:
    foundation = _LeaseFoundation()

    def __init__(self, live, readings):
        self._live = live
        self.local_venue = _LocalVenue(readings)

    def live_sessions(self, colab, repo):
        if self._live is None:
            return None
        return [{"session": s} for s in self._live]


def load_sweep(runs: Path, var: Path, live, readings):
    os.environ["VENUE_RUNNER_VAR"] = str(var)
    package = types.ModuleType("runner_local_truth_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_local_truth_unit"] = package
    foundation = types.ModuleType("runner_local_truth_unit.foundation")
    foundation.REPO = REPO
    foundation.RUNS = runs
    foundation.RUNS_DB = runs.parent / "runs.db"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: NOW
    foundation.staged_write = lambda path, data: Path(path).write_bytes(data)
    foundation.epoch = lambda v: datetime.fromisoformat(str(v)).timestamp() if v else None
    foundation.colab = None
    foundation.json_object_from_output = _json_object_from_output
    foundation.lease = _Lease(live, readings)
    sys.modules["runner_local_truth_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    load_module("runner_local_truth_unit.records", REPO / "sync" / "runner" / "records.py", register=True)
    load_module("runner_local_truth_unit.claims", REPO / "sync" / "runner" / "claims.py", register=True)
    load_module("runner_local_truth_unit.reader", REPO / "sync" / "runner" / "reader.py", register=True)
    return load_module("runner_local_truth_unit.sweep", REPO / "sync" / "runner" / "sweep.py", register=True)


def _store(runs: Path):
    return sys.modules["runner_local_truth_unit.records_store"].Store(
        runs.parent / "runs.db")


def _plant(runs: Path, rec: dict):
    runs.mkdir(parents=True, exist_ok=True)
    _store(runs).append_with_outbox(rec)
    return rec["run_id"]


def _read(runs: Path, run_id: str) -> dict:
    return _store(runs).read(run_id)


def _local_rec(run_id: str, job: str, started_at: str, **over) -> dict:
    # detached_launch is the local dispatch's birth stamp
    # since the fan-in (the claim stamps it like the Colab
    # detach form); the collector's candidate set keys on it.
    rec = {"run_id": run_id, "job": job, "venue": "local", "session": "local-fixture",
           "state": "running", "started_at": started_at, "last_evidence_at": started_at,
           "timeout_s": 18000, "caller": "specimen", "detached_launch": True}
    rec.update(over)
    return rec


def test_u1_specimen_finalizes_from_exit_file(tmp_path):
    """specimen-u1-gate: run dir complete at 17:16Z
    with exit 0, record frozen at "running", session absent
    from the live census — the old sweep's orphan condition.
    The cure finalizes it complete in one pass, stamping the
    exit code and the exit file's mtime (17:16Z), not the
    sweep's clock."""
    runs = tmp_path / "runs"
    rid = "specimen-u1-gate-local-20261124T171326Z"
    readings = {rid: {"reading": "exit", "exit_code": 0, "finished_at": "2026-11-24T17:16:00+00:00", "output_tail": "gate ok\n"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    _plant(runs, _local_rec(rid, "specimen-u1-gate", "2026-11-24T17:13:26+00:00"))
    findings, live_ok = sweep.orphan_sweep()
    assert live_ok
    rec = _read(runs, rid)
    assert rec["state"] == "complete"
    assert rec["exit_code"] == 0
    assert rec["finished_at"] == "2026-11-24T17:16:00+00:00"
    assert rec["output_tail"] == "gate ok\n"
    assert any(f["run_id"] == rid and "finalized complete" in f["action"] for f in findings)


def test_probe3_specimen_finalizes_failed_with_code(tmp_path):
    """specimen-probe3: same freeze, exit 1 in the
    run dir at 17:20Z. The cure finalizes it failed with
    its exit code and completion time — never orphaned."""
    runs = tmp_path / "runs"
    rid = "specimen-probe3-local-20261124T171607Z"
    readings = {rid: {"reading": "exit", "exit_code": 1, "finished_at": "2026-11-24T17:20:00+00:00", "output_tail": "probe failed\n"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    _plant(runs, _local_rec(rid, "specimen-probe3", "2026-11-24T17:16:07+00:00"))
    findings, _ = sweep.orphan_sweep()
    rec = _read(runs, rid)
    assert rec["state"] == "failed"
    assert rec["exit_code"] == 1
    assert rec["finished_at"] == "2026-11-24T17:20:00+00:00"
    assert any(f["run_id"] == rid and "finalized failed" in f["action"] for f in findings)


def test_local_record_finalizes_while_live_list_unreadable(tmp_path):
    """The local truth is local: an unreadable Colab census
    reconciles nothing Colab-side, but a local record still
    finalizes from its container in the same pass."""
    runs = tmp_path / "runs"
    rid = "job-local-20261124T170000Z"
    readings = {rid: {"reading": "exit", "exit_code": 0, "finished_at": "2026-11-24T17:05:00+00:00", "output_tail": ""}}
    sweep = load_sweep(runs, tmp_path / "var", None, readings)
    _plant(runs, _local_rec(rid, "job", "2026-11-24T17:00:00+00:00"))
    _plant(runs, {"run_id": "job-colab-20261124T170000Z", "job": "job", "state": "running",
                  "session": "some-colab-session", "started_at": "2026-11-24T17:00:00+00:00"})
    findings, live_ok = sweep.orphan_sweep()
    assert live_ok is False
    assert _read(runs, rid)["state"] == "complete"
    assert _read(runs, "job-colab-20261124T170000Z")["state"] == "running"
    assert any(f["run_id"] == rid for f in findings)


def test_running_reading_freshens_evidence_only(tmp_path):
    """A live run dir: the record stays "running", but its
    last_evidence_at advances on the real read — the stamp
    that never advanced is what let finished records read
    as abandoned."""
    runs = tmp_path / "runs"
    rid = "job-local-20261124T171000Z"
    readings = {rid: {"reading": "running"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    _plant(runs, _local_rec(rid, "job", "2026-11-24T17:10:00+00:00"))
    findings, _ = sweep.orphan_sweep()
    rec = _read(runs, rid)
    assert rec["state"] == "running"
    assert rec["last_evidence_at"] == NOW
    assert not any(f["run_id"] == rid for f in findings)


def test_absent_within_own_timeout_bound_spared(tmp_path):
    """No run dir yet (a launch still landing, a container
    mid-start): inside the record's own timeout_s the
    absence orphans nothing."""
    runs = tmp_path / "runs"
    rid = "job-local-20261124T173900Z"
    readings = {rid: {"reading": "absent"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    started = datetime.now(timezone.utc).isoformat()
    _plant(runs, _local_rec(rid, "job", started))
    findings, _ = sweep.orphan_sweep()
    assert _read(runs, rid)["state"] == "running"
    assert not any(f["run_id"] == rid for f in findings)


def test_absent_past_own_timeout_bound_orphans(tmp_path):
    """No run dir and the record's own budget spent: the
    timeout settle lands — keyed to timeout_s, not the
    Colab absence-confirm window (900 s in the stub, far
    below this record's age either way; the bound that
    governs is the record's 600 s). The settle is the
    TIMEOUT_KILLED form: a run closed by its own timeout
    produced no verdict of its own, so the record
    terminalizes failed carrying the sweep's verdict and
    its last progress counter, never a verdictless
    orphan write."""
    runs = tmp_path / "runs"
    rid = "job-local-20261124T100000Z"
    readings = {rid: {"reading": "absent"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    _plant(runs, _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=600))
    findings, _ = sweep.orphan_sweep()
    rec = _read(runs, rid)
    assert rec["state"] == "failed"
    assert rec["verdict"] == "TIMEOUT_KILLED"
    assert rec["reaped"]["issued_by"] == "sweep"
    assert rec["reaped"]["reason"] == "timeout"
    assert "last_progress_units" in rec["reaped"]
    assert rec["terminal_event_state"] == "failed"
    assert any(f["run_id"] == rid and "TIMEOUT_KILLED" in f["action"] for f in findings)


def test_unknown_reading_reconciles_nothing(tmp_path):
    """An unreadable container (SSH down, transport cold)
    is never a verdict over a record whose evidence HAS
    advanced: a live run whose reads now fail stands
    exactly as written, however old. (The specimen's
    evidence advanced to 17:00 — a reader saw this run
    alive; the unresolved read protects it.)"""
    runs = tmp_path / "runs"
    rid = "job-local-20261124T100000Z"
    readings = {rid: {"reading": "unknown"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    _plant(runs, _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=600,
                            last_evidence_at="2026-11-24T17:00:00+00:00"))
    findings, _ = sweep.orphan_sweep()
    rec = _read(runs, rid)
    assert rec["state"] == "running"
    assert rec["last_evidence_at"] == "2026-11-24T17:00:00+00:00"
    assert not any(f["run_id"] == rid for f in findings)


def test_unknown_reading_never_evidenced_past_bound_orphans(tmp_path):
    """The never-evidenced backstop: a record no reader has
    ever seen alive (its evidence stamp still reads its
    birth) whose own budget expired is terminal on its own
    clocks even when its container read resolves nothing —
    the specimen class of the gate whose evidence stream
    died at launch and whose record read "running" ~100 min
    past its timeout expiry. The read is not the verdict;
    the record's own clocks are."""
    runs = tmp_path / "runs"
    rid = "job-local-20261124T100000Z"
    readings = {rid: {"reading": "unknown"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    _plant(runs, _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=600))
    findings, _ = sweep.orphan_sweep()
    rec = _read(runs, rid)
    assert rec["state"] == "failed"
    assert rec["verdict"] == "TIMEOUT_KILLED"
    assert rec["reaped"]["issued_by"] == "sweep"
    assert rec["terminal_event_state"] == "failed"
    assert any(f["run_id"] == rid and "TIMEOUT_KILLED" in f["action"] for f in findings)


def test_local_reconcile_backstop_on_unresolved_read(tmp_path):
    """The backstop inside the local reconcile itself (the
    fast pass covers the launched states at sweep level;
    this is the same verdict on the reconcile path, which
    also serves states the pass does not claim): an
    unresolved read over a never-evidenced, past-bound
    record settles it TIMEOUT_KILLED, with the finding
    naming the unresolved read."""
    runs = tmp_path / "runs"
    rid = "job-local-20261124T100000Z"
    readings = {rid: {"reading": "unknown"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    rec = _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=600)
    _plant(runs, rec)
    finding = sweep._local_reconcile(rec)
    assert finding is not None and "read unresolved" in finding["action"]
    settled = _read(runs, rid)
    assert settled["state"] == "failed"
    assert settled["verdict"] == "TIMEOUT_KILLED"


def test_never_evidenced_pass_reads_before_it_terminals(tmp_path):
    """The terminal pass closes through the container read,
    never read-free: a past-bound never-evidenced record
    whose run completed finalizes from its exit file (the
    consumer form — exit standing, record orphaned by the
    read-free form), one whose read resolves nothing still
    settles TIMEOUT_KILLED on its own clocks, the inside-bound twin stands,
    and a Colab-venue record of the same shape stands (the
    census discipline governs those, never this pass)."""
    runs = tmp_path / "runs"
    rid_done = "job-local-done-20261124T100000Z"
    rid_dead = "job-local-dead-20261124T100000Z"
    rid_young = "job-local-20261124T173000Z"
    rid_colab = "job-colab-20261124T100000Z"
    readings = {
        rid_done: {"reading": "exit", "exit_code": 0, "finished_at": "2026-11-24T10:05:00+00:00", "output_tail": "gate ok\n"},
        rid_dead: {"reading": "unknown"},
    }
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    _plant(runs, _local_rec(rid_done, "job", "2026-11-24T10:00:00+00:00", timeout_s=600))
    _plant(runs, _local_rec(rid_dead, "job", "2026-11-24T10:00:00+00:00", timeout_s=600))
    started = datetime.now(timezone.utc).isoformat()
    _plant(runs, _local_rec(rid_young, "job", started))
    _plant(runs, {"run_id": rid_colab, "job": "job", "venue": "colab", "state": "running",
                  "session": "some-colab-session", "started_at": "2026-11-24T10:00:00+00:00",
                  "last_evidence_at": "2026-11-24T10:00:00+00:00", "timeout_s": 600,
                  "caller": "specimen"})
    findings = sweep.terminal_stale_never_evidenced()
    done = _read(runs, rid_done)
    assert done["state"] == "complete"
    assert done["exit_code"] == 0
    dead = _read(runs, rid_dead)
    assert dead["state"] == "failed"
    assert dead["verdict"] == "TIMEOUT_KILLED"
    assert _read(runs, rid_young)["state"] == "running"
    assert _read(runs, rid_colab)["state"] == "running"
    assert {f["run_id"] for f in findings} == {rid_done, rid_dead}


def test_collect_pass_settles_a_completed_local_record(tmp_path):
    """The standing collector's local leg: a local record
    inside its timeout bound (the backstop spares it) but
    collector-stale, whose run completed on its host, is
    finalized by collect_stale_detached — the settlement
    the consumer gates never got, their records frozen at
    "running" while their gates stood complete. A live
    local run in the same pass only freshens."""
    runs = tmp_path / "runs"
    rid_done = "job-local-done-20261124T100000Z"
    rid_live = "job-local-live-20261124T100000Z"
    readings = {
        rid_done: {"reading": "exit", "exit_code": 0, "finished_at": "2026-11-24T10:05:00+00:00", "output_tail": "gate ok\n"},
        rid_live: {"reading": "running"},
    }
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    verbs = types.ModuleType("runner_local_truth_unit.verbs")
    verbs.poll_run = lambda run_id: 3
    sys.modules["runner_local_truth_unit.verbs"] = verbs
    _plant(runs, _local_rec(rid_done, "job", "2026-11-24T10:00:00+00:00", timeout_s=10**9))
    _plant(runs, _local_rec(rid_live, "job", "2026-11-24T10:00:00+00:00", timeout_s=10**9))
    summary = sweep.collect_stale_detached()
    done = _read(runs, rid_done)
    assert done["state"] == "complete"
    assert done["exit_code"] == 0
    assert rid_done in summary["finalized"]
    live = _read(runs, rid_live)
    assert live["state"] == "running"
    assert live["last_evidence_at"] == NOW
    assert rid_live in summary["attended"]


def _collect_sweep(tmp_path, readings):
    """load_sweep plus the verbs stub the collector's
    lazy poll import needs (no Colab candidates stand in
    these pins, so the stub is never called)."""
    runs = tmp_path / "runs"
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    verbs = types.ModuleType("runner_local_truth_unit.verbs")
    verbs.poll_run = lambda run_id: 3
    sys.modules["runner_local_truth_unit.verbs"] = verbs
    return sweep, runs


def test_collect_pass_evidences_the_rd3_form(tmp_path):
    """The rd3 specimen form: a running local record whose
    evidence stands exactly at its last collector
    attendance (collector_at == last_evidence_at, both
    stale) with a live container writer behind it. The
    collector pass evidences it again — the evidence
    advances to the pass's clock, the state does not
    move."""
    rid = "job-local-rd3-20261124T100000Z"
    sweep, runs = _collect_sweep(tmp_path, {rid: {"reading": "running"}})
    _plant(runs, _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=10**9,
                            collector="collector-sweep",
                            collector_at="2026-11-24T17:00:00+00:00",
                            last_evidence_at="2026-11-24T17:00:00+00:00",
                            launch_confirmed_at="2026-11-24T17:00:30+00:00"))
    summary = sweep.collect_stale_detached()
    rec = _read(runs, rid)
    assert summary["checked"] == 1
    assert rec["state"] == "running"
    assert rec["last_evidence_at"] == NOW
    assert rec["collector_at"] == NOW
    assert rid in summary["attended"]


def test_collect_pass_evidences_the_beacon_form(tmp_path):
    """The beacon7b specimen form: no collector fields at
    all and last_evidence_at still reading its birth
    (== started_at) — never attended by anyone. The
    collector pass attends it for the first time: the
    attendance stamp lands and the live reading advances
    the evidence; the state does not move."""
    rid = "job-local-beacon-20261124T100000Z"
    sweep, runs = _collect_sweep(tmp_path, {rid: {"reading": "running"}})
    _plant(runs, _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=10**9))
    summary = sweep.collect_stale_detached()
    rec = _read(runs, rid)
    assert summary["checked"] == 1
    assert rec["state"] == "running"
    assert rec["collector_at"] == NOW
    assert rec["last_evidence_at"] == NOW
    assert rid in summary["attended"]


def test_collect_pass_absent_reading_evidences_nothing(tmp_path):
    """A genuinely absent local run inside its own bound:
    the collect pass's attendance stamp lands (the pass
    did attend), but absence is not evidence — the
    evidence stamp does not advance and the record is
    not orphaned inside its bound. The absence path is
    exactly as it stood."""
    rid = "job-local-absent-20261124T100000Z"
    sweep, runs = _collect_sweep(tmp_path, {rid: {"reading": "absent"}})
    _plant(runs, _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=10**9))
    summary = sweep.collect_stale_detached()
    rec = _read(runs, rid)
    assert summary["checked"] == 1
    assert rec["state"] == "running"
    assert rec["last_evidence_at"] == "2026-11-24T10:00:00+00:00"
    assert summary["finalized"] == []


def test_collect_pass_evidences_despite_a_backstop_backlog(tmp_path):
    """The landing-night starvation, pinned: a terminal
    record the consumption backstop would stamp stands
    in the same store as a live local candidate. At a
    zero budget the pass attends nothing AND stamps
    nothing — the backstop is budget-bound like every
    other phase, so a backlog can no longer burn the
    pass ahead of the evidence loop. On a funded pass
    both land: the running record is evidenced and the
    backlog record takes its stamp."""
    rid = "job-local-live-20261124T100000Z"
    backlog = "aaa-backlog-20261124T090000Z"
    sweep, runs = _collect_sweep(tmp_path, {rid: {"reading": "running"}})
    _plant(runs, {"run_id": backlog, "job": "job", "venue": "local", "state": "complete",
                  "started_at": "2026-11-24T09:00:00+00:00",
                  "pulled": [{"path": "counts.json", "bytes": 3}]})
    _plant(runs, _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=10**9))
    summary = sweep.collect_stale_detached(budget_s=0)
    assert summary["checked"] == 1
    assert summary["capped"] is True
    assert summary["terminal_stamped_consumed"] == []
    assert "collected_at" not in _read(runs, backlog)
    assert _read(runs, rid)["last_evidence_at"] == "2026-11-24T10:00:00+00:00"
    summary = sweep.collect_stale_detached()
    assert _read(runs, rid)["last_evidence_at"] == NOW
    assert _read(runs, rid)["state"] == "running"
    assert summary["terminal_stamped_consumed"] == [backlog]
    assert _read(runs, backlog)["collected_at"]


def test_never_evidenced_terminals_before_unreadable_census(tmp_path):
    """The local verdict never waits on the census: with
    the live list unreadable, a local never-evidenced
    record past its bound still terminals in the same pass
    that reconciles nothing Colab-side."""
    runs = tmp_path / "runs"
    rid = "job-local-20261124T100000Z"
    sweep = load_sweep(runs, tmp_path / "var", None, {})
    _plant(runs, _local_rec(rid, "job", "2026-11-24T10:00:00+00:00", timeout_s=600))
    findings, live_ok = sweep.orphan_sweep()
    assert live_ok is False
    settled = _read(runs, rid)
    assert settled["state"] == "failed"
    assert settled["verdict"] == "TIMEOUT_KILLED"
    assert any(f["run_id"] == rid for f in findings)


def test_dead_container_settles_failed_on_its_confirming_read(tmp_path):
    """The OOM-kill form (d1g7-20261207T082756Z): the
    container stands with no exit file and its root
    process verified gone. The reading is "dead", a
    second read confirms it, and the record settles
    failed in one pass — not at its 8-hour timeout,
    and not as running-forever, which is what the
    tri-state read's missing verdict left it."""
    runs = tmp_path / "runs"
    rid = "job-local-dead-20261207T082756Z"
    readings = {rid: {"reading": "dead", "root_pid": 491770}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    started = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() - 3600, timezone.utc).isoformat()
    _plant(runs, _local_rec(rid, "job", started, timeout_s=28800,
                            launch_confirmed_at=started, root_pid=491770))
    findings, _ = sweep.orphan_sweep()
    rec = _read(runs, rid)
    assert rec["state"] == "failed"
    assert "root process (pid 491770) is gone" in rec["error"]
    assert not rec.get("launch_lost")
    assert any(f["run_id"] == rid and "dead container" in f["action"]
               for f in findings)


def test_dead_reading_unconfirmed_settles_nothing(tmp_path):
    """One dead read is not a verdict: when the
    confirming read disagrees (the container reads
    running — a pid reused, a read raced), the record
    stands exactly as written."""
    runs = tmp_path / "runs"
    rid = "job-local-dead-race-20261207T090000Z"
    readings = {rid: [{"reading": "dead", "root_pid": 4242},
                      {"reading": "running"}]}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    started = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() - 3600, timezone.utc).isoformat()
    _plant(runs, _local_rec(rid, "job", started, timeout_s=28800,
                            launch_confirmed_at=started, root_pid=4242))
    findings, _ = sweep.orphan_sweep()
    assert _read(runs, rid)["state"] == "running"
    assert not any(f["run_id"] == rid for f in findings)


def test_vanished_confirmed_record_orphans_inside_its_timeout(tmp_path):
    """The vanishing form (d1g7-20261207T092056Z): a
    launch-confirmed run whose evidence stopped over
    the stale bound ago and whose run dir a second
    read confirms absent orphans in this pass, hours
    inside its 28,800 s timeout — the frozen
    "running" face the collector visited without
    settling is the defect this pins."""
    runs = tmp_path / "runs"
    rid = "job-local-vanished-20261207T092056Z"
    readings = {rid: {"reading": "absent"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    started = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() - 7200, timezone.utc).isoformat()
    _plant(runs, _local_rec(rid, "job", started, timeout_s=28800,
                            launch_confirmed_at=started))
    findings, _ = sweep.orphan_sweep()
    rec = _read(runs, rid)
    assert rec["state"] == "orphaned"
    assert any(f["run_id"] == rid and "confirmed second read" in f["action"]
               for f in findings)


def test_absent_confirmed_record_with_fresh_evidence_spared(tmp_path):
    """The negative half of the vanishing rule: a
    launch-confirmed record whose evidence is fresh
    (a read saw the run alive moments ago) does not
    orphan on an absent reading inside its timeout —
    the absence must be confirmed AND the evidence
    stale."""
    runs = tmp_path / "runs"
    rid = "job-local-absent-fresh-20261207T100000Z"
    readings = {rid: {"reading": "absent"}}
    sweep = load_sweep(runs, tmp_path / "var", {"some-colab-session"}, readings)
    now_iso = datetime.now(timezone.utc).isoformat()
    _plant(runs, _local_rec(rid, "job", now_iso, timeout_s=28800,
                            launch_confirmed_at=now_iso,
                            last_evidence_at=now_iso))
    findings, _ = sweep.orphan_sweep()
    assert _read(runs, rid)["state"] == "running"
    assert not any(f["run_id"] == rid for f in findings)

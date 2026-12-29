"""Batch B2 daemon-child and resume pins, split from
test_colab_dispatch_parity.py along its section seam
(the file-size cap cure). The harness — the stub
foundation loader, the held-record plant, and the job
plants — stays in test_colab_dispatch_parity and is
imported from there; the pins are unchanged.
"""

import json  # noqa: E402

from test_colab_dispatch_parity import (  # noqa: E402
    JOB, SESSION, STARTED, _fresh, _launch, _only_record,
    _plant_held_record, _plant_state, _state, _store)


def test_daemon_child_adopts_a_held_record_and_launches_on_a_clearing_reading(tmp_path, monkeypatch, capsys):
    """The daemonize-resume combination's child (the
    VENUE_RUN_ID / VENUE_RUN_DAEMON_CHILD env standing,
    no directive — admit): the held record is adopted
    through claims.adopt_held, the predicate is re-read
    at fire time (no state file stands for the target —
    the surface admits), and the dispatch proceeds
    entire on the same record and run id: the hold's
    exit closes as an admission naming the bound
    session, the target rides as the fire's pin, and
    the launch window is reached."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    run_id = f"{JOB}-20261201T071821Z"
    _plant_held_record(repo_root, run_id)
    monkeypatch.setenv("VENUE_RUN_DAEMON_CHILD", "1")
    monkeypatch.setenv("VENUE_RUN_ID", run_id)
    monkeypatch.delenv("VENUE_RUN_HELD_EXIT", raising=False)
    rc = dispatch.launch([JOB, "--resume", run_id])
    assert rc == 0
    assert len(execute_calls) == 1
    assert execute_calls[0]["run_id"] == run_id
    rec = _only_record(repo_root)
    assert rec["state"] == "starting"
    assert rec["resumed"] is True
    assert rec["session_pin"] == SESSION
    assert rec["session"] == SESSION
    hold = rec["hold"]
    assert hold["exit"] == {"via": "admission", "at": STARTED, "session": SESSION}
    assert hold["last_read_at"] == STARTED
    assert hold["attempts"] == 0 and hold["held_count"] == 1


def test_daemon_child_reholds_on_a_still_saturating_reading(tmp_path, monkeypatch, capsys):
    """The fire-time reading governs: the target's state
    file still reads fresh saturated when the child
    fires, so the record re-holds — the attempt stamped
    (attempts incremented, held_count incremented in
    park's form, the fire-time reading at the block's
    head and as its latest reading) — and nothing
    launches; the fire exits 0 on the held print."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    run_id = f"{JOB}-20261201T071821Z"
    _plant_held_record(repo_root, run_id)
    _plant_state(tmp_path / "var", SESSION, _state("saturated", _fresh()))
    monkeypatch.setenv("VENUE_RUN_DAEMON_CHILD", "1")
    monkeypatch.setenv("VENUE_RUN_ID", run_id)
    rc = dispatch.launch([JOB, "--resume", run_id])
    assert rc == 0
    assert execute_calls == []
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "held"
    rec = _only_record(repo_root)
    assert rec["state"] == "held"
    hold = rec["hold"]
    assert hold["attempts"] == 1
    assert hold["held_count"] == 2
    assert hold["exit"] is None
    assert hold["last_reading"]["verdict"] == "saturated"
    assert out["hold"] == hold


def test_daemon_child_refuses_an_unbuilt_directive(tmp_path, monkeypatch, capsys):
    """A directive outside the built set on the child's
    fire refuses named, and the record stands held,
    untouched: an unbuilt directive never silently
    admits. (The built set is admit, replace, and
    terminal — replace and terminal landed with step
    4, and this pin converted to a directive that
    remains unbuilt, its subject unmoved.)"""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    run_id = f"{JOB}-20261201T071821Z"
    planted = _plant_held_record(repo_root, run_id)
    monkeypatch.setenv("VENUE_RUN_DAEMON_CHILD", "1")
    monkeypatch.setenv("VENUE_RUN_ID", run_id)
    monkeypatch.setenv("VENUE_RUN_HELD_EXIT", "sideways")
    rc = dispatch.launch([JOB, "--resume", run_id])
    assert rc == 2
    assert execute_calls == []
    assert "not built" in capsys.readouterr().err
    assert _only_record(repo_root) == planted


def test_foreground_resume_of_a_held_record_stamps_the_resume_exit(tmp_path, monkeypatch, capsys):
    """A caller's own resume of a held record (exit D):
    an admission by hand on the same fire-time reading —
    the reading clears, the dispatch proceeds entire,
    and the hold's exit stamps resume, with no bound
    session named on it (the session rides the two
    launch exits only)."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    run_id = f"{JOB}-20261201T071821Z"
    _plant_held_record(repo_root, run_id)
    rc = dispatch.launch([JOB, "--resume", run_id])
    assert rc == 0
    assert len(execute_calls) == 1
    rec = _only_record(repo_root)
    assert rec["state"] == "starting"
    assert rec["hold"]["exit"] == {"via": "resume", "at": STARTED}


def test_nonheld_record_under_the_daemon_child_form_follows_the_resume_path(tmp_path, monkeypatch, capsys):
    """A record that does not stand held, resumed under
    the daemon child's env form: today's resume path,
    untouched — the run proceeds, no hold block is
    composed, no exit is stamped."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    run_id = f"{JOB}-20261201T071821Z"
    runs = repo_root / "results" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    _store(repo_root).append_with_outbox(
        {"run_id": run_id, "job": JOB, "shape": "cpu-highram",
         "state": "starting", "started_at": STARTED, "resumed": False,
         "venue": "colab", "caller": "test-caller"})
    monkeypatch.setenv("VENUE_RUN_DAEMON_CHILD", "1")
    monkeypatch.setenv("VENUE_RUN_ID", run_id)
    rc = dispatch.launch([JOB, "--resume", run_id])
    assert rc == 0
    assert len(execute_calls) == 1
    rec = _only_record(repo_root)
    assert "hold" not in rec


def test_daemonize_resume_parent_refuses_a_record_that_does_not_stand_held(tmp_path, monkeypatch, capsys):
    """The daemonize-resume parent verifies before it
    spawns: a record standing in any other state, and
    no record at all, refuse named at exit 2, and
    nothing is claimed or launched."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    run_id = f"{JOB}-20261201T071821Z"
    runs = repo_root / "results" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    _store(repo_root).append_with_outbox(
        {"run_id": run_id, "job": JOB, "state": "starting",
         "started_at": STARTED})
    rc = dispatch.launch([JOB, "--resume", run_id, "--daemonize"])
    assert rc == 2
    assert "not held" in capsys.readouterr().err
    assert execute_calls == []

    rc = dispatch.launch([JOB, "--resume", f"{JOB}-20261202T000000Z", "--daemonize"])
    assert rc == 2
    assert "no record stands" in capsys.readouterr().err
    assert execute_calls == []


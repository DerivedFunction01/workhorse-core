"""Venue-state actuators (sync/runner/venue_actuate.py): the
reap decisions, the process-table match, the saturation and
share legs.

Dummy-first, as the plan rules for the kill path: every pin
runs over hand-built process tables and state dicts — no
live venue, no SSH, no real process is ever signalled. The
battery leads with the safety cases: a tree whose root is
dead while descendants survive reparented to init (the
root-pid read sees nothing; the run-dir name match is the
only leg that finds them), a process naming another run's
dir (never a subject), the caller's own chain (never a
subject), and a reap that leaves a survivor (never a
settle). The payload pins are textual: the command names
its run and root, and its output parses back into the
verdict the settle consumes.
"""

import sys
import types
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402


def _load_actuate():
    package = types.ModuleType("runner_va_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_va_unit"] = package
    foundation = types.ModuleType("runner_va_unit.foundation")

    def _epoch(value):
        # The production foundation's epoch, mirrored.
        try:
            return datetime.fromisoformat(str(value)).timestamp()
        except (TypeError, ValueError):
            return None

    foundation.epoch = _epoch
    foundation.staged_write = lambda path, text: Path(path).write_text(text)
    sys.modules["runner_va_unit.foundation"] = foundation
    return load_module(
        "runner_va_unit.venue_actuate",
        REPO / "sync" / "runner" / "venue_actuate.py",
        register=True,
    )


va = _load_actuate()

RUN_DIR = "venue-runs/job-20261126T200000Z"
OTHER_DIR = "venue-runs/other-20261126T200000Z"
NOW = 1_800_000_000.0


def _proc(ppid, pgid, cmdline="", cwd=""):
    return {"ppid": ppid, "pgid": pgid, "cmdline": cmdline, "cwd": cwd}


# --- the match: safety cases first ---


def test_dead_root_reparented_descendants_match_by_run_dir_name():
    # The specimen shape: the root is gone, a shard and its
    # child survive reparented to init, outside the root's
    # process group, still naming the run dir. The name and
    # cwd legs are the only ones that can find them.
    procs = {
        1: _proc(0, 1, "/sbin/init"),
        900: _proc(1, 900, f"python shard.py --out {RUN_DIR}/part", "/root"),
        901: _proc(1, 900, "python next-server.py", RUN_DIR),
        950: _proc(
            1, 950, "python shard.py --out venue-runs/other-x/part", "/root"
        ),
    }
    matched = va.matching_pids(procs, 4242, RUN_DIR)
    assert matched == [900, 901]


def test_live_tree_matches_descendants_and_group_members():
    procs = {
        1: _proc(0, 1, "/sbin/init"),
        4242: _proc(1, 4242, f"bash {RUN_DIR}/run.sh", RUN_DIR),
        4243: _proc(4242, 4242, "python worker.py", "/tmp"),
        4244: _proc(4243, 4242, "python helper.py", "/tmp"),
        4245: _proc(1, 4242, "setsid-less sibling", "/var"),
        700: _proc(1, 700, "unrelated", "/var"),
    }
    matched = va.matching_pids(procs, 4242, RUN_DIR)
    assert matched == [4242, 4243, 4244, 4245]


def test_another_runs_process_is_never_a_subject():
    procs = {
        1: _proc(0, 1, "/sbin/init"),
        4242: _proc(1, 4242, f"bash {RUN_DIR}/run.sh", RUN_DIR),
        950: _proc(1, 950, f"bash {OTHER_DIR}/run.sh", OTHER_DIR),
        951: _proc(950, 950, "python worker.py", OTHER_DIR),
    }
    matched = va.matching_pids(procs, 4242, RUN_DIR)
    assert matched == [4242]


def test_self_chain_and_init_are_never_subjects():
    # The payload process and its ancestors: even standing
    # in the run dir (the checker exec's own cwd), the chain
    # that runs the reap is excluded absolutely, as is pid 1.
    procs = {
        1: _proc(0, 1, f"/sbin/init --cwd {RUN_DIR}"),
        4242: _proc(1, 4242, f"bash {RUN_DIR}/run.sh", RUN_DIR),
        800: _proc(1, 800, "sshd: agent", "/root"),
        801: _proc(800, 801, "bash -c python3 -", RUN_DIR),
        802: _proc(801, 801, "python3 -", RUN_DIR),
    }
    matched = va.matching_pids(procs, 4242, RUN_DIR, exclude={800, 801, 802})
    assert matched == [4242]


def test_survivors_after_partial_kill_still_match_by_name_and_group():
    # Post-kill table: root gone, one group member and one
    # reparented name-match remain. The settle's verify reads
    # them through the captured pgid and the name leg.
    procs = {
        1: _proc(0, 1, "/sbin/init"),
        4245: _proc(1, 4242, "surviving sibling", "/var"),
        900: _proc(1, 900, f"python shard.py --out {RUN_DIR}/part", "/root"),
    }
    left = va.survivors(procs, 4242, RUN_DIR, pgid=4242)
    assert left == [900, 4245]


def test_no_survivors_on_a_clean_table():
    procs = {1: _proc(0, 1, "/sbin/init"), 700: _proc(1, 700, "unrelated", "/var")}
    assert va.survivors(procs, 4242, RUN_DIR, pgid=4242) == []


# --- the settle licence ---


def test_settle_only_on_a_verified_empty_table():
    clean = {"verified_gone": True, "survivors": [], "exit_code": 143}
    assert va.settle_action(clean) == ("settle", 143)
    # The job finished on its own during the reap: its own
    # standing exit code settles it, not the reap's 143.
    own = {"verified_gone": True, "survivors": [], "exit_code": 0}
    assert va.settle_action(own) == ("settle", 0)


def test_a_reap_leaving_a_survivor_never_settles():
    left = {"verified_gone": False, "survivors": [900], "exit_code": None}
    assert va.settle_action(left) == ("hold", [900])
    unverified = {"verified_gone": False, "survivors": [], "exit_code": None}
    assert va.settle_action(unverified)[0] == "hold"
    assert va.settle_action(None)[0] == "hold"
    assert va.settle_action({})[0] == "hold"


# --- the payload ---


def test_reap_command_names_run_and_root_and_parses_back():
    cmd = va.build_reap_command("job-20261126T200000Z", 4242)
    assert "job-20261126T200000Z" in cmd
    assert "VENUE_REAP_EOF" in cmd
    out = 'noise line\nREAPJ {"run_id": "job-20261126T200000Z", "verified_gone": true, "survivors": [], "exit_code": 143, "exit_written": true}\n'
    parsed = va.parse_reap_output(out)
    assert parsed["verified_gone"] is True
    assert va.parse_reap_output("no verdict here") is None
    assert va.parse_reap_output("") is None


# --- reap decisions ---


def _state(jobs, state="wedged"):
    return {
        "venue": "test-venue",
        "state": state,
        "sampled_at": "2026-11-26T20:10:00+00:00",
        "pids_current": 40,
        "pids_capacity": 1024,
        "jobs": jobs,
    }


def _job(run_id, verdict, alive=True, pid=4242, cpu=120.0, delta=0.0):
    return {
        "run_id": run_id,
        "caller": "lane-a",
        "root_pid": pid,
        "tree_alive": alive,
        "cpu_s": cpu,
        "cpu_delta_s": delta,
        "verdict": verdict,
    }


def test_wedged_job_decides_a_reap_with_its_samples_as_evidence():
    state = _state([_job("run-w", "wedged")])
    recs = {
        "run-w": {
            "state": "running",
            "caller": "lane-a",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    decisions, suspended, uncorroborated = va.reap_decisions(
        state,
        recs,
        now_epoch=NOW,
        corroboration={"run-w": {"root_pid_alive": False}},
    )
    assert suspended == []
    assert uncorroborated == []
    assert len(decisions) == 1
    d = decisions[0]
    assert d["run_id"] == "run-w" and d["reason"] == "wedged" and d["root_pid"] == 4242
    assert d["evidence"]["cpu_s"] == 120.0 and d["evidence"]["cpu_delta_s"] == 0.0
    # The licensing death evidence is stamped on the
    # decision: the settled record's `reaped` block
    # carries which fresh face corroborated the kill.
    assert d["evidence"]["corroboration"] == "root-pid-dead"


def test_evidence_face_job_licenses_no_wedged_decision():
    # A projection-leg face (the state marked "evidence",
    # its quantities under the evidence names) never
    # selects the wedged leg — not even carrying the word
    # itself, as a pre-cure state file would: a frozen
    # evidence clock licenses nothing, and the job is not
    # held as uncorroborated either (no wedged decision
    # was proposed for the corroboration gate to withhold).
    job = {
        "run_id": "run-e",
        "caller": "lane-a",
        "root_pid": None,
        "session_live": True,
        "record_standing": True,
        "evidence_s": 3540.0,
        "evidence_delta_s": 0.0,
        "verdict": "wedged",
    }
    state = {
        "venue": "test-venue",
        "state": "evidence-frozen",
        "sampled_at": "2027-01-15T07:59:00+00:00",
        "pids_current": 1,
        "pids_capacity": None,
        "jobs": [job],
        "signal": "evidence",
    }
    recs = {
        "run-e": {
            "state": "running",
            "caller": "lane-a",
            "started_at": "2027-01-15T07:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    decisions, suspended, uncorroborated = va.reap_decisions(
        state,
        recs,
        now_epoch=NOW,
        pidless=True,
        corroboration={"run-e": {"root_pid_alive": False}},
    )
    assert decisions == [] and suspended == [] and uncorroborated == []
    # The timeout leg still keys off the record: past the
    # record's timeout the same face decides on timeout,
    # its decision evidence under the evidence names.
    recs["run-e"]["timeout_s"] = 60
    decisions, suspended, uncorroborated = va.reap_decisions(
        state, recs, now_epoch=NOW, pidless=True
    )
    assert suspended == [] and uncorroborated == []
    assert len(decisions) == 1
    d = decisions[0]
    assert d["reason"] == "timeout"
    assert d["evidence"]["evidence_s"] == 3540.0
    assert d["evidence"]["evidence_delta_s"] == 0.0
    assert "cpu_s" not in d["evidence"]


def test_unreachable_held_job_decides_no_reap_on_either_leg():
    # A job held at "unreachable" (its venue is dark) is
    # never reaped: not on the wedged leg, and not on the
    # timeout leg even with its record long past timeout —
    # the actuator cannot verify a tree it cannot see, and
    # no timeout accrues across a dark window.
    state = _state(
        [_job("run-u", "unreachable"), _job("run-w", "wedged", pid=4343)],
        state="unreachable",
    )
    recs = {
        "run-u": {
            "state": "running",
            "caller": "lane-a",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 60,
        },
        "run-w": {
            "state": "running",
            "caller": "lane-a",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        },
    }
    decisions, suspended, _uncorroborated = va.reap_decisions(
        state,
        recs,
        now_epoch=NOW,
        corroboration={"run-w": {"root_pid_alive": False}},
    )
    assert suspended == []
    assert [d["run_id"] for d in decisions] == ["run-w"]


def test_advancing_past_timeout_decides_a_timeout_reap():
    # The classifier verdicts this tree "advancing" (its CPU
    # still grows); the timeout reap keys off the record.
    state = _state(
        [_job("run-t", "advancing", cpu=900.0, delta=5.0)], state="advancing"
    )
    started = va.epoch("2026-11-26T19:00:00+00:00")
    recs = {
        "run-t": {
            "state": "running",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 600,
        }
    }
    decisions, suspended, uncorroborated = va.reap_decisions(
        state, recs, now_epoch=started + 900
    )
    assert suspended == []
    # The timeout leg keys off the record: no corroboration
    # is owed, and none is stamped.
    assert uncorroborated == []
    assert len(decisions) == 1
    assert decisions[0]["reason"] == "timeout"
    assert "corroboration" not in decisions[0]["evidence"]


def test_stalled_gone_and_terminal_decide_nothing():
    from datetime import datetime, timezone

    recent = datetime.fromtimestamp(NOW - 300, tz=timezone.utc).isoformat()
    state = _state(
        [
            _job("run-s", "stalled"),
            _job("run-g", "gone", alive=False),
            _job("run-done", "wedged", pid=5555),
        ]
    )
    recs = {
        "run-s": {"state": "running", "started_at": recent, "timeout_s": 18000},
        "run-done": {"state": "failed", "started_at": recent, "timeout_s": 18000},
    }
    assert va.reap_decisions(state, recs, now_epoch=NOW) == ([], [], [])


# --- reap suspension ---

SUSPENDED = frozenset({"results-program"})


def _job_as(run_id, verdict, caller, **kw):
    job = _job(run_id, verdict, **kw)
    job["caller"] = caller
    return job


def test_suspended_programme_wedged_job_decides_nothing_and_is_named():
    # The specimen's shape: a wedged verdict over frozen
    # evidence (cpu_delta_s 0.0) on a run of the suspended
    # program. No decision is licensed; the run is named
    # in the suspended set with the reason it would have
    # decided, so the pass reports the hold.
    state = _state([_job_as("run-d", "wedged", "results-program:lane-02")])
    recs = {
        "run-d": {
            "state": "running",
            "caller": "results-program:lane-02",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    decisions, suspended, uncorroborated = va.reap_decisions(
        state, recs, now_epoch=NOW, suspended_callers=SUSPENDED
    )
    assert decisions == []
    # The suspension is named before corroboration is
    # ever consulted: a suspended run is not also
    # reported uncorroborated.
    assert uncorroborated == []
    assert suspended == [
        {"run_id": "run-d", "caller": "results-program:lane-02", "reason": "wedged"}
    ]


def test_same_wedged_job_under_another_caller_decides():
    state = _state([_job_as("run-o", "wedged", "other-programme:lane-9")])
    recs = {
        "run-o": {
            "state": "running",
            "caller": "other-programme:lane-9",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    decisions, suspended, _uncorroborated = va.reap_decisions(
        state,
        recs,
        now_epoch=NOW,
        suspended_callers=SUSPENDED,
        corroboration={"run-o": {"root_pid_alive": False}},
    )
    assert suspended == []
    assert len(decisions) == 1
    assert decisions[0]["run_id"] == "run-o" and decisions[0]["reason"] == "wedged"


def test_suspended_programme_timeout_leg_is_suspended_too():
    # The suspension binds both legs: a live tree of the
    # program past its record's timeout is withheld on
    # the timeout leg exactly as on the wedged leg.
    state = _state(
        [_job_as("run-t", "advancing", "results-program:lane-02", cpu=900.0, delta=5.0)],
        state="advancing",
    )
    started = va.epoch("2026-11-26T19:00:00+00:00")
    recs = {
        "run-t": {
            "state": "running",
            "caller": "results-program:lane-02",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 600,
        }
    }
    decisions, suspended, _uncorroborated = va.reap_decisions(
        state, recs, now_epoch=started + 900, suspended_callers=SUSPENDED
    )
    assert decisions == []
    assert suspended == [
        {"run_id": "run-t", "caller": "results-program:lane-02", "reason": "timeout"}
    ]


def test_suspended_programme_decides_nothing_on_the_pidless_form():
    # The Colab form reads the same seam pidless: a pidless
    # wedged job of the program is withheld there too.
    state = _state([_job_as("run-p", "wedged", "results-program:lane-02", pid=None)])
    recs = {
        "run-p": {
            "state": "running",
            "caller": "results-program:lane-02",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    decisions, suspended, _uncorroborated = va.reap_decisions(
        state, recs, now_epoch=NOW, pidless=True, suspended_callers=SUSPENDED
    )
    assert decisions == []
    assert [s["run_id"] for s in suspended] == ["run-p"]


def test_caller_without_a_colon_is_its_own_programme():
    assert va.programme_of("results-program:lane-02") == "results-program"
    assert va.programme_of("results-program") == "results-program"
    assert va.programme_of(None) == ""
    state = _state([_job_as("run-b", "wedged", "results-program")])
    recs = {
        "run-b": {
            "state": "running",
            "caller": "results-program",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    decisions, suspended, _uncorroborated = va.reap_decisions(
        state, recs, now_epoch=NOW, suspended_callers=SUSPENDED
    )
    assert decisions == []
    assert [s["run_id"] for s in suspended] == ["run-b"]


def test_record_caller_governs_over_the_jobs_caller():
    # The decision's caller is the record's first (the
    # seam's standing resolution): a record of the
    # program is suspended even when the state file's
    # job row names another caller.
    state = _state([_job_as("run-r", "wedged", "lane-a")])
    recs = {
        "run-r": {
            "state": "running",
            "caller": "results-program:lane-02",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    decisions, suspended, _uncorroborated = va.reap_decisions(
        state, recs, now_epoch=NOW, suspended_callers=SUSPENDED
    )
    assert decisions == []
    assert [s["run_id"] for s in suspended] == ["run-r"]


def test_suspension_leaves_the_state_and_its_verdicts_untouched():
    # Classification output is not the suspension's to
    # move: the state dict the seam read stands byte-for-
    # byte as the classifier wrote it.
    import copy

    state = _state([_job_as("run-d", "wedged", "results-program:lane-02")])
    before = copy.deepcopy(state)
    recs = {
        "run-d": {
            "state": "running",
            "caller": "results-program:lane-02",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    va.reap_decisions(state, recs, now_epoch=NOW, suspended_callers=SUSPENDED)
    assert state == before


def test_load_suspended_callers_reads_the_declaration(tmp_path):
    decl = tmp_path / "reap-suspensions.json"
    decl.write_text('{"suspended_callers": ["results-program", "other"]}')
    assert va.load_suspended_callers(decl) == frozenset({"results-program", "other"})


def test_missing_or_malformed_declaration_is_no_suspensions(tmp_path):
    # The standing behaviour: an absent declaration, an
    # unreadable one, and one of the wrong shape each read
    # as the empty set — and a job that would decide under
    # the empty set decides.
    assert va.load_suspended_callers(tmp_path / "absent.json") == frozenset()
    bad = tmp_path / "bad.json"
    bad.write_text("not json")
    assert va.load_suspended_callers(bad) == frozenset()
    wrong = tmp_path / "wrong.json"
    wrong.write_text('{"suspended_callers": "results-program"}')
    assert va.load_suspended_callers(wrong) == frozenset()
    state = _state([_job_as("run-d", "wedged", "results-program:lane-02")])
    recs = {
        "run-d": {
            "state": "running",
            "caller": "results-program:lane-02",
            "started_at": "2026-11-26T19:00:00+00:00",
            "timeout_s": 18000,
        }
    }
    decisions, suspended, _uncorroborated = va.reap_decisions(
        state,
        recs,
        now_epoch=NOW,
        suspended_callers=va.load_suspended_callers(tmp_path / "absent.json"),
        corroboration={"run-d": {"root_pid_alive": False}},
    )
    assert suspended == []
    assert len(decisions) == 1


# --- saturation refusal ---


def _saturated(at_epoch):
    from datetime import datetime, timezone

    stamp = datetime.fromtimestamp(at_epoch, tz=timezone.utc).isoformat()
    return {
        "venue": "test-venue",
        "state": "saturated",
        "sampled_at": stamp,
        "pids_current": 1000,
        "pids_capacity": 1024,
        "jobs": [],
    }


def test_saturation_refusal_names_the_state_when_fresh():
    refusal = va.saturation_refusal(_saturated(NOW), now_epoch=NOW)
    assert refusal is not None
    assert "saturated" in refusal and "1000/1024" in refusal


def test_saturation_refusal_ignores_stale_advancing_and_absent():
    assert va.saturation_refusal(_saturated(NOW - 7200), now_epoch=NOW) is None
    advancing = _saturated(NOW)
    advancing["state"] = "advancing"
    assert va.saturation_refusal(advancing, now_epoch=NOW) is None
    unreachable = _saturated(NOW)
    unreachable["state"] = "unreachable"
    assert va.saturation_refusal(unreachable, now_epoch=NOW) is None
    assert va.saturation_refusal(None, now_epoch=NOW) is None


# --- share sizing ---


def _share_state(current, capacity=1024, at_epoch=NOW):
    from datetime import datetime, timezone

    stamp = datetime.fromtimestamp(at_epoch, tz=timezone.utc).isoformat()
    return {
        "venue": "test-venue",
        "state": "advancing",
        "sampled_at": stamp,
        "pids_current": current,
        "pids_capacity": capacity,
        "jobs": [],
    }


def test_share_scales_declared_cores_by_the_free_fraction():
    share = va.share_for(_share_state(0), 8, now_epoch=NOW)
    assert share == {"workers": 8, "free_fraction": 1.0, "basis": "state"}
    share = va.share_for(_share_state(512), 8, now_epoch=NOW)
    assert share["workers"] == 4 and share["free_fraction"] == 0.5
    share = va.share_for(_share_state(1023), 8, now_epoch=NOW)
    assert share["workers"] == 1


def test_share_without_a_fresh_state_is_unscaled_and_named():
    share = va.share_for(None, 8, now_epoch=NOW)
    assert share["workers"] == 8 and share["basis"] == "no-state"
    share = va.share_for(_share_state(0, at_epoch=NOW - 7200), 8, now_epoch=NOW)
    assert share["workers"] == 8 and share["basis"] == "stale-state"
    share = va.share_for(_share_state(0), None, now_epoch=NOW)
    assert share["workers"] is None and share["basis"] == "no-cores-declared"


def test_gate_class_share_floors_on_missing_or_stale_evidence():
    # Stall-cure step 5 (audit V5): a gate-class job never
    # stamps full declared cores on missing evidence — it
    # floors to one worker, basis naming the floor.
    share = va.share_for(None, 8, now_epoch=NOW, gate_class=True)
    assert share == {"workers": 1, "free_fraction": None, "basis": "no-state-gate-floor"}
    share = va.share_for(_share_state(0, at_epoch=NOW - 7200), 8, now_epoch=NOW, gate_class=True)
    assert share["workers"] == 1 and share["basis"] == "stale-state-gate-floor"
    no_occupancy = _share_state(0)
    no_occupancy["pids_current"] = None
    share = va.share_for(no_occupancy, 8, now_epoch=NOW, gate_class=True)
    assert share["workers"] == 1 and share["basis"] == "no-occupancy-gate-floor"
    # A fresh state sizes a gate job by the same free
    # fraction as any job — the floor is only for missing
    # evidence, never a standing cap.
    share = va.share_for(_share_state(512), 8, now_epoch=NOW, gate_class=True)
    assert share["workers"] == 4 and share["basis"] == "state"
    # And a non-gate job keeps the standing unscaled form
    # on the same missing evidence.
    share = va.share_for(None, 8, now_epoch=NOW)
    assert share["workers"] == 8 and share["basis"] == "no-state"


def test_share_divides_against_live_co_tenant_workers():
    # The oversubscription specimen: the state-based sizing
    # is capped at the cores the live tenants have not
    # taken, on every evidence face — fresh state included
    # (the pid fraction reads an empty host while two
    # gates' workers oversubscribe it), stale state
    # included (the store reading is fresh when the
    # sampler's is not).
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=16)
    assert share["workers"] == 1 and share["basis"] == "state-divided"
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=10)
    assert share["workers"] == 6 and share["basis"] == "state-divided"
    share = va.share_for(_share_state(0, at_epoch=NOW - 7200), 16, now_epoch=NOW, live_workers=16)
    assert share["workers"] == 1 and share["basis"] == "stale-state-divided"
    share = va.share_for(None, 16, now_epoch=NOW, live_workers=15)
    assert share["workers"] == 1 and share["basis"] == "no-state-divided"
    # A division that does not bind changes nothing, basis
    # included; and no live workers under a certified set
    # is the exact form — uncertified, the same sizing
    # chunks to the ladder's top (the quantization test
    # below carries that interaction in full).
    share = va.share_for(_share_state(512), 16, now_epoch=NOW, live_workers=4)
    assert share["workers"] == 8 and share["basis"] == "state"
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=0, known_exact=True)
    assert share == {"workers": 16, "free_fraction": 1.0, "basis": "state"}
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=0)
    assert share == {"workers": 8, "free_fraction": 1.0, "basis": "state-chunked"}
    # The gate floor is already the minimum: the division
    # never lifts it and never needs to cut it.
    share = va.share_for(None, 16, now_epoch=NOW, gate_class=True, live_workers=16)
    assert share["workers"] == 1 and share["basis"] == "no-state-gate-floor"


def test_share_quantizes_to_the_chunk_ladder_unless_the_set_is_known_exactly():
    # Owner direction, priced from the store: a share
    # whose active set is not certified falls to the
    # ladder chunk at or below it (2/4/6/8, capped at 8);
    # a certified set keeps the exact division.
    share = va.share_for(_share_state(0), 16, now_epoch=NOW)
    assert share["workers"] == 8 and share["basis"] == "state-chunked"
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, known_exact=True)
    assert share["workers"] == 16 and share["basis"] == "state"
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=10)
    assert share["workers"] == 6 and share["basis"] == "state-divided"
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=11)
    assert share["workers"] == 4 and share["basis"] == "state-divided-chunked"
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=11, known_exact=True)
    assert share["workers"] == 5 and share["basis"] == "state-divided"
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=15)
    assert share["workers"] == 1 and share["basis"] == "state-divided"
    # The ladder's own values stand unchanged, and a
    # sub-chunk sizing keeps its value (never inflated).
    share = va.share_for(_share_state(512), 8, now_epoch=NOW)
    assert share["workers"] == 4 and share["basis"] == "state"
    share = va.share_for(_share_state(768), 8, now_epoch=NOW)
    assert share["workers"] == 2 and share["basis"] == "state"


def test_share_floors_a_divided_birth_at_a_working_width_under_contention():
    # Owner direction, 2026-12-28: the division's floor of
    # one made a contended job serial for its whole life
    # while cores stood free. With the venue's core count
    # and the counted concurrent demand (live tenants plus
    # claiming births plus this one) given, a divided birth
    # floors at min(MIN_SHARE_FLOOR, declared, venue cores
    # // demand) whenever the grant times the demand stays
    # within the venue's cores.
    # The owner's specimen: 8 declared, 7 live workers on a
    # 16-core host — the cap read 1; the floor grants 4.
    share = va.share_for(_share_state(0), 8, now_epoch=NOW, live_workers=7,
                         venue_cores=16, demand=2)
    assert share["workers"] == 4 and share["basis"] == "state-divided-floored"
    # The floor never exceeds the declared cores.
    share = va.share_for(_share_state(0), 2, now_epoch=NOW, live_workers=1,
                         venue_cores=16, demand=2)
    assert share["workers"] == 2 and share["basis"] == "state-divided-floored"
    # The guard: a demand whose equal share is one leaves
    # the division governing — the floor may not
    # oversubscribe the host.
    share = va.share_for(_share_state(0), 16, now_epoch=NOW, live_workers=15,
                         venue_cores=16, demand=9)
    assert share["workers"] == 1 and share["basis"] == "state-divided"
    # An equal share of three floors at three, and the
    # floored grant is not chunked below the floor.
    share = va.share_for(_share_state(0), 8, now_epoch=NOW, live_workers=7,
                         venue_cores=16, demand=5)
    assert share["workers"] == 3 and share["basis"] == "state-divided-floored"
    # Missing evidence earns no floor: no venue core count
    # or no demand count, the division stands as priced.
    share = va.share_for(_share_state(0), 8, now_epoch=NOW, live_workers=7)
    assert share["workers"] == 1 and share["basis"] == "state-divided"
    share = va.share_for(_share_state(0), 8, now_epoch=NOW, live_workers=7,
                         venue_cores=16)
    assert share["workers"] == 1 and share["basis"] == "state-divided"
    # The gate-class floor on missing evidence is a
    # separate protection: the contention floor never
    # lifts it.
    share = va.share_for(None, 16, now_epoch=NOW, gate_class=True, live_workers=16,
                         venue_cores=16, demand=2)
    assert share["workers"] == 1 and share["basis"] == "no-state-gate-floor"
    # An undivided sizing is never floored.
    share = va.share_for(_share_state(512), 16, now_epoch=NOW, live_workers=4,
                         venue_cores=16, demand=3)
    assert share["workers"] == 8 and share["basis"] == "state"


def test_timeout_killed_fields_carry_the_reaper_verdict_and_progress():
    # Stall-cure step 5: a timeout settle's verdict is the
    # reaper's — TIMEOUT_KILLED — with the run's last
    # progress counter attached from its record.
    decision = {
        "run_id": "job-a-20260101T000000Z",
        "reason": "timeout",
        "evidence": {"verdict": "advancing", "age_s": 3700.0, "timeout_s": 3600},
    }
    fields = va.timeout_killed_fields(
        decision, {"progress_units": 42}, at="2026-01-01T01:00:00+00:00"
    )
    assert fields["verdict"] == "TIMEOUT_KILLED"
    assert fields["exit_code"] == va.REAP_EXIT_CODE
    reaped = fields["reaped"]
    assert reaped["reason"] == "timeout" and reaped["issued_by"] == "reaper"
    assert reaped["verdict"] == "TIMEOUT_KILLED"
    assert reaped["state_verdict"] == "advancing"
    assert reaped["last_progress_units"] == 42
    assert reaped["age_s"] == 3700.0 and reaped["timeout_s"] == 3600
    # The legacy checkpoint-units stamp is the counter's
    # fallback; no progress ever reported reads None.
    fields = va.timeout_killed_fields(decision, {"last_checkpoint_units": 7}, at="t")
    assert fields["reaped"]["last_progress_units"] == 7
    fields = va.timeout_killed_fields(decision, {}, at="t")
    assert fields["reaped"]["last_progress_units"] is None

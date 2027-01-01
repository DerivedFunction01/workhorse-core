"""Detached runs and the poll reconcile, against the fake
colab CLI: --detach returns at once, --wait reads only the
local record, --poll drives the run to its terminal state,
"""

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

from runner_harness import FAKE, _detach_smoke, _write_run_record, cli_calls, flaky_env, logging_wrapper, read_record, run_bin, run_verb, runner_env, runs_dir, set_flaky_ctl, terminal_events, write_record  # noqa: F401


def test_detach_returns_at_once_and_poll_reconciles_to_complete(tmp_path):
    """E5: --detach launches and returns with the record at
    polling — the launcher is gone, so the record is frozen
    """
    env = runner_env(tmp_path)
    out = _detach_smoke(env)
    assert out["session"], "detach printed no session"
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["state"] == "polling", "the record advanced with no poller alive"
    assert rec.get("detached_launch") is True
    rc = 3
    deadline = time.time() + 180
    while rc == 3 and time.time() < deadline:
        rc = run_verb(env, "--poll", out["run_id"]).returncode
    assert rc == 0, "the reconciles never drove the run to completion"
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["state"] == "complete"
    events = terminal_events(env, out["run_id"])
    assert len(events) == 1 and events[0]["detail"]["state"] == "complete"
    assert events[0]["detail"]["session"] == out["session"]
    assert run_verb(env, "--poll", out["run_id"]).returncode == 0
    assert len(terminal_events(env, out["run_id"])) == 1, "a second terminal event was announced"
    assert run_verb(env, "--wait", out["run_id"], "--max", "5").returncode == 0


def test_detach_record_carries_root_pid_from_the_launch(tmp_path):
    """Venue-state plan, step 2, Colab leg: the launcher
    prints the detached spawn's pid as root_pid= and the
    """
    env = runner_env(tmp_path)
    out = _detach_smoke(env)
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["state"] == "polling"
    assert isinstance(rec["root_pid"], int) and rec["root_pid"] > 0


def test_poll_routes_by_the_launch_session_not_the_binding(tmp_path):
    """VENUE DEFECT 2, leg c: the launch stamps launch_session
    in the same save as remote_out, and collection reads the
    """
    env = runner_env(tmp_path)
    out = _detach_smoke(env)
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["launch_session"] == out["session"], "the launch never stamped its session as the launch record"
    rec["session"] = "reaped-binding-name"
    write_record(runs_dir(env), rec)
    rc = 3
    deadline = time.time() + 180
    while rc == 3 and time.time() < deadline:
        rc = run_verb(env, "--poll", out["run_id"]).returncode
    assert rc == 0, "the poll never collected the run from its launch session"
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["state"] == "complete"


def test_wait_reads_only_the_local_record(tmp_path):
    """E13: --wait exits 0/1/3 by the record's state and makes
    zero CLI calls — the counting wrapper proves the wait never
    """
    wrapper = logging_wrapper(tmp_path)
    env = runner_env(tmp_path)
    env.update(COLAB_BIN=str(wrapper), FAKE_COLAB_REAL=str(FAKE))
    runs = runs_dir(env)
    runs.mkdir(parents=True, exist_ok=True)
    _write_run_record(runs, "wait-done", "some-session", state="complete")
    _write_run_record(runs, "wait-bad", "some-session", state="failed")
    _write_run_record(runs, "wait-live", "some-session", state="polling")
    assert run_verb(env, "--wait", "wait-done").returncode == 0
    assert run_verb(env, "--wait", "wait-bad").returncode == 1
    assert run_verb(env, "--wait", "wait-live", "--max", "1").returncode == 3
    assert run_verb(env, "--wait", "wait-missing").returncode == 2
    assert cli_calls(env) == [], "the wait touched the CLI"


def test_wait_resolves_a_job_name_to_its_newest_run(tmp_path):
    """The unified attach target (W5 item 4): a --wait naming
    a job resolves to the job's newest run in the core
    """
    env = runner_env(tmp_path)
    runs = runs_dir(env)
    runs.mkdir(parents=True, exist_ok=True)
    for run_id, state, started in (
        ("waitjob-20261101T000000Z", "failed", "2026-11-01T00:00:00+00:00"),
        ("waitjob-20261102T000000Z", "complete", "2026-11-02T00:00:00+00:00"),
    ):
        _write_run_record(runs, run_id, "some-session", state=state,
                          job="waitjob", started=started)
    assert run_verb(env, "--wait", "waitjob").returncode == 0
    assert run_verb(env, "--wait", "no-such-job").returncode == 2


def test_poll_loop_fails_fast_once_the_session_is_confirmed_absent(tmp_path):
    """E11: the poll loop counts consecutive poll failures; at
    the bound it classifies the session, and a confirmed-absent
    """
    wrapper = tmp_path / "killer_colab.py"
    wrapper.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, subprocess, sys\n"
        "from pathlib import Path\n"
        "state = Path(os.environ['FAKE_COLAB_STATE'])\n"
        "args = sys.argv[1:]\n"
        "if 'exec' in args and any(a.endswith('/remote/reader.py') for a in args):\n"
        "    marker = state / 'killed'\n"
        "    if not marker.exists():\n"
        "        state.mkdir(parents=True, exist_ok=True)\n"
        "        marker.write_text('1')\n"
        "        name = args[args.index('-s') + 1]\n"
        "        (state / 'sessions' / name / 'ACTIVE').unlink(missing_ok=True)\n"
        "        binding_path = Path(os.environ['HOME']) / '.config' / 'colab-cli' / 'sessions.json'\n"
        "        try:\n"
        "            binding = json.loads(binding_path.read_text())\n"
        "            if isinstance(binding, dict) and name in binding:\n"
        "                del binding[name]\n"
        "                binding_path.write_text(json.dumps(binding))\n"
        "        except (OSError, ValueError):\n"
        "            pass\n"
        "    print('killer wrapper: reader refused', file=sys.stderr)\n"
        "    sys.exit(1)\n"
        "sys.exit(subprocess.run([sys.executable, os.environ['FAKE_COLAB_REAL'], *args]).returncode)\n"
    )
    wrapper.chmod(0o755)
    env = runner_env(tmp_path)
    env.update(COLAB_BIN=str(wrapper), FAKE_COLAB_REAL=str(FAKE))
    started = time.time()
    r = subprocess.run([sys.executable, str(run_bin(env)), "smoke"], capture_output=True, text=True, env=env, timeout=300)
    elapsed = time.time() - started
    assert r.returncode == 1, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["state"] == "failed"
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["state"] == "failed"
    assert "confirmed absent" in rec["error"] and f"--resume {out['run_id']}" in rec["error"]
    assert rec["last_classification"]["verdict"] == "absent"
    assert elapsed < 120, f"the run polled a dead session for {elapsed:.0f}s instead of failing at the bound"
    events = terminal_events(env, out["run_id"])
    assert len(events) == 1 and events[0]["detail"]["state"] == "failed"


def test_poll_classification_unknown_never_fails_the_run(tmp_path):
    """E11: unknown is not death. With the session census
    damaged — the CLI's local binding unreadable, the core's
    definitive unknown (an unreadable census is no evidence,
    never an absence) — and the
    """
    env = flaky_env(tmp_path, ctl={"fail_reads": 99})
    out = _detach_smoke(env)
    binding = Path(env["HOME"]) / ".config" / "colab-cli" / "sessions.json"
    saved_binding = binding.read_text()
    binding.write_text("")
    for _ in range(3):
        assert run_verb(env, "--poll", out["run_id"]).returncode == 3
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["state"] == "polling", "an unknown classification failed or orphaned the run"
    assert rec["poll_failures"] == 3
    assert rec["last_classification"]["verdict"] == "unknown"
    binding.write_text(saved_binding)
    set_flaky_ctl(env, {"fail_reads": 0})
    rc = 3
    deadline = time.time() + 180
    while rc == 3 and time.time() < deadline:
        rc = run_verb(env, "--poll", out["run_id"]).returncode
    assert rc == 0
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["state"] == "complete"


def test_poll_failure_burst_below_the_bound_changes_nothing(tmp_path):
    """E11: transients are transients. Two refused reader execs
    (bound is three) are noted and the run completes on the next
    """
    env = flaky_env(tmp_path, ctl={"fail_reads": 2})
    r = subprocess.run([sys.executable, str(run_bin(env)), "smoke"], capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["state"] == "complete"
    rec = read_record(runs_dir(env), out["run_id"])
    assert "last_classification" not in rec, "a sub-bound burst was classified"
    assert rec.get("poll_failures") == 0


def _install_pull_smoke(env, name="smokepull"):
    """The smoke job's heartbeat payload under a declared
    pull results route: the fixture programme's default
    route is the branch form, whose collection never rides
    the download channel at all, so the chunked-transfer
    specimen stands on a job that declares the pull
    exception (with its reason, as the form requires).
    Installed the stray-job way: the fixture repo's jobs
    symlink is replaced by a real dir holding this one job.
    """
    root = Path(env["TEST_REPO_ROOT"])
    jobs_dir = root / "adapters" / "colab" / "jobs"
    if jobs_dir.is_symlink():
        jobs_dir.unlink()
    job_dir = jobs_dir / name
    job_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"name": name, "script": "adapters/colab/snippets/jobs/heartbeat_job.py",
                "args": ["--units", "3", "--unit-seconds", "1", "--seed", "smoke"],
                "outputs": ["unit-0.bin", "unit-1.bin", "unit-2.bin", "checkpoint.json", "heartbeat.log"],
                "shape": "cpu-highram", "checkpoint_pull_seconds": 2, "timeout": 600, "units": 3,
                "footprint": {"workers": 1},
                "results": {"route": "pull",
                            "reason": "the chunked-transfer specimen (E6) rides the pull channel; the programme default is the branch route, which never downloads"}}
    (job_dir / "job.json").write_text(json.dumps(manifest))
    return name


def test_pull_routes_an_oversize_output_through_the_chunked_transfer(tmp_path):
    """E6: an output above the 50 MB single-file ceiling moves
    via transfer.chunked_download — the downloads the channel
    """
    wrapper = logging_wrapper(tmp_path)
    env = runner_env(tmp_path)
    env.update(COLAB_BIN=str(wrapper), FAKE_COLAB_REAL=str(FAKE))
    name = _install_pull_smoke(env)
    r = subprocess.run([sys.executable, str(run_bin(env)), name, "--detach"], capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    rec = read_record(runs_dir(env), out["run_id"])
    sandbox = Path(env["FAKE_COLAB_STATE"]) / "sessions" / rec["session"] / rec["remote_out"]
    checkpoint = sandbox / "checkpoint.json"
    deadline = time.time() + 120
    while time.time() < deadline:
        if checkpoint.exists() and json.loads(checkpoint.read_text()).get("completed_units", 0) >= 3:
            break
        time.sleep(0.5)
    else:
        raise AssertionError("the fake payload never completed its units")
    seed = hashlib.sha256(f"{tmp_path}:{out['run_id']}".encode()).digest()
    block = seed * (1024 * 1024 // len(seed))
    pattern = block * 51
    (sandbox / "unit-0.bin").write_bytes(pattern)
    r = run_verb(env, "--poll", out["run_id"])
    assert r.returncode == 0, r.stdout + r.stderr
    downloads = [" ".join(call) for call in cli_calls(env) if "download" in call]
    assert any("unit-0.bin.dl-" in d for d in downloads), "the oversize output did not move in parts"
    assert not any("unit-0.bin" in d and ".dl-" not in d for d in downloads), "the oversize output also moved as one plain download"
    landed = Path(env["TEST_REPO_ROOT"]) / "results" / out["run_id"] / "unit-0.bin"
    assert landed.stat().st_size == len(pattern)
    assert hashlib.sha256(landed.read_bytes()).hexdigest() == hashlib.sha256(pattern).hexdigest()
    rec = read_record(runs_dir(env), out["run_id"])
    pulled = {p["path"]: p for p in rec["pulled"]}
    assert pulled["unit-0.bin"]["route"] == "chunked"


def test_poll_reconciles_a_foreground_shaped_record(tmp_path):
    """The resolution seam is launch-form-agnostic (the
    commission): a "polling" record whose launcher died — the
    """
    env = runner_env(tmp_path)
    out = _detach_smoke(env)
    rec = read_record(runs_dir(env), out["run_id"])
    rec.pop("detached_launch", None)  # the foreground shape
    write_record(runs_dir(env), rec)
    rc = 3
    deadline = time.time() + 180
    while rc == 3 and time.time() < deadline:
        rc = run_verb(env, "--poll", out["run_id"]).returncode
    assert rc == 0
    rec = read_record(runs_dir(env), out["run_id"])
    assert rec["state"] == "complete"
    assert rec.get("collector_at"), "the reconciling polls never stamped their touches"
    assert rec.get("last_evidence_at"), "the record carries no evidence stamp"


def test_wait_reports_collector_staleness_from_the_record(tmp_path):
    """--wait's still-running read names attendance: a record
    whose collector stamps are fresh reports
    """
    env = runner_env(tmp_path)
    out = _detach_smoke(env)
    r = run_verb(env, "--wait", out["run_id"], "--max", "0")
    assert r.returncode == 3, r.stdout + r.stderr
    assert json.loads(r.stdout)["collector_stale"] is False
    rec = read_record(runs_dir(env), out["run_id"])
    old = "2026-11-12T00:00:00+00:00"
    rec["started_at"] = old
    rec["last_evidence_at"] = old
    rec.pop("collector_at", None)
    write_record(runs_dir(env), rec)
    r = run_verb(env, "--wait", out["run_id"], "--max", "0")
    assert r.returncode == 3, r.stdout + r.stderr
    assert json.loads(r.stdout)["collector_stale"] is True

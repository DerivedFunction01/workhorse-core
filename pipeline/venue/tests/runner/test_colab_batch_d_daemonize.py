"""Batch D daemonize pins: the pre-claim over the grouped
and sealed forms, split from test_colab_batch_d.py along
its section seam (the file-size cap cure). The harness —
the stub-foundation loader and the job plants — stays in
test_colab_batch_d and is imported from there; the pins
themselves are unchanged.
"""

import json
import subprocess
import sys
import types

from test_colab_batch_d import (  # noqa: E402
    JOB, SHA_A, SHA_B, _launch, _only_record, _plant_job,
    _plant_sealed, _records)



# --- (4) the daemonize pre-claim over the grouped/sealed forms ---
#
# The pre-claim (claims.spawn_daemon) validates the manifest
# before it claims, through the same pass the attached flow
# runs. The grouped (union) and sealed forms resolve their
# declared files manifest-locally at that pass (the re-base
# above); a pre-claim validating on the canonical resolution
# alone refused a daemonized fire of either form with the
# script-presence text, over files standing beside the
# manifest, before the child could reach the attached pass.
# These pins drive dispatch.launch's daemonize branch with
# the child's spawn faked at claims.subprocess (the
# daemonize-resolution form): the sealed and union fires
# claim and spawn, and a plain fire's pre-claim verdicts —
# the pass and the refusal — are the canonical ones,
# unchanged.

FAKE_PID = 424242


class _FakeProc:
    pid = FAKE_PID


def _daemonize(dispatch, monkeypatch, args):
    """Run the daemonize branch over args with the daemon
    child's spawn faked; returns (exit code, popen argv
    list). The claims leaf is the one load_dispatch loaded
    into the stub package."""
    claims = sys.modules["runner_bd_unit.claims"]
    calls = []

    def fake_popen(argv, **kwargs):
        calls.append(argv)
        return _FakeProc()

    fake_subprocess = types.SimpleNamespace(
        Popen=fake_popen, STDOUT=subprocess.STDOUT, DEVNULL=subprocess.DEVNULL)
    monkeypatch.setattr(claims, "subprocess", fake_subprocess)
    rc = dispatch.launch([*args, "--daemonize"])
    return rc, calls


def test_sealed_colab_daemonize_passes_the_pre_claim(tmp_path, monkeypatch, capsys):
    """A daemonized sealed fire: the pre-claim reads the
    register, re-bases, and finds the script's blob beside
    the manifest — the claim lands (venue colab, the fake
    child's pid stamped) and the child spawns. Before the
    cure this refused at the pre-claim with the
    script-presence text and claimed nothing."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_sealed(repo_root)
    rc, calls = _daemonize(dispatch, monkeypatch, ["sealed-job"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "daemonized"
    rec = _only_record(repo_root)
    assert rec["run_id"] == out["run_id"]
    assert rec["state"] == "claiming"
    assert rec["venue"] == "colab"
    assert rec["daemon_child_pid"] == FAKE_PID
    assert len(calls) == 1
    assert execute_calls == []


def test_colab_union_daemonize_passes_the_pre_claim(tmp_path, monkeypatch, capsys):
    """A daemonized union fire: the invocation's own
    --union tokens are the pre-claim's evidence of the
    form — it re-bases on them and the job's beside-manifest
    script satisfies presence, so the claim lands and the
    child spawns with the union flags riding its argv."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root)
    rc, calls = _daemonize(dispatch, monkeypatch, [
        JOB, "--union", f"feat-a={SHA_A}", "--union", f"feat-b={SHA_B}",
        "--check-path", "pipeline/venue"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "daemonized"
    rec = _only_record(repo_root)
    assert rec["state"] == "claiming"
    assert rec["venue"] == "colab"
    assert len(calls) == 1
    assert "--union" in calls[0]
    assert execute_calls == []


def test_daemonize_claim_carries_the_firing_caller(tmp_path, monkeypatch, capsys):
    """The claim is born attributed: the parent resolves
    the invocation's caller claim and stamps it on the
    pre-claim, so the firing seat is identifiable from
    the record while the claim stands. Before the cure
    the pre-claim hardcoded caller None and every
    daemonize claim stood anonymous — the window the
    bare re-fire hid in."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root, "plain-job",
               manifest_over={"script": "adapters/colab/jobs/plain-job/run.py"})
    rc, calls = _daemonize(dispatch, monkeypatch, ["plain-job", "--caller", "named-caller"])
    assert rc == 0
    rec = _only_record(repo_root)
    assert rec["state"] == "claiming"
    assert rec["caller"] == "named-caller"
    assert len(calls) == 1


def test_plain_colab_daemonize_pre_claim_unchanged(tmp_path, monkeypatch, capsys):
    """The plain half, passing: a production-form Colab
    manifest (its script named venue-root-relative, the
    file beside the manifest) daemonizes through the
    pre-claim exactly as before — no register entry, no
    union tokens, no re-base, the canonical resolution
    carries it."""
    execute_calls = []
    dispatch, repo_root = _launch(tmp_path, monkeypatch, execute_calls)
    _plant_job(repo_root, "plain-job",
               manifest_over={"script": "adapters/colab/jobs/plain-job/run.py"})
    rc, calls = _daemonize(dispatch, monkeypatch, ["plain-job"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "daemonized"
    rec = _only_record(repo_root)
    assert rec["state"] == "claiming"
    assert rec["venue"] == "colab"
    assert len(calls) == 1
    assert execute_calls == []


def test_plain_colab_daemonize_missing_script_refuses_as_before(tmp_path, monkeypatch, capsys):
    """The plain half, refusing: a declared script that
    stands nowhere refuses at the pre-claim in the
    canonical text, with no claim written and no child
    spawned — the cure for the grouped/sealed forms does
    not soften a plain manifest's presence verdict."""
    dispatch, repo_root = _launch(tmp_path, monkeypatch, [])
    job_dir = _plant_job(repo_root, "ghost-job",
                         manifest_over={"script": "adapters/colab/jobs/ghost-job/run.py"})
    (job_dir / "run.py").unlink()
    rc, calls = _daemonize(dispatch, monkeypatch, ["ghost-job"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "daemonize pre-claim failed" in err
    assert "manifest script not found" in err
    assert calls == []
    assert _records(repo_root) == []

"""Gate-job template specimens: proportional proof in the
formed wrap.

Each specimen forms the canonical template
(adapters/local/template/gate-job/run.sh.template) over a
fictional fixture repo whose check.py is a logging shim,
and runs the wrap end to end:

- changed-file selection: the scoped paths the formation
  named are the paths the check runs — exactly those,
  never --all — and the result names the tree sha, the
  check form, and the sample pair;
- unchanged tree: a standing verdict staged from the
  store for the exact tree + form is adopted and the
  check (poisoned to fail if invoked) never runs;
- smoke first: a declared smoke subset runs before the
  scoped selection, which still runs and still verdicts;
- --all as a check form is refused before formation.

Every repo, job, and path here is fictional, authored in
this file's tmp dirs.
"""

import json
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
TEMPLATE = REPO / "adapters" / "local" / "template" / "gate-job" / "run.sh.template"


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _fixture_repo(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    _git(src, "init", "-b", "main")
    _git(src, "config", "user.email", "fixture@example.invalid")
    _git(src, "config", "user.name", "Fixture")
    log = tmp_path / "check-calls.log"
    fail = tmp_path / "check-fails"
    shim = (
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$*\" >> '{log}'\n"
        f"if [ -f '{fail}' ]; then echo poisoned; exit 9; fi\n"
        "echo '3 passed'\n"
    )
    (src / "init_venv.py").write_text(
        "from pathlib import Path\n"
        "py = Path('.venv/bin/python')\n"
        "py.parent.mkdir(parents=True, exist_ok=True)\n"
        f"py.write_text({shim!r})\n"
        "py.chmod(0o755)\n"
    )
    (src / "check.py").write_text("# fixture check entry\n")
    (src / "mod_a.py").write_text("VALUE = 1\n")
    _git(src, "add", "-A")
    _git(src, "commit", "-m", "fixture tree")
    head = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    tree = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD^{tree}"], check=True, capture_output=True, text=True).stdout.strip()
    return src, head, tree, log, fail


def _form(tmp_path, *, head, check_paths, smoke_paths="", confidence="", tolerance=""):
    text = TEMPLATE.read_text()
    subs = {
        "__JOB_NAME__": "fixture-gate",
        "__BRANCH__": "main",
        "__WANT_SHA__": head,
        "__ASSERT_TIP__": "0",
        "__CHECK_PATHS__": check_paths,
        "__SMOKE_PATHS__": smoke_paths,
        "__SAMPLE_CONFIDENCE__": confidence,
        "__SAMPLE_TOLERANCE__": tolerance,
        "__WORKERS__": "2",
        "__THREADS__": "2",
    }
    for token, value in subs.items():
        text = text.replace(token, value)
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "run.sh").write_text(text)
    return run_dir


def _run(run_dir, src):
    env = dict(os.environ)
    env["REPO_URL"] = str(src)
    return subprocess.run(
        ["bash", "run.sh"], cwd=run_dir, env=env, capture_output=True, text=True, timeout=120
    )


def _result(run_dir):
    return json.loads((run_dir / "products" / "gate-result.json").read_text())


def test_changed_file_selection_scopes_the_check(tmp_path):
    src, head, tree, log, _fail = _fixture_repo(tmp_path)
    run_dir = _form(tmp_path, head=head, check_paths="mod_a.py tests/test_a.py", confidence="0.95", tolerance="0.05")
    proc = _run(run_dir, src)
    assert proc.returncode == 0, proc.stdout[-2000:]
    calls = log.read_text().splitlines()
    assert len(calls) == 1
    assert "mod_a.py" in calls[0] and "tests/test_a.py" in calls[0]
    assert "--all" not in calls[0]
    result = _result(run_dir)
    assert result["state"] == "complete"
    assert result["tree_sha"] == tree
    assert result["check_form"] == ["mod_a.py", "tests/test_a.py"]
    assert result["verdict_basis"] == "executed"
    assert result["sample_confidence"] == 0.95
    assert result["sample_tolerance"] == 0.05
    assert result["tests_passed"] == 3


def test_unchanged_tree_reuses_standing_verdict(tmp_path):
    src, head, tree, log, fail = _fixture_repo(tmp_path)
    run_dir = _form(tmp_path, head=head, check_paths="mod_a.py tests/test_a.py")
    (run_dir / "standing-verdict.json").write_text(json.dumps({
        "tree_sha": tree,
        "check_form": ["tests/test_a.py", "mod_a.py"],
        "check_rc": 0,
        "source_run_id": "fixture-run-1",
        "basis": "executed",
        "invalidated": None,
    }))
    fail.write_text("poison\n")
    proc = _run(run_dir, src)
    assert proc.returncode == 0, proc.stdout[-2000:]
    assert not log.exists()
    result = _result(run_dir)
    assert result["state"] == "complete"
    assert result["verdict_basis"] == "standing-verdict"
    assert result["verdict_source"] == "standing-verdict:fixture-run-1"
    assert result["check_rc"] == 0


def test_stale_standing_verdict_is_never_trusted(tmp_path):
    src, head, tree, log, _fail = _fixture_repo(tmp_path)
    run_dir = _form(tmp_path, head=head, check_paths="mod_a.py")
    (run_dir / "standing-verdict.json").write_text(json.dumps({
        "tree_sha": "f" * 40,
        "check_form": ["mod_a.py"],
        "check_rc": 0,
        "source_run_id": "fixture-run-stale",
        "invalidated": None,
    }))
    proc = _run(run_dir, src)
    assert proc.returncode == 0, proc.stdout[-2000:]
    assert "does not name this tree" in proc.stdout
    assert len(log.read_text().splitlines()) == 1
    assert _result(run_dir)["verdict_basis"] == "executed"


def test_smoke_runs_first_and_scoped_selection_verdicts(tmp_path):
    src, head, tree, log, _fail = _fixture_repo(tmp_path)
    run_dir = _form(tmp_path, head=head, check_paths="mod_a.py tests/test_a.py", smoke_paths="mod_a.py")
    proc = _run(run_dir, src)
    assert proc.returncode == 0, proc.stdout[-2000:]
    calls = log.read_text().splitlines()
    assert len(calls) == 2
    assert "tests/test_a.py" not in calls[0]
    assert "tests/test_a.py" in calls[1]
    assert (run_dir / "products" / "check-smoke.txt").exists()
    assert _result(run_dir)["verdict_source"] == "check.txt"


def test_full_run_check_form_is_refused(tmp_path):
    src, head, tree, log, _fail = _fixture_repo(tmp_path)
    run_dir = _form(tmp_path, head=head, check_paths="--all")
    proc = _run(run_dir, src)
    assert proc.returncode == 2
    assert "scheduled backstop" in proc.stdout
    assert not log.exists()

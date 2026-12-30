"""The /ops fake is the suite's only endpoint: it
installs on the endpoint code's presence alone and
pins its own endpoint env for the session."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parent.parent
TARGET = (
    "tests/test_lease_unit/test_shared_writer.py"
    "::test_mode_discipline_through_the_seam"
)
ENDPOINT_ENV = ("SCHEDULER_HOST", "SCHEDULER_PORT", "SCHED_OPS_TOKEN_DIR")
# Port 1: a named service nothing can answer on — a write
# the seam sends there is refused, never performed.
DEAD_PORT = "1"


def _run_nested(cwd, args, env, basetemp=None):
    argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if basetemp is not None:
        argv.append(f"--basetemp={basetemp}")
    argv += args
    proc = subprocess.run(
        argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=600
    )
    assert proc.returncode == 0, (
        f"nested run failed ({proc.returncode}):\n"
        f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
    )
    return proc


def _env_without_endpoint():
    env = dict(os.environ)
    for name in ENDPOINT_ENV:
        env.pop(name, None)
    return env


def test_fake_installs_despite_an_inherited_endpoint(tmp_path):
    """Inherited endpoint env naming a dead service:
    the fake still installs and performs the writes."""
    token_dir = tmp_path / "inherited-tokens"
    token_dir.mkdir()
    env = _env_without_endpoint()
    env["SCHEDULER_HOST"] = "127.0.0.1"
    env["SCHEDULER_PORT"] = DEAD_PORT
    env["SCHED_OPS_TOKEN_DIR"] = str(token_dir)
    _run_nested(CHECKOUT, [TARGET], env, basetemp=tmp_path / "base-a")
    # The inherited token home was never the fake's:
    # nothing was minted into it or read from it.
    assert list(token_dir.iterdir()) == []


def test_no_inherited_endpoint_behaves_as_before(tmp_path):
    """A clean endpoint environment: the fake installs
    and the writer test passes, as before."""
    _run_nested(
        CHECKOUT, [TARGET], _env_without_endpoint(), basetemp=tmp_path / "base-b"
    )


_PROBE = '''
import os

def test_probe_env_untouched():
    """No fake installed: the inherited endpoint values
    stand exactly as the environment delivered them."""
    assert os.environ.get("SCHEDULER_PORT") == "1"
    assert os.environ.get("SCHEDULER_HOST") == "127.0.0.1"
    assert os.environ.get("SCHED_OPS_TOKEN_DIR", "").endswith("inherited-tokens")
'''


def test_standalone_layout_fallback_stands(tmp_path):
    """A standalone venue tree: the conftest stands no
    fake up and pins nothing there."""
    venue = tmp_path / "standalone" / "pipeline" / "venue"
    tests = venue / "tests"
    tests.mkdir(parents=True)
    shutil.copy(CHECKOUT / "tests" / "conftest.py", tests / "conftest.py")
    (tests / "test_probe_env.py").write_text(_PROBE, encoding="utf-8")
    token_dir = tmp_path / "inherited-tokens"
    token_dir.mkdir()
    env = _env_without_endpoint()
    env["SCHEDULER_HOST"] = "127.0.0.1"
    env["SCHEDULER_PORT"] = DEAD_PORT
    env["SCHED_OPS_TOKEN_DIR"] = str(token_dir)
    _run_nested(venue, ["tests/test_probe_env.py"], env)

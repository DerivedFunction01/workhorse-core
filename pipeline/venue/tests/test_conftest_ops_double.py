"""The /ops double is the suite's only endpoint.

The live path this pins shut: the session double used to
stand down whenever the operator's environment already
named an endpoint (SCHEDULER_PORT set), so a suite run
inside a sched-exec or serve-shaped environment sent the
writer seam's writes to the named live service, resolved
with live caller tokens — the suite's one non-hermetic
path. The cure: the double stands up on the endpoint
code's presence alone and pins its own SCHEDULER_HOST /
SCHEDULER_PORT / SCHED_OPS_TOKEN_DIR for the session.

Each specimen is a nested pytest run, because the
stand-up decision is a session-start act: the nested
run's environment is the fixture under test. The nested
target is the shared-writer suite's mode-discipline
test, which performs real staged writes through the seam
— it can pass only if an endpoint performed them.
"""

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


def test_double_stands_up_despite_an_inherited_endpoint(tmp_path):
    """Inherited endpoint env naming a dead service with
    an empty token home: the writer test still passes, so
    the double stood up, pinned its own endpoint and
    tokens, and performed the writes itself — the named
    service was never the suite's to use."""
    token_dir = tmp_path / "inherited-tokens"
    token_dir.mkdir()
    env = _env_without_endpoint()
    env["SCHEDULER_HOST"] = "127.0.0.1"
    env["SCHEDULER_PORT"] = DEAD_PORT
    env["SCHED_OPS_TOKEN_DIR"] = str(token_dir)
    _run_nested(CHECKOUT, [TARGET], env, basetemp=tmp_path / "base-a")
    # The inherited token home was never the double's:
    # nothing was minted into it or read from it.
    assert list(token_dir.iterdir()) == []


def test_no_inherited_endpoint_behaves_as_before(tmp_path):
    """A clean endpoint environment: the double stands up
    exactly as it always has and the writer test passes —
    the cure changes the inherited case, not this one."""
    _run_nested(
        CHECKOUT, [TARGET], _env_without_endpoint(), basetemp=tmp_path / "base-b"
    )


_PROBE = '''
import os

def test_probe_env_untouched():
    """No double stood up: the inherited endpoint values
    stand exactly as the environment delivered them."""
    assert os.environ.get("SCHEDULER_PORT") == "1"
    assert os.environ.get("SCHEDULER_HOST") == "127.0.0.1"
    assert os.environ.get("SCHED_OPS_TOKEN_DIR", "").endswith("inherited-tokens")
'''


def test_standalone_layout_fallback_stands(tmp_path):
    """A standalone venue tree (no scheduling package
    beside it): the conftest — the real file, copied into
    the layout — stands no double up and pins nothing,
    even with an inherited endpoint naming a service.
    The seam's standalone-layout fallback remains the
    suite's exercise there, exactly as before."""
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

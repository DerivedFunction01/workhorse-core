"""The results-branch wiring's insteadOf seam (the
env-build round-three refusal): the
machine's global git config rewrites
https://github.com/ to git@github.com: (the plant's
insteadOf), so a registry https URL is an ssh remote
for wiring purposes. These specimens pin that the
fire leg's ls-remote, the collector's origin reads,
and the retirement push each ride the pinned machine
command for such a URL — overriding a stale ambient
GIT_SSH_COMMAND pointing at the per-user ssh
directory — rather than riding bare into strict
host-key verification. The read itself still names
the registry URL; git applies the rewrite.

Split from test_results_branch along the file's seam:
that file stands at the cap, and these specimens land
here rather than grow it. The loader and the key-home
and env helpers are test_results_branch's, shared by
import (the suite's own cross-test form).
"""

import types

from test_results_branch import BRANCH, _env, _key_home, load_pkg

import pytest


@pytest.fixture(autouse=True)
def _db_backend(monkeypatch):
    monkeypatch.setenv("VENUE_RUNS_BACKEND", "db")


HTTPS_URL = "https://github.com/example/results-repo.git"


def _rewrite_fake(calls):
    """A subprocess fake for the insteadOf specimens:
    the config read answers the machine's https-to-ssh
    rewrite, every other git call answers the standing
    branch head."""

    class _Config:
        stdout = "url.git@github.com:.insteadof https://github.com/\n"
        stderr = ""
        returncode = 0

    class _Heads:
        stdout = "abc123\trefs/heads/" + BRANCH + "\n"
        stderr = ""
        returncode = 0

    def fake_run(argv, **kw):
        calls.append((argv, kw))
        if len(argv) > 1 and argv[1] == "config":
            return _Config()
        return _Heads()

    return fake_run


def test_fire_heads_leg_rewrites_https_url_to_ssh_wiring(tmp_path):
    """The insteadOf specimen (the env-build round-three
    refusal): a registry https URL the machine rewrites
    to ssh is an ssh remote for wiring purposes. The
    heads leg's ls-remote rides the pinned command —
    overriding a stale ambient GIT_SSH_COMMAND pointing
    at the per-user ssh directory — never bare into
    strict host-key verification. The read itself still
    names the registry URL; git applies the rewrite."""
    mods = load_pkg(tmp_path)
    form = mods["results_form"]
    home = _key_home(tmp_path)
    calls = []
    real_subprocess = form.subprocess
    form.subprocess = types.SimpleNamespace(
        run=_rewrite_fake(calls), TimeoutExpired=real_subprocess.TimeoutExpired
    )
    try:
        with (
            _env("VENUE_GIT_KEY_HOME", str(home)),
            _env(
                "GIT_SSH_COMMAND",
                "ssh -i /nonexistent/id -o UserKnownHostsFile=/nonexistent/known_hosts -o StrictHostKeyChecking=yes",
            ),
        ):
            heads, err = form.origin_heads(HTTPS_URL)
    finally:
        form.subprocess = real_subprocess
    assert err is None and heads == [BRANCH]
    assert any(argv[1] == "config" for argv, _kw in calls)
    argv, kw = next((a, k) for a, k in calls if a[1] == "ls-remote")
    assert argv == ["git", "ls-remote", "--heads", HTTPS_URL]
    command = kw["env"]["GIT_SSH_COMMAND"]
    assert f"-i {home / 'id_machine'}" in command
    assert f"UserKnownHostsFile={home / 'known_hosts_machine'}" in command
    assert "/nonexistent/" not in command


def test_settle_env_rewrites_https_url_to_ssh_wiring(tmp_path):
    """The settle leg's insteadOf specimen: the same
    https-to-ssh rewrite binds the collector's origin
    reads — a registry https URL builds the pinned
    environment, overriding a stale ambient
    GIT_SSH_COMMAND, rather than riding bare."""
    mods = load_pkg(tmp_path)
    verify = mods["results_verify"]
    home = _key_home(tmp_path)
    calls = []
    real_subprocess = verify.subprocess
    verify.subprocess = types.SimpleNamespace(
        run=_rewrite_fake(calls), TimeoutExpired=real_subprocess.TimeoutExpired
    )
    try:
        with (
            _env("VENUE_GIT_KEY_HOME", str(home)),
            _env(
                "GIT_SSH_COMMAND",
                "ssh -i /nonexistent/id -o UserKnownHostsFile=/nonexistent/known_hosts -o StrictHostKeyChecking=yes",
            ),
        ):
            env, err = verify._git_env(HTTPS_URL)
    finally:
        verify.subprocess = real_subprocess
    assert err is None and env is not None
    command = env["GIT_SSH_COMMAND"]
    assert f"-i {home / 'id_machine'}" in command
    assert f"UserKnownHostsFile={home / 'known_hosts_machine'}" in command
    assert "/nonexistent/" not in command


def test_retirement_env_rewrites_https_url_to_ssh_wiring(tmp_path):
    """The retirement leg's insteadOf specimen: a
    registry https URL builds the pinned environment
    for the deletion push, same rewrite, same
    override of a stale ambient command."""
    mods = load_pkg(tmp_path)
    lifecycle = mods["results_lifecycle"]
    home = _key_home(tmp_path)
    calls = []
    real_subprocess = lifecycle.subprocess
    lifecycle.subprocess = types.SimpleNamespace(
        run=_rewrite_fake(calls), TimeoutExpired=real_subprocess.TimeoutExpired
    )
    try:
        with (
            _env("VENUE_GIT_KEY_HOME", str(home)),
            _env(
                "GIT_SSH_COMMAND",
                "ssh -i /nonexistent/id -o UserKnownHostsFile=/nonexistent/known_hosts -o StrictHostKeyChecking=yes",
            ),
        ):
            env, err = lifecycle._git_env(HTTPS_URL)
    finally:
        lifecycle.subprocess = real_subprocess
    assert err is None and env is not None
    command = env["GIT_SSH_COMMAND"]
    assert f"-i {home / 'id_machine'}" in command
    assert f"UserKnownHostsFile={home / 'known_hosts_machine'}" in command
    assert "/nonexistent/" not in command

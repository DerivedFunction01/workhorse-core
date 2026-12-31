"""Local launch uploads (the mfa-drop binding): a manifest's
"uploads" stage beside the script into the run dir, each
under its own warmup-disciplined step, between the script
"""

import hashlib
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

REC = {"run_id": "mfa-drop-local-20261125T120000Z"}
TARGET = {"host": "machine.invalid", "user": "agent"}
SCRIPT = b"#!/bin/sh\ntrue\n"
UPLOADS = [("mfa-code.txt", b"123456"), ("extra.txt", b"x")]


UPLOAD_NAMES = tuple(name for name, _data in UPLOADS)


def _step_of(remote: str, staged: set) -> str:
    """The launch's step names over one remote command: a
    part's passes are its verify-first probe (a SHA-256
    """
    if "mkdir" in remote:
        return "mkdir"
    for name in UPLOAD_NAMES:
        if name in remote:
            if remote.startswith("sha256sum"):
                return f"verify:{name}" if name in staged else f"probe:{name}"
            if remote.startswith("cp "):
                return f"upload:{name}"
            if "cat >" in remote:
                return f"stage:{name}"
    if "cat >" in remote:
        return "upload"
    return "launch"


class FakeSSH:
    """A scripted _ssh seam, as in the warmup suite, keyed
    on the finer step names above and recording the bytes
    """

    def __init__(self, script=None):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.calls = []
        self.fs = {}
        self.staged = set()

    def __call__(self, target, remote, input_bytes=None, timeout=90):
        step = _step_of(remote, self.staged)
        self.calls.append((step, remote, input_bytes))
        outcomes = self.script.get(step) or []
        outcome = "ok"
        if outcomes:
            outcome = outcomes[0] if isinstance(outcomes[0], tuple) else outcomes.pop(0)
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(cmd="ssh", timeout=timeout)
        if isinstance(outcome, tuple):
            return subprocess.CompletedProcess(["ssh"], 1, b"", outcome[1].encode())
        if step.startswith("stage:"):
            path = remote.split("cat >", 1)[1].strip()
            self.fs[path] = input_bytes
            self.staged.add(step.split(":", 1)[1])
            return subprocess.CompletedProcess(["ssh"], 0, b"", b"")
        if remote.startswith("sha256sum"):
            path = remote.split(None, 1)[1].strip()
            if path not in self.fs:
                return subprocess.CompletedProcess(
                    ["ssh"], 1, b"", f"sha256sum: {path}: No such file or directory".encode())
            digest = hashlib.sha256(self.fs[path]).hexdigest()
            return subprocess.CompletedProcess(["ssh"], 0, f"{digest}  {path}\n".encode(), b"")
        if remote.startswith("cp "):
            _cp, src, dst = remote.split()
            if src not in self.fs:
                return subprocess.CompletedProcess(
                    ["ssh"], 1, b"", f"cp: cannot stat '{src}': No such file or directory".encode())
            self.fs[dst] = self.fs[src]
            return subprocess.CompletedProcess(["ssh"], 0, b"", b"")
        return subprocess.CompletedProcess(["ssh"], 0, b"launched\n", b"")

    def steps(self):
        return [s for s, _remote, _data in self.calls]


def load_launch(monkeypatch, fake):
    mod = load_module("venue_run_uploads_unit", REPO / "bin" / "venue-run")
    monkeypatch.setattr(mod, "_ssh", fake)
    monkeypatch.setattr(mod, "LAUNCH_BACKOFF_S", (0, 0))
    return mod


def test_uploads_stage_in_order_between_script_and_launch(monkeypatch):
    """The sequence is mkdir, script, each upload in
    manifest order as a part step — probe, stage, verify,
    """
    fake = FakeSSH()
    mod = load_launch(monkeypatch, fake)
    assert mod._launch(REC, SCRIPT, TARGET, UPLOADS) is None
    assert fake.steps() == [
        "mkdir",
        "upload",
        "probe:mfa-code.txt",
        "stage:mfa-code.txt",
        "verify:mfa-code.txt",
        "upload:mfa-code.txt",
        "probe:extra.txt",
        "stage:extra.txt",
        "verify:extra.txt",
        "upload:extra.txt",
        "launch",
    ]
    carried = {s: data for s, _remote, data in fake.calls}
    assert carried["upload"] == SCRIPT
    assert carried["stage:mfa-code.txt"] == b"123456"
    assert carried["stage:extra.txt"] == b"x"
    for step, remote, _data in fake.calls:
        if step.startswith("stage:"):
            name = step.split(":", 1)[1]
            assert remote.startswith("cat > ")
            assert "runs-parts/" in remote
            assert remote.endswith(f"/{name}")
        if step.startswith("upload:"):
            name = step.split(":", 1)[1]
            assert remote.startswith("cp ")
            assert remote.endswith(f"/runs/{REC['run_id']}/{name}")


def test_upload_timeout_retries_under_the_warmup_discipline(monkeypatch):
    """An upload step that times out once is retried inside
    the same fire, like every launch step; the steps that
    """
    fake = FakeSSH({"upload:mfa-code.txt": ["timeout"]})
    mod = load_launch(monkeypatch, fake)
    assert mod._launch(REC, SCRIPT, TARGET, UPLOADS) is None
    steps = fake.steps()
    assert steps.count("upload:mfa-code.txt") == 2
    assert steps.count("mkdir") == 1
    assert steps.count("upload") == 1
    assert steps.count("launch") == 1


def test_upload_failure_refuses_naming_the_file_and_never_launches(monkeypatch):
    """An answered upload failure refuses the launch,
    naming the file that failed; the launch step never
    """
    fake = FakeSSH({"upload:extra.txt": [("fail", "disk full")]})
    mod = load_launch(monkeypatch, fake)
    err = mod._launch(REC, SCRIPT, TARGET, UPLOADS)
    assert err is not None and err.startswith("upload extra.txt failed:"), err
    assert "disk full" in err
    assert "launch" not in fake.steps()

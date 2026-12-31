import importlib.util
"""upload_one's plain path under the transfer's
disciplines (stall packet item 2).

The specimen class: the plain byte upload was one-shot
— a single transient write timeout on one leg killed
the whole launch — and the slot's state was never read
before the upload, so a re-fire replayed every leg
with parts skipped zero, even the legs whose bytes
already stood verified in their slots from the stalled
window. The chunked transfer already carried both
disciplines in its own form (per-part attempts with
linear backoff inside a wall budget; a part whose
far-side copy matches its per-part SHA-256 is not
moved again); the plain path now mirrors them:

- the byte upload retries inside the file's wall
  budget (upload_window's budget, consulted between
  attempts; each attempt's bound capped at the
  budget's remainder), a timeout or a nonzero return
  counting as a failed attempt, as in the transfer;
- the verify probe reads the slot BEFORE the upload:
  a slot already holding the expected size and SHA-256
  skips the byte upload entirely and proceeds on the
  probe's verdict, the skip journaled on the
  launch-health journal naming the skip; a mismatch
  (other bytes, or an empty slot) proceeds to the
  upload under the post-upload verify as before; a
  probe phase that stalls fails the file on the
  probe's own stall faces rather than stacking the
  upload on a channel that just proved stalling.

These pins drive upload_one against a stub foundation
whose funnel is scripted on both channels: upload
outcomes (ok / timeout / rc) and exec outcomes (the
probe's readings: absent / size / hash / timeout).
"""

import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import evict_package, load_module  # noqa: E402

DEST = "wrap.py"
SIZE = 2788
SKIP_DETAIL = f"{DEST}: upload skipped — the slot already holds the verified bytes"


def _json_object_from_output(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no JSON object in output")


class ScriptedFunnel:
    """Upload outcomes and probe readings follow the two
    scripts. An upload call past its script is an
    assertion failure — the skip pins script no upload
    at all."""

    def __init__(self, upload_script, exec_script):
        self.upload_script = list(upload_script)
        self.exec_script = list(exec_script)
        self.upload_calls = 0
        self.exec_calls = 0

    def __call__(self, *argv, timeout=None):
        if argv[0] == "upload":
            self.upload_calls += 1
            outcome = self.upload_script.pop(0)
            if outcome[0] == "timeout":
                raise subprocess.TimeoutExpired(argv, timeout)
            if outcome[0] == "rc":
                return subprocess.CompletedProcess(argv, outcome[1], "", "boom")
            assert outcome[0] == "ok", outcome
            return subprocess.CompletedProcess(argv, 0, "", "")
        assert argv[0] == "exec", argv
        self.exec_calls += 1
        outcome = self.exec_script.pop(0)
        if outcome[0] == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        if outcome[0] == "absent":
            body = json.dumps({"size": None, "sha256": None})
            return subprocess.CompletedProcess(argv, 0, body + "\n", "")
        if outcome[0] == "size":
            body = json.dumps({"size": outcome[1],
                               "sha256": hashlib.sha256(b"x" * outcome[1]).hexdigest()})
            return subprocess.CompletedProcess(argv, 0, body + "\n", "")
        if outcome[0] == "hash":
            body = json.dumps({"size": SIZE, "sha256": outcome[1]})
            return subprocess.CompletedProcess(argv, 0, body + "\n", "")
        raise AssertionError(outcome)


def load_launch(tmp_path, funnel):
    evict_package("runner_plain_unit")
    package = types.ModuleType("runner_plain_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_plain_unit"] = package
    foundation = types.ModuleType("runner_plain_unit.foundation")
    foundation.REPO = tmp_path
    foundation.PLATFORM_ARGV = tmp_path / "argv.py"
    foundation.colab = funnel
    foundation.json_object_from_output = _json_object_from_output
    journal = []
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda repo, session, stage, ok, detail="": journal.append(
            {"stage": stage, "ok": ok, "detail": detail}))
    foundation.transfer = types.SimpleNamespace(
        chunked_upload=lambda *a, **k: {"ok": True})
    sys.modules["runner_plain_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    launch = load_module(
        "runner_plain_unit.launch", REPO / "sync" / "runner" / "launch.py", register=True)
    return launch, journal


@pytest.fixture(autouse=True)
def fast_disciplines(monkeypatch):
    monkeypatch.setenv("VENUE_RUN_PROBE_ATTEMPTS", "3")
    monkeypatch.setenv("VENUE_RUN_PROBE_BACKOFF_S", "0")
    monkeypatch.setenv("VENUE_RUN_UPLOAD_ATTEMPTS", "3")
    monkeypatch.setenv("VENUE_RUN_UPLOAD_BACKOFF_S", "0")


def make_src(tmp_path):
    src = tmp_path / "wrap.py"
    src.write_bytes(b"x" * SIZE)
    return src


def test_transient_upload_timeout_retries_inside_the_budget(tmp_path):
    """One attempt dies on a transient write timeout,
    the retry lands, the post-upload probe verifies:
    the launch proceeds, with two upload calls and the
    journal's one probe entry — pre-cure the first
    timeout was the launch's terminal face."""
    funnel = ScriptedFunnel([("timeout",), ("ok",)], [("absent",), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, funnel)
    assert launch.upload_one("sess", make_src(tmp_path), DEST, "tag") is None
    assert funnel.upload_calls == 2 and funnel.exec_calls == 2
    assert journal == [{"stage": "probe", "ok": True, "detail": DEST}]


def test_transient_upload_failure_retries(tmp_path):
    """A nonzero return is a failed attempt in the
    transfer's form: it retries the same way a timeout
    does, inside the same budget."""
    funnel = ScriptedFunnel([("rc", 3), ("ok",)], [("absent",), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, funnel)
    assert launch.upload_one("sess", make_src(tmp_path), DEST, "tag") is None
    assert funnel.upload_calls == 2
    assert journal == [{"stage": "probe", "ok": True, "detail": DEST}]


def test_slot_already_verified_skips_the_byte_upload(tmp_path):
    """The re-entry case: the pre-probe reads the slot
    holding the expected size and hash, so no byte
    moves at all — the leg proceeds on the probe's
    verdict, and the journal's one entry names the
    skip on the probe stage."""
    funnel = ScriptedFunnel([], [("size", SIZE)])
    launch, journal = load_launch(tmp_path, funnel)
    assert launch.upload_one("sess", make_src(tmp_path), DEST, "tag") is None
    assert funnel.upload_calls == 0 and funnel.exec_calls == 1
    assert journal == [{"stage": "probe", "ok": True, "detail": SKIP_DETAIL}]


def test_slot_holding_a_wrong_hash_uploads(tmp_path):
    """The skip is hash-keyed, never name-keyed: a slot
    holding same-size foreign bytes is overwritten by
    the upload and verified after it."""
    foreign = hashlib.sha256(b"y" * SIZE).hexdigest()
    funnel = ScriptedFunnel([("ok",)], [("hash", foreign), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, funnel)
    assert launch.upload_one("sess", make_src(tmp_path), DEST, "tag") is None
    assert funnel.upload_calls == 1 and funnel.exec_calls == 2
    assert journal == [{"stage": "probe", "ok": True, "detail": DEST}]


def test_slot_holding_a_wrong_size_uploads(tmp_path):
    """A definitive size mismatch on the pre-probe is
    information, not a verdict: the upload proceeds
    and the post-upload probe gates."""
    funnel = ScriptedFunnel([("ok",)], [("size", 1069), ("size", SIZE)])
    launch, journal = load_launch(tmp_path, funnel)
    assert launch.upload_one("sess", make_src(tmp_path), DEST, "tag") is None
    assert funnel.upload_calls == 1 and funnel.exec_calls == 2
    assert journal == [{"stage": "probe", "ok": True, "detail": DEST}]


def test_persistent_upload_timeout_exhausts_with_the_standing_face(tmp_path):
    """Every attempt times out: the bound holds at the
    transfer's three attempts, and the terminal face
    is the one the one-shot path returned — the error
    string and the journal detail are unchanged."""
    funnel = ScriptedFunnel([("timeout",)] * 3, [("absent",)])
    launch, journal = load_launch(tmp_path, funnel)
    err = launch.upload_one("sess", make_src(tmp_path), DEST, "tag")
    assert err == f"upload timed out for {DEST}"
    assert funnel.upload_calls == 3
    assert journal == [{"stage": "upload", "ok": False,
                        "detail": f"{DEST}: upload timed out"}]


def test_persistent_upload_failure_exhausts_with_the_standing_face(tmp_path):
    """Every attempt returns nonzero: the last
    attempt's error stands as the terminal face, in
    the one-shot path's own form."""
    funnel = ScriptedFunnel([("rc", 7)] * 3, [("absent",)])
    launch, journal = load_launch(tmp_path, funnel)
    err = launch.upload_one("sess", make_src(tmp_path), DEST, "tag")
    assert err == "upload failed (rc 7): boom"
    assert funnel.upload_calls == 3
    assert journal == [{"stage": "upload", "ok": False, "detail": DEST}]


def test_upload_budget_refuses_retries_and_names_the_stall(tmp_path, monkeypatch):
    """At budget zero the first attempt's timeout is
    met by the between-attempts budget check: the
    remaining attempts are refused and the error is
    the window's named channel stall, phase upload —
    one upload call in total."""
    monkeypatch.setenv("VENUE_RUN_UPLOAD_BUDGET_S", "0")
    funnel = ScriptedFunnel([("timeout",), ("ok",)], [("absent",)])
    launch, journal = load_launch(tmp_path, funnel)
    err = launch.upload_one("sess", make_src(tmp_path), DEST, "tag")
    assert err is not None and err.startswith("channel stall:")
    assert "(phase: upload)" in err
    assert funnel.upload_calls == 1
    assert journal == [{"stage": "upload", "ok": False,
                        "detail": f"{DEST}: upload channel stall"}]


def test_preprobe_stall_fails_on_the_probe_faces(tmp_path):
    """The pre-probe's phase exhausts on stall
    signatures: the file fails on the probe's own
    faces and no upload is stacked on the channel
    that just proved stalling."""
    funnel = ScriptedFunnel([], [("timeout",)] * 3)
    launch, journal = load_launch(tmp_path, funnel)
    err = launch.upload_one("sess", make_src(tmp_path), DEST, "tag")
    assert err == f"upload verify timed out for {DEST}"
    assert funnel.upload_calls == 0 and funnel.exec_calls == 3
    assert journal == [{"stage": "probe", "ok": False,
                        "detail": f"{DEST}: verify probe timed out"}]

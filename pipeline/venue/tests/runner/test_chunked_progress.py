import importlib.util
"""The chunked upload's per-part heartbeat: the launch
window's blind spot inside one transfer.

The window stamps before every funnel call (the
heartbeat execute threads through upload_one), and the
plain path beats per attempt — but one chunked transfer
was a single funnel call for its whole budget (the
transfer's 1200 s wall): a live driver mid-transfer and
a dead one read identically on the record face, and the
stale-starting clock aged the window from the transfer's
first call however many parts had landed. The transfer
already emits a progress event once the part count is
known and after every part lands or is skipped
(bin/colab-xfer's record is written from these calls);
upload_one's chunked branch now wires that surface to
the window's heartbeat, one restamp per emission. These
pins drive upload_one against a stub foundation whose
transfer is a fake that captures its arguments and
emits on the production contract.
"""

import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

CHUNKED_SIZE = 50 * 1024 * 1024 + 1


class FakeTransfer:
    """chunked_upload on the production signature: captures
    the call, emits the progress contract (part count known,
    then one emission per part), and lands."""

    def __init__(self):
        self.calls = []

    def chunked_upload(self, session, src, slot, staging_token=None, progress=None, budget_s=None):
        self.calls.append({"session": session, "slot": slot, "staging_token": staging_token, "progress": progress})
        if progress is not None:
            for done in (1, 2, 3):
                progress({"parts": 3, "parts_done": done, "resumed_parts": 0, "moved_parts": done})
        return {"ok": True}


def load_launch(tmp_path, transfer):
    package = types.ModuleType("runner_chunkprog_unit")
    package.__path__ = [str(REPO / "sync" / "runner")]
    sys.modules["runner_chunkprog_unit"] = package
    foundation = types.ModuleType("runner_chunkprog_unit.foundation")
    foundation.REPO = tmp_path
    foundation.PLATFORM_ARGV = tmp_path / "argv.py"

    def _no_colab(*argv, **kwargs):
        raise AssertionError(f"colab reached on the chunked path: {argv}")

    foundation.colab = _no_colab
    foundation.json_object_from_output = lambda text: {}
    journal = []
    foundation.lease = types.SimpleNamespace(
        append_launch_outcome=lambda repo, session, stage, ok, detail="": journal.append(
            {"stage": stage, "ok": ok, "detail": detail}))
    foundation.transfer = transfer
    sys.modules["runner_chunkprog_unit.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    launch = load_module(
        "runner_chunkprog_unit.launch", REPO / "sync" / "runner" / "launch.py", register=True)
    return launch, journal


def make_big_src(tmp_path):
    src = tmp_path / "big.bin"
    with open(src, "wb") as fh:
        fh.truncate(CHUNKED_SIZE)
    return src


def test_chunked_branch_beats_once_per_part(tmp_path):
    """The captured progress callback is wired to the
    window's heartbeat: the pre-transfer beat, then one
    restamp per part emission — the record's
    launch_window_at now prices the window by its last
    part."""
    transfer = FakeTransfer()
    launch, journal = load_launch(tmp_path, transfer)
    beats = []
    err = launch.upload_one("sess", make_big_src(tmp_path), "big.bin", "tag", heartbeat=lambda: beats.append(1))
    assert err is None
    assert len(transfer.calls) == 1
    assert transfer.calls[0]["slot"] == "big.bin"
    assert transfer.calls[0]["staging_token"] == "tag"
    assert callable(transfer.calls[0]["progress"])
    assert len(beats) == 4
    assert journal == [{"stage": "upload", "ok": True, "detail": "big.bin"}]


def test_chunked_branch_without_heartbeat_passes_no_progress(tmp_path):
    """No heartbeat threaded in (the direct-call form):
    the transfer receives progress=None and runs exactly
    as before the wiring."""
    transfer = FakeTransfer()
    launch, _journal = load_launch(tmp_path, transfer)
    err = launch.upload_one("sess", make_big_src(tmp_path), "big.bin", "tag")
    assert err is None
    assert len(transfer.calls) == 1
    assert transfer.calls[0]["progress"] is None

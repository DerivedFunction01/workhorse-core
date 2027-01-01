"""The sampler's entry-unavailable pass: a target whose
door entry is unavailable in the sampler's process class
was not read — no backoff stamp moves, no sample is
taken, and the pass reports the skip with its reason."""

import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402


def _entry():
    return load_module(
        "venue_state_sample_entry_unit", REPO / "bin" / "venue-state-sample"
    )


class _Store:
    def __init__(self):
        self.saved = []

    def load_backoff(self, target_id):
        return {"interval_s": 3600, "next_read_at": 0.0}

    def save_backoff(self, target_id, stamp):
        self.saved.append((target_id, stamp))


def test_entry_unavailable_target_is_skipped_unstamped(tmp_path):
    entry = _entry()
    store = _Store()
    sample_mod = types.SimpleNamespace(
        SampleStore=lambda root: store,
        backoff_due=lambda stamp, at_epoch: True,
        backoff_stamp=lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("a stamp moved for an unread target")),
    )
    mods = {
        "foundation": types.SimpleNamespace(
            now=lambda: "2027-01-01T00:00:00+00:00",
            epoch=lambda at: 1798761600.0,
        ),
        "sample": sample_mod,
        "classify": types.SimpleNamespace(),
    }

    def forbidden(target):
        raise AssertionError("the transport ran for an unread target")

    local_venue = types.SimpleNamespace(
        entry_available=lambda target: False,
        ensure_transport=forbidden,
        ssh_args=forbidden,
    )
    report = entry._pass_target(
        "door-t", {"door": {"binding": "x"}}, tmp_path, tmp_path,
        mods, local_venue, force=True,
    )
    assert report["state"] == "backoff-skip"
    assert report["reason"] == "entry-unavailable"
    assert store.saved == []

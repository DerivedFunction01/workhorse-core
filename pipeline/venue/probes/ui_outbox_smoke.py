"""Smoke: the lease UI outbox over the wire against a stub
lease CLI: the after-filter reads without acknowledging,
and the reaper spool drains into the outbox exactly once
(lease-renewed and the envelope kinds alike)."""

import contextlib
import json
import sys
import tempfile
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(VENUE.parent))
sys.path.insert(0, str(VENUE / "tests" / "fixtures"))
sys.path.insert(0, str(VENUE / "tests" / "ui"))
from ui_harness import UiServer  # noqa: E402


@contextlib.contextmanager
def served(extra_env=None):
    scratch = Path(tempfile.mkdtemp(prefix="ui-outbox-smoke-"))
    server = UiServer(scratch, extra_env=extra_env)
    try:
        yield server
    finally:
        server.close()


def check_outbox_after_filters_without_acknowledging():
    with served() as ui:
        ui.post("/api/lease/start", {"shape": "cpu-highram", "hours": 1})
        ui.post("/api/lease/stop", {"session": "amber-otter-42"})

        page = ui.get_json("/api/outbox?after=1")
        assert [e["seq"] for e in page["events"]] == [2]
        assert page["last_seq"] == 2
        # reading never acknowledges: the same query returns the same page
        again = ui.get_json("/api/outbox?after=1")
        assert again == page
        everything = ui.get_json("/api/outbox?after=0")
        assert [e["seq"] for e in everything["events"]] == [1, 2]


def check_reaper_spool_drains_into_the_outbox_once():
    """Core-side events (lease-renewed, spooled by reap() into
    var/reaper-events.jsonl) are folded into the outbox by the
    server, its only writer, exactly once; an unfinished line
    is left for the next drain."""
    with served() as ui:
        spool = ui.var / "reaper-events.jsonl"
        spool.parent.mkdir(parents=True, exist_ok=True)
        spool.write_text(json.dumps({"kind": "lease-renewed", "session": "amber-otter-42", "shape": "cpu-highram", "driver": 2, "old_session": "amber-otter-42", "new_session": "amber-otter-42-r123"}) + "\n")
        events = ui.outbox_events()
        assert [e["kind"] for e in events] == ["lease-renewed"]
        assert events[0]["detail"] == {"session": "amber-otter-42", "shape": "cpu-highram", "driver": 2, "old_session": "amber-otter-42", "new_session": "amber-otter-42-r123"}
        assert ui.outbox_events() == events  # drained once, never duplicated
        with spool.open("a") as fh:
            fh.write('{"kind": "lease-renewed", "session": "l4"')  # unterminated
        assert ui.outbox_events() == events
        with spool.open("a") as fh:
            fh.write(', "driver": 1, "old_session": "l4", "new_session": "l4-r9"}\n')
        events2 = ui.outbox_events()
        assert [e["kind"] for e in events2] == ["lease-renewed", "lease-renewed"]
        assert events2[1]["detail"]["new_session"] == "l4-r9"


def check_envelope_spool_kinds_drain_into_the_outbox():
    """The envelope outbox kinds ride the same reaper-events drain as
    lease-renewed: spooled by the core, folded in by the server."""
    with served() as ui:
        spool = ui.var / "reaper-events.jsonl"
        spool.parent.mkdir(parents=True, exist_ok=True)
        spool.write_text(
            json.dumps({"kind": "envelope-lease-started", "session": "amber-otter-42", "shape": "cpu-highram", "envelope_id": "2026-11-01T00:00:00+00:00", "caller": "alpha-lane"}) + "\n"
            + json.dumps({"kind": "envelope-lease-released", "session": "amber-otter-42", "shape": "cpu-highram", "envelope_id": "2026-11-01T00:00:00+00:00", "reason": "deadline"}) + "\n"
        )
        events = ui.outbox_events()
        assert [e["kind"] for e in events] == ["envelope-lease-started", "envelope-lease-released"]
        assert events[0]["detail"]["caller"] == "alpha-lane"
        assert events[1]["detail"]["reason"] == "deadline"


CHECKS = [
    ("outbox_after_filters_without_acknowledging", check_outbox_after_filters_without_acknowledging),
    ("reaper_spool_drains_into_the_outbox_once", check_reaper_spool_drains_into_the_outbox_once),
    ("envelope_spool_kinds_drain_into_the_outbox", check_envelope_spool_kinds_drain_into_the_outbox),
]


def main() -> int:
    failed = []
    for name, fn in CHECKS:
        try:
            fn()
        except Exception as err:  # a smoke reports, never raises
            failed.append(name)
            print(f"FAIL {name}: {err!r}")
        else:
            print(f"PASS {name}")
    print("SMOKE " + ("FAIL: " + ", ".join(failed) if failed else "PASS"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

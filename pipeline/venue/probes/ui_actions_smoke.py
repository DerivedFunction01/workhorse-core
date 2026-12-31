"""Smoke: the lease UI mutation endpoints against a stub
lease CLI: grant, start, stop, extend, shorten, adopt,
access release and budget caps invoke the core with the
right argv and append the right outbox events, refusals
and validation included; restart spawns ui.sh detached."""

import contextlib
import sys
import tempfile
import time
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(VENUE.parent))
sys.path.insert(0, str(VENUE / "tests" / "fixtures"))
sys.path.insert(0, str(VENUE / "tests" / "ui"))
from ui_harness import UiServer  # noqa: E402


@contextlib.contextmanager
def served(extra_env=None):
    scratch = Path(tempfile.mkdtemp(prefix="ui-actions-smoke-"))
    server = UiServer(scratch, extra_env=extra_env)
    try:
        yield server
    finally:
        server.close()


def check_grant_passes_burst_shape():
    with served() as ui:
        status, result = ui.post("/api/grant", {"hours": 4, "burst": "t4"})
        assert status == 200 and result["action"] == "granted"
        assert "grant --hours 4 --burst t4" in ui.invocations()
        events = ui.outbox_events()
        assert events[0]["kind"] == "grant-started"
        assert events[0]["detail"]["burst"] == "t4"


def check_start_invokes_acquire_and_appends_event():
    with served() as ui:
        status, result = ui.post("/api/lease/start", {"shape": "cpu-highram", "hours": 2})
        assert status == 200
        assert result["action"] == "acquired"
        assert "acquire --shape cpu-highram --create --hours 2 --via panel --caller panel" in ui.invocations()
        events = ui.outbox_events()
        assert len(events) == 1
        assert events[0]["kind"] == "lease-started"
        assert events[0]["seq"] == 1
        assert events[0]["detail"]["shape"] == "cpu-highram"
        assert events[0]["detail"]["hours"] == 2


def check_start_carries_panel_actor_claim():
    # Session shape gate: the server claims the panel actor in the
    # child env on every core call, so a panel start can ride the
    # core's bypass (env claim + --via panel together).
    with served() as ui:
        status, _result = ui.post("/api/lease/start", {"shape": "cpu", "hours": 1})
        assert status == 200
        assert "acquire --shape cpu --create --hours 1 --via panel --caller panel" in ui.invocations()
        assert "actor:panel" in ui.invocations()


def check_stop_grant_ungrant_flow_and_seqs():
    with served() as ui:
        status, result = ui.post("/api/lease/stop", {"session": "amber-otter-42"})
        assert status == 200 and result["action"] == "released"
        status, result = ui.post("/api/grant", {"hours": 4})
        assert status == 200 and result["action"] == "granted"
        status, result = ui.post("/api/ungrant", {"confirm": True})
        assert status == 200 and result["action"] == "grant-ended"

        invocations = ui.invocations()
        assert "release amber-otter-42" in invocations
        assert "grant --hours 4" in invocations
        assert "ungrant" in invocations

        events = ui.outbox_events()
        assert [e["kind"] for e in events] == ["lease-stopped", "grant-started", "grant-ended"]
        assert [e["seq"] for e in events] == [1, 2, 3]


def check_start_core_failure_appends_failed_event():
    with served({"STUB_LEASE_FAIL": "acquire"}) as server:
        status, _ = server.post("/api/lease/start", {"shape": "cpu-highram", "hours": 2})
        assert status == 502
        events = server.outbox_events()
        assert len(events) == 1
        assert events[0]["kind"] == "lease-start-failed"
        assert events[0]["detail"]["shape"] == "cpu-highram"


def check_start_requires_shape():
    with served() as ui:
        status, body = ui.post("/api/lease/start", {"hours": 2})
        assert status == 400
        assert ui.outbox_events() == []


def check_extend_lease_endpoint():
    with served() as ui:
        status, result = ui.post("/api/lease/extend", {"session": "amber-otter-42", "hours": 2})
        assert status == 200
        assert result["action"] == "extended"
        assert "extend amber-otter-42 --hours 2" in ui.invocations()
        events = ui.outbox_events()
        assert len(events) == 1
        assert events[0]["kind"] == "lease-extended"
        assert events[0]["detail"]["session"] == "amber-otter-42"
        assert events[0]["detail"]["hours"] == 2
        assert events[0]["detail"]["old_deadline"] == "2026-11-02T00:00:00+00:00"
        assert events[0]["detail"]["new_deadline"] == "2026-11-02T02:00:00+00:00"


def check_extend_grant_endpoint():
    with served() as ui:
        status, result = ui.post("/api/grant/extend", {"hours": 4})
        assert status == 200
        assert result["action"] == "grant-extended"
        assert "extend-grant --hours 4" in ui.invocations()
        events = ui.outbox_events()
        assert len(events) == 1
        assert events[0]["kind"] == "grant-extended"
        assert events[0]["detail"]["hours"] == 4
        assert events[0]["detail"]["old_until"] == "2026-11-02T00:00:00+00:00"
        assert events[0]["detail"]["new_until"] == "2026-11-02T04:00:00+00:00"


def check_extend_refusals_are_failures_with_events():
    """A core refusal (exit 1 + refusal action) is classified as a
    failure by is_success and lands in the outbox as the *-failed
    kind; the refusal body still passes through to the page so the
    reason surfaces."""
    with served({"STUB_EXTEND_REFUSE": "1"}) as server:
        status, result = server.post("/api/lease/extend", {"session": "amber-otter-42", "hours": 2})
        assert status == 200
        assert result["action"] == "refused-budget"
        status, result = server.post("/api/grant/extend", {"hours": 2})
        assert status == 200
        assert result["action"] == "grant-inactive"
        assert [e["kind"] for e in server.outbox_events()] == ["lease-extend-failed", "grant-extend-failed"]


def check_extend_validation():
    with served() as ui:
        assert ui.post("/api/lease/extend", {"hours": 2})[0] == 400
        assert ui.post("/api/lease/extend", {"session": "amber-otter-42"})[0] == 400
        assert ui.post("/api/lease/extend", {"session": "amber-otter-42", "hours": -1})[0] == 400
        assert ui.post("/api/grant/extend", {})[0] == 400
        assert ui.post("/api/grant/extend", {"hours": 0})[0] == 400
        assert ui.invocations() == []
        assert ui.outbox_events() == []


def check_server_restart_spawns_ui_sh_detached():
    """POST /api/server/restart answers immediately with
    restart-requested and spawns `ui.sh restart` detached (via the
    VENUE_LEASE_UI_SH override); the answering server itself is not
    blocked or stopped by the spawn."""
    scratch = Path(tempfile.mkdtemp(prefix="ui-actions-smoke-"))
    sh_log = scratch / "ui-sh.log"
    stub_sh = scratch / "stub_ui.sh"
    stub_sh.write_text(f'#!/usr/bin/env bash\necho "$@" >> "{sh_log}"\n')
    stub_sh.chmod(0o755)
    server = UiServer(scratch, extra_env={"VENUE_LEASE_UI_SH": str(stub_sh)})
    try:
        status, result = server.post("/api/server/restart", {})
        assert status == 200
        assert result == {"action": "restart-requested"}
        # the detached spawn lands without the request waiting on it
        deadline = time.time() + 5
        while time.time() < deadline:
            if sh_log.exists() and "restart" in sh_log.read_text():
                break
            time.sleep(0.1)
        assert sh_log.exists() and sh_log.read_text().splitlines() == ["restart"]
        # and this server is still alive and serving afterwards
        data = server.get_json("/api/state")
        assert data["records"][0]["session"] == "amber-otter-42"
        # a restart is not a lease event: nothing enters the outbox
        assert server.outbox_events() == []
    finally:
        server.close()


def check_budget_caps_endpoint():
    with served() as ui:
        status, data = ui.post("/api/config/budget", {"daily_cu_budget": 25, "monthly_cu_budget": None})
        assert status == 200
        assert data["action"] == "caps-updated"
        assert data["caps"] == {"daily": 25, "monthly": None, "standing_daily": 2.0}
        assert data["previous"]["daily"] == 10
        assert "budget-caps --daily 25 --monthly none" in ui.invocations()
        events = ui.outbox_events()
        assert [e["kind"] for e in events] == ["budget-caps-changed"]
        assert events[0]["detail"]["caps"]["daily"] == 25


def check_budget_caps_endpoint_rejects_bad_bodies():
    with served() as ui:
        for payload in ({}, {"unknown_cap": 5}, {"daily_cu_budget": -1}, {"daily_cu_budget": "10"}, {"daily_cu_budget": True}):
            status, _ = ui.post("/api/config/budget", payload)
            assert status == 400, payload
        assert ui.invocations() == []  # nothing reached the core
        assert ui.outbox_events() == []


def check_budget_caps_core_refusal_is_a_400():
    with served({"STUB_CAPS_INVALID": "1"}) as server:
        status, data = server.post("/api/config/budget", {"daily_cu_budget": 5})
        assert status == 400
        assert data["action"] == "caps-invalid"
        assert server.outbox_events() == []


def check_access_release_endpoint_and_outbox():
    """The one-tap release routes through the core verb; a
    released session lands in the outbox, a record-backed one is
    refused with the core's answer."""
    with served() as ui:
        status, result = ui.post("/api/access/release", {"session": "stray-1"})
        assert status == 200 and result["action"] == "session-released"
        assert "release-session stray-1" in ui.invocations()
        events = ui.outbox_events()
        assert [e["kind"] for e in events] == ["session-released"]
        assert events[0]["detail"]["session"] == "stray-1"
        status, result = ui.post("/api/access/release", {"session": "recorded-session"})
        assert status == 409 and result["action"] == "session-has-record"
        status, _ = ui.post("/api/access/release", {})
        assert status == 400


def check_access_release_endpoint_invokes_core():
    with served() as ui:
        status, data = ui.post("/api/access/release", {"endpoint": "m-hm-fake-endpoint"})
        assert status == 200 and data["action"] == "session-released"
        assert "release-session --endpoint m-hm-fake-endpoint" in ui.invocations()
        events = [e for e in ui.outbox_events() if e["kind"] == "session-released"]
        assert len(events) == 1 and events[0]["detail"]["session"] == "m-hm-fake-endpoint"


def check_access_release_endpoint_refusal_is_409():
    with served() as ui:
        status, data = ui.post("/api/access/release", {"endpoint": "recorded-endpoint"})
        assert status == 409 and data["action"] == "session-has-record"


def check_access_release_endpoint_validation():
    with served() as ui:
        status, _ = ui.post("/api/access/release", {"session": "stray-fox-7", "endpoint": "m-hm-fake-endpoint"})
        assert status == 400
        status, _ = ui.post("/api/access/release", {"endpoint": ""})
        assert status == 400
        assert not any(line.startswith("release-session ") for line in ui.invocations())


def check_adopt_endpoint_invokes_core_and_appends_event():
    with served() as ui:
        status, data = ui.post("/api/lease/adopt", {"session": "stray-fox-7"})
        assert status == 200 and data["action"] == "adopted"
        assert "adopt stray-fox-7 --caller panel" in ui.invocations()
        events = [e for e in ui.outbox_events() if e["kind"] == "lease-adopted"]
        assert len(events) == 1 and events[0]["detail"]["session"] == "stray-fox-7"


def check_adopt_by_endpoint_event_subject_is_the_minted_name():
    with served() as ui:
        status, data = ui.post("/api/lease/adopt", {"endpoint": "m-hm-fake-endpoint"})
        assert status == 200 and data["action"] == "adopted"
        assert "adopt --endpoint m-hm-fake-endpoint --caller panel" in ui.invocations()
        events = [e for e in ui.outbox_events() if e["kind"] == "lease-adopted"]
        assert len(events) == 1 and events[0]["detail"]["session"] == "minted-name-1"


def check_adopt_endpoint_forwards_deadline_and_shape():
    with served() as ui:
        status, _ = ui.post("/api/lease/adopt", {"session": "stray-fox-7", "deadline": "2026-11-09T00:00:00+00:00", "shape": "cpu-highram"})
        assert status == 200
        assert "adopt stray-fox-7 --deadline 2026-11-09T00:00:00+00:00 --shape cpu-highram --caller panel" in ui.invocations()


def check_adopt_endpoint_refusal_is_409_with_event():
    with served({"STUB_ADOPT_REFUSE": "1"}) as server:
        status, data = server.post("/api/lease/adopt", {"session": "stray-fox-7"})
        assert status == 409 and data["action"] == "adopt-deadline-past"
        events = [e for e in server.outbox_events() if e["kind"] == "lease-adopt-failed"]
        assert len(events) == 1 and events[0]["detail"]["session"] == "stray-fox-7"


def check_adopt_endpoint_core_failure_is_502():
    with served({"STUB_LEASE_FAIL": "adopt"}) as server:
        status, _ = server.post("/api/lease/adopt", {"session": "stray-fox-7"})
        assert status == 502


def check_adopt_endpoint_validation():
    with served() as ui:
        status, _ = ui.post("/api/lease/adopt", {})
        assert status == 400
        status, _ = ui.post("/api/lease/adopt", {"session": "stray-fox-7", "deadline": "not-a-date"})
        assert status == 400
        status, _ = ui.post("/api/lease/adopt", {"session": "stray-fox-7", "hours": -1})
        assert status == 400
        status, _ = ui.post("/api/lease/adopt", {"session": "stray-fox-7", "deadline": "2026-11-09T00:00:00+00:00", "hours": 3})
        assert status == 400
        assert not any(line.startswith("adopt ") for line in ui.invocations())


def check_shorten_endpoint_invokes_core_and_appends_event():
    with served() as ui:
        status, data = ui.post("/api/lease/shorten", {"session": "amber-otter-42", "hours": 2})
        assert status == 200 and data["action"] == "shortened"
        assert "shorten amber-otter-42 --hours 2 --caller panel" in ui.invocations()
        events = [e for e in ui.outbox_events() if e["kind"] == "lease-shortened"]
        assert len(events) == 1 and events[0]["detail"]["session"] == "amber-otter-42"


def check_shorten_endpoint_refusal_is_409_with_event():
    with served({"STUB_SHORTEN_REFUSE": "1"}) as server:
        status, data = server.post("/api/lease/shorten", {"session": "amber-otter-42", "hours": 2})
        assert status == 409 and data["action"] == "shorten-not-earlier"
        events = [e for e in server.outbox_events() if e["kind"] == "lease-shorten-failed"]
        assert len(events) == 1 and events[0]["detail"]["session"] == "amber-otter-42"


def check_shorten_endpoint_core_failure_is_502():
    with served({"STUB_LEASE_FAIL": "shorten"}) as server:
        status, _ = server.post("/api/lease/shorten", {"session": "amber-otter-42", "hours": 2})
        assert status == 502


def check_shorten_endpoint_validation():
    with served() as ui:
        status, _ = ui.post("/api/lease/shorten", {})
        assert status == 400
        status, _ = ui.post("/api/lease/shorten", {"session": "amber-otter-42"})
        assert status == 400
        status, _ = ui.post("/api/lease/shorten", {"session": "amber-otter-42", "deadline": "2026-11-09T00:00:00+00:00", "hours": 2})
        assert status == 400
        status, _ = ui.post("/api/lease/shorten", {"session": "amber-otter-42", "hours": -1})
        assert status == 400
        status, _ = ui.post("/api/lease/shorten", {"session": "amber-otter-42", "deadline": "not-a-date"})
        assert status == 400
        assert not any(line.startswith("shorten ") for line in ui.invocations())


CHECKS = [
    ("grant_passes_burst_shape", check_grant_passes_burst_shape),
    ("start_invokes_acquire_and_appends_event", check_start_invokes_acquire_and_appends_event),
    ("start_carries_panel_actor_claim", check_start_carries_panel_actor_claim),
    ("stop_grant_ungrant_flow_and_seqs", check_stop_grant_ungrant_flow_and_seqs),
    ("start_core_failure_appends_failed_event", check_start_core_failure_appends_failed_event),
    ("start_requires_shape", check_start_requires_shape),
    ("extend_lease_endpoint_invokes_core_and_appends_event", check_extend_lease_endpoint),
    ("extend_grant_endpoint_invokes_core_and_appends_event", check_extend_grant_endpoint),
    ("extend_refusals_are_failures_with_events", check_extend_refusals_are_failures_with_events),
    ("extend_validation", check_extend_validation),
    ("server_restart_spawns_ui_sh_detached", check_server_restart_spawns_ui_sh_detached),
    ("budget_caps_endpoint_invokes_core_and_appends_event", check_budget_caps_endpoint),
    ("budget_caps_endpoint_rejects_bad_bodies", check_budget_caps_endpoint_rejects_bad_bodies),
    ("budget_caps_core_refusal_is_a_400", check_budget_caps_core_refusal_is_a_400),
    ("access_release_endpoint_and_outbox", check_access_release_endpoint_and_outbox),
    ("access_release_endpoint_invokes_core_and_appends_event", check_access_release_endpoint_invokes_core),
    ("access_release_endpoint_refusal_is_409", check_access_release_endpoint_refusal_is_409),
    ("access_release_endpoint_validation", check_access_release_endpoint_validation),
    ("adopt_endpoint_invokes_core_and_appends_event", check_adopt_endpoint_invokes_core_and_appends_event),
    ("adopt_by_endpoint_event_subject_is_the_minted_name", check_adopt_by_endpoint_event_subject_is_the_minted_name),
    ("adopt_endpoint_forwards_deadline_and_shape", check_adopt_endpoint_forwards_deadline_and_shape),
    ("adopt_endpoint_refusal_is_409_with_event", check_adopt_endpoint_refusal_is_409_with_event),
    ("adopt_endpoint_core_failure_is_502", check_adopt_endpoint_core_failure_is_502),
    ("adopt_endpoint_validation", check_adopt_endpoint_validation),
    ("shorten_endpoint_invokes_core_and_appends_event", check_shorten_endpoint_invokes_core_and_appends_event),
    ("shorten_endpoint_refusal_is_409_with_event", check_shorten_endpoint_refusal_is_409_with_event),
    ("shorten_endpoint_core_failure_is_502", check_shorten_endpoint_core_failure_is_502),
    ("shorten_endpoint_validation", check_shorten_endpoint_validation),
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

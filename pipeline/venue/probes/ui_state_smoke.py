"""Smoke: the lease UI server serves the state contract
against a stub lease CLI (index, theme, state portions,
specs, envelope, claims, channel verdict, orphan and
listener portions, per-portion failure isolation)."""

import contextlib
import sys
import tempfile
import urllib.error
from pathlib import Path

VENUE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(VENUE.parent))
sys.path.insert(0, str(VENUE / "tests" / "fixtures"))
sys.path.insert(0, str(VENUE / "tests" / "ui"))
import repo_fixture  # noqa: E402
from ui_harness import UiServer  # noqa: E402


@contextlib.contextmanager
def served(extra_env=None):
    scratch = Path(tempfile.mkdtemp(prefix="ui-state-smoke-"))
    server = UiServer(scratch, extra_env=extra_env)
    try:
        yield server
    finally:
        server.close()


def check_index_and_theme_served():
    with served() as ui:
        status, body = ui.get("/")
        assert status == 200
        assert "Colab Lease" in body
        assert "/static/theme.css" in body
        status, css = ui.get("/static/theme.css")
        assert status == 200
        assert "--ui-accent" in css  # workbench token, mirrored


def check_state_passes_core_json_through():
    with served() as ui:
        data = ui.get_json("/api/state")
        assert data["records"][0]["session"] == "amber-otter-42"
        assert data["records"][0]["record"]["session"] == "amber-otter-42"
        assert data["records"][0]["record"]["shape"] == "cpu-highram"
        assert data["records"][0]["action"] == "active"
        assert data["grant"] is None
        assert data["budget"]["balance"] == 571.7
        # The caps are the fixture repo's authored panel settings
        # (tests/fixtures/repo_fixture.py), compared against the
        # fixture constants, never the operator's live config.
        assert data["caps"]["daily_cu_budget"] == repo_fixture.FIXTURE_DAILY_CAP
        assert data["caps"]["monthly_cu_budget"] == repo_fixture.FIXTURE_MONTHLY_CAP
        assert "state" in ui.invocations()


def check_state_part_endpoints_serve_their_slice():
    """Progressive loading: each portion endpoint invokes only its
    own core portion and returns only its slice (plus the repo-file
    config on the portions whose sections render it)."""
    with served() as ui:
        records = ui.get_json("/api/state/records")
        assert records["records"][0]["session"] == "amber-otter-42"
        assert "budget" not in records and "specs" not in records

        specs = ui.get_json("/api/state/specs")
        assert {s["id"] for s in specs["specs"]} == {"cpu-highram", "cpu", "t4"}
        assert "profiles" not in specs
        assert "caps" in specs

        budget = ui.get_json("/api/state/budget")
        assert budget["budget"]["balance"] == 571.7
        assert "caps" in budget and "profiles" not in budget

        grant = ui.get_json("/api/state/grant")
        assert grant["grant"] is None and grant["envelope"] is None

        meta = ui.get_json("/api/state/meta")
        assert meta["bridge"] is None
        assert meta["stackdump_last_at"] is None

        invocations = ui.invocations()
        for part in ("records", "specs", "budget", "grant", "meta"):
            assert f"state --part {part}" in invocations
        assert "state" not in invocations  # the composed read was never used


def check_state_payloads_carry_stackdump_last_at():
    """stackdump-contract: v1, clause 6: every state response
    reports the last dump's timestamp (one field, no content);
    the harness runs with the watchdog disabled, so it is null."""
    with served() as ui:
        data = ui.get_json("/api/state")
        assert data["stackdump_last_at"] is None
        records = ui.get_json("/api/state/records")
        assert records["stackdump_last_at"] is None


def check_state_part_failure_is_isolated():
    """One portion's core failure 502s only its own endpoint."""
    with served({"STUB_LEASE_FAIL": "state:records"}) as server:
        try:
            server.get("/api/state/records")
            raise AssertionError("records endpoint should have failed")
        except urllib.error.HTTPError as err:
            assert err.code == 502
        budget = server.get_json("/api/state/budget")
        assert budget["budget"]["balance"] == 571.7


def check_frontend_loads_state_in_portions():
    """The panel never makes the composed read: app.js polls the
    portion endpoints, and every section carries its own load-state
    line in the served page."""
    with served() as ui:
        _, js = ui.get("/static/app.js")
        for part in ("records", "specs", "budget", "grant", "orphans"):
            assert f"/api/state/{part}" in js
        assert 'api("/api/state")' not in js
        _, html = ui.get("/")
        for part in ("records", "specs", "budget", "grant", "orphans", "logs"):
            assert f'data-part-status="{part}"' in html


def check_state_serves_specs_including_null_rate():
    with served() as ui:
        data = ui.get_json("/api/state")
        specs = {s["id"]: s for s in data["specs"]}
        assert set(specs) == {"cpu-highram", "cpu", "t4"}
        assert specs["cpu-highram"]["rate_cu_per_hour"] == 0.26
        assert specs["cpu-highram"]["high_mem"] is True
        assert specs["t4"]["gpu"] == "T4"
        # the null-rate entry is what drives the UI's "Cost unconfirmed"
        assert specs["t4"]["rate_cu_per_hour"] is None
        # every spec carries its catalog label
        assert specs["cpu-highram"]["label"] == "High-RAM CPU"
        assert specs["cpu"]["label"] == "Standard CPU"
        assert specs["t4"]["label"] == "T4 GPU"


def check_envelope_state_passes_through():
    """With a grant active the core serves an envelope block (scope,
    snapshot caps, attributed leases); the server passes it through
    untouched for the grant card to render."""
    with served({"STUB_GRANT": "1"}) as server:
        data = server.get_json("/api/state")
        env = data["envelope"]
        assert env["id"] == "2026-11-01T00:00:00+00:00"
        assert env["caps"] == {"daily": 10, "monthly": 100, "standing_daily": 2.0}
        assert env["scope"]["shapes"] == ["cpu", "cpu-highram"]
        assert env["records"][0]["session"] == "amber-otter-42"
        assert env["records"][0]["caller"] == "alpha-lane"
        assert data["grant"]["scope"]["caps"]["daily"] == 10


def check_records_serve_the_sync_claim():
    """The records portion carries each lease's live sync claim;
    the server passes it through untouched, and the lease card
    renders the holder and expiry from the served field."""
    with served({"STUB_SYNC_CLAIM": "1"}) as server:
        data = server.get_json("/api/state")
        entry = data["records"][0]
        assert entry["sync_claim"]["caller"] == "alpha"
        assert entry["sync_claim"]["expires_at"] == "2099-01-01T01:00:00+00:00"
    js = (VENUE / "ui" / "static" / "app.js").read_text()
    assert "entry.sync_claim" in js and "Sync claim" in js


def check_records_carry_the_channel_verdict():
    """The channel verdict rides the records portion: a
    live-looking record whose census channel keeps failing
    serves suspect where consumers steer (dead channel)."""
    with served() as ui:
        data = ui.get_json("/api/state/records")
        by_session = {e["session"]: e for e in data["records"]}
        channel = by_session["amber-otter-42"]["channel"]
        assert channel["verdict"] == "suspect" and channel["consecutive_failures"] == 3
        full = ui.get_json("/api/state")
        assert {e["session"]: e for e in full["records"]}["amber-otter-42"]["channel"] == channel


def check_state_orphans_part_served():
    with served() as ui:
        data = ui.get_json("/api/state/orphans")
        assert [o["session"] for o in data["orphans"]] == ["stray-fox-7"]
        assert data["orphans"][0]["derived_deadline"] == "2026-11-09T00:00:00+00:00"
        assert data["orphans"][0]["deadline_source"] == "renewal-config"
        assert "state --part orphans" in ui.invocations()


def check_state_listeners_part_served():
    """The listener census rides its own portion, keyed by
    session, suspects derived by the core."""
    with served() as ui:
        data = ui.get_json("/api/state/listeners")
        census = data["listeners"]["amber-otter-42"]
        assert census["listeners"][0]["port"] == 3273
        assert census["listeners"][0]["suspect"] == ["deleted-cwd", "predates-lease"]
        assert "state --part listeners" in ui.invocations()


def check_state_orphans_failure_is_isolated():
    with served({"STUB_LEASE_FAIL": "state:orphans"}) as server:
        try:
            server.get("/api/state/orphans")
            raise AssertionError("orphans endpoint should have failed")
        except urllib.error.HTTPError as err:
            assert err.code == 502
        budget = server.get_json("/api/state/budget")
        assert budget["budget"]["balance"] == 571.7


def check_frontend_polls_orphans_portion_and_loads_module():
    """The orphan census reaches the page as its own state portion
    and its renderer ships as a sibling module: app.js polls the
    portion, index.html carries the section and loads orphans.js."""
    with served() as ui:
        _, js = ui.get("/static/app.js")
        assert "/api/state/orphans" in js
        _, html = ui.get("/")
        assert 'id="slot-orphans"' in html
        assert 'id="orphan-cards"' in html
        assert "/static/orphans.js" in html


CHECKS = [
    ("index_and_theme_served", check_index_and_theme_served),
    ("state_passes_core_json_through", check_state_passes_core_json_through),
    ("state_part_endpoints_serve_their_slice", check_state_part_endpoints_serve_their_slice),
    ("state_payloads_carry_stackdump_last_at", check_state_payloads_carry_stackdump_last_at),
    ("state_part_failure_is_isolated", check_state_part_failure_is_isolated),
    ("frontend_loads_state_in_portions", check_frontend_loads_state_in_portions),
    ("state_serves_specs_including_null_rate", check_state_serves_specs_including_null_rate),
    ("envelope_state_passes_through", check_envelope_state_passes_through),
    ("records_serve_the_sync_claim_and_the_card_renders_it", check_records_serve_the_sync_claim),
    ("records_carry_the_channel_verdict", check_records_carry_the_channel_verdict),
    ("state_orphans_part_served", check_state_orphans_part_served),
    ("state_listeners_part_served", check_state_listeners_part_served),
    ("state_orphans_failure_is_isolated", check_state_orphans_failure_is_isolated),
    ("frontend_polls_orphans_portion_and_loads_module", check_frontend_polls_orphans_portion_and_loads_module),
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

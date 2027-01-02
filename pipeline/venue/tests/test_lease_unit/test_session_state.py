"""Lease unit tests: session_state under the census contract:
only the CLI census file is read — missing is unknown, damaged
is unknown, a carried name alive, otherwise absent; no retries."""

from unit_harness import (  # noqa: F401
    cp,
    damage_census,
    gate_permissive,
    lease,
    plant_census,
    remove_census,
    repo,
)


def _never_called(*a, **k):
    raise AssertionError("session_state must not dial the CLI callable")


def test_session_state_alive_when_census_carries_the_name(repo):
    plant_census(["lilac-reef-93", "other-1"])
    diag = {}
    assert lease.session_state(_never_called, "lilac-reef-93", diag) == "alive"
    assert diag == {"attempts": 1}


def test_session_state_absent_when_readable_census_lacks_the_name(repo):
    plant_census(["other-1"])
    diag = {}
    assert lease.session_state(_never_called, "lilac-reef-93", diag) == "absent"
    assert diag == {"attempts": 1}


def test_session_state_absent_on_a_readable_empty_census(repo):
    plant_census(())
    diag = {}
    assert lease.session_state(_never_called, "lilac-reef-93", diag) == "absent"
    assert diag == {"attempts": 1}


def test_session_state_unknown_when_census_is_missing(repo):
    remove_census()
    diag = {}
    assert lease.session_state(_never_called, "lilac-reef-93", diag) == "unknown"
    assert diag == {"attempts": 1, "read_error": "census-unreadable"}


def test_session_state_unknown_when_census_is_damaged(repo):
    damage_census()
    diag = {}
    assert lease.session_state(_never_called, "lilac-reef-93", diag) == "unknown"
    assert diag == {"attempts": 1, "read_error": "binding-damaged"}


def test_session_state_unknown_when_census_is_not_a_map(repo):
    damage_census(content=b'["lilac-reef-93"]')
    diag = {}
    assert lease.session_state(_never_called, "lilac-reef-93", diag) == "unknown"
    assert diag == {"attempts": 1, "read_error": "binding-damaged"}

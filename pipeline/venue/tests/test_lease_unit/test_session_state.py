"""Lease unit tests: session_state classification under the
census contract (venue-refresh Step 16).

session_state dials nothing and consults no assignments face:
it reads the CLI census file ($HOME/.config/colab-cli/
sessions.json) through cli_lifecycle.census_names(). A missing
census is "unknown" (read_error "census-unreadable"); a present
but empty, unparseable, or non-map census is "unknown"
(read_error "binding-damaged"); a name carried by a readable
census is "alive"; a readable census without the name is
"absent". There are no retries by design: a local state read
has no channel to retry against, so every verdict carries
diag attempts == 1. The stub colab callable is never invoked.
"""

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

"""Staffing actuation tests (supervision plan Step 3):
the tick actuates the Step 2 defect rows — a steer
to the owning coordinator, re-posted on the registry
reminder cadence until a later measure clears the
row, escalating to main past the registry escalation
bound. Steers are app-issued records in the attention
store (the actuation ledgers; attention fold A2 —
no send is minted, the entry carries the steer's
handle, target, and text), visible in the app. The hard-stop floor is structural: only
the two measure kinds actuate, and a row naming a
hard-stop class never does. The specimen state is
the Step 2 recorded window: 14:00Z reads a serial
defect (one family on one session, the other idle).
"""

import copy
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from attention.infra import store as store_mod  # noqa: E402
from attention.services.measure import (  # noqa: E402
    continuation,
    registry,
    staffing,
    venue,
)
from attention.settings import Settings  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "venue-results"
CALM = "quiet-ridge-11"
SCARLET = "amber-cliff-23"
BUNDLE = "2026-11-19-supervision-reminders"


def at(hour, minute=0):
    return datetime(2026, 8, 6, hour, minute, tzinfo=UTC)


def settings():
    return Settings(run_records_dir=FIXTURES / "detached")


def specimen_records(now):
    records = venue.read_run_store(FIXTURES / "runs", now)
    declarations = registry.active_declarations()
    return [
        r
        for r in records
        if venue.attribute_slug(r["caller"], declarations) == "specimen"
    ]


def defect_state(now, frontier=None):
    """The served-view state at a defect instant: the
    14:00Z specimen (one family on one session,
    the other idle) with the program's open work armed."""
    facts = venue.families_at(specimen_records(now), now, 30)
    armed = [
        {
            "project": "specimen-repo",
            "todo": todo,
            "row": {
                "project": "specimen-repo",
                "programme": "specimen-repo",
                "todo": todo,
                "bundle": "2026-11-17-specimen-continuous-improvement",
                "status": "doing",
                "armed_at": (now - timedelta(minutes=5)).isoformat(),
                "cadence_minutes": 15,
            },
            "ingested_at": now,
        }
        for todo in ("ci-corefin-coci-build", "ci-research-discovery-lane")
    ]
    state = store_mod.empty_state()
    state["programmes"] = []
    state["armed_rows"] = armed
    state["capacity_snapshot"] = {
        "at": now,
        "sessions": [{"session": CALM}, {"session": SCARLET}],
        "session_runs": {CALM: 1, SCARLET: 0},
        "idle_since": {SCARLET: now - timedelta(minutes=52)},
        "specs": [],
    }
    state["venue_snapshot"] = {
        "specimen": {"at": now, "jobs": len(specimen_records(now)), **facts}
    }
    if frontier is not None:
        state["frontier_snapshot"] = {BUNDLE: frontier}
    return state


def frontier_entry(slug, project="specimen-viewer"):
    return {
        "bundle": BUNDLE,
        "project": project,
        "slug": slug,
        "at": at(14),
        "expected": ["lane-a", "lane-b"],
        "actual": ["lane-a"],
        "missing": ["lane-b"],
        "serial_excluded": ["shared-step"],
    }


def _refresh_capacity(state, now):
    """The live capacity loop re-collects on its own
    cadence, so a tick minutes later reads a fresh
    snapshot: advance the frozen fixture snapshot's
    stamp to the tick, keeping the specimen facts.
    Without this the 15-minute staleness bound
    drops the serial row from the view and the
    ledger clears — the measure's own semantics,
    not the actuation's."""
    state["capacity_snapshot"]["at"] = now
    for facts in (state.get("venue_snapshot") or {}).values():
        facts["at"] = now


def staffing_steers(state):
    """The staffing ledger's entries, in insertion
    order: one entry per standing row, its `pings`
    counting the steers posted for it, its `text`
    the latest steer's summary + detail."""
    steers = []
    for entry in (state.get(continuation.STAFFING_LEDGER) or {}).values():
        entry = dict(entry)
        entry["text"] = "%s %s" % (
            entry.get("summary") or "", entry.get("detail") or "")
        steers.append(entry)
    return steers


def packet_unlanded(slug):
    """The registry contract with the segment
    packet marker unlanded: the contract as it
    stood in the recorded specimen window, before
    the packet landing flipped the marker by
    amendment. The window is measured under the
    contract as it stood in the window; the live
    seed now carries the flip."""
    contract = _REAL_CONTRACT_FOR(slug)
    if contract:
        for entry in contract.get("staffable_queue") or []:
            if entry["key"] == "specimen-packet-landing":
                entry["landed"] = False
    return contract


class StaffingActuationTests(unittest.TestCase):
    def test_defect_posts_exactly_one_steer_per_tick(self):
        state = defect_state(at(14))
        self.assertTrue(continuation.run_staffing_pass(state, settings(), at(14)))
        steers = staffing_steers(state)
        self.assertEqual(len(steers), 1)
        steer = steers[0]
        self.assertEqual(steer["handle"], "@specimen-field")
        self.assertEqual(steer["target"], "@specimen-field")
        self.assertIn("cobalt", steer["text"])
        self.assertIn("amber-cliff-23", steer["text"])
        # A second pass on the same tick posts no twin.
        self.assertFalse(continuation.run_staffing_pass(state, settings(), at(14)))
        self.assertEqual(len(staffing_steers(state)), 1)
        self.assertEqual(staffing_steers(state)[0]["pings"], 1)

    def test_repost_after_reminder_cadence_not_before(self):
        # The field contract's reminder cadence is 30m.
        state = defect_state(at(14))
        continuation.run_staffing_pass(state, settings(), at(14))
        _refresh_capacity(state, at(14, 15))
        self.assertFalse(
            continuation.run_staffing_pass(state, settings(), at(14, 15))
        )
        self.assertEqual(staffing_steers(state)[0]["pings"], 1)
        _refresh_capacity(state, at(14, 31))
        self.assertTrue(
            continuation.run_staffing_pass(state, settings(), at(14, 31))
        )
        self.assertEqual(staffing_steers(state)[0]["pings"], 2)

    def test_cleared_measure_stops_reposts(self):
        state = defect_state(at(14))
        continuation.run_staffing_pass(state, settings(), at(14))
        self.assertEqual(len(staffing_steers(state)), 1)
        # The 11:00Z specimen reads staffed on the
        # count bands as first seeded, and the queue
        # stands nothing due there either, under the
        # contract as it stood in the window — its
        # staffable-now work was staffed and pruned
        # by amendment, and the one remaining item
        # was gated on the packet marker, which stood
        # unlanded at that instant (the flip came
        # later, by amendment, when the packet
        # landed). Under the cured floor (8 distinct
        # register families in active work) the
        # specimen's five families no longer clear
        # the measure, so the clearing state tops the
        # snapshot up to the floor with three further
        # families in flight — the measure clears:
        # the row is gone, the ledger entry leaves
        # with it, and no further steer posts (the
        # pass still reports the ledger clear as a
        # change).
        staffed = defect_state(at(11))
        families = staffed["venue_snapshot"]["specimen"]["families"]
        for name in ("fam-a", "fam-b", "fam-c"):
            families[name] = {"sessions": [CALM], "runs": 1, "child_runs": 1}
        state["venue_snapshot"] = staffed["venue_snapshot"]
        state["capacity_snapshot"] = staffed["capacity_snapshot"]
        with mock.patch.object(
            registry, "staffing_contract_for", packet_unlanded
        ):
            cleared = continuation.run_staffing_pass(state, settings(), at(11))
        self.assertTrue(cleared)
        self.assertEqual(state.get(continuation.STAFFING_LEDGER), {})

    def test_escalation_at_the_bound_not_before(self):
        # The field registry bound is 1h past first sight.
        state = defect_state(at(14))
        continuation.run_staffing_pass(state, settings(), at(14))
        _refresh_capacity(state, at(14, 31))
        continuation.run_staffing_pass(state, settings(), at(14, 31))
        steers = staffing_steers(state)
        self.assertEqual(len(steers), 1)
        self.assertEqual(steers[0]["pings"], 2)
        self.assertEqual(steers[0]["target"], "@specimen-field")
        self.assertFalse(steers[0]["escalated"])
        self.assertNotIn("escalated", steers[0]["text"])
        _refresh_capacity(state, at(15, 1))
        continuation.run_staffing_pass(state, settings(), at(15, 1))
        steers = staffing_steers(state)
        self.assertEqual(len(steers), 1)
        escalated = steers[0]
        self.assertEqual(escalated["pings"], 3)
        self.assertTrue(escalated["escalated"])
        self.assertEqual(escalated["target"], "main")
        self.assertIn("escalated to main", escalated["text"])
        self.assertIn("@specimen-field has not responded", escalated["text"])

    def test_frontier_shortfall_steers_naming_prerequisite_due(self):
        state = defect_state(at(14), frontier=frontier_entry("specimen"))
        continuation.run_staffing_pass(state, settings(), at(14))
        steers = staffing_steers(state)
        # One steer per standing row: the serial row and
        # the frontier row.
        self.assertEqual(len(steers), 2)
        frontier = [s for s in steers if "frontier shortfall" in s["text"]]
        self.assertEqual(len(frontier), 1)
        self.assertEqual(frontier[0]["handle"], "@specimen-field")
        self.assertIn(BUNDLE, frontier[0]["text"])
        self.assertIn("lane-b", frontier[0]["text"])

    def test_slug_null_frontier_steers_by_bundle_and_project(self):
        # The supervision bundle the frontier could not
        # attribute: the steer is addressed by the
        # bundle and project it carries — never dropped,
        # never an invented slug — and never escalates,
        # since no registry declaration names a
        # coordinator to hold to the bound.
        state = defect_state(at(14), frontier=frontier_entry(None))
        continuation.run_staffing_pass(state, settings(), at(14))
        steers = staffing_steers(state)
        frontier = [s for s in steers if "frontier shortfall" in s["text"]]
        self.assertEqual(len(frontier), 1)
        self.assertEqual(frontier[0]["handle"], "specimen-viewer")
        self.assertEqual(frontier[0]["target"], "specimen-viewer")
        self.assertIn(BUNDLE, frontier[0]["text"])
        self.assertNotIn("specimen-platform", frontier[0]["text"])
        # Past any bound, the row still never escalates:
        # no registry declaration names a coordinator to
        # hold to it; the re-post at the next cadence is
        # what the tick exercises.
        _refresh_capacity(state, at(16, 1))
        continuation.run_staffing_pass(state, settings(), at(16, 1))
        steers = staffing_steers(state)
        frontier = [s for s in steers if "frontier shortfall" in s["text"]]
        self.assertEqual(len(frontier), 1)
        self.assertEqual(frontier[0]["pings"], 2)
        self.assertTrue(all(s["target"] != "main" for s in frontier))

    def test_hard_stop_class_never_actuates(self):
        state = defect_state(at(14))
        view = staffing.build_staffing(state, settings(), at(14))
        serial = [
            r for r in view["rows"] if r["kind"] == "serial_staffing"
        ][0]
        poisoned = dict(
            serial, kind="permission_card", _key="permission_card:specimen"
        )
        with mock.patch.object(
            staffing, "build_staffing",
            return_value={"rows": [serial, poisoned]},
        ):
            changed = continuation.run_staffing_pass(
                state, settings(), at(14)
            )
        self.assertTrue(changed)
        steers = staffing_steers(state)
        self.assertEqual(len(steers), 1)
        self.assertEqual(steers[0]["handle"], "@specimen-field")

    def test_todo_route_targets_the_bundle(self):
        row = {
            "kind": "serial_staffing",
            "topic": "specimen",
            "handle": "@specimen-field",
            "handler_label": "Specimen — field extractor",
        }
        route = {"sender": "wb", "kind": "todo", "bundle": "b-1"}
        with mock.patch.object(
            registry, "coordinator_route_for", return_value=route
        ):
            handle, target = continuation._staffing_route(row, "specimen")
        self.assertEqual(handle, "@specimen-field")
        self.assertEqual(target, "b-1")

    def test_retired_handler_gets_no_steer(self):
        state = defect_state(at(14))
        state["handlers"] = [{"handle": "@specimen-field", "retired": True}]
        self.assertFalse(continuation.run_staffing_pass(state, settings(), at(14)))
        self.assertEqual(staffing_steers(state), [])

    def test_run_pass_actuates_the_staffing_leg(self):
        state = defect_state(at(14))
        self.assertTrue(continuation.run_pass(state, settings(), at(14)))
        self.assertEqual(len(staffing_steers(state)), 1)


# A synthetic queue in the commission's form, for
# the steer specimens: the seeded queue's only
# remaining work is gated on an unlanded marker,
# so the seed itself never reads due and cannot
# raise a commission — the steer form is proven
# against this fixture instead.
SYNTHETIC_QUEUE = [
    {
        "key": "trace-pricing",
        "label": "Trace pricing",
        "family": "tracefam",
        "staffable_when": None,
    },
    {
        "key": "register-close",
        "label": "Register close",
        "marker": True,
        "landed": False,
    },
    {
        "key": "reader-pricing",
        "label": "Reader pricing",
        "family": "readerfam",
        "staffable_when": "register-close",
    },
    {
        "key": "packet-landing",
        "label": "Packet landing",
        "marker": True,
        "landed": False,
    },
    {
        "key": "round-build",
        "label": "Round build",
        "family": "roundfam",
        "staffable_when": "packet-landing",
    },
]

_REAL_CONTRACT_FOR = registry.staffing_contract_for


def synthetic_queue_contract(slug):
    """The registry contract with its staffable
    queue swapped for the synthetic fixture."""
    contract = _REAL_CONTRACT_FOR(slug)
    if contract is not None:
        contract["staffable_queue"] = copy.deepcopy(SYNTHETIC_QUEUE)
    return contract


class CommissionSteerTests(unittest.TestCase):
    """The commission form (staffing-commission
    amendment): where the serial row carries due
    queue work, the steer's next act names it in
    queue order, with the gate clause for each item
    still gated on an unlanded marker; the clearing
    stays later-measure-only. The queue behind the
    row is the synthetic fixture above."""

    def test_serial_steer_carries_the_commission(self):
        state = defect_state(at(14))
        with mock.patch.object(
            registry, "staffing_contract_for", synthetic_queue_contract
        ):
            continuation.run_staffing_pass(state, settings(), at(14))
        steers = staffing_steers(state)
        self.assertEqual(len(steers), 1)
        text = steers[0]["text"]
        self.assertIn(
            "Staffing commission — staff: "
            "Trace pricing.",
            text,
        )
        self.assertIn(
            "Reader pricing staffs on "
            "Register close.",
            text,
        )
        self.assertIn(
            "Round build staffs on "
            "Packet landing.",
            text,
        )
        # The commission replaces the generic next act.
        self.assertNotIn("staff a second family", text)

    def test_commission_clears_only_on_a_staffing_measure(self):
        state = defect_state(at(14))
        with mock.patch.object(
            registry, "staffing_contract_for", synthetic_queue_contract
        ):
            continuation.run_staffing_pass(state, settings(), at(14))
            # Nothing but a later measure clears the row —
            # an acknowledgement never does: at the next
            # cadence the commission re-posts while the
            # queue work still stands unstaffed.
            _refresh_capacity(state, at(14, 31))
            self.assertTrue(
                continuation.run_staffing_pass(state, settings(), at(14, 31))
            )
            steers = staffing_steers(state)
            self.assertEqual(len(steers), 1)
            self.assertEqual(steers[0]["pings"], 2)
            self.assertIn("Staffing commission", steers[0]["text"])
            # The measure showing the due family in
            # flight, bands met, clears it: no third
            # steer, and the ledger entry leaves.
            staffed = defect_state(at(11))
            families = staffed["venue_snapshot"]["specimen"]["families"]
            families["tracefam"] = {"sessions": [CALM], "runs": 1, "child_runs": 1}
            # Topped up to the cured floor of 8: the
            # specimen's five families plus tracefam
            # read below the floor on their own.
            for name in ("fam-a", "fam-b"):
                families[name] = {"sessions": [CALM], "runs": 1, "child_runs": 1}
            state["venue_snapshot"] = staffed["venue_snapshot"]
            state["capacity_snapshot"] = staffed["capacity_snapshot"]
            self.assertTrue(continuation.run_staffing_pass(state, settings(), at(11)))
        self.assertEqual(state.get(continuation.STAFFING_LEDGER), {})

    def test_no_queue_keeps_the_generic_next_act(self):
        # A serial row with no queue behind it (the
        # frontier program shape) keeps the generic
        # next act byte-identical.
        row = {
            "kind": "serial_staffing",
            "topic": None,
            "handle": "@specimen-field",
            "handler_label": "Specimen — field extractor",
            "families": [{"name": "cobalt", "sessions": [CALM], "runs": 1}],
            "idle_sessions": [{"name": SCARLET, "idle_minutes": 52}],
            "conditions": ["fewer_than_min_families_in_flight"],
        }
        _summary, detail = continuation._serial_steer(row, None, False, None)
        self.assertIn(
            "Next act: staff distinct register families up to the "
            "contract's floor in active work, or verify family by "
            "family that no parallelizable work stands.",
            detail,
        )
        self.assertNotIn("Staffing commission", detail)


if __name__ == "__main__":
    unittest.main()

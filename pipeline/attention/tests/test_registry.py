"""Supervision registry pins (the platform supervision
plan, Step 1): every specimen program's configured
row loads and validates, a missing or invalid field
refuses loudly naming the field, the field program's
row reproduces the family-concurrency staffing
contract verbatim as data, the sweep's measure
classes are seeded per program, the coordinator
routes are wb-sent, and the drain tail carries the
standing defaults plus each program's baked-in
extras. Fixture data only — the specimen declarations
the harness seeds (tests/__init__), no live store or
workspace reads. The live rows are instance data in
an untracked config and are never pinned here.
"""

import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from attention.services.measure import registry  # noqa: E402

# The field program's staffing contract in its
# specimen form, written out here from the ruling's
# shape (the numeric floor of at least 8 distinct
# register families in active work at all times; the
# measure work-denominated — the expected count set
# by the register's staffable families, sessions
# capacity and never the denominator;
# one-deep-per-session while families wait a defect
# by definition): the configured row is checked
# against this source, not against itself. The
# specimen queue keeps the gated work item so the
# validation pins exercise that shape; family keys
# are the venue measure's workstream stems.
EXPECTED_SPECIMEN_CONTRACT = {
    "unit": "table_family",
    "evidence_window_minutes": 30,
    "min_families_in_flight": 8,
    "defect_conditions": [
        "fewer_than_min_families_in_flight",
        "one_deep_per_session_while_staffable_families_wait",
        "prerequisite_due_family_unstaffed",
    ],
    "delegate_counts_toward_concurrency": False,
    "no_parallel_work_claim": "void_unless_verified_family_by_family",
    "clearing": "later_measure_only",
    "non_response_after_consecutive_runs": 2,
    "reminder_cadence_minutes": 30,
    "staffable_queue": [
        {
            "key": "specimen-register-close",
            "label": "Specimen register close",
            "marker": True,
            "landed": False,
        },
        {
            "key": "specimen-packet-landing",
            "label": "Specimen packet landing (composed tree settles)",
            "marker": True,
            "landed": True,
        },
        {
            "key": "specimen-instrument-build",
            "label": "Specimen instrument build",
            "family": "specimenbuild",
            "staffable_when": "specimen-packet-landing",
        },
    ],
}

EXPECTED_SLUGS = {
    "specimen",
    "specimen-classifier",
    "specimen-tenant",
    "specimen-platform",
}


class SeedLoads(unittest.TestCase):
    def test_every_live_programme_row_loads(self):
        rows = registry.declarations()
        self.assertEqual({r["slug"] for r in rows}, EXPECTED_SLUGS)
        for row in rows:
            self.assertIs(registry.validate_declaration(row), row)

    def test_active_declarations_exclude_the_retired_row(self):
        active = {r["slug"] for r in registry.active_declarations()}
        self.assertEqual(
            active, {"specimen", "specimen-tenant", "specimen-platform"}
        )

    def test_returned_rows_are_copies(self):
        row = registry.for_slug("specimen")
        row["cadence_minutes"] = 999
        row["measure_classes"].append("register_seam")
        fresh = registry.for_slug("specimen")
        self.assertEqual(fresh["cadence_minutes"], 15)
        self.assertNotIn("register_seam", fresh["measure_classes"])


class LoudRefusal(unittest.TestCase):
    def _row(self):
        return copy.deepcopy(registry.for_slug("specimen-platform"))

    def test_each_missing_field_refuses_loudly(self):
        for field in registry.REQUIRED_FIELDS:
            row = self._row()
            del row[field]
            with self.assertRaises(registry.RegistryError) as caught:
                registry.validate_declaration(row)
            self.assertIn(field, str(caught.exception))

    def test_invalid_values_refuse(self):
        bad = {
            "venue": "moon",
            "cadence_minutes": 0,
            "escalation_hours": -1,
            "staffing_band": {"min": 12, "max": 10},
            "measure_classes": ["idle", "bogus"],
            "drain_tail": [],
            "retired": "no",
        }
        for field, value in bad.items():
            row = self._row()
            row[field] = value
            with self.assertRaises(registry.RegistryError) as caught:
                registry.validate_declaration(row)
            self.assertIn(field, str(caught.exception))

    def test_route_must_be_wb_sent(self):
        row = self._row()
        row["coordinator_route"] = {
            "sender": "cron",
            "kind": "chat",
            "handle": "@specimen-platform",
        }
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_declaration(row)
        self.assertIn("coordinator_route", str(caught.exception))

    def test_chat_route_requires_a_handle(self):
        row = self._row()
        row["coordinator_route"] = {"sender": "wb", "kind": "chat"}
        with self.assertRaises(registry.RegistryError):
            registry.validate_declaration(row)

    def test_todo_route_requires_a_bundle(self):
        row = self._row()
        row["coordinator_route"] = {"sender": "wb", "kind": "todo"}
        with self.assertRaises(registry.RegistryError):
            registry.validate_declaration(row)
        row["coordinator_route"] = {
            "sender": "wb",
            "kind": "todo",
            "bundle": "2026-11-19-supervision-reminders",
        }
        self.assertIs(registry.validate_declaration(row), row)


class SpecimenContract(unittest.TestCase):
    def test_field_row_reproduces_the_contract_verbatim(self):
        contract = registry.staffing_contract_for("specimen")
        self.assertEqual(contract, EXPECTED_SPECIMEN_CONTRACT)

    def test_no_other_programme_carries_a_staffing_contract(self):
        for slug in ("specimen-classifier", "specimen-tenant", "specimen-platform"):
            self.assertIsNone(registry.staffing_contract_for(slug))


class StaffableQueue(unittest.TestCase):
    def _row(self):
        return copy.deepcopy(registry.for_slug("specimen"))

    def _queue(self, row):
        return row["staffing_contract"]["staffable_queue"]

    def test_seeded_queue_loads_in_order(self):
        contract = registry.staffing_contract_for("specimen")
        queue = contract["staffable_queue"]
        # The specimen queue in full: the two
        # precondition markers and the instrument
        # build gated on the packet marker's landing.
        self.assertEqual(
            [entry["key"] for entry in queue],
            [
                "specimen-register-close",
                "specimen-packet-landing",
                "specimen-instrument-build",
            ],
        )
        markers = {e["key"]: e["landed"] for e in queue if e.get("marker")}
        self.assertEqual(
            markers,
            {"specimen-register-close": False, "specimen-packet-landing": True},
        )

    def test_valid_queue_amendments_load(self):
        row = self._row()
        queue = self._queue(row)
        queue[1]["landed"] = True
        del queue[0]
        self.assertIs(registry.validate_declaration(row), row)

    def test_duplicate_keys_refuse(self):
        row = self._row()
        self._queue(row).append(dict(self._queue(row)[0]))
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_declaration(row)
        self.assertIn("staffable_queue", str(caught.exception))

    def test_gate_naming_an_unknown_key_refuses(self):
        row = self._row()
        self._queue(row)[2]["staffable_when"] = "no-such-key"
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_declaration(row)
        self.assertIn("staffable_queue", str(caught.exception))
        self.assertIn("no-such-key", str(caught.exception))

    def test_work_item_without_a_family_refuses(self):
        row = self._row()
        del self._queue(row)[2]["family"]
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_declaration(row)
        self.assertIn("staffable_queue", str(caught.exception))

    def test_marker_carrying_a_family_refuses(self):
        row = self._row()
        self._queue(row)[1]["family"] = "segform"
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_declaration(row)
        self.assertIn("staffable_queue", str(caught.exception))

    def test_marker_carrying_a_gate_refuses(self):
        row = self._row()
        self._queue(row)[1]["staffable_when"] = None
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_declaration(row)
        self.assertIn("staffable_queue", str(caught.exception))

    def test_marker_without_a_landed_flag_refuses(self):
        row = self._row()
        del self._queue(row)[1]["landed"]
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_declaration(row)
        self.assertIn("staffable_queue", str(caught.exception))

    def test_queue_is_optional(self):
        row = self._row()
        del row["staffing_contract"]["staffable_queue"]
        self.assertIs(registry.validate_declaration(row), row)


class SweepClassesAndRoutes(unittest.TestCase):
    def test_sweep_measure_classes_seeded_per_programme(self):
        for slug in EXPECTED_SLUGS:
            classes = registry.measure_classes_for(slug)
            for core in ("idle", "serial", "stall", "orphan"):
                self.assertIn(core, classes, f"{slug} missing {core}")

    def test_terminal_class_is_enabled_for_every_active_programme(self):
        # The terminal-unconsumed class:
        # every active program declares it; the
        # retired row does not gain it retroactively.
        for row in registry.active_declarations():
            self.assertIn(
                "terminal",
                registry.measure_classes_for(row["slug"]),
                f"{row['slug']} missing terminal",
            )
        self.assertNotIn("terminal", registry.measure_classes_for("specimen-classifier"))

    def test_unlanded_class_is_enabled_for_every_active_programme(self):
        # The unlanded class: seeded with
        # the terminal declarers — every active
        # program declares it; the retired row does
        # not gain it retroactively.
        for row in registry.active_declarations():
            self.assertIn(
                "unlanded",
                registry.measure_classes_for(row["slug"]),
                f"{row['slug']} missing unlanded",
            )
        self.assertNotIn("unlanded", registry.measure_classes_for("specimen-classifier"))

    def test_caller_stems_are_declared_where_the_caller_is_not_the_slug(self):
        self.assertEqual(
            registry.for_slug("specimen-tenant").get("caller_stems"), ["speciment"]
        )
        self.assertEqual(
            registry.for_slug("specimen-platform").get("caller_stems"),
            ["specimenwork"],
        )
        bad = registry.for_slug("specimen-tenant")
        bad["caller_stems"] = "speciment"
        with self.assertRaises(registry.RegistryError):
            registry.validate_declaration(bad)

    def test_register_seam_is_the_tenants_alone(self):
        self.assertIn("register_seam", registry.measure_classes_for("specimen-tenant"))
        for slug in ("specimen", "specimen-classifier", "specimen-platform"):
            self.assertNotIn("register_seam", registry.measure_classes_for(slug))

    def test_coordinator_routes_are_wb_sent_chat_routes(self):
        for row in registry.declarations():
            route = registry.coordinator_route_for(row["slug"])
            self.assertEqual(route["sender"], "wb")
            self.assertEqual(route["kind"], "chat")
            self.assertIn(route["handle"], row["handles"])


class DrainTail(unittest.TestCase):
    def test_standing_defaults_seed_every_programme(self):
        default_keys = {item["key"] for item in registry.DEFAULT_DRAIN_TAIL}
        self.assertEqual(default_keys, {"consolidation", "doc-updates", "performance"})
        for slug in EXPECTED_SLUGS:
            keys = {item["key"] for item in registry.drain_tail_for(slug)}
            self.assertTrue(default_keys <= keys, slug)

    def test_tenants_baked_in_extra_is_declared(self):
        keys = {item["key"] for item in registry.drain_tail_for("specimen-tenant")}
        self.assertIn("specimen-debt-paydown", keys)
        for slug in ("specimen", "specimen-classifier", "specimen-platform"):
            keys = {item["key"] for item in registry.drain_tail_for(slug)}
            self.assertNotIn("specimen-debt-paydown", keys)


class Accessors(unittest.TestCase):
    def test_for_handle_prefers_the_active_programme(self):
        self.assertEqual(registry.for_handle("@specimen-field")["slug"], "specimen")
        self.assertEqual(
            registry.for_handle("@specimen-platform")["slug"], "specimen-platform"
        )
        self.assertIsNone(registry.for_handle("@nobody"))
        self.assertIsNone(registry.for_handle(None))

    def test_cadence_and_escalation_fall_back_to_the_default(self):
        self.assertEqual(registry.cadence_for("@specimen-platform", 99), 15)
        self.assertEqual(registry.cadence_for("@nobody", 99), 99)
        self.assertEqual(registry.escalation_for("@specimen-tenant", 7), 1)
        self.assertEqual(registry.escalation_for(None, 7), 7)

    def test_wb_projects_linkage(self):
        row = registry.for_slug("specimen")
        self.assertEqual(registry.wb_projects_for(row), ["specimen-repo"])
        # An undeclared list falls back to the slug, the
        # harness's own keying (programmes.wb_projects).
        row = registry.for_slug("specimen-classifier")
        self.assertEqual(registry.wb_projects_for(row), ["specimen-classifier"])

    def test_platform_wb_projects_name_both_surfaces(self):
        # The platform program's workbench surface
        # answers to two names, one per surface: the wb
        # server serves the bundle under one project
        # slug while the armed-row file drop keys its
        # rows by the other. Both are declared, so the
        # frontier attribution and the armed match read
        # the same program.
        row = registry.for_slug("specimen-platform")
        self.assertEqual(
            registry.wb_projects_for(row),
            ["specimen-viewer", "specimen-record"],
        )


# The fabricated decision-class set (stall-cure
# Step 11): the six classes with the plan's ruled
# deadlines and defaults, in the registry's declared
# order. Fabricated rows only — the live rows are
# instance data in the untracked config.
FABRICATED_DECISION_CLASSES = [
    {
        "class": "refire-changed",
        "deadline_s": 3600,
        "default": "execute-refire",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "lane-reassign",
        "deadline_s": 900,
        "default": "spawn-successor",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "proof-expand",
        "deadline_s": 3600,
        "default": "expand-on-sample",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "landing-order",
        "deadline_s": 900,
        "default": "gate-complete-first",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "unknown-writeoff",
        "deadline_s": 3600,
        "default": "write-off",
        "review": "new evidence",
        "enabled": True,
    },
    {
        "class": "override-use",
        "deadline_s": 3600,
        "default": "execute-override-once",
        "review": "new evidence",
        "enabled": True,
    },
]


class DecisionClasses(unittest.TestCase):
    def _row(self, slug="refire-changed"):
        for row in FABRICATED_DECISION_CLASSES:
            if row["class"] == slug:
                return copy.deepcopy(row)
        raise AssertionError(slug)

    def _point_loader_at(self, payload):
        """Write a fabricated config and point the
        registry loader at it for one test; the env
        override restores on cleanup."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "supervision-registry.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        old = os.environ.get("ATTENTION_SUPERVISION_REGISTRY")
        os.environ["ATTENTION_SUPERVISION_REGISTRY"] = str(path)

        def restore():
            if old is None:
                os.environ.pop("ATTENTION_SUPERVISION_REGISTRY", None)
            else:
                os.environ["ATTENTION_SUPERVISION_REGISTRY"] = old

        self.addCleanup(restore)
        return path

    def test_the_fabricated_six_validate_whole(self):
        for row in FABRICATED_DECISION_CLASSES:
            self.assertIs(registry.validate_decision_class(row), row)
        self.assertEqual(
            [row["class"] for row in FABRICATED_DECISION_CLASSES],
            list(registry.DECISION_CLASSES),
        )
        self.assertEqual(
            [row["default"] for row in FABRICATED_DECISION_CLASSES],
            list(registry.DECISION_DEFAULTS),
        )

    def test_each_missing_field_refuses_loudly(self):
        for field in registry.DECISION_CLASS_FIELDS:
            row = self._row()
            del row[field]
            with self.assertRaises(registry.RegistryError) as caught:
                registry.validate_decision_class(row)
            self.assertIn(field, str(caught.exception))

    def test_unknown_class_refuses(self):
        row = self._row()
        row["class"] = "landing-orders"
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_decision_class(row)
        self.assertIn("class", str(caught.exception))

    def test_a_hard_stop_slug_refuses(self):
        # The floor never enters this machinery: a
        # hard-stop class is outside the closed
        # vocabulary and refuses like any unknown slug.
        row = self._row()
        row["class"] = "external-send"
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_decision_class(row)
        self.assertIn("class", str(caught.exception))

    def test_unknown_default_verb_refuses(self):
        row = self._row()
        row["default"] = "fire-when-ready"
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_decision_class(row)
        self.assertIn("default", str(caught.exception))

    def test_non_positive_deadline_refuses(self):
        for value in (0, -900, "3600"):
            row = self._row()
            row["deadline_s"] = value
            with self.assertRaises(registry.RegistryError) as caught:
                registry.validate_decision_class(row)
            self.assertIn("deadline_s", str(caught.exception))

    def test_blank_review_and_non_boolean_enabled_refuse(self):
        row = self._row()
        row["review"] = ""
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_decision_class(row)
        self.assertIn("review", str(caught.exception))
        row = self._row()
        row["enabled"] = "yes"
        with self.assertRaises(registry.RegistryError) as caught:
            registry.validate_decision_class(row)
        self.assertIn("enabled", str(caught.exception))

    def test_a_non_mapping_row_refuses(self):
        with self.assertRaises(registry.RegistryError):
            registry.validate_decision_class(["refire-changed"])

    def test_the_specimen_config_carries_no_section(self):
        # The specimen config is the list form: the
        # class set loads empty and every lookup misses.
        self.assertEqual(registry.decision_classes(), [])
        self.assertIsNone(registry.decision_class_for("refire-changed"))

    def test_the_fabricated_six_load_whole_through_the_loader(self):
        specimen = Path(__file__).resolve().parent / "fixtures"
        declarations = json.loads(
            (specimen / "supervision-registry.specimen.json").read_text(
                encoding="utf-8"
            )
        )
        self._point_loader_at(
            {
                "declarations": declarations,
                "decision_classes": FABRICATED_DECISION_CLASSES,
            }
        )
        rows = registry.decision_classes()
        self.assertEqual(rows, FABRICATED_DECISION_CLASSES)
        # The declaration half loads beside the section.
        self.assertEqual(
            {r["slug"] for r in registry.declarations()}, EXPECTED_SLUGS
        )
        row = registry.decision_class_for("landing-order")
        self.assertEqual(row["default"], "gate-complete-first")
        self.assertEqual(row["deadline_s"], 900)
        self.assertIsNone(registry.decision_class_for("external-send"))

    def test_returned_class_rows_are_copies(self):
        self._point_loader_at(
            {"decision_classes": FABRICATED_DECISION_CLASSES}
        )
        row = registry.decision_class_for("refire-changed")
        row["deadline_s"] = 1
        fresh = registry.decision_class_for("refire-changed")
        self.assertEqual(fresh["deadline_s"], 3600)

    def test_a_duplicate_class_refuses_at_load(self):
        rows = FABRICATED_DECISION_CLASSES + [self._row("lane-reassign")]
        self._point_loader_at({"decision_classes": rows})
        with self.assertRaises(registry.RegistryError) as caught:
            registry.decision_classes()
        self.assertIn("decision_classes", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

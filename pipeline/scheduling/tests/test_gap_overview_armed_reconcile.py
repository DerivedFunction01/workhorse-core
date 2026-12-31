"""Pins for the armed-store reconcile in bin/gap-overview:
the pass reconciles the work record's armed rows against
the todo files before measuring them, so a row whose todo
has closed (the close bypassed the harness writers, or
predates the row link) is removed in the act that would
have counted it, a missing row for an armed todo is
written, and the measure counts the reconciled set.
Fixture stores throughout; the reconcile is forced with
GAP_OVERVIEW_ARMED_RECONCILE=1 and stays off when the
stores are overridden without the forcing seam.
"""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import (MOD, NOW1,
                                         build_attention_db,
                                         build_register_db,
                                         stage_runs, write)
import testsupport


def todo_file(todo_id, status, armed_at):
    return (
        "---\n"
        f"id: {todo_id}\n"
        f"title: {todo_id} title\n"
        f"status: {status}\n"
        "created: 2026-11-28\n"
        "updated: 2026-11-28\n"
        "progress_check: 15m\n"
        f"progress_armed: {armed_at}\n"
        "---\n\n"
        "progress-checkpoint: 2026-11-28T11:58:00Z — moving\n"
    )


def row(todo_id, status="doing"):
    return json.dumps(
        {
            "armed_at": "2026-11-28T10:00:00+00:00",
            "bundle": "bundle-a",
            "cadence": "15m",
            "cadence_minutes": 15,
            "handle": todo_id,
            "programme": "proj",
            "project": "proj",
            "status": status,
            "todo": todo_id,
            "title": f"{todo_id} title",
        }
    )


class ArmedReconcileCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        root = self.tmp / "proj"
        todos = root / ".plans" / "bundle-a" / "todos"
        write(todos / "live-task.md", todo_file(
            "live-task", "doing",
            "2026-11-28T10:00:00+00:00"))
        write(todos / "closed-task.md", todo_file(
            "closed-task", "done",
            "2026-11-28T10:00:00+00:00"))
        write(todos / "unregistered-task.md", todo_file(
            "unregistered-task", "doing",
            "2026-11-28T10:00:00+00:00"))
        write(root / "workbench.yaml",
              "name: Proj\nslug: proj\nplans: .plans\n")
        self.armed = self.tmp / "armed"
        write(self.armed / "wb-armed-proj-live-task.json",
              row("live-task"))
        write(self.armed / "wb-armed-proj-closed-task.json",
              row("closed-task"))
        # A second project whose manifest lives below
        # its registry root (the workrecord's own shape:
        # the repo root carries no plans at its top, the
        # harness project sits in a subdir). Its live row
        # must survive the reconcile — the removal leg
        # trusts the project set's completeness.
        nested_root = self.tmp / "nestedroot"
        nested = nested_root / "sub"
        write(nested / "workbench.yaml",
              "name: Nested\nslug: nestedproj\n"
              "plans: .plans\n")
        write(nested / ".plans" / "bundle-a" / "todos"
              / "nested-task.md",
              todo_file("nested-task", "doing",
                        "2026-11-28T10:00:00+00:00"))
        write(self.armed
              / "wb-armed-nestedproj-nested-task.json",
              row("nested-task").replace(
                  '"programme": "proj"',
                  '"programme": "nestedproj"').replace(
                  '"project": "proj"',
                  '"project": "nestedproj"'))
        write(
            self.tmp / "repos.json",
            json.dumps({"repos": {
                "proj": {"root": str(root),
                         "project": "proj"},
                "nestedroot": {"root": str(nested_root)},
            }}),
        )
        write(self.tmp / "callers.json", "{}")
        build_attention_db(self.tmp / "attention.db")
        build_register_db(self.tmp / "register.db")
        stage_runs(self.tmp / "runs.db", [])
        env = {
            "GAP_OVERVIEW_ARMED_DIR": str(self.armed),
            "GAP_OVERVIEW_REPOS_REGISTRY":
                str(self.tmp / "repos.json"),
            "GAP_OVERVIEW_RUNS_DB": str(self.tmp / "runs.db"),
            "GAP_OVERVIEW_CALLERS":
                str(self.tmp / "callers.json"),
            "GAP_OVERVIEW_ATTENTION_DB":
                str(self.tmp / "attention.db"),
            "GAP_OVERVIEW_REGISTER_DB":
                str(self.tmp / "register.db"),
            "GAP_OVERVIEW_GOALS":
                str(self.tmp / "goals.json"),
            "GAP_OVERVIEW_LOCAL_TEST_DISPOSITIONS": str(
                self.tmp / "local-test-dispositions.json"),
            "GAP_OVERVIEW_SPECIMEN_STATE": str(
                self.tmp / "specimen" / "state.json"),
            "GAP_OVERVIEW_SPECIMEN_HEARTBEAT": str(
                self.tmp / "specimen" / "heartbeat.jsonl"),
            "GAP_OVERVIEW_OUTBOX":
                str(self.tmp / "outbox.json"),
            "GAP_OVERVIEW_VENUE_VAR":
                str(self.tmp / "venue-var"),
            "GAP_OVERVIEW_STATE_DIR": str(self.tmp / "state"),
            "GAP_OVERVIEW_NOW": NOW1,
            "WB_ATTENTION_ARMED_DIR": str(self.armed),
        }
        os.environ.update(env)
        self.root = root

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def overview(self):
        return json.loads(
            (self.tmp / "state" / "overview.json").read_text())

    def test_reconcile_cures_both_directions(self):
        os.environ["GAP_OVERVIEW_ARMED_RECONCILE"] = "1"
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        rec = ov["armed_reconcile"]
        self.assertEqual(rec["action"], "reconciled")
        self.assertIn("wb-armed-proj-closed-task",
                      rec["removed"])
        self.assertIn("wb-armed-proj-unregistered-task",
                      rec["written"])
        self.assertFalse(
            (self.armed
             / "wb-armed-proj-closed-task.json").exists())
        self.assertTrue(
            (self.armed
             / "wb-armed-proj-unregistered-task.json")
            .is_file())
        self.assertTrue(
            (self.armed
             / "wb-armed-proj-live-task.json").is_file())
        # The measure counts the reconciled set: two armed
        # todos, not the three rows the pass found.
        self.assertEqual(ov["coverage"]["proj"]["armed"], 2)
        # The nested project's live row survives: the
        # sweep's manifest walk found the project below
        # its registry root.
        self.assertNotIn("wb-armed-nestedproj-nested-task",
                         rec["removed"])
        self.assertTrue(
            (self.armed
             / "wb-armed-nestedproj-nested-task.json")
            .is_file())

    def test_fixture_stores_without_forcing_stay_untouched(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(ov["armed_reconcile"]["action"],
                         "skipped")
        self.assertTrue(
            (self.armed
             / "wb-armed-proj-closed-task.json").is_file())
        # The count coincides with the reconciled one —
        # two rows stand either way — but the composition
        # differs: the ghost stands here and the live
        # unregistered todo has no row.
        self.assertEqual(ov["coverage"]["proj"]["armed"], 2)
        self.assertFalse(
            (self.armed
             / "wb-armed-proj-unregistered-task.json")
            .exists())


if __name__ == "__main__":
    unittest.main()

"""Pins for bin/gap-overview: the goal face
(bin/gap_goals.py).

The specimen is the decision-layer defect, fictionalized:
a programme goal named its next phase in its own record
and the work stood invisible — first with no todo armed
under it at all, then with a todo registered (an armed
row written at its cadence) that never transitioned to
doing, which the todo measure counted as armed coverage
and read no further. The face's two legs pin against
both forms: an armed row in a non-doing status, past
one cadence since it armed and carrying no stop line,
flags as unarmed open work; and a goal record carrying
open work (its latest post's ongoing list, a standing
owner_waiting) with no live row standing under it —
no doing armed todo and no claimed/doing register row
among the ids its own refs name — measures as unarmed
open work in the coverage, flagged past two missed
intervals at the record's ping cadence.
"""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import (
    MOD,
    NOW1,
    build_attention_db,
    build_register_db,
    stage_runs,
    write,
)
import testsupport


def _armed_row(project, todo, status, armed_at, title=""):
    return json.dumps(
        {
            "programme": project,
            "project": project,
            "bundle": "bundle-1",
            "todo": todo,
            "title": title,
            "status": status,
            "cadence_minutes": 15,
            "armed_at": armed_at,
        }
    )


def _goal(slug, project, posts, created="2026-11-28T08:00:00+00:00",
          cadence=15):
    return {
        "slug": slug,
        "project": project,
        "title": slug,
        "contract": {
            "objective": f"{slug} objective",
            "complete_when": "done",
            "blocked_only_when": "never",
            "continuation": "continue",
        },
        "ping": {"cadence_minutes": cadence, "armed": True},
        "posts": posts,
        "created_at": created,
        "updated_at": created,
    }


def _post(code, posted_at, **fields):
    post = {
        "handle": "lane",
        "status_code": code,
        "summary": "post",
        "posted_at": posted_at,
    }
    post.update(fields)
    return post


class GapOverviewGoalsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def _build(self, goals_text=None):
        tmp = self.tmp
        armed = tmp / "armed"
        armed.mkdir(parents=True)
        # A doing row: supervised, and the standing-under
        # target for the covered goal below.
        write(
            armed / "wb-armed-prog-a-live-one.json",
            _armed_row("prog-a", "live-one", "doing",
                       "2026-11-28T11:59:00+00:00"),
        )
        # The specimen's second form: registered, never
        # started, three hours past its cadence.
        write(
            armed / "wb-armed-prog-a-never-started.json",
            _armed_row("prog-a", "never-started", "todo",
                       "2026-11-28T09:00:00+00:00",
                       title="Decision layer over the forms"),
        )
        # Registered five minutes ago: inside its first
        # interval — an entry, not yet a flag.
        write(
            armed / "wb-armed-prog-a-fresh-one.json",
            _armed_row("prog-a", "fresh-one", "todo",
                       "2026-11-28T11:55:00+00:00"),
        )
        # Registered and declared-stopped: the stop is
        # intake, the row is not unarmed.
        write(
            armed / "wb-armed-prog-a-stopped-one.json",
            _armed_row("prog-a", "stopped-one", "todo",
                       "2026-11-28T09:00:00+00:00"),
        )
        root = tmp / "prog-a"
        write(tmp / "repos.json", json.dumps(
            {"repos": {"prog-a": {"root": str(root)}}}))
        write(
            root / ".plans" / "bundle-1" / "todos"
            / "stopped-one.md",
            "status: todo\n"
            'stop: {"reason": "named-hold", '
            '"since": "2026-11-28T10:00:00+00:00"}\n',
        )
        write(tmp / "callers.json",
              json.dumps({"programmes": {}}))
        build_attention_db(tmp / "attention.db")
        build_register_db(tmp / "register.db")
        stage_runs(tmp / "runs.db", [])
        (tmp / "venue-var").mkdir()
        if goals_text is not None:
            write(tmp / "goals.json", goals_text)
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(
                    tmp / "repos.json"
                ),
                "GAP_OVERVIEW_RUNS_DB": str(tmp / "runs.db"),
                "GAP_OVERVIEW_CALLERS": str(
                    tmp / "callers.json"
                ),
                "GAP_OVERVIEW_ATTENTION_DB": str(
                    tmp / "attention.db"
                ),
                "GAP_OVERVIEW_REGISTER_DB": str(
                    tmp / "register.db"
                ),
                "GAP_OVERVIEW_GOALS": str(tmp / "goals.json"),
                "GAP_OVERVIEW_LOCAL_TEST_DISPOSITIONS": str(
                    tmp / "local-test-dispositions.json"
                ),
                "GAP_OVERVIEW_SPECIMEN_STATE": str(
                    tmp / "specimen" / "state.json"
                ),
                "GAP_OVERVIEW_SPECIMEN_HEARTBEAT": str(
                    tmp / "specimen" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_OUTBOX": str(tmp / "outbox.json"),
                "GAP_OVERVIEW_VENUE_VAR": str(tmp / "venue-var"),
                "GAP_OVERVIEW_STATE_DIR": str(tmp / "state"),
                "GAP_OVERVIEW_NOW": NOW1,
            }
        )

    def overview(self):
        return json.loads(
            (self.tmp / "state" / "overview.json").read_text()
        )

    def entries_by_id(self):
        return {
            e["id"]: e
            for e in self.overview()["unarmed_open_work"]
        }

    def flagged_ids(self):
        return {f["id"] for f in self.overview()["flagged"]}

    def test_armed_row_never_started_flags_unarmed(self):
        self._build()
        self.assertEqual(MOD.main(["--once"]), 0)
        entry = self.entries_by_id()["todo:prog-a:never-started"]
        self.assertEqual(entry["source"], "armed-row")
        self.assertEqual(entry["title"],
                         "Decision layer over the forms")
        self.assertTrue(entry["flagged"])
        self.assertIn("todo:prog-a:never-started",
                      self.flagged_ids())
        cov = self.overview()["coverage"]["prog-a"]
        self.assertEqual(cov["unarmed_open"], 2)

    def test_armed_row_inside_first_interval_stands_unflagged(self):
        self._build()
        self.assertEqual(MOD.main(["--once"]), 0)
        entry = self.entries_by_id()["todo:prog-a:fresh-one"]
        self.assertFalse(entry["flagged"])
        self.assertNotIn("todo:prog-a:fresh-one",
                         self.flagged_ids())

    def test_armed_row_with_stop_line_is_intake_not_unarmed(self):
        self._build()
        self.assertEqual(MOD.main(["--once"]), 0)
        self.assertNotIn("todo:prog-a:stopped-one",
                         self.entries_by_id())
        stops = {
            s["id"]: s for s in self.overview()["declared_stops"]
        }
        self.assertIn("todo:prog-a:stopped-one", stops)
        self.assertEqual(
            stops["todo:prog-a:stopped-one"]["stop"]["reason"],
            "named-hold",
        )

    def test_absent_goal_store_is_an_honest_absence(self):
        self._build()
        self.assertEqual(MOD.main(["--once"]), 0)
        goals = self.overview()["goals"]
        self.assertFalse(goals["present"])
        self.assertEqual(goals["records"], 0)
        self.assertEqual(goals["armed_not_started"], 2)

    def test_goal_with_open_work_and_nothing_under_it_flags(self):
        goals = {"goals": [_goal("goal-open", "prog-a", [
            _post("WORKING", "2026-11-28T09:00:00+00:00",
                  ongoing=["Phase 4 decision layer"],
                  refs={"plan": "p1", "todo_ids": []}),
        ])]}
        self._build(goals_text=json.dumps(goals))
        self.assertEqual(MOD.main(["--once"]), 0)
        entry = self.entries_by_id()["goal:goal-open"]
        self.assertEqual(entry["source"], "goal-store")
        self.assertEqual(entry["open_items"],
                         ["Phase 4 decision layer"])
        self.assertTrue(entry["flagged"])
        self.assertIn("goal:goal-open", self.flagged_ids())
        cov = self.overview()["coverage"]["prog-a"]
        self.assertEqual(cov["goals_active"], 1)
        self.assertEqual(cov["goals_unarmed"], 1)
        self.assertEqual(cov["unarmed_open"], 3)

    def test_goal_covered_by_a_doing_todo_in_its_refs(self):
        goals = {"goals": [_goal("goal-covered", "prog-a", [
            _post("WORKING", "2026-11-28T09:00:00+00:00",
                  ongoing=["Phase 4 decision layer"],
                  refs={"plan": "p1", "todo_ids": ["live-one"]}),
        ])]}
        self._build(goals_text=json.dumps(goals))
        self.assertEqual(MOD.main(["--once"]), 0)
        self.assertNotIn("goal:goal-covered",
                         self.entries_by_id())
        self.assertEqual(
            self.overview()["goals"]["active"], 1)
        self.assertEqual(
            self.overview()["goals"]["unarmed"], 0)

    def test_goal_covered_by_a_live_register_row_in_its_refs(self):
        goals = {"goals": [_goal("goal-reg", "reg-prog", [
            _post("WORKING", "2026-11-28T09:00:00+00:00",
                  ongoing=["Register-carried phase"],
                  refs={"plan": "p1", "todo_ids": ["overdue"]}),
        ])]}
        self._build(goals_text=json.dumps(goals))
        self.assertEqual(MOD.main(["--once"]), 0)
        self.assertNotIn("goal:goal-reg", self.entries_by_id())

    def test_terminal_and_declared_goals_do_not_flag(self):
        goals = {"goals": [
            _goal("goal-done", "prog-a", [
                _post("DONE", "2026-11-28T09:00:00+00:00"),
            ]),
            _goal("goal-blocked", "prog-a", [
                _post("BLOCKED-OWNER",
                      "2026-11-28T09:00:00+00:00",
                      ongoing=["Held phase"],
                      basis_citation={"thread": "main",
                                      "at": "2026-11-28"}),
            ]),
        ]}
        self._build(goals_text=json.dumps(goals))
        self.assertEqual(MOD.main(["--once"]), 0)
        entries = self.entries_by_id()
        self.assertNotIn("goal:goal-done", entries)
        declared = entries["goal:goal-blocked"]
        self.assertEqual(declared["declared"], "BLOCKED-OWNER")
        self.assertFalse(declared["flagged"])
        self.assertNotIn("goal:goal-blocked", self.flagged_ids())
        self.assertEqual(self.overview()["goals"]["active"], 1)
        self.assertEqual(self.overview()["goals"]["declared"], 1)

    def test_owner_waiting_goal_is_open_work(self):
        goals = {"goals": [_goal("goal-waiting", "prog-a", [
            _post("WORKING", "2026-11-28T09:00:00+00:00",
                  owner_waiting={
                      "label": "Digest approval surface",
                      "commissioned_at":
                          "2026-11-28T08:30:00+00:00",
                  }),
        ])]}
        self._build(goals_text=json.dumps(goals))
        self.assertEqual(MOD.main(["--once"]), 0)
        entry = self.entries_by_id()["goal:goal-waiting"]
        self.assertEqual(entry["open_items"],
                         ["Digest approval surface"])
        self.assertTrue(entry["flagged"])

    def test_misshapen_goal_store_flags_the_store(self):
        self._build(goals_text="{not json")
        self.assertEqual(MOD.main(["--once"]), 0)
        self.assertIn("goal:store-unreadable", self.flagged_ids())
        self.assertFalse(self.overview()["goals"]["present"])


if __name__ == "__main__":
    unittest.main()

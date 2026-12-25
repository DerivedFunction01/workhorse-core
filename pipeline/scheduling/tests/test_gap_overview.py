"""Pins for bin/gap-overview, the scripted no-progress
overview: fixture stores in a scratch tree, fixed clock —
the flagged set, the declared-stop intake, the terminal
candidates, and the expectation check across two passes.
"""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import (MOD, NOW1, NOW2,
                                         build_attention_db,
                                         build_register_db, write)
import testsupport


class GapOverviewCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        root = self.tmp / "proj"
        write(
            root / ".plans" / "bundle-a" / "todos" / "fresh.md",
            "status: doing\n"
            "progress-checkpoint: 2026-11-28T11:58:00Z — moving\n",
        )
        write(
            root / ".plans" / "bundle-a" / "todos" / "stale.md",
            "status: doing\n"
            "progress-checkpoint: 2026-11-28T11:00:00Z — last word\n",
        )
        write(
            root / ".plans" / "bundle-a" / "todos" / "stopped.md",
            "status: doing\n"
            "progress-checkpoint: 2026-11-28T11:59:00Z — halting\n"
            'stop: {"reason": "venue-down", "since": '
            '"2026-11-28T11:59:00Z", "ref": null, '
            '"citation": null}\n',
        )
        armed = self.tmp / "armed"
        for name, todo, status in (
            ("fresh", "fresh", "doing"),
            ("stale", "stale", "doing"),
            ("stopped", "stopped", "doing"),
            ("done", "fresh", "done"),
        ):
            write(
                armed / f"wb-armed-proj-{name}.json",
                json.dumps(
                    {
                        "armed_at": "2026-11-28T10:00:00+00:00",
                        "bundle": "bundle-a",
                        "cadence_minutes": 15,
                        "programme": "proj",
                        "project": "proj",
                        "status": status,
                        "todo": todo,
                        "title": f"todo {name}",
                    }
                ),
            )
        write(
            self.tmp / "repos.json",
            json.dumps(
                {"repos": {"proj": {"root": str(root), "project": "proj"}}}
            ),
        )
        runs = self.tmp / "runs"
        write(
            runs / "never-ev.json",
            json.dumps(
                {
                    "run_id": "never-ev",
                    "caller": "lane-a",
                    "state": "running",
                    "started_at": "2026-11-28T05:00:00+00:00",
                    "last_evidence_at": "2026-11-28T05:00:00+00:00",
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            runs / "fresh-run.json",
            json.dumps(
                {
                    "run_id": "fresh-run",
                    "caller": "lane-a",
                    "state": "running",
                    "started_at": "2026-11-28T11:55:00+00:00",
                    "last_evidence_at": "2026-11-28T11:59:00+00:00",
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            runs / "term.json",
            json.dumps(
                {
                    "run_id": "term",
                    "caller": "lane-a",
                    "state": "failed",
                    "started_at": "2026-11-28T11:00:00+00:00",
                    "last_evidence_at": "2026-11-28T11:30:00+00:00",
                    "terminal_event_at": "2026-11-28T11:30:00+00:00",
                    "terminal_event_state": "failed",
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            runs / "old-term.json",
            json.dumps(
                {
                    "run_id": "old-term",
                    "caller": "lane-b",
                    "state": "complete",
                    "started_at": "2026-11-26T12:00:00+00:00",
                    "last_evidence_at": "2026-11-26T12:30:00+00:00",
                    "terminal_event_at": "2026-11-26T12:30:00+00:00",
                    "terminal_event_state": "complete",
                    "collected_at": "2026-11-26T12:35:00+00:00",
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            runs / "settled-term.json",
            json.dumps(
                {
                    "run_id": "settled-term",
                    "caller": "lane-a",
                    "state": "failed",
                    "started_at": "2026-11-28T10:50:00+00:00",
                    "last_evidence_at": "2026-11-28T11:20:00+00:00",
                    "terminal_event_at": "2026-11-28T11:20:00+00:00",
                    "terminal_event_state": "failed",
                    "finished_at": "2026-11-28T11:20:05+00:00",
                    "exit_code": 3,
                    "timeout_s": 3600,
                }
            ),
        )
        write(
            self.tmp / "callers.json",
            json.dumps({"programmes": {"lane-a": "proj"}}),
        )
        build_attention_db(self.tmp / "attention.db")
        build_register_db(self.tmp / "register.db")
        finding = {"argv": ["python3", "x.py"], "kind": "script"}
        write(
            self.tmp / "local-test-dispositions.json",
            json.dumps(
                {
                    "dispositions": {
                        "sig-recent": {
                            "disposition": None,
                            "finding": finding,
                            "opened_at": "2026-11-28T11:30:00+00:00",
                            "last_raised_at": "2026-11-28T11:30:00+00:00",
                            "programme": "proj",
                            "status": "open",
                        },
                        "sig-old": {
                            "disposition": None,
                            "finding": finding,
                            "opened_at": "2026-11-26T11:00:00+00:00",
                            "last_raised_at": "2026-11-26T11:00:00+00:00",
                            "programme": "proj",
                            "status": "open",
                        },
                        "sig-disp": {
                            "disposition": {
                                "reason": "known",
                                "actor": "h1",
                                "stamp": "2026-11-28T11:00:00+00:00",
                            },
                            "finding": finding,
                            "opened_at": "2026-11-26T11:00:00+00:00",
                            "programme": "proj",
                            "status": "open",
                        },
                        "sig-closed": {
                            "disposition": None,
                            "finding": finding,
                            "opened_at": "2026-11-26T11:00:00+00:00",
                            "programme": "proj",
                            "status": "closed",
                        },
                    }
                }
            ),
        )
        write(
            self.tmp / "derivative" / "state.json",
            json.dumps(
                {
                    "commissioned": {"slug-d": {"at": "2026-11-28"}},
                    "replaced": {"slug-b": "lanes/slug-b.md"},
                    "returned": {},
                }
            ),
        )
        lanes = [
            {"slug": "slug-a", "state": "past-interval",
             "last_record_at": "2026-11-28T11:00:00+00:00"},
            {"slug": "slug-b", "state": "returned-incomplete",
             "last_record_at": "2026-11-28T11:00:00+00:00"},
            {"slug": "slug-c", "state": "live",
             "last_record_at": "2026-11-28T11:55:00+00:00"},
            {"slug": "slug-d", "state": "past-interval",
             "last_record_at": "2026-11-28T11:00:00+00:00"},
        ]
        write(
            self.tmp / "derivative" / "heartbeat.jsonl",
            json.dumps({"ts": "2026-11-28T11:45:00+00:00",
                        "lanes": []})
            + "\n"
            + json.dumps({"ts": NOW1, "lanes": lanes})
            + "\n",
        )
        write(
            self.tmp / "venue-var" / "venue-state-opal.json",
            json.dumps({"classification": "live"}),
        )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(self.tmp / "repos.json"),
                "GAP_OVERVIEW_RUNS_DIR": str(runs),
                "GAP_OVERVIEW_CALLERS": str(self.tmp / "callers.json"),
                "GAP_OVERVIEW_ATTENTION_DB": str(
                    self.tmp / "attention.db"
                ),
                "GAP_OVERVIEW_REGISTER_DB": str(
                    self.tmp / "register.db"
                ),
                "GAP_OVERVIEW_LOCAL_TEST_DISPOSITIONS": str(
                    self.tmp / "local-test-dispositions.json"
                ),
                "GAP_OVERVIEW_DERIVATIVE_STATE": str(
                    self.tmp / "derivative" / "state.json"
                ),
                "GAP_OVERVIEW_DERIVATIVE_HEARTBEAT": str(
                    self.tmp / "derivative" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_OUTBOX": str(self.tmp / "outbox.json"),
                "GAP_OVERVIEW_VENUE_VAR": str(self.tmp / "venue-var"),
                "GAP_OVERVIEW_STATE_DIR": str(self.tmp / "state"),
                "GAP_OVERVIEW_NOW": NOW1,
            }
        )
        self.root = root

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def overview(self):
        return json.loads(
            (self.tmp / "state" / "overview.json").read_text()
        )

    def test_lane_records_feed_declared_stops_and_coverage(self):
        lane_root = self.tmp / "laneprog"
        write(
            lane_root / "lanes" / "03-lane.md",
            "# Lane 03\n"
            'stop: {"reason": "execution_risk_flag", "since": '
            '"2026-11-28T11:59:00Z", "ref": null, '
            '"citation": null}\n',
        )
        write(lane_root / "lanes" / "04-lane.md", "# Lane 04\n")
        write(
            self.tmp / "repos.json",
            json.dumps(
                {
                    "repos": {
                        "proj": {
                            "root": str(self.root),
                            "project": "proj",
                        },
                        "laneprog": {"root": str(lane_root)},
                    }
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        lane_stops = [
            s
            for s in ov["declared_stops"]
            if s["id"] == "lane:laneprog:03-lane"
        ]
        self.assertEqual(len(lane_stops), 1)
        self.assertEqual(
            lane_stops[0]["stop"]["reason"], "execution_risk_flag"
        )
        self.assertEqual(lane_stops[0]["programme"], "laneprog")
        self.assertEqual(
            ov["coverage"]["laneprog"],
            {
                "armed": 0,
                "doing": 0,
                "flagged": 0,
                "lanes": 2,
                "lanes_stopped": 1,
            },
        )
        # The armed program's own intake is undisturbed.
        self.assertEqual(
            ov["coverage"]["proj"],
            {"armed": 4, "doing": 3, "flagged": 1, "active_runs": 2},
        )

    def test_flags_stale_todo_and_never_evidenced_run(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        ids = {item["id"] for item in ov["flagged"]}
        self.assertIn("todo:proj:stale", ids)
        self.assertIn("run:never-ev", ids)
        self.assertIn("wait:w1", ids)
        self.assertNotIn("todo:proj:fresh", ids)
        stale = next(
            i for i in ov["flagged"] if i["id"] == "todo:proj:stale"
        )
        self.assertEqual(stale["age_s"], 3600)
        self.assertEqual(stale["bound_s"], 900)
        self.assertEqual(
            ov["coverage"]["proj"],
            {"armed": 4, "doing": 3, "flagged": 1, "active_runs": 2},
        )
        self.assertEqual(len(ov["declared_stops"]), 1)
        self.assertEqual(
            ov["declared_stops"][0]["stop"]["reason"], "venue-down"
        )
        self.assertEqual(
            [c["id"] for c in ov["terminal_unconsumed_candidates"]],
            ["run:term"],
        )
        self.assertEqual(ov["venues"], {"opal": "live"})
        self.assertEqual(ov["attention"]["handlers"], 2)
        self.assertEqual(ov["attention"]["items_total"], 4)
        self.assertEqual(ov["attention"]["items_open"], 3)
        # 5 standing flags + the register fixture's 2
        # (stale-ready unclaimed, overdue checkpoint).
        self.assertEqual(len(ov["expectations"]["new"]), 7)
        self.assertEqual(ov["expectations"]["persisting"], [])

    def test_transition_records_move_the_progress_basis(self):
        # A lane whose progress-checkpoint lines stand in
        # prose form (no leading instant) still records
        # its acts in the file's machine transition log;
        # the basis is the newest transition, never the
        # frozen armed_at.
        todos = self.root / ".plans" / "bundle-a" / "todos"
        transition = (
            'transition: {{"at": "{at}", "actor": "set-status", '
            '"verb": "set-status", "field": "status", '
            '"old": "doing", "new": "doing"}}\n'
        )
        write(
            todos / "moved.md",
            "status: doing\n"
            "progress-checkpoint: record act landed, "
            "carriage on the records branch\n"
            + transition.format(at="2026-11-28T11:30:00+00:00")
            + transition.format(at="2026-11-28T11:59:00+00:00"),
        )
        write(
            todos / "movedstale.md",
            "status: doing\n"
            "progress-checkpoint: capture phase complete\n"
            + transition.format(at="2026-11-28T11:00:00+00:00"),
        )
        armed = self.tmp / "armed"
        for name in ("moved", "movedstale"):
            write(
                armed / f"wb-armed-proj-{name}.json",
                json.dumps(
                    {
                        "armed_at": "2026-11-28T10:00:00+00:00",
                        "bundle": "bundle-a",
                        "cadence_minutes": 15,
                        "programme": "proj",
                        "project": "proj",
                        "status": "doing",
                        "todo": name,
                        "title": f"todo {name}",
                    }
                ),
            )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        ids = {item["id"] for item in ov["flagged"]}
        self.assertNotIn("todo:proj:moved", ids)
        self.assertIn("todo:proj:movedstale", ids)
        movedstale = next(
            i for i in ov["flagged"] if i["id"] == "todo:proj:movedstale"
        )
        self.assertEqual(
            movedstale["last_progress_at"], "2026-11-28T11:00:00+00:00"
        )
        self.assertEqual(movedstale["age_s"], 3600)
        self.assertEqual(
            ov["coverage"]["proj"],
            {"armed": 6, "doing": 5, "flagged": 2, "active_runs": 2},
        )

    def test_lane_rollup_keeps_completed_phase_callers(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        lanes = {entry["caller"]: entry for entry in ov["lanes"]}
        # lane-a: two live runs (one stalled), one unconsumed
        # terminal — measured as a lane in its own right.
        self.assertEqual(
            lanes["lane-a"],
            {
                "caller": "lane-a",
                "programme": "proj",
                "live": 2,
                "held": 0,
                "stalled": 1,
                "terminal_unconsumed": 1,
                "newest_run_at": "2026-11-28T11:55:00+00:00",
                "newest_terminal_at": "2026-11-28T11:30:00+00:00",
            },
        )
        # lane-b: only a collected terminal older than the
        # lookback — out of the measured set.
        self.assertNotIn("lane-b", lanes)

    def test_expectation_check_across_passes(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        write(
            self.root / ".plans" / "bundle-a" / "todos" / "stale.md",
            "status: doing\n"
            "progress-checkpoint: 2026-11-28T12:19:00Z — resumed\n",
        )
        os.environ["GAP_OVERVIEW_NOW"] = NOW2
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertIn("todo:proj:stale", ov["expectations"]["resolved"])
        self.assertIn("run:never-ev", ov["expectations"]["persisting"])
        run = next(
            i for i in ov["flagged"] if i["id"] == "run:never-ev"
        )
        self.assertEqual(run["first_flagged_at"], NOW1)

    def test_unreadable_attention_store_is_flagged(self):
        os.environ["GAP_OVERVIEW_ATTENTION_DB"] = str(
            self.tmp / "no-such.db"
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(
            ov["attention"],
            {"present": False, "past_due_digest_items": 0},
        )
        store_flags = [
            i for i in ov["flagged"] if i["kind"] == "attention-store"
        ]
        self.assertEqual(
            [i["id"] for i in store_flags],
            ["attention:store-unreadable"],
        )
        self.assertEqual(ov["past_due_digest_items"], [])

    def test_register_ready_unclaimed_flags_and_counts(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        ready_flags = [
            i for i in ov["flagged"]
            if i["kind"] == "register-ready-unclaimed"
        ]
        self.assertEqual([i["id"] for i in ready_flags],
                         ["register:stale-ready"])
        self.assertEqual(ready_flags[0]["detail"]["age_s"], 3600)
        overdue = [
            i for i in ov["flagged"]
            if i["kind"] == "register-checkpoint-overdue"
        ]
        self.assertEqual([i["id"] for i in overdue],
                         ["register:overdue"])
        counts = ov["register"]["programmes"]["reg-prog"]
        self.assertEqual(
            counts, {"open": 5, "ready": 3, "doing": 2,
                     "claimable": 2})
        cov = ov["coverage"]["reg-prog"]
        self.assertEqual(cov["register_open"], 5)
        self.assertEqual(cov["register_ready"], 3)
        self.assertEqual(cov["register_doing"], 2)

    def test_register_missing_db_is_boot_state(self):
        os.environ["GAP_OVERVIEW_REGISTER_DB"] = str(
            self.tmp / "no-register.db"
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(ov["register"],
                         {"present": False, "programmes": {}})
        self.assertEqual(
            [i for i in ov["flagged"]
             if i["kind"].startswith("register")], [])

    def test_past_due_digest_items_carry_digest_lines_only(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        lines = ov["past_due_digest_items"]
        self.assertEqual([line["item"] for line in lines],
                         ["past-carried"])
        self.assertEqual(lines[0]["id"], "item:past-carried")
        self.assertEqual(lines[0]["due_at"],
                         "2026-11-28T11:00:00+00:00")
        self.assertEqual(lines[0]["age_s"], 3600)
        self.assertEqual(
            ov["attention"]["past_due_digest_items"], 1
        )

    def test_watcher_episodes_lines_and_over_bound_flags(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        episodes = {e["id"]: e for e in ov["watcher_episodes"]}
        self.assertEqual(
            set(episodes),
            {"local-test:sig-recent", "local-test:sig-old",
             "derivative:slug-a"},
        )
        self.assertEqual(episodes["local-test:sig-recent"]["age_s"],
                         1800)
        self.assertEqual(episodes["local-test:sig-old"]["age_s"],
                         49 * 3600)
        flagged = {i["id"] for i in ov["flagged"]}
        self.assertIn("watcher:local-test:sig-old", flagged)
        self.assertIn("watcher:derivative:slug-a", flagged)
        self.assertNotIn("watcher:local-test:sig-recent", flagged)
        old = next(
            i for i in ov["flagged"]
            if i["id"] == "watcher:local-test:sig-old"
        )
        self.assertEqual(old["kind"], "watcher-episode")
        self.assertEqual(old["detail"]["bound_s"], 86400)
        self.assertEqual(old["detail"]["bound_s"],
                         MOD.LOCAL_TEST_EPISODE_BOUND_S)
        self.assertEqual(
            ov["watchers"],
            {
                "local_test_open": 2,
                "local_test_over_bound": 1,
                "derivative_standing": 1,
                "episodes": 3,
            },
        )

    def test_reconcile_pings_age_against_the_ack_bound(self):
        # The account that follows a planted reconcile
        # ping is measured: an unacked agent-due ping
        # carrying the reconcile body flags past the
        # one-hour bound with its age and target; acked,
        # young, and non-reconcile pings do not flag,
        # and the summary carries the whole unacked
        # population.
        def ping(pid, created, state, body="bodies/restart-reconcile.md",
                 kind="agent-due", detail=None):
            return {
                "id": pid, "kind": kind, "body_ref": body,
                "created": created, "state": state,
                "job_id": f"restart-reconcile-boot1234-{pid}",
                "detail": detail or {},
            }

        old_detail = {
            "target_chat": "chat-owner-1",
            "boot_id": "boot1234-full",
            "items": [{"run_id": "r1"}, {"run_id": "r2"}],
            "more": 3,
        }
        write(
            self.tmp / "outbox.json",
            json.dumps(
                {
                    "pings": [
                        ping("acked-old", "2026-11-28T08:00:00+00:00",
                             "acked"),
                        ping("young", "2026-11-28T11:30:00+00:00",
                             "pending"),
                        ping("old-ping", "2026-11-28T09:00:00+00:00",
                             "pending", detail=old_detail),
                        ping("other-body", "2026-11-28T08:00:00+00:00",
                             "pending",
                             body="bodies/memory-index-watchdog.md"),
                        ping("report-kind", "2026-11-28T08:00:00+00:00",
                             "pending", kind="report"),
                    ]
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(
            ov["pings"],
            {
                "present": True,
                "unacked": 2,
                "overdue": 1,
                "oldest_age_s": 10800,
                "bound_s": 3600,
            },
        )
        flag = next(
            i for i in ov["flagged"] if i["id"] == "ping:old-ping"
        )
        self.assertEqual(flag["kind"], "ping")
        self.assertEqual(flag["class"], "reconcile-ping-overdue")
        self.assertEqual(flag["age_s"], 10800)
        self.assertEqual(flag["bound_s"], 3600)
        self.assertEqual(flag["target_chat"], "chat-owner-1")
        self.assertEqual(flag["boot_id"], "boot1234-full")
        self.assertEqual(flag["items"], 5)
        ids = {item["id"] for item in ov["flagged"]}
        self.assertNotIn("ping:young", ids)
        self.assertNotIn("ping:acked-old", ids)
        self.assertNotIn("ping:other-body", ids)
        self.assertNotIn("ping:report-kind", ids)

    def test_usage_refusal(self):
        self.assertEqual(MOD.main(["--bogus"]), 2)


class GapOverviewDecisionsCase(unittest.TestCase):
    """The decisions section: fabricated decision
    instances in the outbox and a fabricated journal,
    measured per class — pending, defaulted, vetoed,
    and the overdue-unactuated defect face. Minimal
    stores; every other source points at an absent
    scratch path so the pass reads this fixture only."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        (self.tmp / "armed").mkdir(parents=True)
        (self.tmp / "runs").mkdir(parents=True)

        def instance(pid, slug, subject, deadline, state,
                     **extra):
            ping = {
                "id": pid,
                "kind": "agent-due",
                "body_ref": "bodies/decision-actuate.md",
                "created": "2026-11-28T11:00:00+00:00",
                "state": state,
                "job_id": f"decision-{slug}-{subject}",
                "detail": {
                    "decision_class": slug,
                    "deadline": deadline,
                    "subject": subject,
                    "default_payload": {"verb": "specimen"},
                },
            }
            ping.update(extra)
            return ping

        write(
            self.tmp / "outbox.json",
            json.dumps(
                {
                    "pings": [
                        # Inside its deadline: pending.
                        instance(
                            "d-pending", "unknown-writeoff",
                            "specimen-run-pending",
                            "2026-11-28T13:00:00+00:00", "pending",
                        ),
                        # Past its deadline, no journal
                        # entry: overdue-unactuated.
                        instance(
                            "d-overdue", "unknown-writeoff",
                            "specimen-run-overdue",
                            "2026-11-28T11:00:00+00:00", "pending",
                        ),
                        # Retired before its deadline with
                        # no journal entry: vetoed.
                        instance(
                            "d-vetoed", "unknown-writeoff",
                            "specimen-run-vetoed",
                            "2026-11-28T13:00:00+00:00", "acked",
                            acked_at="2026-11-28T11:30:00+00:00",
                        ),
                        # Past its deadline but journaled
                        # actuated: defaulted, not overdue.
                        instance(
                            "d-journaled", "lane-reassign",
                            "specimen-lane-journaled",
                            "2026-11-28T11:00:00+00:00", "pending",
                        ),
                        # Not a decision instance at all.
                        {
                            "id": "plain",
                            "kind": "agent-due",
                            "body_ref": "bodies/restart-reconcile.md",
                            "created": "2026-11-28T11:00:00+00:00",
                            "state": "pending",
                            "job_id": "restart-reconcile-x",
                            "detail": {},
                        },
                    ]
                }
            ),
        )

        def journal_entry(slug, subject, deadline, outcome):
            return {
                "class": slug,
                "subject": subject,
                "deadline": deadline,
                "outcome": outcome,
                "verb": "specimen",
                "result": "specimen result",
                "at": "2026-11-28T11:05:00+00:00",
            }

        write(
            self.tmp / "decision-actuate" / "journal.json",
            json.dumps(
                [
                    # Journal-only defaulted (its instance
                    # no longer stands in the outbox).
                    journal_entry(
                        "unknown-writeoff", "specimen-run-done",
                        "2026-11-28T11:00:00+00:00", "defaulted",
                    ),
                    journal_entry(
                        "lane-reassign", "specimen-lane-journaled",
                        "2026-11-28T11:00:00+00:00", "actuated",
                    ),
                    journal_entry(
                        "lane-reassign", "specimen-lane-vetoed",
                        "2026-11-28T11:00:00+00:00", "vetoed",
                    ),
                ]
            ),
        )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(self.tmp / "armed"),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(
                    self.tmp / "repos.json"
                ),
                "GAP_OVERVIEW_RUNS_DIR": str(self.tmp / "runs"),
                "GAP_OVERVIEW_CALLERS": str(
                    self.tmp / "callers.json"
                ),
                "GAP_OVERVIEW_ATTENTION_DB": str(
                    self.tmp / "attention.db"
                ),
                "GAP_OVERVIEW_REGISTER_DB": str(
                    self.tmp / "register.db"
                ),
                "GAP_OVERVIEW_LOCAL_TEST_DISPOSITIONS": str(
                    self.tmp / "local-test-dispositions.json"
                ),
                "GAP_OVERVIEW_DERIVATIVE_STATE": str(
                    self.tmp / "derivative" / "state.json"
                ),
                "GAP_OVERVIEW_DERIVATIVE_HEARTBEAT": str(
                    self.tmp / "derivative" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_OUTBOX": str(self.tmp / "outbox.json"),
                "GAP_OVERVIEW_DECISION_JOURNAL": str(
                    self.tmp / "decision-actuate" / "journal.json"
                ),
                "GAP_OVERVIEW_VENUE_VAR": str(self.tmp / "venue-var"),
                "GAP_OVERVIEW_STATE_DIR": str(self.tmp / "state"),
                "GAP_OVERVIEW_NOW": NOW1,
            }
        )

    def _cleanup_env(self):
        os.environ.clear()
        os.environ.update(self._old_env)

    def overview(self):
        return json.loads(
            (self.tmp / "state" / "overview.json").read_text()
        )

    def test_decisions_section_counts_each_class(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(
            ov["decisions"],
            {
                "present": True,
                "classes": {
                    "lane-reassign": {
                        "pending": 0,
                        "defaulted": 1,
                        "vetoed": 1,
                        "overdue_unactuated": 0,
                    },
                    "unknown-writeoff": {
                        "pending": 1,
                        "defaulted": 1,
                        "vetoed": 1,
                        "overdue_unactuated": 1,
                    },
                },
                "overdue": [
                    {
                        "class": "unknown-writeoff",
                        "subject": "specimen-run-overdue",
                        "deadline": "2026-11-28T11:00:00+00:00",
                        "ping_id": "d-overdue",
                    }
                ],
                "pending": 1,
                "defaulted": 2,
                "vetoed": 2,
                "overdue_unactuated": 1,
            },
        )

    def test_absent_journal_reads_as_empty(self):
        os.environ["GAP_OVERVIEW_DECISION_JOURNAL"] = str(
            self.tmp / "no-journal.json"
        )
        write(self.tmp / "outbox.json", json.dumps({"pings": []}))
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        self.assertEqual(
            ov["decisions"],
            {
                "present": False,
                "classes": {},
                "overdue": [],
                "pending": 0,
                "defaulted": 0,
                "vetoed": 0,
                "overdue_unactuated": 0,
            },
        )


if __name__ == "__main__":
    unittest.main()

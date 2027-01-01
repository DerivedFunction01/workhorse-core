"""Pins for bin/gap-overview: the deterministic-leg predicates."""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import MOD, NOW1, stage_runs, write
import testsupport


class GapOverviewPredicateCase(unittest.TestCase):
    """The deterministic-leg predicates: frozen evidence per non-terminal run, sampler age/staleness per session, and the tenant census with its concentration face, in production shapes (the run record's fields, the classify form of the venue-state file, whose jobs face is the census; the lease record stands as history the census never reads).
    A sibling fixture, not the base case's: the base case's expectations pin its own population exactly."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        self._run_records = []

        def stage(record):
            self._run_records.append(record)
            stage_runs(self.tmp / "runs.db", self._run_records)

        self._stage_run = stage
        stage(
            {
                "run_id": "fresh-run",
                "job": "gate-job",
                "caller": "lane-a",
                "state": "running",
                "session": "teal",
                "started_at": "2026-11-28T11:55:00+00:00",
                "last_evidence_at": "2026-11-28T11:59:00+00:00",
                "timeout_s": 3600,
            }
        )
        stage(
            {
                "run_id": "never-ev",
                "job": "gate-job",
                "caller": "lane-a",
                "state": "running",
                "session": "teal",
                "started_at": "2026-11-28T05:00:00+00:00",
                "last_evidence_at": "2026-11-28T05:00:00+00:00",
                "timeout_s": 3600,
            }
        )
        for run_id, started, evidence in (
            ("frozen-run", "2026-11-28T11:30:00+00:00",
             "2026-11-28T11:43:20+00:00"),
            ("bound-run", "2026-11-28T11:30:00+00:00",
             "2026-11-28T11:45:00+00:00"),
            ("warm-run", "2026-11-28T11:30:00+00:00",
             "2026-11-28T11:50:00+00:00"),
        ):
            stage(
                {
                    "run_id": run_id,
                    "job": "gate-job",
                    "caller": "lane-a",
                    "state": "polling",
                    "session": "teal",
                    "started_at": started,
                    "last_evidence_at": evidence,
                    "timeout_s": 18000,
                }
            )
        def standing(run_id):
            return {
                "run_id": run_id,
                "caller": "lane-a",
                "root_pid": 4242,
                "tree_alive": True,
                "cpu_s": 12.0,
                "cpu_delta_s": 1.0,
                "rss_bytes": None,
                "verdict": "advancing",
            }

        var = self.tmp / "venue-var"
        write(
            var / "venue-state-opal.json",
            json.dumps({"classification": "live"}),
        )
        write(
            var / "venue-state-teal.json",
            json.dumps(
                {
                    "venue": "teal",
                    "state": "advancing",
                    "sampled_at": "2026-11-28T11:40:00+00:00",
                    "pids_current": 3,
                    "pids_capacity": 100,
                    "jobs": [
                        standing("r1"),
                        standing("r2"),
                        standing("r3"),
                    ],
                }
            ),
        )
        write(
            var / "venue-state-hazel.json",
            json.dumps(
                {
                    "classification": "live",
                    "sampled_at": "2026-11-28T11:59:00+00:00",
                }
            ),
        )
        write(
            var / "lease-teal.json",
            json.dumps(
                {
                    "session": "teal",
                    "caller": "lane-a",
                    "shape": "cpu-highram",
                    # Five ids, two of them settled history: the lease list only grows, and the census never reads it:
                    # teal's three tenants stand on its sampler face.
                    "jobs": ["r1", "r2", "r3", "r4-done",
                             "r5-done"],
                }
            ),
        )
        write(
            var / "lease-hazel.json",
            json.dumps({"session": "hazel", "jobs": []}),
        )
        write(
            var / "lease-spend.json",
            json.dumps({"jobs": ["not-a-session"]}),
        )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(self.tmp / "repos.json"),
                "GAP_OVERVIEW_RUNS_DB": str(self.tmp / "runs.db"),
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
                "GAP_OVERVIEW_SPECIMEN_STATE": str(
                    self.tmp / "specimen" / "state.json"
                ),
                "GAP_OVERVIEW_SPECIMEN_HEARTBEAT": str(
                    self.tmp / "specimen" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_OUTBOX": str(self.tmp / "outbox.json"),
                "GAP_OVERVIEW_VENUE_VAR": str(var),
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

    def test_frozen_evidence_is_its_own_field_beside_the_bounds(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        runs = {r["run_id"]: r for r in ov["runs"]}
        self.assertEqual(runs["frozen-run"]["evidence_age_s"], 1000)
        self.assertTrue(runs["frozen-run"]["frozen_evidence"])
        self.assertEqual(runs["frozen-run"]["job"], "gate-job")
        self.assertEqual(runs["frozen-run"]["caller"], "lane-a")
        # At the bound exactly, the flag stands (>=).
        self.assertEqual(runs["bound-run"]["evidence_age_s"], 900)
        self.assertTrue(runs["bound-run"]["frozen_evidence"])
        self.assertEqual(runs["warm-run"]["evidence_age_s"], 600)
        self.assertFalse(runs["warm-run"]["frozen_evidence"])
        self.assertFalse(runs["fresh-run"]["frozen_evidence"])
        self.assertTrue(runs["never-ev"]["frozen_evidence"])
        # Frozen at 900 s is not yet a bound-based flag:
        # the flag rides its own field, not the flagged set.
        flagged_ids = {i["id"] for i in ov["flagged"]}
        self.assertNotIn("run:frozen-run", flagged_ids)
        self.assertNotIn("run:bound-run", flagged_ids)
        # And a flagged run entry carries the field too.
        never = next(
            i for i in ov["flagged"] if i["id"] == "run:never-ev"
        )
        self.assertTrue(never["frozen_evidence"])
        self.assertEqual(never["evidence_age_s"], 7 * 3600)
        self.assertEqual(MOD.FROZEN_EVIDENCE_S, 900)

    def test_sampler_age_staleness_and_tenant_census(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        sessions = {s["session"]: s for s in ov["sessions"]}
        self.assertEqual(
            set(sessions), {"opal", "teal", "hazel"}
        )
        teal = sessions["teal"]
        self.assertEqual(teal["state"], "advancing")
        self.assertEqual(teal["sample_age_s"], 1200)
        self.assertTrue(teal["sampler_stale"])
        # The census is the sampler face's three standing jobs, not the lease list's five ids (two are settled history), and not the five
        # non-terminal run records naming teal: where the sampler projects a jobs face, that face governs.
        self.assertEqual(teal["tenants"], 3)
        self.assertFalse(teal["idle_state_with_tenants"])
        self.assertTrue(teal["live"])
        hazel = sessions["hazel"]
        self.assertEqual(hazel["state"], "live")
        self.assertEqual(hazel["sample_age_s"], 60)
        self.assertFalse(hazel["sampler_stale"])
        self.assertEqual(hazel["tenants"], 0)
        # The base fixture's state file carries no
        # sampled_at: age unknown, never stale.
        opal = sessions["opal"]
        self.assertIsNone(opal["sample_age_s"])
        self.assertFalse(opal["sampler_stale"])
        self.assertEqual(opal["tenants"], 0)
        self.assertEqual(MOD.SAMPLER_STALE_S, 900)

    def test_sampler_staleness_reads_the_declared_backoff(self):
        # The specimen pair from the live store: a sample
        # aged 1125 s against a declared 960 s backoff
        # whose next read stands eleven minutes out never
        # flags; a sample aged past its interval plus the
        # flat bound, with the declared read long past,
        # still does. Both targets are live sessions, so
        # the gone-scoping does not mask the verdicts.
        from datetime import datetime, timezone

        now1 = datetime(2026, 11, 28, 12, 0, 0,
                        tzinfo=timezone.utc)
        var = self.tmp / "venue-var"
        write(
            var / "venue-state-birch.json",
            json.dumps(
                {
                    "venue": "birch",
                    "state": "advancing",
                    "sampled_at": "2026-11-28T11:41:15+00:00",
                    "jobs": [],
                }
            ),
        )
        write(
            var / "venue-sample-backoff-birch.json",
            json.dumps(
                {
                    "interval_s": 960,
                    "live": False,
                    "next_read_at": now1.timestamp() + 660,
                }
            ),
        )
        write(
            var / "venue-state-cedar.json",
            json.dumps(
                {
                    "venue": "cedar",
                    "state": "advancing",
                    "sampled_at": "2026-11-28T11:10:00+00:00",
                    "jobs": [],
                }
            ),
        )
        write(
            var / "venue-sample-backoff-cedar.json",
            json.dumps(
                {
                    "interval_s": 960,
                    "live": False,
                    "next_read_at": now1.timestamp() - 3600,
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        sessions = {s["session"]: s
                    for s in self.overview()["sessions"]}
        birch = sessions["birch"]
        self.assertEqual(birch["sample_age_s"], 1125)
        self.assertEqual(birch["sampler_backoff_interval_s"], 960)
        self.assertFalse(birch["sampler_stale"])
        cedar = sessions["cedar"]
        self.assertEqual(cedar["sample_age_s"], 3000)
        self.assertTrue(cedar["sampler_stale"])
        # The flat-bound session from the base fixture is
        # unchanged: no backoff record stands for teal.
        self.assertTrue(sessions["teal"]["sampler_stale"])
        self.assertNotIn("sampler_backoff_interval_s",
                         sessions["teal"])

    def test_sampler_staleness_reads_the_sample_store(self):
        # The sampler writes the sample store, not the
        # face files (the refresh plan's ninth step): a
        # target whose face stamp froze at the last
        # face-file write reads its age from the store's
        # latest sample — fresh in the store, it never
        # flags; and the store governs in the convicting
        # direction too, against a fresh face stamp.
        from datetime import datetime, timezone

        now1 = datetime(2026, 11, 28, 12, 0, 0,
                        tzinfo=timezone.utc)
        var = self.tmp / "venue-var"
        write(
            var / "venue-state-birch.json",
            json.dumps(
                {
                    "venue": "birch",
                    "state": "advancing",
                    "sampled_at": "2026-11-28T10:00:00+00:00",
                    "jobs": [],
                }
            ),
        )
        write(
            var / "venue-samples-birch.jsonl",
            json.dumps(
                {"venue": "birch",
                 "at": "2026-11-28T11:30:00+00:00"}
            ) + "\n" + json.dumps(
                {"venue": "birch",
                 "at": "2026-11-28T11:58:20+00:00"}
            ) + "\n",
        )
        write(
            var / "venue-state-cedar.json",
            json.dumps(
                {
                    "venue": "cedar",
                    "state": "advancing",
                    "sampled_at": "2026-11-28T11:59:00+00:00",
                    "jobs": [],
                }
            ),
        )
        write(
            var / "venue-samples-cedar.jsonl",
            json.dumps(
                {"venue": "cedar",
                 "at": "2026-11-28T11:00:00+00:00"}
            ) + "\n",
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        sessions = {s["session"]: s
                    for s in self.overview()["sessions"]}
        birch = sessions["birch"]
        self.assertEqual(birch["sample_age_s"], 100)
        self.assertFalse(birch["sampler_stale"])
        cedar = sessions["cedar"]
        self.assertEqual(cedar["sample_age_s"], 3600)
        self.assertTrue(cedar["sampler_stale"])

    def test_lease_target_folds_into_the_machines_entry(self):
        # A local venue's two faces: the sampler reads the machine under its target name, the lease record stands under the lease's session
        # name and names the target. The overview carries the machine once, keyed by the target, with the lease face folded in and the lease name as its alias: a still-up check keyed to either name finds the sampler's payload.
        var = self.tmp / "venue-var"
        write(
            var / "venue-state-fleet.json",
            json.dumps(
                {
                    "venue": "fleet",
                    "state": "idle",
                    "sampled_at": "2026-11-28T11:59:00+00:00",
                    "pids_current": 7,
                    "pids_capacity": 4096,
                    "jobs": [],
                }
            ),
        )
        write(
            var / "lease-local-fleet.json",
            json.dumps(
                {
                    "session": "local-fleet",
                    "target": "fleet",
                    "venue": "local",
                    "jobs": ["r1"],
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        sessions = {s["session"]: s for s in ov["sessions"]}
        self.assertNotIn("local-fleet", sessions)
        fleet = sessions["fleet"]
        self.assertEqual(fleet["lease_session"], "local-fleet")
        self.assertTrue(fleet["lease_present"])
        self.assertEqual(fleet["tenants"], 1)
        self.assertEqual(fleet["state"], "idle")
        self.assertEqual(fleet["sample_age_s"], 60)
        self.assertTrue(fleet["live"])

    def test_gone_session_ancient_sample_never_flags_stale(self):
        # The sampler's terminal face: a session whose lease record has left the store stands state "gone", its state file terminalized in
        # place: it never advances again by design, so however ancient the sample, its age is not neglect and the flag stays down (the actuation leg posts nothing for it). The age itself still rides the entry.
        var = self.tmp / "venue-var"
        write(
            var / "venue-state-coral.json",
            json.dumps(
                {
                    "venue": "coral",
                    "state": "gone",
                    "sampled_at": "2026-11-20T12:00:00+00:00",
                    "pids_current": 0,
                    "pids_capacity": None,
                    "jobs": [],
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        sessions = {s["session"]: s for s in ov["sessions"]}
        coral = sessions["coral"]
        self.assertEqual(coral["state"], "gone")
        self.assertEqual(coral["sample_age_s"], 8 * 86400)
        self.assertFalse(coral["lease_present"])
        self.assertFalse(coral["live"])
        self.assertFalse(coral["sampler_stale"])

    def test_carried_sessions_keep_the_staleness_face(self):
        # The boundary the gone scope must not cross: a session the sampler still carries keeps its staleness face however its state file
        # reads. An "unreachable" session is dark, not gone: it returns when its venue answers again; and a "gone" state file whose lease record stands again is the return window before its first fresh sample. In both, an un-advanced sample is a true reading and flags exactly as a live session's does.
        var = self.tmp / "venue-var"
        write(
            var / "venue-state-amber.json",
            json.dumps(
                {
                    "venue": "amber",
                    "state": "unreachable",
                    "sampled_at": "2026-11-28T11:40:00+00:00",
                    "pids_current": None,
                    "pids_capacity": None,
                    "jobs": [],
                }
            ),
        )
        write(
            var / "lease-amber.json",
            json.dumps({"session": "amber", "jobs": []}),
        )
        write(
            var / "venue-state-coral.json",
            json.dumps(
                {
                    "venue": "coral",
                    "state": "gone",
                    "sampled_at": "2026-11-28T11:40:00+00:00",
                    "pids_current": 0,
                    "pids_capacity": None,
                    "jobs": [],
                }
            ),
        )
        write(
            var / "lease-coral.json",
            json.dumps({"session": "coral", "jobs": []}),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        sessions = {s["session"]: s for s in ov["sessions"]}
        for name in ("amber", "coral"):
            entry = sessions[name]
            self.assertTrue(entry["live"], name)
            self.assertEqual(entry["sample_age_s"], 1200, name)
            self.assertTrue(entry["sampler_stale"], name)

    def test_concentration_face_names_both_sides(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        conc = ov["concentration"]
        self.assertTrue(conc["concentrated"])
        self.assertEqual(conc["heavy"], ["teal"])
        self.assertEqual(conc["empty"], ["hazel", "opal"])
        self.assertEqual(conc["tenant_bound"], 3)
        self.assertEqual(MOD.CONCENTRATION_TENANTS, 3)

    def test_concentration_needs_an_empty_live_session(self):
        (self.tmp / "venue-var" / "venue-state-hazel.json").unlink()
        (self.tmp / "venue-var" / "lease-hazel.json").unlink()
        (self.tmp / "venue-var" / "venue-state-opal.json").unlink()
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        conc = ov["concentration"]
        self.assertFalse(conc["concentrated"])
        self.assertEqual(conc["heavy"], ["teal"])
        self.assertEqual(conc["empty"], [])

    def test_lease_history_is_not_tenancy(self):
        # The regression specimen: a session whose lease record carries only historical job ids while the sampler reads it idle with an
        # empty jobs face. The lease list only grows, so a census from it reads tenants >= 1 forever and the sweep's tenant-free test can never pass; the cured census reads the live face: zero tenants, and the session is idle-eligible (the sweep's composition: live, sampler state idle, tenant-free, no contradiction flag).
        var = self.tmp / "venue-var"
        write(
            var / "venue-state-quartz.json",
            json.dumps(
                {
                    "venue": "quartz",
                    "state": "idle",
                    "sampled_at": "2026-11-28T11:59:00+00:00",
                    "pids_current": 0,
                    "pids_capacity": 100,
                    "jobs": [],
                }
            ),
        )
        write(
            var / "lease-quartz.json",
            json.dumps(
                {
                    "session": "quartz",
                    "jobs": ["old-1", "old-2", "old-3",
                             "old-4"],
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        sessions = {s["session"]: s for s in ov["sessions"]}
        quartz = sessions["quartz"]
        self.assertEqual(quartz["state"], "idle")
        self.assertTrue(quartz["live"])
        self.assertEqual(quartz["tenants"], 0)
        self.assertFalse(quartz["idle_state_with_tenants"])
        self.assertIn("quartz", ov["concentration"]["empty"])

    def test_only_standing_faces_count_as_tenants(self):
        # The census derivation is the classifier's own: a pre-launch face stands on its run directory, not a job tree, and a gone face's
        # tree is dead: neither is a tenant beside the one standing job.
        def face(run_id, verdict, alive):
            return {
                "run_id": run_id,
                "caller": "lane-a",
                "root_pid": 4242,
                "tree_alive": alive,
                "cpu_s": 12.0,
                "cpu_delta_s": 0.0,
                "rss_bytes": None,
                "verdict": verdict,
            }

        var = self.tmp / "venue-var"
        write(
            var / "venue-state-beryl.json",
            json.dumps(
                {
                    "venue": "beryl",
                    "state": "advancing",
                    "sampled_at": "2026-11-28T11:59:00+00:00",
                    "pids_current": 1,
                    "pids_capacity": 100,
                    "jobs": [
                        face("live-one", "advancing", True),
                        face("not-yet", "pre-launch", True),
                        face("dead-one", "gone", False),
                    ],
                }
            ),
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        sessions = {s["session"]: s for s in ov["sessions"]}
        beryl = sessions["beryl"]
        self.assertEqual(beryl["tenants"], 1)
        self.assertFalse(beryl["idle_state_with_tenants"])

    def test_idle_with_record_tenants_flags_the_contradiction(self):
        # A session the sampler projects no jobs face for is censused from the run records naming it: one non-terminal record stands as a
        # tenant while a terminal record beside it is settled history. The sampler reads the session idle, so the two faces contradict: the overview surfaces the measure defect on the entry, never a not-tenant-free rationale.
        var = self.tmp / "venue-var"
        write(
            var / "venue-state-opal.json",
            json.dumps(
                {
                    "venue": "opal",
                    "state": "idle",
                    "sampled_at": "2026-11-28T11:59:00+00:00",
                    "pids_current": 0,
                    "pids_capacity": 100,
                }
            ),
        )
        write(
            var / "lease-opal.json",
            json.dumps({"session": "opal", "jobs": []}),
        )
        self._stage_run(
            {
                "run_id": "opal-live",
                "job": "gate-job",
                "caller": "lane-a",
                "state": "running",
                "session": "opal",
                "started_at": "2026-11-28T11:55:00+00:00",
                "last_evidence_at": "2026-11-28T11:59:00+00:00",
                "timeout_s": 3600,
            }
        )
        self._stage_run(
            {
                "run_id": "opal-done",
                "job": "gate-job",
                "caller": "lane-a",
                "state": "succeeded",
                "session": "opal",
                "started_at": "2026-11-28T11:00:00+00:00",
                "last_evidence_at": "2026-11-28T11:30:00+00:00",
                "timeout_s": 3600,
            }
        )
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        sessions = {s["session"]: s for s in ov["sessions"]}
        opal = sessions["opal"]
        self.assertEqual(opal["state"], "idle")
        self.assertEqual(opal["tenants"], 1)
        self.assertTrue(opal["idle_state_with_tenants"])


class GapOverviewHuskCase(unittest.TestCase):
    """The husk face: the sampler's per-job verdicts joined to the runs by run id (bin/gap_husk.py), with ripeness keyed on the verdict's own ages: a wedged verdict past its grace anchor or its record's timeout, a pre-launch verdict past the legitimate hold on the launcher clock. Production shapes: the classify form of the venue-state file (its per-job verdicts), the run record's own stamps.
    The populations the frozen-evidence predicate never reaches: a wedged job whose record evidence stays fresh, a pre-launch husk in claiming with no evidence stamp, and a gone session's carried job read from its frozen state file."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        records = []

        def run(run_id, state, session, **fields):
            record = {
                "run_id": run_id,
                "job": "gate-job",
                "caller": "lane-a",
                "state": state,
                "session": session,
            }
            record.update(fields)
            records.append(record)

        fresh = "2026-11-28T11:59:30+00:00"
        run("wedged-fresh", "running", "teal",
            started_at="2026-11-28T11:00:00+00:00",
            last_evidence_at=fresh, timeout_s=18000)
        run("wedged-young", "running", "teal",
            started_at="2026-11-28T11:55:00+00:00",
            last_evidence_at=fresh, timeout_s=18000)
        run("wedged-timeout", "running", "teal",
            started_at="2026-11-28T11:50:00+00:00",
            last_evidence_at=fresh, timeout_s=300)
        run("prelaunch-old", "claiming", "teal",
            started_at="2026-11-28T08:00:00+00:00")
        run("prelaunch-window", "claiming", "teal",
            started_at="2026-11-28T08:00:00+00:00",
            launch_window_at=fresh)
        run("gone-wedged", "polling", "coral",
            started_at="2026-11-28T10:00:00+00:00",
            last_evidence_at=fresh, timeout_s=18000)
        run("plain-run", "running", "teal",
            started_at="2026-11-28T11:55:00+00:00",
            last_evidence_at=fresh, timeout_s=18000)
        stage_runs(self.tmp / "runs.db", records)

        def job(run_id, verdict):
            return {
                "run_id": run_id,
                "caller": "lane-a",
                "root_pid": 4242,
                "tree_alive": True,
                "cpu_s": 12.0,
                "cpu_delta_s": 0.0,
                "rss_bytes": None,
                "verdict": verdict,
            }

        var = self.tmp / "venue-var"
        write(
            var / "venue-state-teal.json",
            json.dumps(
                {
                    "venue": "teal",
                    "state": "advancing",
                    "sampled_at": "2026-11-28T11:59:00+00:00",
                    "pids_current": 3,
                    "pids_capacity": 100,
                    "jobs": [
                        job("wedged-fresh", "wedged"),
                        job("wedged-young", "wedged"),
                        job("wedged-timeout", "wedged"),
                        job("prelaunch-old", "pre-launch"),
                        job("prelaunch-window", "pre-launch"),
                    ],
                }
            ),
        )
        write(
            var / "venue-state-coral.json",
            json.dumps(
                {
                    "venue": "coral",
                    "state": "gone",
                    "sampled_at": "2026-11-20T12:00:00+00:00",
                    "pids_current": 0,
                    "pids_capacity": 100,
                    "jobs": [job("gone-wedged", "wedged")],
                }
            ),
        )
        os.environ.update(
            {
                "GAP_OVERVIEW_ARMED_DIR": str(armed),
                "GAP_OVERVIEW_REPOS_REGISTRY": str(self.tmp / "repos.json"),
                "GAP_OVERVIEW_RUNS_DB": str(self.tmp / "runs.db"),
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
                "GAP_OVERVIEW_SPECIMEN_STATE": str(
                    self.tmp / "specimen" / "state.json"
                ),
                "GAP_OVERVIEW_SPECIMEN_HEARTBEAT": str(
                    self.tmp / "specimen" / "heartbeat.jsonl"
                ),
                "GAP_OVERVIEW_OUTBOX": str(self.tmp / "outbox.json"),
                "GAP_OVERVIEW_VENUE_VAR": str(var),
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

    def test_wedged_verdict_ripens_on_its_grace_anchor(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        # The specimen class entire: the record evidence stays fresh, the frozen predicate never trips,
        # and the wedged verdict ripens on its own age.
        fresh = runs["wedged-fresh"]
        self.assertFalse(fresh["frozen_evidence"])
        self.assertEqual(fresh["evidence_age_s"], 30)
        self.assertEqual(fresh["verdict"], "wedged")
        self.assertEqual(fresh["verdict_session"], "teal")
        self.assertEqual(fresh["verdict_age_s"], 3600)
        self.assertTrue(fresh["husk_ripened"])
        self.assertEqual(fresh["husk_basis"], "wedged")
        # The face's kind rides beside the ripening: a
        # classify-form job stands on the process read.
        self.assertEqual(fresh["husk_face"], "process")
        # The timeout leg of the same verdict: inside the
        # grace, past the record's own timeout.
        timed = runs["wedged-timeout"]
        self.assertEqual(timed["verdict_age_s"], 600)
        self.assertTrue(timed["husk_ripened"])
        self.assertEqual(timed["husk_basis"], "wedged")

    def test_wedged_verdict_inside_its_grace_does_not_ripen(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        young = runs["wedged-young"]
        self.assertEqual(young["verdict"], "wedged")
        self.assertEqual(young["verdict_age_s"], 300)
        self.assertFalse(young["husk_ripened"])
        self.assertIsNone(young["husk_basis"])

    def test_prelaunch_claiming_husk_enters_and_ripens(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        runs = {r["run_id"]: r for r in ov["runs"]}
        # A claiming record enters the runs section on its verdict alone: outside the state trio, and carrying no evidence stamp for the
        # frozen predicate to read.
        old = runs["prelaunch-old"]
        self.assertEqual(old["state"], "claiming")
        self.assertIsNone(old["evidence_age_s"])
        self.assertFalse(old["frozen_evidence"])
        self.assertEqual(old["verdict"], "pre-launch")
        self.assertEqual(old["verdict_age_s"], 14400)
        self.assertTrue(old["husk_ripened"])
        self.assertEqual(old["husk_basis"], "pre-launch")
        # A pre-launch window still landing files keeps its launcher stamps fresh: inside the hold,
        # however old its birth.
        window = runs["prelaunch-window"]
        self.assertEqual(window["verdict"], "pre-launch")
        self.assertEqual(window["verdict_age_s"], 30)
        self.assertFalse(window["husk_ripened"])
        # None of the husk population flags on the
        # record-bound predicates.
        flagged_ids = {i["id"] for i in ov["flagged"]}
        for run_id in runs:
            self.assertNotIn(f"run:{run_id}", flagged_ids)

    def test_gone_sessions_wedged_job_ripens_from_its_frozen_file(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        gone = runs["gone-wedged"]
        self.assertEqual(gone["verdict"], "wedged")
        self.assertEqual(gone["verdict_session"], "coral")
        self.assertEqual(gone["verdict_age_s"], 7200)
        self.assertTrue(gone["husk_ripened"])
        self.assertEqual(gone["husk_basis"], "wedged")
        # A run with no verdict anywhere carries the
        # face as an honest absence.
        plain = runs["plain-run"]
        self.assertIsNone(plain["verdict"])
        self.assertIsNone(plain["verdict_session"])
        self.assertIsNone(plain["verdict_age_s"])
        self.assertFalse(plain["husk_ripened"])
        self.assertIsNone(plain["husk_basis"])
        self.assertIsNone(plain["husk_face"])

    def test_husk_bounds_are_the_venue_homes_values(self):
        # The leaf loads its bounds from their homes, venue_classify's grace and starting_settle's
        # stale-starting bound, and these pins convict any drift between the leaf and the homes.
        self.assertEqual(MOD._husk.GRACE_S, 600)
        self.assertEqual(MOD._husk.PRELAUNCH_HOLD_S, 7200)
if __name__ == "__main__":
    unittest.main()

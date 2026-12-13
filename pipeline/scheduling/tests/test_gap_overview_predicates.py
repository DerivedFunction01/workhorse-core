"""Pins for bin/gap-overview: the deterministic-leg predicates."""

import json
import os
import unittest
from pathlib import Path

from tests.gap_overview_fixtures import MOD, NOW1, write
import testsupport


class GapOverviewPredicateCase(unittest.TestCase):
    """The deterministic-leg predicates: frozen evidence
    per non-terminal run, sampler age/staleness per
    session, and the tenant census with its
    concentration face — production shapes (the run
    record's fields, the classify form of the
    venue-state file, the lease record's jobs list).
    A sibling fixture, not the base case's: the base
    case's expectations pin its own population exactly."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        runs = self.tmp / "runs"
        write(
            runs / "fresh-run.json",
            json.dumps(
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
            ),
        )
        write(
            runs / "never-ev.json",
            json.dumps(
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
            ),
        )
        for run_id, started, evidence in (
            ("frozen-run", "2026-11-28T11:30:00+00:00",
             "2026-11-28T11:43:20+00:00"),
            ("bound-run", "2026-11-28T11:30:00+00:00",
             "2026-11-28T11:45:00+00:00"),
            ("warm-run", "2026-11-28T11:30:00+00:00",
             "2026-11-28T11:50:00+00:00"),
        ):
            write(
                runs / f"{run_id}.json",
                json.dumps(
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
                ),
            )
        var = self.tmp / "venue-var"
        write(
            var / "venue-state-msi.json",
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
                    "jobs": [],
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
                    "jobs": ["r1", "r2", "r3"],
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
            set(sessions), {"msi", "teal", "hazel"}
        )
        teal = sessions["teal"]
        self.assertEqual(teal["state"], "advancing")
        self.assertEqual(teal["sample_age_s"], 1200)
        self.assertTrue(teal["sampler_stale"])
        self.assertEqual(teal["tenants"], 3)
        self.assertTrue(teal["live"])
        hazel = sessions["hazel"]
        self.assertEqual(hazel["state"], "live")
        self.assertEqual(hazel["sample_age_s"], 60)
        self.assertFalse(hazel["sampler_stale"])
        self.assertEqual(hazel["tenants"], 0)
        # The base fixture's state file carries no
        # sampled_at: age unknown, never stale.
        msi = sessions["msi"]
        self.assertIsNone(msi["sample_age_s"])
        self.assertFalse(msi["sampler_stale"])
        self.assertEqual(msi["tenants"], 0)
        self.assertEqual(MOD.SAMPLER_STALE_S, 900)

    def test_lease_target_folds_into_the_machines_entry(self):
        # A local venue's two faces: the sampler reads
        # the machine under its target name, the lease
        # record stands under the lease's session name
        # and names the target. The overview carries the
        # machine once, keyed by the target, with the
        # lease face folded in and the lease name as its
        # alias — a still-up check keyed to either name
        # finds the sampler's payload.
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
        # The sampler's terminal face: a session whose
        # lease record has left the store stands state
        # "gone", its state file terminalized in place —
        # it never advances again by design, so however
        # ancient the sample, its age is not neglect and
        # the flag stays down (the actuation leg posts
        # nothing for it). The age itself still rides
        # the entry.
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
        # The boundary the gone scope must not cross: a
        # session the sampler still carries keeps its
        # staleness face however its state file reads.
        # An "unreachable" session is dark, not gone —
        # it returns when its venue answers again — and
        # a "gone" state file whose lease record stands
        # again is the return window before its first
        # fresh sample. In both, an un-advanced sample
        # is a true reading and flags exactly as a live
        # session's does.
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
        self.assertEqual(conc["empty"], ["hazel", "msi"])
        self.assertEqual(conc["tenant_bound"], 3)
        self.assertEqual(MOD.CONCENTRATION_TENANTS, 3)

    def test_concentration_needs_an_empty_live_session(self):
        (self.tmp / "venue-var" / "venue-state-hazel.json").unlink()
        (self.tmp / "venue-var" / "lease-hazel.json").unlink()
        (self.tmp / "venue-var" / "venue-state-msi.json").unlink()
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        conc = ov["concentration"]
        self.assertFalse(conc["concentrated"])
        self.assertEqual(conc["heavy"], ["teal"])
        self.assertEqual(conc["empty"], [])


class GapOverviewHuskCase(unittest.TestCase):
    """The husk face: the sampler's per-job verdicts
    joined to the runs by run id (bin/gap_husk.py), with
    ripeness keyed on the verdict's own ages — a wedged
    verdict past its grace anchor or its record's
    timeout, a pre-launch verdict past the legitimate
    hold on the launcher clock. Production shapes: the
    classify form of the venue-state file (its per-job
    verdicts), the run record's own stamps. The
    populations the frozen-evidence predicate never
    reaches: a wedged job whose record evidence stays
    fresh, a pre-launch husk in claiming with no
    evidence stamp, and a gone session's carried job
    read from its frozen state file."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        runs = self.tmp / "runs"

        def run(run_id, state, session, **fields):
            record = {
                "run_id": run_id,
                "job": "gate-job",
                "caller": "lane-a",
                "state": state,
                "session": session,
            }
            record.update(fields)
            write(runs / f"{run_id}.json", json.dumps(record))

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
        # The specimen class entire: the record evidence
        # stays fresh — the frozen predicate never trips —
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
        # A claiming record enters the runs section on
        # its verdict alone — outside the state trio, and
        # carrying no evidence stamp for the frozen
        # predicate to read.
        old = runs["prelaunch-old"]
        self.assertEqual(old["state"], "claiming")
        self.assertIsNone(old["evidence_age_s"])
        self.assertFalse(old["frozen_evidence"])
        self.assertEqual(old["verdict"], "pre-launch")
        self.assertEqual(old["verdict_age_s"], 14400)
        self.assertTrue(old["husk_ripened"])
        self.assertEqual(old["husk_basis"], "pre-launch")
        # A pre-launch window still landing files keeps
        # its launcher stamps fresh: inside the hold,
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
        # The leaf loads its bounds from their homes —
        # venue_classify's grace and starting_settle's
        # stale-starting bound — and these pins convict
        # any drift between the leaf and the homes.
        self.assertEqual(MOD._husk.GRACE_S, 600)
        self.assertEqual(MOD._husk.PRELAUNCH_HOLD_S, 7200)


class GapOverviewHeldCase(unittest.TestCase):
    """The held face: a held record in the runs section
    carrying its hold block and admission_open, composed
    from the sampler's venue-state face at the hold's
    state key in step 1's saturation terms (bin/gap_held.py)
    — counted held in its lane, never live, frozen_evidence
    never set at any age, and no husk verdict joined.
    Production shapes: the run record's hold block as
    held.compose_hold stamps it, the venue-state file's
    standing fields. Fictional sessions throughout."""

    def setUp(self):
        self.tmp = Path(testsupport.scratch_dir())
        self.addCleanup(testsupport.release, self.tmp)
        self.addCleanup(self._cleanup_env)
        self._old_env = dict(os.environ)
        armed = self.tmp / "armed"
        armed.mkdir(parents=True)
        write(self.tmp / "repos.json", json.dumps({"repos": {}}))
        write(self.tmp / "callers.json", json.dumps({}))
        runs = self.tmp / "runs"

        def hold(target, key, sampled):
            return {
                "target": target,
                "face": "session",
                "state_key": key,
                "verdict": "saturated",
                "pids_current": 90,
                "pids_capacity": 100,
                "sampled_at": sampled,
                "held_at": "2026-11-28T11:58:30+00:00",
                "held_count": 1,
                "attempts": 0,
                "last_read_at": "2026-11-28T11:58:30+00:00",
                "last_reading": {
                    "verdict": "saturated",
                    "venue": target,
                    "pids_current": 90,
                    "pids_capacity": 100,
                    "sampled_at": sampled,
                    "memory_current_bytes": None,
                    "memory_max_bytes": None,
                },
                "exit": None,
            }

        def held_run(run_id, target, key, sampled):
            write(
                runs / f"{run_id}.json",
                json.dumps(
                    {
                        "run_id": run_id,
                        "job": "gate-job",
                        "caller": "lane-a",
                        "state": "held",
                        "session": None,
                        "started_at": "2026-11-28T11:30:00+00:00",
                        "last_evidence_at": "2026-11-28T11:30:00+00:00",
                        "timeout_s": 18000,
                        "hold": hold(target, key, sampled),
                    }
                ),
            )

        held_run("held-open", "violet", "violet",
                 "2026-11-28T11:58:00+00:00")
        held_run("held-closed", "indigo", "indigo",
                 "2026-11-28T11:58:00+00:00")
        held_run("held-stale", "ochre", "ochre",
                 "2026-11-28T11:00:00+00:00")
        write(
            runs / "plain-run.json",
            json.dumps(
                {
                    "run_id": "plain-run",
                    "job": "gate-job",
                    "caller": "lane-a",
                    "state": "running",
                    "session": "violet",
                    "started_at": "2026-11-28T11:55:00+00:00",
                    "last_evidence_at": "2026-11-28T11:59:30+00:00",
                    "timeout_s": 18000,
                }
            ),
        )
        var = self.tmp / "venue-var"
        for name, state, sampled in (
            ("violet", "advancing", "2026-11-28T11:59:00+00:00"),
            ("indigo", "saturated", "2026-11-28T11:59:00+00:00"),
            ("ochre", "saturated", "2026-11-28T11:00:00+00:00"),
        ):
            write(
                var / f"venue-state-{name}.json",
                json.dumps(
                    {
                        "venue": name,
                        "state": state,
                        "sampled_at": sampled,
                        "pids_current": 90 if state == "saturated" else 3,
                        "pids_capacity": 100,
                        "jobs": [],
                    }
                ),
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

    def test_held_entry_carries_its_hold_face_and_admission(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        open_ = runs["held-open"]
        self.assertEqual(open_["state"], "held")
        self.assertIsNone(open_["session"])
        face = open_["hold"]
        self.assertEqual(face["target"], "violet")
        self.assertEqual(face["face"], "session")
        self.assertEqual(face["state_key"], "violet")
        self.assertEqual(face["verdict"], "saturated")
        self.assertEqual(face["pids_current"], 90)
        self.assertEqual(face["pids_capacity"], 100)
        self.assertEqual(face["held_at"], "2026-11-28T11:58:30+00:00")
        self.assertEqual(face["held_count"], 1)
        self.assertEqual(face["attempts"], 0)
        self.assertIsNone(face["exit"])
        self.assertEqual(
            face["last_reading"]["sampled_at"],
            "2026-11-28T11:58:00+00:00",
        )
        # The record's own timeout_s rides the entry —
        # the terminal bound the driver prices against
        # the hold's age (step 4).
        self.assertEqual(open_["timeout_s"], 18000)
        # The target's face has drained on a fresh file:
        # admission stands open.
        self.assertTrue(open_["admission_open"])
        # A fresh saturated face at the state key closes it.
        self.assertFalse(runs["held-closed"]["admission_open"])
        # A stale saturated face admits — a measure's
        # silence is not a verdict.
        self.assertTrue(runs["held-stale"]["admission_open"])

    def test_held_never_live_never_frozen_no_husk_no_flag(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        ov = self.overview()
        runs = {r["run_id"]: r for r in ov["runs"]}
        for run_id in ("held-open", "held-closed", "held-stale"):
            entry = runs[run_id]
            # Evidence aged 1800 s — past every bound —
            # and the flag still never sets on a held run.
            self.assertEqual(entry["evidence_age_s"], 1800, run_id)
            self.assertFalse(entry["frozen_evidence"], run_id)
            self.assertIsNone(entry["verdict"], run_id)
            self.assertIsNone(entry["verdict_session"], run_id)
            self.assertIsNone(entry["verdict_age_s"], run_id)
            self.assertFalse(entry["husk_ripened"], run_id)
            self.assertIsNone(entry["husk_basis"], run_id)
        lanes = {lane["caller"]: lane for lane in ov["lanes"]}
        lane = lanes["lane-a"]
        self.assertEqual(lane["live"], 1)
        self.assertEqual(lane["held"], 3)
        flagged_ids = {i["id"] for i in ov["flagged"]}
        for run_id in runs:
            self.assertNotIn(f"run:{run_id}", flagged_ids)

    def test_non_held_entry_shape_is_unmoved(self):
        self.assertEqual(MOD.main(["--once"]), 0)
        runs = {r["run_id"]: r for r in self.overview()["runs"]}
        plain = runs["plain-run"]
        self.assertEqual(
            set(plain),
            {
                "run_id", "job", "caller", "programme", "state",
                "session", "started_at", "last_evidence_at",
                "evidence_age_s", "frozen_evidence", "verdict",
                "verdict_session", "verdict_age_s", "husk_ripened",
                "husk_basis", "husk_face",
            },
        )
        self.assertNotIn("hold", plain)
        self.assertNotIn("admission_open", plain)


if __name__ == "__main__":
    unittest.main()

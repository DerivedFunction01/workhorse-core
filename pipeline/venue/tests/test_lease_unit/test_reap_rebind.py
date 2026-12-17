"""Lease unit tests: the reaper self-healing leg
(sync/lease/lifecycle/reap_rebind.py) — the rebind on a
session's first sight, its self-verification probe, the
evidence-keyed suspension re-read, and the disarm.

The venue-touching acts ride the leg's seams (a stub
verify / fire / wait / post), so no venue is touched;
the probe classifies through the real cured seam
(venue_actuate.reap_decisions over the recorded
specimens' faces), as the wedged-corroboration suite
drives it.
"""

import json
from pathlib import Path

from unit_harness import NOW, lease, repo  # noqa: F401

reap_rebind = lease.reap_rebind


def _seed_session(repo, session="hazel-temple-76", caller="results-program"):
    rec = {
        "session": session,
        "shape": "cpu-highram",
        "shape_spec": {"gpu": None, "tpu": None, "high_mem": True},
        "rate_cu_per_hour": 0.26,
        "acquired_at": "2026-10-29T17:00:00+00:00",
        "deadline": "2026-10-30T01:00:00+00:00",
        "last_used_at": "2026-10-29T17:30:00+00:00",
        "jobs": [],
        "caller": caller,
        "venue": "colab",
    }
    lease.save_record(repo, rec)
    return rec


def _seams(posted, plant_errors=()):
    """The venue acts as stubs: verify fails with each of
    plant_errors in turn, then stands; the re-plant fire
    and wait succeed; posts are captured."""
    errors = list(plant_errors)

    def verify(session, run_id):
        return errors.pop(0) if errors else None

    return {
        "verify_git_plant": verify,
        "fire_plant": lambda session: "plant-run-1",
        "wait_plant": lambda run_id: {"state": "complete", "run_id": run_id},
        "post_defect": lambda title, detail: posted.append((title, detail)),
    }


def test_generation_keys_the_identity(repo):
    assert reap_rebind.generation_of("brisk-newt-39-r1796743076", {}) == 1796743076
    rec = {"acquired_at": "2026-10-29T17:00:00+00:00"}
    assert reap_rebind.generation_of("hazel-temple-76", rec) == int(
        NOW.timestamp() - 3600
    )


def test_first_sight_rebind_arms_and_is_idempotent(repo):
    posted = []
    rec = _seed_session(repo)
    record = reap_rebind.rebind(
        repo, rec, trigger="suite", seams=_seams(posted)
    )
    assert record["coverage"] == "armed"
    assert record["failed_leg"] is None
    assert record["key"] == ["hazel-temple-76", record["generation"]]
    # The rebind order, on the record's face.
    assert list(record["legs"]) == [
        "liveness",
        "settle_coverage",
        "classifier",
        "git_plant",
        "suspension",
    ]
    # The probe's two directions, against the new session.
    assert record["probe"]["false_reap"]["verdict"] == "non-reapable"
    assert record["probe"]["dead"]["verdict"] == "convicts"
    assert record["probe"]["plant"] == "verified"
    assert record["legs"]["git_plant"]["standing"] == "verified"
    # The claimed-but-dead class is named among the passes,
    # and the dead-resume cure is named as booked, not bound.
    closes = [p["closes"] for p in record["legs"]["settle_coverage"]["passes"]]
    assert "claimed-but-dead (daemon-orphan)" in closes
    assert "claimed-but-dead (launch-lost)" in closes
    assert any("dead-resume" in c and "not re-bound" in c for c in closes)
    # The record stands in var/, and a second rebind is a
    # no-op read of it.
    path = reap_rebind.rebind_record_path(repo, "hazel-temple-76")
    assert json.loads(path.read_text())["coverage"] == "armed"
    again = reap_rebind.rebind(repo, rec, trigger="suite", seams=_seams(posted))
    assert again.get("noop") is True
    assert posted == []


def test_plant_replants_where_it_does_not_stand(repo):
    posted = []
    rec = _seed_session(repo)
    seams = _seams(posted, plant_errors=["git plant on session hazel-temple-76 failed its key check(s)"])
    record = reap_rebind.rebind(repo, rec, trigger="suite", seams=seams)
    assert record["legs"]["git_plant"]["standing"] == "replanted-verified"
    assert record["coverage"] == "armed"
    assert posted == []


def test_failed_probe_disarms_and_posts_the_defect(repo, monkeypatch):
    posted = []
    rec = _seed_session(repo)
    # The false-reap specimen presented with a dead face
    # classifies reapable — the probe's failure direction.
    monkeypatch.setitem(
        reap_rebind.FALSE_REAP_PROBE,
        "face",
        {"root_pid_alive": False, "run_dir_present": False},
    )
    record = reap_rebind.rebind(
        repo, rec, trigger="suite", seams=_seams(posted)
    )
    assert record["coverage"] == "disarmed"
    assert "false-reap" in record["failed_leg"]
    assert record["defect_posted"] is True
    assert len(posted) == 1
    assert "hazel-temple-76" in posted[0][0]
    assert "DISARMED" in posted[0][0]
    assert reap_rebind.disarmed_sessions(repo) == {"hazel-temple-76"}


def test_unestablishable_plant_disarms(repo):
    posted = []
    rec = _seed_session(repo)
    seams = _seams(posted, plant_errors=["no key", "still no key"])
    record = reap_rebind.rebind(repo, rec, trigger="suite", seams=seams)
    assert record["legs"]["git_plant"]["standing"] == "failed"
    assert record["coverage"] == "disarmed"
    assert "git plant" in record["failed_leg"]
    assert len(posted) == 1


# --- the re-arm: a standing disarmed record is retried --


def test_disarmed_record_is_retried_by_ensure_rebound(repo):
    posted = []
    rec = _seed_session(repo)
    first = reap_rebind.rebind(
        repo,
        rec,
        trigger="suite",
        seams=_seams(posted, plant_errors=["no key", "still no key"]),
    )
    assert first["coverage"] == "disarmed"
    assert reap_rebind.disarmed_sessions(repo) == {"hazel-temple-76"}
    assert len(posted) == 1
    # The failure's cause cured — the plant now stands —
    # the next full pass retries the disarmed identity
    # instead of reading its record as a completed rebind:
    # the legs re-run and the fresh record replaces the
    # standing one, naming the retry on its face.
    fresh = reap_rebind.ensure_rebound(repo, trigger="suite", seams=_seams(posted))
    assert len(fresh) == 1
    retry = fresh[0]
    assert retry["session"] == "hazel-temple-76"
    assert retry["coverage"] == "armed"
    assert retry["legs"]["git_plant"]["standing"] == "verified"
    assert retry["probe"]["false_reap"]["verdict"] == "non-reapable"
    assert retry["retry_of_disarmed"]["failed_leg"] == first["failed_leg"]
    assert retry["retry_of_disarmed"]["rebound_at"] == first["rebound_at"]
    path = reap_rebind.rebind_record_path(repo, "hazel-temple-76")
    standing = json.loads(path.read_text())
    assert standing["coverage"] == "armed"
    assert standing["retry_of_disarmed"]["failed_leg"] == first["failed_leg"]
    assert reap_rebind.disarmed_sessions(repo) == set()
    assert len(posted) == 1


def test_armed_record_is_not_retried_by_ensure_rebound(repo):
    posted = []
    rec = _seed_session(repo)
    record = reap_rebind.rebind(repo, rec, trigger="suite", seams=_seams(posted))
    assert record["coverage"] == "armed"

    def forbidden(session, run_id):
        raise AssertionError("an armed record's rebind must not re-run")

    fresh = reap_rebind.ensure_rebound(
        repo, trigger="suite", seams={"verify_git_plant": forbidden}
    )
    assert fresh == []
    path = reap_rebind.rebind_record_path(repo, "hazel-temple-76")
    assert json.loads(path.read_text())["coverage"] == "armed"
    assert posted == []


def test_disarmed_retry_failing_again_stands_disarmed(repo):
    posted = []
    rec = _seed_session(repo)
    reap_rebind.rebind(
        repo,
        rec,
        trigger="suite",
        seams=_seams(posted, plant_errors=["no key", "still no key"]),
    )
    assert len(posted) == 1
    # The cause not cured: the retry runs once in this
    # pass, fails on its own evidence, and posts its own
    # defect — it does not loop inside the pass.
    fresh = reap_rebind.ensure_rebound(
        repo,
        trigger="suite",
        seams=_seams(posted, plant_errors=["no key", "still no key"]),
    )
    assert len(fresh) == 1
    retry = fresh[0]
    assert retry["coverage"] == "disarmed"
    assert "git plant" in retry["failed_leg"]
    assert retry["defect_posted"] is True
    assert retry["retry_of_disarmed"]["failed_leg"] is not None
    assert len(posted) == 2
    assert reap_rebind.disarmed_sessions(repo) == {"hazel-temple-76"}
    path = reap_rebind.rebind_record_path(repo, "hazel-temple-76")
    assert json.loads(path.read_text())["coverage"] == "disarmed"


# --- the suspension re-read, over injected faces ---------


class _Leaves:
    """The two leaves the re-read reads, as stubs over
    fixture records."""

    def __init__(self, records, declared):
        self.records = type(
            "R", (), {"load_run_record": staticmethod(lambda rid: records.get(rid))}
        )()
        self.venue_actuate = type(
            "A",
            (),
            {"load_suspended_callers": staticmethod(lambda: frozenset(declared))},
        )()

    def __getitem__(self, name):
        return getattr(self, name)


def _faces(standing, liveness, jobs):
    return {
        "standing_sessions": lambda: standing,
        "liveness_stands": lambda session: session in liveness,
        "state_jobs": lambda session: jobs.get(session),
    }


_SPECIMENS = [
    {
        "name": "l14-ir",
        "run_id": "results-efts-counts-item2-l14-ir-20261204T221347Z",
    },
    {
        "name": "s1lock-ir",
        "run_id": "results-efts-counts-s01-s1lock-ir-20261204T214550Z",
    },
    {
        "name": "cr-eq conjunction",
        "run_id": "results-efts-counts-item2-cr-eq-20261204T224118Z",
    },
    {
        "name": "cr-eq conjunction (the suspension's specimen)",
        "run_id": "results-efts-counts-item2-cr-eq-20261205T011151Z",
    },
    {
        "name": "results-phase3-d1-refire-pq (the taxed specimen)",
        "run_id": "results-phase3-d1-refire-pq-20261208T163936Z",
    },
]
reap_rebind.SPECIMENS_BY_PROGRAMME = {"results-program": _SPECIMENS}

# The probe specimens are program data, provisioned per
# checkout in the untracked config the module loads at
# import — a bare tree carries none, and the probe tests
# must not ride on an operator's provisioning standing in
# the checkout under test. The suite seeds its own from
# the tracked example the live config itself is seeded
# from, in the same module-level form as the programme
# specimens above.
_EXAMPLE_SPECIMENS = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "config"
        / "reap-specimens.example.json"
    ).read_text(encoding="utf-8")
)
reap_rebind.FALSE_REAP_PROBE = _EXAMPLE_SPECIMENS["false_reap_probe"]
reap_rebind.DEAD_PROBE = _EXAMPLE_SPECIMENS["dead_probe"]


def _specimen_records(session="local-fixture"):
    return {
        s["run_id"]: {"run_id": s["run_id"], "session": session, "root_pid": 4242}
        for s in _SPECIMENS
    }


def test_suspension_lapses_when_every_specimen_is_dead_or_gone():
    # The taxed specimen stood on a session that resolved
    # to a successor; the rest read dead on the fresh state.
    records = _specimen_records()
    taxed = "results-phase3-d1-refire-pq-20261208T163936Z"
    records[taxed] = {"run_id": taxed, "session": "brisk-newt-39", "root_pid": 1}
    leaves = _Leaves(records, {"results-program"})
    jobs = {
        "local-fixture": {
            s["run_id"]: {"tree_alive": False, "verdict": "wedged"}
            for s in _SPECIMENS
            if s["run_id"] != taxed
        }
    }
    faces = _faces({"brisk-newt-39-r1796743076": {}}, set(), jobs)
    out = reap_rebind._suspension_reread(leaves, faces)
    verdict = out["verdicts"][0]
    assert verdict["verdict"] == "lapses"
    reads = {s["name"]: s["read"] for s in verdict["specimens"]}
    assert reads["l14-ir"] == "dead"
    assert reads["results-phase3-d1-refire-pq (the taxed specimen)"] == "gone"


def test_suspension_carries_by_a_binding_specimen():
    leaves = _Leaves(_specimen_records(), {"results-program"})
    jobs = {
        "local-fixture": {
            _SPECIMENS[0]["run_id"]: {"tree_alive": True, "verdict": "advancing"}
        }
    }
    faces = _faces({"local-fixture": {}}, {"local-fixture"}, jobs)
    out = reap_rebind._suspension_reread(leaves, faces)
    verdict = out["verdicts"][0]
    assert verdict["verdict"] == "carries"
    assert verdict["specimens"][0]["read"] == "binding"


def test_suspension_carries_when_a_specimen_is_unread():
    leaves = _Leaves(_specimen_records(), {"results-program"})
    # Sessions stand, but no fresh state face stands to
    # read: nothing lapses on absent evidence.
    faces = _faces({"local-fixture": {}}, {"local-fixture"}, {})
    out = reap_rebind._suspension_reread(leaves, faces)
    verdict = out["verdicts"][0]
    assert verdict["verdict"] == "carries"
    assert all(s["read"] == "unread" for s in verdict["specimens"])

"""Evidence-face monotonicity at the one write layer:
a save whose copy carries an older evidence stamp than
the standing record's never rewinds the face.

The specimens:

- the rewind: a record stamped fresh by a named leg
  (a venue-process read), then saved again from a stale
  copy loaded before the stamp (a run's monitor parent
  on its own cadence), keeps the fresh stamp and its
  leg on disk.
- the advance: a saving copy carrying a fresher stamp
  than the standing record's moves the face forward.
- a first write with no standing record lands as-is.
"""

import json

from results_branch_support import load_pkg

STARTED = "2026-12-16T00:00:00+00:00"
FRESH = "2026-12-16T08:11:08+00:00"
STALE = "2026-12-16T07:25:06+00:00"


def _record(mods, **extra):
    rec = {"run_id": "evidence-run", "job": "evidence-job",
           "caller": "test:lane", "started_at": STARTED,
           "state": "running", **extra}
    return rec


def _standing(tmp_path):
    return json.loads((tmp_path / "runs" / "evidence-run.json").read_text())


def _plant(tmp_path, **extra):
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    rec = {"run_id": "evidence-run", "job": "evidence-job",
           "caller": "test:lane", "started_at": STARTED,
           "state": "running", **extra}
    (runs / "evidence-run.json").write_text(json.dumps(rec))


def test_stale_copy_save_does_not_rewind_the_evidence_face(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    _plant(tmp_path, last_evidence_at=FRESH,
           evidence_leg="venue-process-read",
           evidence_sampled_at=FRESH,
           evidence_source_at=FRESH, source_event_at=FRESH)
    stale = _record(mods, last_evidence_at=STALE,
                    evidence_leg="record-write",
                    evidence_sampled_at=STALE)
    records.save_record(stale)
    standing = _standing(tmp_path)
    assert standing["last_evidence_at"] == FRESH
    assert standing["evidence_leg"] == "venue-process-read"
    assert standing["evidence_source_at"] == FRESH


def test_deliberate_older_source_stamp_with_a_fresh_sampling_governs(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    _plant(tmp_path, last_evidence_at=FRESH,
           evidence_leg="venue-process-read",
           evidence_sampled_at=FRESH,
           evidence_source_at=FRESH, source_event_at=FRESH)
    deliberate = _record(mods, last_evidence_at=STALE,
                         evidence_leg="venue-process-read",
                         evidence_sampled_at="2026-12-16T09:00:00+00:00")
    records.save_record(deliberate)
    standing = _standing(tmp_path)
    assert standing["last_evidence_at"] == STALE


def test_fresher_stamp_in_the_saving_copy_advances_the_face(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    records.save_record(_record(mods, last_evidence_at=STALE,
                                evidence_leg="record-write"))
    records.save_record(_record(mods, last_evidence_at=FRESH,
                                evidence_leg="venue-process-read"))
    standing = _standing(tmp_path)
    assert standing["last_evidence_at"] == FRESH
    assert standing["evidence_leg"] == "venue-process-read"


def test_first_write_lands_as_is(tmp_path):
    mods = load_pkg(tmp_path)
    records = mods["records"]
    records.save_record(_record(mods, last_evidence_at=STALE))
    standing = _standing(tmp_path)
    assert standing["last_evidence_at"] == STALE


def _plant_share(runs, run_id, state, workers, **extra):
    rec = {"run_id": run_id, "job": "share-job", "state": state,
           "share": {"workers": workers, "free_fraction": None, "basis": "state"}, **extra}
    (runs / f"{run_id}.json").write_text(json.dumps(rec))


def test_live_share_workers_counts_only_live_tenants_on_the_binding(tmp_path):
    # The co-tenancy reading a birth prices against: live
    # records on the same target sum their stamped
    # workers; terminal and held records hold none, other
    # targets are another host's tenancy, and the birth's
    # own record is excluded by id.
    mods = load_pkg(tmp_path)
    records = mods["records"]
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    _plant_share(runs, "live-a", "polling", 16, target="aux-host", session="host-a")
    _plant_share(runs, "live-b", "running", 15, target="aux-host", session="host-a")
    _plant_share(runs, "done-c", "complete", 16, target="aux-host", session="host-a")
    _plant_share(runs, "held-d", "held", 16, target="aux-host", session="host-a")
    _plant_share(runs, "other-e", "polling", 16, target="main-host", session="host-b")
    _plant_share(runs, "noshare-f", "polling", None, target="aux-host", session="host-a")
    assert records.live_share_workers(runs, target="aux-host") == 31
    assert records.live_share_workers(runs, target="aux-host", exclude_run_id="live-a") == 15
    assert records.live_share_workers(runs, session="host-b") == 16
    assert records.live_share_workers(runs, target="nowhere") == 0


def test_live_share_census_names_the_tenancy_the_sum_cannot_see(tmp_path):
    # The exactness evidence: a live tenant with no share
    # stamp counts as unstamped, a torn record file as
    # unreadable (store-wide — a torn record's binding is
    # itself unreadable), and neither folds into the sum.
    mods = load_pkg(tmp_path)
    records = mods["records"]
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    _plant_share(runs, "live-a", "polling", 16, target="aux-host", session="host-a")
    bare = {"run_id": "bare-b", "job": "share-job", "state": "running", "target": "aux-host", "session": "host-a"}
    (runs / "bare-b.json").write_text(json.dumps(bare))
    (runs / "torn-c.json").write_text("{not json")
    census = records.live_share_census(runs, target="aux-host")
    assert census == {"workers": 16, "stamped": 1, "unstamped": 1, "unreadable": 1,
                      "tenants": 2, "claiming": 0}
    # The demand counts (the contention floor's input):
    # every live tenant record counts as a tenant, and a
    # claiming record — a birth in flight, width not yet
    # committed — counts in both.
    _plant_share(runs, "claim-d", "claiming", 4, target="aux-host", session="host-a")
    census = records.live_share_census(runs, target="aux-host")
    assert census["tenants"] == 3 and census["claiming"] == 1

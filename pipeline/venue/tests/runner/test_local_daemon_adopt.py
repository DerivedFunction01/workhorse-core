"""Daemon-claim adoption on the local twin (bin/venue-run's
_local_main): a daemonized local fire's child adopts the
parent's pre-claim instead of minting a twin record.

The defect (the daemonize pre-claim cure's second face,
b849cf66 cured the first): claims.spawn_daemon hands the
child the parent's minted id through the env
(VENUE_RUN_ID / VENUE_RUN_DAEMON_CHILD), and the Colab
child adopts the claim (dispatch.py: claims.adopt, the
record moved to "starting" with claim_adopted_at). The
local main never read the env: it minted its own record
at its claim_first_save birth and executed under that
id, so the claim stood "claiming" unadopted forever —
the peel4 specimen: claim …T071821Z unadopted while its
child …T071825Z ran complete exit 0 under the twin id.

The pins drive bin/venue-run's main over the heartbeat
suite's stub-foundation form, with the claims seam faked
at the module's claims binding (an adopt faithful to
claims.adopt's contract over a dict store) and the core
store faked at save_record / claim_first_save:

1. a daemon child adopts the standing claim — one
   record, the claimed id, no claim_first_save birth,
   the claim's facts intact (started_at, claim_by,
   daemon_child_pid), the local birth facts landed
   around them (session, target, caller, venue,
   detached_launch, the job's timeout/heartbeat bounds,
   the resolved shape over the claim's placeholder);
2. a daemon child whose named claim does not stand
   falls back to the Colab form's fallback — a fresh
   record under the parent's minted id, claimed by the
   child itself through claim_first_save;
3. a plain launch (no daemon env) never attempts
   adoption and its birth record is the pre-cure record,
   key for key.
"""

import json
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

CLAIMED_ID = "daemon-local-20261201T071821Z"
CLAIM_STARTED = "2026-12-01T07:18:21+00:00"
ADOPTED_AT = "2026-12-01T07:18:25+00:00"
CHILD_PID = 424242

MANIFEST = {
    "script": "run.sh",
    "caller": "workhorse",
    "shape": "local",
    "timeout_s": 300,
    "heartbeat": "heartbeat.json",
    "heartbeat_max_age_s": 1800,
}


def _claim() -> dict:
    """The parent's pre-claim as claims.pre_claim +
    spawn_daemon stamp it: shapeless (spawn_daemon passes
    no shape), the venue resolved by the b849cf66 cure,
    the child's pid stamped after the spawn."""
    return {
        "run_id": CLAIMED_ID,
        "job": "daemon-local",
        "shape": None,
        "state": "claiming",
        "started_at": CLAIM_STARTED,
        "resumed": False,
        "claim_by": "daemonize-parent",
        "claim_deadline": "2026-12-01T07:23:21+00:00",
        "venue": "local",
        "daemon_child_pid": CHILD_PID,
    }


def _drive(tmp_path, monkeypatch, capsys, *, claim, daemon_env, adopt_calls, events=None):
    mod = load_module("venue_run_daemon_adopt_unit", REPO / "bin" / "venue-run")
    jobs = tmp_path / "jobs"
    job_dir = jobs / "daemon-local"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (job_dir / "run.sh").write_text("#!/usr/bin/env bash\ntrue\n", encoding="utf-8")
    store: dict = {}
    births: list = []
    saves: list = []

    def fake_claim(rec):
        births.append(json.loads(json.dumps(rec)))
        store[rec["run_id"]] = json.loads(json.dumps(rec))
        return rec["run_id"]

    def fake_save(rec):
        saves.append(json.loads(json.dumps(rec)))
        store[rec["run_id"]] = json.loads(json.dumps(rec))

    def fake_adopt(run_id, shape_id):
        # claims.adopt's contract, over the fake store: the
        # claim moved to "starting" with claim_adopted_at,
        # or None when no daemonize pre-claim stands.
        adopt_calls.append((run_id, shape_id))
        if events is not None:
            events.append("adopt")
        prior = store.get(run_id)
        if prior is None or prior.get("state") != "claiming" or prior.get("claim_by") != "daemonize-parent":
            return None
        adopted = json.loads(json.dumps(prior))
        adopted.update(state="starting", claim_adopted_at=ADOPTED_AT)
        adopted.setdefault("shape", shape_id)
        return adopted

    if claim is not None:
        store[claim["run_id"]] = json.loads(json.dumps(claim))
    monkeypatch.setattr(mod, "JOBS", jobs)
    monkeypatch.setattr(mod.sealed, "load_register", lambda repo: {})
    monkeypatch.setattr(mod.sealed, "entry_for", lambda register, job: None)
    monkeypatch.setattr(mod.lease, "caller_claim_error", lambda repo, flag, env: None)
    monkeypatch.setattr(mod.lease, "resolve_caller", lambda repo, flag, env: "workhorse")
    def fake_acquire(repo, shape, caller, hours):
        if events is not None:
            events.append("acquire")
        return {
            "action": "created",
            "record": {"session": "local-fixture", "target": "machine"},
        }

    monkeypatch.setattr(mod.lease, "acquire_local", fake_acquire)
    monkeypatch.setattr(
        mod, "_record_target", lambda rec: {"host": "machine.invalid", "user": "agent"}
    )
    monkeypatch.setattr(mod.local_venue, "ensure_transport", lambda target: True)
    monkeypatch.setattr(
        mod.local_venue, "shape_target", lambda repo, shape_id: (None, None, None)
    )
    monkeypatch.setattr(mod, "save_record", fake_save)
    monkeypatch.setattr(mod, "claim_first_save", fake_claim)
    monkeypatch.setattr(mod, "_launch", lambda rec, script, target, uploads=(): None)
    monkeypatch.setattr(mod, "claims", types.SimpleNamespace(adopt=fake_adopt))
    if daemon_env:
        monkeypatch.setenv("VENUE_RUN_ID", CLAIMED_ID)
        monkeypatch.setenv("VENUE_RUN_DAEMON_CHILD", "1")
    else:
        monkeypatch.delenv("VENUE_RUN_ID", raising=False)
        monkeypatch.delenv("VENUE_RUN_DAEMON_CHILD", raising=False)
    monkeypatch.setattr(
        sys,
        "argv",
        ["venue-run", "daemon-local", "--caller", "workhorse", "--detach"],
    )
    assert mod.main() == 0
    out = json.loads(capsys.readouterr().out)
    return out, store, births, saves


def test_daemon_child_adopts_the_standing_claim(tmp_path, monkeypatch, capsys):
    adopt_calls: list = []
    out, store, births, saves = _drive(
        tmp_path, monkeypatch, capsys,
        claim=_claim(), daemon_env=True, adopt_calls=adopt_calls,
    )
    assert out == {"run_id": CLAIMED_ID, "state": "running", "session": "local-fixture"}
    assert adopt_calls == [(CLAIMED_ID, "local")]
    # One record, the claimed id: no claim_first_save
    # birth, no twin record minted beside the claim.
    assert births == []
    assert list(store) == [CLAIMED_ID]
    assert all(saved["run_id"] == CLAIMED_ID for saved in saves)
    rec = store[CLAIMED_ID]
    # The state advanced through "starting" on the
    # adopted record, and the adoption stamp stands.
    assert saves[0]["state"] == "starting"
    assert rec["state"] == "running"
    assert rec["claim_adopted_at"] == ADOPTED_AT
    # The claim's own facts stand, un-restamped.
    assert rec["claim_by"] == "daemonize-parent"
    assert rec["daemon_child_pid"] == CHILD_PID
    assert rec["started_at"] == CLAIM_STARTED
    # The local birth facts landed around them: the
    # child's session and target, its resolved caller,
    # the collector's detached_launch stamp, the job's
    # timeout and heartbeat bounds, and the resolved
    # shape over the claim's shapeless placeholder.
    assert rec["shape"] == "local"
    assert rec["session"] == "local-fixture"
    assert rec["target"] == "machine"
    assert rec["caller"] == "workhorse"
    assert rec["venue"] == "local"
    assert rec["detached_launch"] is True
    assert rec["timeout_s"] == 300
    assert rec["heartbeat"] == "heartbeat.json"
    assert rec["heartbeat_max_age_s"] == 1800


def test_adoption_precedes_the_lease_acquisition(tmp_path, monkeypatch, capsys):
    """The adopt-first pin: the child adopts and saves
    the claim before the entry's lease acquisition runs,
    so the record stands "starting" with a live driver
    for the whole entry path (acquisition, transport
    ensures, repeat gate) instead of reading "claiming"
    — a stillborn claim's face — until the birth."""
    adopt_calls: list = []
    events: list = []
    out, store, births, saves = _drive(
        tmp_path, monkeypatch, capsys,
        claim=_claim(), daemon_env=True, adopt_calls=adopt_calls, events=events,
    )
    assert events.index("adopt") < events.index("acquire")
    assert saves[0]["state"] == "starting"
    assert saves[0]["claim_adopted_at"] == ADOPTED_AT


def test_daemon_child_without_a_claim_claims_the_minted_id_itself(
    tmp_path, monkeypatch, capsys
):
    adopt_calls: list = []
    out, store, births, saves = _drive(
        tmp_path, monkeypatch, capsys,
        claim=None, daemon_env=True, adopt_calls=adopt_calls,
    )
    # The adoption was attempted and refused by the empty
    # store; the fallback is the Colab form's: a fresh
    # record under the parent's minted id, claimed by the
    # child itself — never a second, timestamp-minted id
    # the parent did not report.
    assert adopt_calls == [(CLAIMED_ID, "local")]
    assert len(births) == 1
    assert births[0]["run_id"] == CLAIMED_ID
    assert out == {"run_id": CLAIMED_ID, "state": "running", "session": "local-fixture"}
    assert list(store) == [CLAIMED_ID]
    rec = store[CLAIMED_ID]
    assert rec["state"] == "running"
    assert "claim_by" not in rec and "claim_adopted_at" not in rec
    assert rec["detached_launch"] is True
    assert rec["timeout_s"] == 300
    assert rec["heartbeat"] == "heartbeat.json"
    assert rec["heartbeat_max_age_s"] == 1800


def test_plain_launch_never_attempts_adoption(tmp_path, monkeypatch, capsys):
    adopt_calls: list = []
    out, store, births, saves = _drive(
        tmp_path, monkeypatch, capsys,
        claim=None, daemon_env=False, adopt_calls=adopt_calls,
    )
    assert adopt_calls == []
    assert len(births) == 1
    birth = births[0]
    # The birth record, key for key in the literal's
    # order: the birth_form declaration stands with the
    # state it qualifies, ahead of the birth clock; the
    # transport stamp (venue-parity census 2.9 — every
    # local birth names the form it ships by) stands
    # before the share stamp, last as it stands before
    # the birth save.
    assert list(birth) == [
        "run_id", "job", "shape", "session", "target", "caller", "venue",
        "state", "birth_form", "started_at", "detached_launch", "timeout_s",
        "heartbeat", "heartbeat_max_age_s", "transport", "share",
    ]
    assert birth["birth_form"] == "local"
    assert birth["transport"] == {"kind": "ssh-tree", "bytes_moved": 0}
    assert birth["job"] == "daemon-local"
    assert birth["shape"] == "local"
    assert birth["session"] == "local-fixture"
    assert birth["target"] == "machine"
    assert birth["caller"] == "workhorse"
    assert birth["venue"] == "local"
    assert birth["state"] == "starting"
    assert birth["detached_launch"] is True
    assert birth["timeout_s"] == 300
    assert birth["heartbeat"] == "heartbeat.json"
    assert birth["heartbeat_max_age_s"] == 1800
    assert birth["run_id"].startswith("daemon-local-")
    assert birth["run_id"] != CLAIMED_ID
    assert out == {"run_id": birth["run_id"], "state": "running", "session": "local-fixture"}
    assert list(store) == [birth["run_id"]]

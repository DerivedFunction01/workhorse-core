"""The attach verbs against a pre-composition claim: a
daemonize parent's pre-claim stands in the store with no
target, no container, nothing venue-side — the claim is
the whole run. Poll serves the claim's face from the
record, wait rides the claim until the birth composes,
and stop settles the claim in place (its claimant
terminated) instead of every verb refusing for want of
a venue target."""

import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def load_attach():
    spec = importlib.util.spec_from_file_location(
        "local_attach_under_test", REPO / "sync" / "runner" / "local_attach.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


CLAIM = {
    "run_id": "claim-job-20261227T223828Z",
    "job": "claim-job",
    "venue": "local",
    "caller": "lane-a",
    "state": "claiming",
    "birth_form": "daemonize",
    "birth_pid": 999999,
    "daemon_child_pid": 999998,
    "claim_deadline": "2026-12-27T22:41:28+00:00",
    "advance_deadline": "2026-12-27T23:08:28+00:00",
    "started_at": "2026-12-27T22:38:28+00:00",
}


def _seams(mod, rec, **over):
    def fail(msg):
        raise AssertionError(f"attach failed instead of serving the claim face: {msg}")

    seams = {
        "fail": fail,
        "venue": type("V", (), {"ensure_transport": staticmethod(lambda target: True)})(),
        "terminal_states": {"complete", "failed", "orphaned", "cancelled", "written-off"},
        "load_run_record": lambda run_id: rec,
        "newest_record_for_job": lambda job: None,
        "is_shard_parent": lambda r: False,
        "record_target": lambda r: None,
        "poll": lambda r, target: {"state": "running"},
        "wait": lambda r, target, max_s, timeout_s: 0,
        "now": lambda: "2026-12-27T23:00:00+00:00",
        "mark_terminal": lambda r, state, **kw: r.update(state=state, **kw),
        "caller": "lane-test",
    }
    seams.update(over)
    return seams


def test_poll_serves_the_claim_face_and_reads_still_in_flight(capsys):
    mod = load_attach()
    rec = dict(CLAIM)
    rc = mod.attach({"wait": False, "stop": False, "max": None}, rec["run_id"], _seams(mod, rec))
    assert rc == 3
    face = json.loads(capsys.readouterr().out)
    assert face["state"] == "claiming" and face["phase"] == "pre-composition"
    assert face["claimant_pid"] == 999998 and face["claimant_alive"] is False
    assert face["advance_deadline"] == CLAIM["advance_deadline"]


def test_wait_rides_the_claim_until_the_birth_composes(capsys, monkeypatch):
    mod = load_attach()
    monkeypatch.setattr(mod, "POLL_S", 0)
    claiming = dict(CLAIM)
    composed = dict(CLAIM, state="running", target="local-aux")
    loads = iter([claiming, composed])
    waited = []
    seams = _seams(
        mod, claiming,
        load_run_record=lambda run_id: next(loads),
        record_target=lambda r: {"host": "h"} if r.get("target") else None,
        wait=lambda r, target, max_s, timeout_s: waited.append(r["run_id"]) or 0)
    rc = mod.attach({"wait": True, "stop": False, "max": None}, claiming["run_id"], seams)
    assert rc == 0 and waited == [claiming["run_id"]]


def test_stop_settles_a_pre_composition_claim_in_place():
    mod = load_attach()
    rec = dict(CLAIM)
    seams = _seams(mod, rec)
    rc, out = mod.stop_run_single(rec, "seat gave up waiting", seams)
    assert rc == 1
    assert out["state"] == "failed" and out["exit_code"] == 143 and out["stopped"] is True
    assert rec["operator_stop"]["form"] == "claim-term"
    assert rec["operator_stop"]["by"] == "lane-test"

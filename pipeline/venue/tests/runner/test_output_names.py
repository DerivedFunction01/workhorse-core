"""The collected-output set: declared outputs plus the
machinery's standing payload log, and its pull."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO / "sync"))

from runner import output_names, pull  # noqa: E402


def test_collected_outputs_appends_the_payload_log():
    assert output_names.collected_outputs({"outputs": ["a.log"]}) == ["a.log", "output.log", "heartbeat.log"]


def test_collected_outputs_dedupes_a_declared_payload_log():
    job = {"outputs": ["output.log", "a.log"]}
    assert output_names.collected_outputs(job) == ["output.log", "a.log", "heartbeat.log"]


def test_collected_outputs_on_an_undeclared_job():
    assert output_names.collected_outputs({}) == ["output.log", "heartbeat.log"]
    assert output_names.collected_outputs(None) == ["output.log", "heartbeat.log"]


def _fake_download(deliver: dict):
    def download(*argv, **kwargs):
        dest = Path(argv[-1])
        name = argv[-2].rsplit("/", 1)[-1]
        if name in deliver:
            dest.write_bytes(deliver[name])
        return None

    return download


def test_pull_collects_the_payload_log_beside_the_declared_set(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "REPO", tmp_path)
    monkeypatch.setattr(pull, "colab", _fake_download({"a.log": b"declared", "output.log": b"payload stdout"}))
    rec = {"run_id": "spec-collect", "pulled": []}
    job = {"outputs": ["a.log"]}
    state = {"outputs": {"a.log": {"size": 8, "mtime": 1.0}, "output.log": {"size": 14, "mtime": 1.0}}}
    pulled = pull.pull_outputs(rec, job, "sess", "out", state)
    paths = {entry["path"] for entry in pulled}
    assert paths == {"a.log", "output.log"}
    assert (tmp_path / "results" / "spec-collect" / "output.log").read_bytes() == b"payload stdout"


def test_pull_without_a_payload_log_stays_quiet(tmp_path, monkeypatch):
    monkeypatch.setattr(pull, "REPO", tmp_path)
    monkeypatch.setattr(pull, "colab", _fake_download({"a.log": b"declared"}))
    rec = {"run_id": "spec-quiet", "pulled": []}
    job = {"outputs": ["a.log"]}
    state = {"outputs": {"a.log": {"size": 8, "mtime": 1.0}}}
    pulled = pull.pull_outputs(rec, job, "sess", "out", state)
    assert {entry["path"] for entry in pulled} == {"a.log"}
    assert "output.log" not in (rec.get("pull_failures") or {})
    assert "output.log" not in (rec.get("last_pull_error") or "")

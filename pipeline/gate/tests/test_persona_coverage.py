"""Persona coverage pins: the supply side of the
reconstruction cure. Tests, fixtures, seeds, and sample
data draw their realistic material from the canonical
fictional world (contracts/persona/persona.json) — a
surface that names a handler, job, program, venue,
session, or balance the pack does not declare fails
here, so instance data in a fixture fails like anywhere
else instead of passing as local colour.

Covered surfaces: the scheduler frontend's seed entries
(every job id is a tracked system job or a persona job);
the contracts attention fixtures (handlers are persona
handlers); the attention sample data (handlers are
persona or builtin handlers); the venue-results fixture
runs (jobs, callers, and sessions belong to the specimen
program; every balance string carries a persona
reading and every usage rate a persona rate).
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PERSONA = json.loads((ROOT / "contracts" / "persona" / "persona.json").read_text())


def _persona_jobs():
    jobs = set()
    for programme in PERSONA["programmes"]:
        jobs.update(programme.get("jobs", []))
    return jobs


def _persona_handlers():
    handlers = set(PERSONA["builtin_handlers"])
    for programme in PERSONA["programmes"]:
        handlers.update(programme.get("handlers", []))
    return handlers


def _tracked_system_jobs():
    jobs_dir = ROOT / "pipeline" / "scheduling" / "jobs"
    return {p.stem for p in jobs_dir.glob("*.yaml")}


class PersonaCoverageTests(unittest.TestCase):
    def test_seed_entries_name_only_system_or_persona_jobs(self):
        seeds = json.loads(
            (ROOT / "apps" / "scheduler" / "frontend" / "src" / "mock" / "seed-entries.json").read_text())
        allowed = _tracked_system_jobs() | _persona_jobs()
        # Liveness entries are named for their session, a
        # declared persona form (venue-liveness-<session>).
        liveness = {
            f"venue-liveness-{s}" for s in PERSONA["venues"]["liveness_sessions"]}
        offenders = [
            entry["id"] for entry in seeds
            if entry["id"] not in allowed and entry["id"] not in liveness]
        self.assertEqual(
            offenders, [],
            f"seed jobs outside the system set and the persona pack: {offenders}")

    def test_contracts_fixtures_use_persona_handlers(self):
        handlers = _persona_handlers()
        for name in ("attention-programme.json", "attention-send.json"):
            doc = json.loads((ROOT / "contracts" / "fixtures" / name).read_text())
            text = json.dumps(doc)
            for handle in re.findall(r'"(@[a-z0-9-]+)"', text):
                self.assertTrue(
                    handle in handlers or handle == PERSONA["operator"]["handle"],
                    f"{name}: handle {handle} is not persona material")

    def test_sample_data_handlers_are_persona_or_builtin(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "sample_data_persona", ROOT / "pipeline" / "attention" / "infra" / "sample_data.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        handlers = _persona_handlers()
        offenders = [h["handle"] for h in mod.HANDLERS if h["handle"] not in handlers]
        self.assertEqual(
            offenders, [],
            f"sample-data handlers outside the persona pack: {offenders}")

    def test_venue_result_fixtures_carry_persona_values(self):
        account = PERSONA["venues"]["cloud_account"]
        readings = {f"{v:.2f}" for v in account["balance_readings"]}
        rates = {f"{v:.2f}" for v in account["usage_rates_per_hour"]}
        specimen = next(p for p in PERSONA["programmes"] if p["id"] == "specimen")
        sessions = set(specimen["sessions"])
        callers = set(specimen["callers"])
        runs = ROOT / "pipeline" / "attention" / "tests" / "fixtures" / "venue-results" / "runs"
        balance_pat = re.compile(r"Current balance: (\d+\.\d{2}) compute units")
        rate_pat = re.compile(r"Usage rate: (\d+\.\d{2})/hr")
        for path in sorted(runs.glob("*.json")):
            rec = json.loads(path.read_text())
            self.assertTrue(
                rec["job"].startswith("specimen-ci-"),
                f"{path.name}: job outside the specimen programme")
            rest = rec["job"][len("specimen-ci-"):]
            self.assertTrue(
                any(
                    rest == fam or rest.startswith(fam + "-")
                    for fam in specimen["families"]),
                f"{path.name}: undeclared specimen family in {rec['job']}")
            self.assertIn(
                rec["caller"], callers,
                f"{path.name}: caller outside the persona pack")
            if rec.get("session") is not None:
                self.assertIn(
                    rec["session"], sessions,
                    f"{path.name}: session outside the persona pack")
            text = path.read_text()
            for value in balance_pat.findall(text):
                self.assertIn(
                    value, readings,
                    f"{path.name}: balance {value} is not a persona reading")
            for value in rate_pat.findall(text):
                self.assertIn(
                    value, rates,
                    f"{path.name}: usage rate {value} is not a persona rate")


if __name__ == "__main__":
    unittest.main()

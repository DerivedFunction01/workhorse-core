import importlib.util
"""land-record writer pins: a landing record prices
its phases from the gate run records it names, counts
fires and venue-minutes onto the record, and refuses
a landing whose gate runs carry no green verdict.
Run records are seeded through the store in a temp
results dir — no live record is ever an input.
"""

import json
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "sync" / "runner"
BIN = REPO / "bin" / "land-record"

sys.path.insert(0, str(REPO / "tests" / "fixtures"))
from module_loader import load_module  # noqa: E402

STARTED = "2026-11-26T16:00:00+00:00"
_PKG_SEQ = [0]


def _epoch(value):
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _load_store():
    """One stub package over the runner tree, its
    records_store loaded (the store suites' form)."""
    _PKG_SEQ[0] += 1
    pkg_name = f"land_record_unit_{_PKG_SEQ[0]}"
    package = types.ModuleType(pkg_name)
    package.__path__ = [str(RUNNER)]
    sys.modules[pkg_name] = package
    foundation = types.ModuleType(f"{pkg_name}.foundation")
    foundation.REPO = RUNNER
    foundation.RUNS = RUNNER / "runs"
    foundation.VENUE = "test-venue"
    foundation.now = lambda: STARTED
    foundation.epoch = _epoch
    foundation.staged_write = \
        lambda path, data: Path(path).write_bytes(data)
    sys.modules[f"{pkg_name}.foundation"] = foundation
    _env_spec = importlib.util.spec_from_file_location(
        "pipeline_venue_env", str(REPO / "env.py")
    )
    _env_mod = importlib.util.module_from_spec(_env_spec)
    _env_spec.loader.exec_module(_env_mod)
    foundation.env = _env_mod
    for name in ("records_face", "records_shards",
                 "records_history", "records_store"):
        load_module(f"{pkg_name}.{name}", RUNNER / f"{name}.py",
                    register=True)
    return sys.modules[f"{pkg_name}.records_store"]


def _run_record(state="complete", exit_code=0, started=None, finished=None, **extra):
    record = {
        "run_id": "r",
        "state": state,
        "exit_code": exit_code,
        "started_at": started,
        "finished_at": finished,
    }
    record.update(extra)
    return record


class LandRecord(unittest.TestCase):
    def _results(self, tmp, runs):
        results = Path(tmp) / "results"
        results.mkdir(parents=True)
        store = _load_store().Store(results / "runs.db")
        for run_id, record in runs.items():
            store.append_with_outbox({**record, "run_id": run_id})
        return results

    def _invoke(self, results, *argv):
        return subprocess.run(
            [
                sys.executable,
                str(BIN),
                "--results-dir",
                str(results),
                "--now",
                "2026-11-26T17:00:00+00:00",
                *argv,
            ],
            capture_output=True,
            text=True,
        )

    def test_record_prices_phases_and_counts_fires(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = self._results(
                tmp,
                {
                    "gate-a": _run_record(
                        started="2026-11-26T16:00:00+00:00",
                        finished="2026-11-26T16:10:00+00:00",
                    ),
                    "gate-b": _run_record(
                        started="2026-11-26T16:20:00+00:00",
                        finished="2026-11-26T16:35:00+00:00",
                        constituents=[{"branch": "x"}, {"branch": "y"}],
                    ),
                },
            )
            proc = self._invoke(
                results,
                "--sha",
                "b" * 40,
                "--gate-run",
                "gate-a",
                "--gate-run",
                "gate-b",
            )
            self.assertEqual(0, proc.returncode, proc.stderr)
            written = list((results / "landings").glob("*.json"))
            self.assertEqual(1, len(written))
            record = json.loads(written[0].read_text(encoding="utf-8"))
        self.assertEqual(2, record["fires"])
        self.assertEqual(25.0, record["venue_minutes"])
        self.assertEqual(2, record["constituent_count"])
        # Formation opens at the first fire; the verdict
        # is the last green run's finish (16:35).
        self.assertEqual(35.0, record["phases_minutes"]["formation_to_gate"])
        self.assertEqual(25.0, record["phases_minutes"]["gate_to_landed"])
        self.assertEqual(60.0, record["phases_minutes"]["formation_to_landed"])

    def test_no_green_verdict_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = self._results(
                tmp,
                {
                    "gate-red": _run_record(
                        exit_code=1,
                        started="2026-11-26T16:00:00+00:00",
                        finished="2026-11-26T16:10:00+00:00",
                    )
                },
            )
            proc = self._invoke(
                results, "--sha", "b" * 40, "--gate-run", "gate-red"
            )
            self.assertEqual(2, proc.returncode)
            self.assertIn("no gate run completed green", proc.stderr)
            self.assertFalse((results / "landings").exists())

    def test_missing_run_record_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = self._results(tmp, {})
            proc = self._invoke(
                results, "--sha", "b" * 40, "--gate-run", "gate-ghost"
            )
            self.assertEqual(2, proc.returncode)
            self.assertIn("no run record gate-ghost", proc.stderr)


if __name__ == "__main__":
    unittest.main()

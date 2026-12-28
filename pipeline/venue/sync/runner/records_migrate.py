#!/usr/bin/env python3
"""The file-store importer: walk a runs directory and
insert each record through the store's assembly path,
with the refusals tree and the UI outbox beside it.
Step 2's module; the import itself landed with step
1's store, ahead of the step's bin entry, sample
verification, and resume form."""

import json
from pathlib import Path

from . import records_store


def import_dir(store, runs_dir, outbox_file=None):
    """Import a file-store directory into store;
    returns the report. Bad files quarantine
    (not_json / no_run_id); duplicate outbox seqs
    quarantine under outbox_quarantined_seq."""
    runs_dir = Path(runs_dir)
    report = {"source_files": 0, "imported": 0, "duplicates": 0,
              "quarantined": {"not_json": [], "no_run_id": []},
              "refusals_imported": 0, "outbox_imported": 0,
              "outbox_quarantined_seq": [], "outbox_seq_gaps": []}
    conn = records_store.connect(store.db_path)
    try:
        with records_store._tx(conn):
            for path in sorted(runs_dir.glob("*.json")):
                report["source_files"] += 1
                rec = records_store._json_file(path)
                if not isinstance(rec, dict):
                    report["quarantined"]["not_json"].append(
                        path.name)
                    continue
                if not rec.get("run_id"):
                    report["quarantined"]["no_run_id"].append(
                        path.name)
                    continue
                if store._fetch(conn, rec["run_id"]) is not None:
                    report["duplicates"] += 1
                store._write(conn, rec, guard=False)
                report["imported"] += 1
            refusals = runs_dir / "refusals"
            if refusals.is_dir():
                for path in sorted(refusals.glob("*.json")):
                    entry = records_store._json_file(path)
                    if not isinstance(entry, dict):
                        report["quarantined"]["not_json"].append(
                            f"refusals/{path.name}")
                        continue
                    conn.execute(
                        "INSERT INTO refusals (job, caller, "
                        "target, verdict, at, evidence, "
                        "resolved, refusal) VALUES (?, ?, ?, "
                        "?, ?, ?, ?, ?)",
                        (entry.get("job"), entry.get("caller"),
                         entry.get("target"),
                         entry.get("verdict"), entry.get("at"),
                         json.dumps(entry.get("evidence")),
                         json.dumps(entry.get("resolved")),
                         json.dumps(entry.get("refusal"))))
                    report["refusals_imported"] += 1
            if outbox_file is not None \
                    and Path(outbox_file).exists():
                _import_outbox(conn, Path(outbox_file), report)
        seqs = [r[0] for r in conn.execute(
            "SELECT seq FROM outbox ORDER BY seq").fetchall()]
        if seqs:
            have = set(seqs)
            report["outbox_seq_gaps"] = [
                s for s in range(seqs[0], seqs[-1] + 1)
                if s not in have]
        return report
    finally:
        conn.close()


def _import_outbox(conn, path, report):
    """The outbox leg of import_dir: first claim of a
    seq wins; later claims quarantine by seq."""
    for lineno, line in enumerate(
            path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if not isinstance(event, dict) \
                or not isinstance(event.get("seq"), int):
            report["quarantined"]["not_json"].append(
                f"{path.name}:{lineno}")
            continue
        seq = event["seq"]
        standing = conn.execute(
            "SELECT 1 FROM outbox WHERE seq = ?",
            (seq,)).fetchone()
        if standing is not None:
            report["outbox_quarantined_seq"].append(seq)
            continue
        conn.execute(
            "INSERT INTO outbox (seq, ts, kind, detail) "
            "VALUES (?, ?, ?, ?)",
            (seq, str(event.get("ts") or ""),
             str(event.get("kind") or ""),
             json.dumps(event.get("detail") or {})))
        report["outbox_imported"] += 1

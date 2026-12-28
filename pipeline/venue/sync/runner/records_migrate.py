#!/usr/bin/env python3
"""The file-store importer and its verification
surface: import a runs directory into the SQLite
store, census and sample-check the imported
population, and export it back (the rollback form)."""

import json
import random
from pathlib import Path

from . import records_store

SAMPLE_SIZE = 300


class ImportRefused(Exception):
    """An import into a database that already carries
    records, without the resume flag, is refused
    before any write."""


def _tallies():
    """Empty (venue, state) tallies, the shape the
    census and import reports both carry."""
    return {"by_venue": {}, "by_state": {},
            "by_venue_state": {}}


def _fold(tallies, rec):
    """Fold one record into (venue, state) tallies."""
    venue, state = rec.get("venue"), rec.get("state")
    by_venue = tallies["by_venue"]
    by_venue[venue] = by_venue.get(venue, 0) + 1
    by_state = tallies["by_state"]
    by_state[state] = by_state.get(state, 0) + 1
    nested = tallies["by_venue_state"].setdefault(venue, {})
    nested[state] = nested.get(state, 0) + 1


def census_dir(runs_dir):
    """The pre-import census of a file-store
    directory: counts over distinct run ids (first
    claim wins), quarantine lists, refusal count."""
    runs_dir = Path(runs_dir)
    census = {"source_files": 0, "records": 0,
              "duplicate_files": 0,
              "quarantined": {"not_json": [], "no_run_id": []},
              "refusals": 0, **_tallies()}
    claimed = set()
    for path in sorted(runs_dir.glob("*.json")):
        census["source_files"] += 1
        rec = records_store._json_file(path)
        if not isinstance(rec, dict):
            census["quarantined"]["not_json"].append(path.name)
            continue
        if not rec.get("run_id"):
            census["quarantined"]["no_run_id"].append(path.name)
            continue
        if rec["run_id"] in claimed:
            census["duplicate_files"] += 1
            continue
        claimed.add(rec["run_id"])
        census["records"] += 1
        _fold(census, rec)
    refusals = runs_dir / "refusals"
    if refusals.is_dir():
        for path in sorted(refusals.glob("*.json")):
            if isinstance(records_store._json_file(path), dict):
                census["refusals"] += 1
    return census


def import_dir(store, runs_dir, outbox_file=None, resume=False):
    """Import a file-store directory into store and
    return the report; a non-empty database refuses
    unless resume is set. Bad files quarantine."""
    standing = store.count()
    if standing and not resume:
        raise ImportRefused(
            f"database at {store.db_path} already carries "
            f"{standing} record(s); pass resume to import "
            "into it")
    runs_dir = Path(runs_dir)
    report = {"source_files": 0, "imported": 0, "duplicates": 0,
              "duplicate_files": 0,
              "quarantined": {"not_json": [], "no_run_id": []},
              "refusals_imported": 0, "outbox_imported": 0,
              "outbox_quarantined_seq": [], "outbox_seq_gaps": [],
              "missing": []}
    claimed = {}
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
                if rec["run_id"] in claimed:
                    report["duplicate_files"] += 1
                else:
                    claimed[rec["run_id"]] = None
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
    finally:
        conn.close()
    tallies = _tallies()
    for run_id in claimed:
        rec = store.read(run_id)
        if rec is None:
            report["missing"].append(run_id)
        else:
            _fold(tallies, rec)
    report.update(tallies)
    return report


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


def counts_match(report, census):
    """Compare an import report's standing tallies
    against the pre-import census; the verdict names
    every mismatching tally."""
    mismatches = []
    for scope in ("by_venue", "by_state"):
        keys = set(report.get(scope, {})) \
            | set(census.get(scope, {}))
        for key in sorted(keys, key=str):
            got = report.get(scope, {}).get(key)
            want = census.get(scope, {}).get(key)
            if got != want:
                mismatches.append(
                    {"scope": scope, "key": key,
                     "report": got, "census": want})
    pairs = set()
    for tallies in (report.get("by_venue_state", {}),
                    census.get("by_venue_state", {})):
        for venue, states in tallies.items():
            for state in states:
                pairs.add((venue, state))
    for venue, state in sorted(
            pairs, key=lambda pair: (str(pair[0]), str(pair[1]))):
        got = report.get("by_venue_state", {}) \
            .get(venue, {}).get(state)
        want = census.get("by_venue_state", {}) \
            .get(venue, {}).get(state)
        if got != want:
            mismatches.append(
                {"scope": "by_venue_state",
                 "key": f"{venue}|{state}",
                 "report": got, "census": want})
    if report.get("missing"):
        mismatches.append(
            {"scope": "missing", "key": "run_id",
             "report": report["missing"], "census": []})
    return {"match": not mismatches, "mismatches": mismatches}


_KNOWN_KEYS = frozenset(
    records_store.TEXT_COLS + records_store.INT_COLS
    + records_store.REAL_COLS + records_store.BOOL_COLS
    + records_store.CHILD_KINDS + records_store.LIST_KINDS
    + ("run_id", "share"))


def _shape_class(rec):
    """The census band a record's shape falls in:
    the stable families it carries, 'residue' when
    a key rides the residue table, else 'scalar'."""
    bands = []
    if any(key in rec for key in records_store.CHILD_KINDS):
        bands.append("child")
    if any(key in rec for key in records_store.LIST_KINDS):
        bands.append("list")
    if "share" in rec:
        bands.append("share")
    if any(key not in _KNOWN_KEYS for key in rec):
        bands.append("residue")
    return "+".join(bands) if bands else "scalar"


def _stratum(rec):
    """One sample stratum: (venue, state, shape)."""
    return (rec.get("venue"), rec.get("state"),
            _shape_class(rec))


def _stratum_label(key):
    """A stratum key as one report string."""
    return "|".join(str(part) for part in key)


def draw_sample(population, size, seed=0):
    """A stratified draw over (venue, state, shape):
    proportional quotas by largest remainder, one per
    stratum while the size allows, drawn under the seed."""
    strata = {}
    for rec in population:
        strata.setdefault(_stratum(rec), []).append(rec)
    take = min(size, len(population))
    if take <= 0:
        return []
    keys = sorted(strata, key=_stratum_label)
    if take < len(keys):
        ranked = sorted(
            keys, key=lambda k: (-len(strata[k]),
                                 _stratum_label(k)))
        quotas = {key: 1 if key in ranked[:take] else 0
                  for key in keys}
    else:
        quotas = _quotas(strata, keys, take, len(population))
    rng = random.Random(seed)
    picks = []
    for key in keys:
        members = sorted(strata[key],
                         key=lambda rec: rec["run_id"])
        picks.extend(rng.sample(members, quotas[key]))
    return sorted(picks, key=lambda rec: rec["run_id"])


def _quotas(strata, keys, take, total):
    """Proportional quotas for draw_sample: floor
    shares, one per stratum, then largest-remainder
    distribution inside each stratum's capacity."""
    quotas = {key: min(len(strata[key]),
                       (take * len(strata[key])) // total)
              for key in keys}
    for key in keys:
        quotas[key] = max(quotas[key], 1)
    while sum(quotas.values()) > take:
        key = max((k for k in keys if quotas[k] > 1),
                  key=lambda k: (quotas[k], _stratum_label(k)))
        quotas[key] -= 1
    while sum(quotas.values()) < take:
        candidates = [k for k in keys
                      if quotas[k] < len(strata[k])]
        if not candidates:
            break
        key = max(
            candidates,
            key=lambda k: (take * len(strata[k]) / total
                           - quotas[k], _stratum_label(k)))
        quotas[key] += 1
    return quotas


def _source_records(runs_dir):
    """run id -> source record dict, first claim in
    sorted filename order (the importer's order)."""
    sources = {}
    for path in sorted(Path(runs_dir).glob("*.json")):
        rec = records_store._json_file(path)
        if isinstance(rec, dict) and rec.get("run_id"):
            sources.setdefault(rec["run_id"], rec)
    return sources


def sample_check(store, runs_dir, size=SAMPLE_SIZE, seed=0):
    """Draw the ruled stratified sample of imported
    records and check each one field-for-field
    against its source file; returns the report."""
    sources = _source_records(runs_dir)
    population = [rec for rec in store.iter_all()
                  if rec["run_id"] in sources]
    picks = draw_sample(population, size, seed)
    discrepancies = []
    strata = {}
    for rec in picks:
        label = _stratum_label(_stratum(rec))
        strata[label] = strata.get(label, 0) + 1
        source = sources[rec["run_id"]]
        for field in sorted(set(source) | set(rec)):
            if field not in source:
                discrepancies.append(
                    {"run_id": rec["run_id"], "field": field,
                     "source": "<absent>",
                     "imported": rec[field]})
            elif field not in rec:
                discrepancies.append(
                    {"run_id": rec["run_id"], "field": field,
                     "source": source[field],
                     "imported": "<absent>"})
            elif source[field] != rec[field]:
                discrepancies.append(
                    {"run_id": rec["run_id"], "field": field,
                     "source": source[field],
                     "imported": rec[field]})
    return {"population": len(population),
            "sampled": len(picks), "strata": strata,
            "ok": not discrepancies,
            "discrepancies": discrepancies}


def export_dir(store, out_dir):
    """Export every record the store carries back to
    files in the file store's own form, refusals tree
    beside it; returns the report (the rollback form)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"exported": 0, "refusals_exported": 0}
    for rec in store.iter_all():
        target = out_dir / f"{rec['run_id']}.json"
        target.write_text(json.dumps(rec, indent=2))
        report["exported"] += 1
    conn = store._ro()
    if conn is not None:
        try:
            rows = conn.execute(
                "SELECT id, job, caller, target, verdict, "
                "at, evidence, resolved, refusal FROM "
                "refusals ORDER BY id").fetchall()
        finally:
            conn.close()
        for row in rows:
            entry = {
                "job": row[1], "caller": row[2],
                "target": row[3], "verdict": row[4],
                "at": row[5],
                "evidence": json.loads(row[6]) if row[6]
                else None,
                "resolved": json.loads(row[7]) if row[7]
                else None,
                "refusal": json.loads(row[8]) if row[8]
                else None}
            path = out_dir / "refusals" \
                / f"refusal-{row[0]}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(entry, indent=2))
            report["refusals_exported"] += 1
    return report

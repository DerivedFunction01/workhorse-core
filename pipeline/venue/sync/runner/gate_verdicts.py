#!/usr/bin/env python3
"""Gate verdict reuse: the standing verdict for a tree,
read from the run-record store.

A gate's verdict is a function of the tree it judged and
the check form it ran — the same tree under the same form
re-gates to the same verdict, and re-executing it buys
nothing but the venue time the wall-clock record already
priced. This leaf is the verb surface over the store the
verdicts already live in (results/runs, through
records.py — no new store, no cache file):

  lookup      the standing verdict for (tree sha, check
              form), or None
  stamp       a gate writer stamps its executed verdict
              onto its own run record (the gate_verdict
              field) as the run settles
  invalidate  a standing verdict found wrong (a substrate
              defect, a mis-composed tree that slipped its
              assertion) is invalidated on its record with
              a reason; lookup skips it from then on, and
              the next fire executes
  list        every standing verdict the store carries

A verdict is reusable only from a TERMINAL record whose
stamp matches the key exactly: the tree sha (the gated
tree's own sha — a commit's `^{tree}`, the snapshot
bundle manifest's tree) and the check form (the scoped
check paths, as a set — path order is presentation, not
selection). The newest stamp wins. A stamp whose record
never settled, or whose verdict was invalidated, is not
a verdict: it is a claim, and lookup does not serve it.

The stamp is written by the gate writer, never by a
reader: lookup is read-only over the record set it is
given, and the store forms below are the only writers
beside the writers' own settle paths.
"""

import json

from .foundation import RUNS, now
from .records import TERMINAL_STATES, load_run_record, save_record

VERDICT_FIELD = "gate_verdict"


def normalize_check_form(check_form) -> list:
    """The check form as a sorted set of path strings:
    selection is a set, so two formations naming the same
    paths in different orders share one key."""
    if isinstance(check_form, str):
        parts = check_form.replace(",", " ").split()
    else:
        parts = [str(p) for p in (check_form or [])]
    return sorted({p for p in parts if p})


def verdict_key(tree_sha, check_form) -> str:
    """The reuse key: the gated tree's sha and the check
    form, normalized. Empty when either leg is missing —
    a keyless verdict is never stamped or served."""
    sha = str(tree_sha or "").strip().lower()
    form = normalize_check_form(check_form)
    if not sha or not form:
        return ""
    return sha + "|" + ",".join(form)


def stamp_verdict(rec: dict, *, tree_sha, check_form, check_rc,
                  basis: str = "executed") -> "dict | None":
    """Stamp an executed gate verdict onto its own run
    record. Returns the stamp, or None when the key is
    incomplete or the rc is not an integer — an unkeyed
    verdict is executed evidence for its own run only and
    enters no reuse."""
    key = verdict_key(tree_sha, check_form)
    try:
        rc = int(check_rc)
    except (TypeError, ValueError):
        return None
    if not key:
        return None
    stamp = {
        "key": key,
        "tree_sha": str(tree_sha).strip().lower(),
        "check_form": normalize_check_form(check_form),
        "check_rc": rc,
        "basis": basis,
        "source_run_id": rec.get("run_id"),
        "stamped_at": now(),
        "invalidated": None,
    }
    rec[VERDICT_FIELD] = stamp
    return stamp


def invalidate_verdict(rec: dict, *, reason: str) -> bool:
    """Invalidate the verdict stamped on a record, with
    the reason. Returns False when the record carries no
    standing verdict to invalidate (none stamped, or
    already invalidated) — invalidation is a verdict act,
    not a rewrite of history: the stamp stays, marked."""
    stamp = rec.get(VERDICT_FIELD)
    if not isinstance(stamp, dict) or stamp.get("invalidated"):
        return False
    stamp["invalidated"] = {"reason": str(reason), "at": now()}
    return True


def _standing(rec: dict) -> "dict | None":
    """The reusable verdict a record carries, shaped for
    a reader, or None: the record must be terminal, the
    stamp present and uninvalidated."""
    if rec.get("state") not in TERMINAL_STATES:
        return None
    stamp = rec.get(VERDICT_FIELD)
    if not isinstance(stamp, dict) or stamp.get("invalidated"):
        return None
    if not stamp.get("key"):
        return None
    return {
        "key": stamp["key"],
        "tree_sha": stamp.get("tree_sha"),
        "check_form": stamp.get("check_form"),
        "check_rc": stamp.get("check_rc"),
        "state": rec.get("state"),
        "basis": stamp.get("basis"),
        "source_run_id": stamp.get("source_run_id") or rec.get("run_id"),
        "stamped_at": stamp.get("stamped_at"),
    }


def lookup_verdict(records, *, tree_sha, check_form) -> "dict | None":
    """The standing verdict for (tree sha, check form)
    over a record set, or None. The newest stamp wins —
    a re-executed fire (after an invalidation, or a form
    the stamp predates) supersedes the older verdict for
    the same key."""
    key = verdict_key(tree_sha, check_form)
    if not key:
        return None
    best = None
    for rec in records:
        if not isinstance(rec, dict):
            continue
        verdict = _standing(rec)
        if verdict is None or verdict["key"] != key:
            continue
        if best is None or str(verdict["stamped_at"] or "") >= str(best["stamped_at"] or ""):
            best = verdict
    return best


def list_verdicts(records) -> list:
    """Every standing verdict over a record set: one per
    key, the newest stamp, in key order. Invalidated and
    non-terminal stamps are not verdicts and do not list."""
    by_key = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        verdict = _standing(rec)
        if verdict is None:
            continue
        standing = by_key.get(verdict["key"])
        if standing is None or str(verdict["stamped_at"] or "") >= str(standing["stamped_at"] or ""):
            by_key[verdict["key"]] = verdict
    return [by_key[key] for key in sorted(by_key)]


def _store_records() -> list:
    """Every record the run-record store carries, read
    for the reading (an unreadable record is skipped,
    never fatal — the store_failure_history precedent).
    Under the database backend the read rides the
    wrapper's iteration over the store."""
    from . import records_store
    if records_store.backend() == "db":
        return list(records_store.iter_records())
    records = []
    if RUNS.exists():
        for path in RUNS.glob("*.json"):
            try:
                rec = json.loads(path.read_text())
            except (ValueError, OSError):
                continue
            if isinstance(rec, dict):
                records.append(rec)
    return records


def store_lookup_verdict(*, tree_sha, check_form) -> "dict | None":
    """lookup_verdict over the run-record store itself."""
    return lookup_verdict(_store_records(), tree_sha=tree_sha, check_form=check_form)


def store_list_verdicts() -> list:
    """list_verdicts over the run-record store itself."""
    return list_verdicts(_store_records())


def store_invalidate_verdict(*, tree_sha, check_form, reason) -> bool:
    """Invalidate the standing verdict for a key in the
    store: the newest stamped record for the key takes
    the invalidation and is saved back through
    records.save_record. False when no standing verdict
    for the key exists to invalidate."""
    verdict = store_lookup_verdict(tree_sha=tree_sha, check_form=check_form)
    if verdict is None:
        return False
    rec = load_run_record(str(verdict["source_run_id"]))
    if rec is None:
        return False
    if not invalidate_verdict(rec, reason=reason):
        return False
    save_record(rec)
    return True


def _main(argv) -> int:
    """The verb surface as a command, for formation and
    operators: lookup prints the standing verdict JSON
    (exit 3 when none stands), invalidate marks it with
    a reason, list prints every standing verdict."""
    import argparse

    parser = argparse.ArgumentParser(prog="gate_verdicts")
    sub = parser.add_subparsers(dest="verb", required=True)
    for name in ("lookup", "invalidate"):
        p = sub.add_parser(name)
        p.add_argument("--tree", required=True)
        p.add_argument("--paths", required=True,
                       help="the check form: comma- or space-separated scoped paths")
        if name == "invalidate":
            p.add_argument("--reason", required=True)
    sub.add_parser("list")
    args = parser.parse_args(argv)
    if args.verb == "list":
        print(json.dumps(store_list_verdicts()))
        return 0
    if args.verb == "lookup":
        verdict = store_lookup_verdict(tree_sha=args.tree, check_form=args.paths)
        if verdict is None:
            return 3
        print(json.dumps(verdict))
        return 0
    ok = store_invalidate_verdict(
        tree_sha=args.tree, check_form=args.paths, reason=args.reason)
    print(json.dumps({"invalidated": ok}))
    return 0 if ok else 3


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))

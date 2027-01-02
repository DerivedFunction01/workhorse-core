#!/usr/bin/env python3
"""Foreign-census pass (hourly): the gate's foreign-content census over the tracked tree — tracked file names and contents, the tracked-code specimen and shape legs, and commit messages over every local branch. The census is the gate component (pipeline/gate/foreigncensus.py) run in cadence mode.
Findings collapse to keys (a commit, a tracked file), and the pass keeps the standing key set and its scope in its own state (state/foreign-census/last.json). The scope stands on the pass's face every run, so a count can never read as more than the tracked population it stands on. Untracked state is outside this census.
Exit 0: no new or grown key (a standing population does not re-fire). Exit 3: new or grown keys, one FOREIGN-CENSUS line per key prints and the job's report rule escalates them. Exit 1: the census itself could not run (no provisioned denylist, no git read), a machinery failure, reported as one.
The pass writes only its own census state."""
import json
import os
import sys
import tempfile

REPO_ROOT = os.path.abspath(os.path.join(
    os.path.dirname(__file__),
    "..", "..", "..", ".."))
sys.path.insert(
    0, os.path.join(REPO_ROOT, "pipeline"))

from gate import foreigncensus  # noqa: E402

STATE_DIR = os.path.join(
    REPO_ROOT, "pipeline", "scheduling", "state",
    "foreign-census")
STATE_FILE = os.path.join(STATE_DIR, "last.json")


def _key(row):
    where, _lineno, kind, _declared = row
    if kind == "class/shape-specimen":
        return "shape|" + where
    if kind == "class/tracked-specimen":
        return "specimen|" + where
    if kind == "denylist/message-literal":
        return "message|" + where
    return "row|" + where


def _load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and \
                isinstance(data.get("counts"), dict):
            return {str(k): int(v)
                    for k, v in data["counts"].items()}
    except (OSError, ValueError):
        pass
    return {}


def _save_state(counts, scope):
    os.makedirs(STATE_DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE_DIR)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"scope": scope, "counts": counts},
                  fh, indent=1, sort_keys=True)
    os.rename(tmp, STATE_FILE)


def main():
    literals, provisioned = foreigncensus._literals(
        REPO_ROOT)
    if not provisioned:
        print("FOREIGN-CENSUS: ERROR - required "
              "denylist not provisioned on the "
              "principal tree; census cannot run")
        return 1
    _terms, terms_ok = foreigncensus._terms(REPO_ROOT)
    if not terms_ok:
        print("FOREIGN-CENSUS: ERROR - required "
              "programme-terms plant not provisioned "
              "on the principal tree; the tracked-code "
              "specimen population cannot run")
        return 1
    _forms, forms_ok = foreigncensus._fictional_forms(
        REPO_ROOT)
    if not forms_ok:
        print("FOREIGN-CENSUS: ERROR - required "
              "fictional-forms plant not provisioned "
              "on the principal tree; the shape "
              "population cannot run")
        return 1
    rows, failures, _scanned, scope = foreigncensus.scan(
        REPO_ROOT, REPO_ROOT,
        all_refs=True, tracked=True)
    print(f"foreign-census: scope: "
          f"{scope['tracked_files']} tracked file(s), "
          f"{scope['messages']} commit message(s)")
    counts = {}
    specimens = {}
    for row in rows:
        key = _key(row)
        counts[key] = counts.get(key, 0) + 1
        specimens.setdefault(key, row)
    standing = _load_state()
    fresh = {key: count for key, count in counts.items()
             if count > standing.get(key, 0)}
    _save_state(counts, scope)
    if not fresh:
        return 0
    for key in sorted(fresh):
        where, lineno, kind, _d = specimens[key]
        if kind == "class/shape-specimen":
            print(f"FOREIGN-CENSUS: {where}: specimen "
                  f"shape with no fictional-register "
                  f"form in tracked code (content "
                  f"withheld)")
        elif kind == "class/tracked-specimen":
            print(f"FOREIGN-CENSUS: {where}: programme "
                  f"term with a specimen shape in "
                  f"tracked code (content withheld)")
        elif kind == "denylist/message-literal":
            print(f"FOREIGN-CENSUS: {where} message "
                  f"line {lineno}: denylist literal "
                  f"in a commit message (content "
                  f"withheld)")
    print(f"foreign-census: {len(fresh)} new or "
          f"grown finding key(s), {len(counts)} "
          f"standing, over {scope['tracked_files']} "
          f"tracked file(s) and {scope['messages']} "
          f"commit message(s)")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())

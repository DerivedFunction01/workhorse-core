#!/usr/bin/env python3
"""The governed mid-session /content reclamation leg
(the --reclaim-content verb in main.py).
The standing doctrine (run_dir.run_upload_dir) is that a
run's remote upload directory is never cleaned
"""

import json
import subprocess

from .foundation import REPO, colab, json_object_from_output, now
from .records import TERMINAL_STATES, load_run_record, save_record

# The census walks every tree under runs/ — on a full
# session that is a real walk, so its bounds are wider
# than a probe's: the kernel bound rides inside the
import os
import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)
# A removal deletes bytes; a large tree's rmtree is the
# slowest act this leg performs, so its bounds are the
# widest the leg carries.


def _stage_payload(session: str, tag: str, body: str):
    """Stage one exec payload under var/ (the run-dir
    create's form: a regenerated script feeding a session
    exec, no durable state)."""
    script = REPO / "var" / f"{tag}-{session}.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(body)
    return script


def _exec_payload(session: str, script, kernel_timeout_s: int, timeout_s: float):
    """One bounded kernel exec of a staged payload.
    Returns (parsed, error): the parsed JSON object and
    None, or None and the error string. A timeout, a
    """
    try:
        r = colab(
            "exec", "-s", session, "--timeout", str(kernel_timeout_s),
            "-f", str(script), timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return None, f"content reclaim: exec on {session} timed out"
    if r.returncode != 0:
        return None, (
            f"content reclaim: exec on {session} failed "
            f"(rc {r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}")
    try:
        landed = json_object_from_output(r.stdout)
    except ValueError:
        return None, f"content reclaim: exec on {session} returned an unreadable response"
    if not isinstance(landed, dict):
        return None, f"content reclaim: exec on {session} returned an unreadable response"
    return landed, None


def census(session: str):
    """The session's tree census, in both ranges:
    {run_id: bytes} for every directory standing under
    the session root's runs/, and {tree: bytes} for
    """
    body = (
        "import json, os\n"
        "n = os.getcwd\n"
        "BASE = '/content' if n() == '/content' else n()\n"
        "def tree_bytes(path):\n"
        "    total = 0\n"
        "    for dirpath, _dirs, files in os.walk(path):\n"
        "        for name_f in files:\n"
        "            try:\n"
        "                total += os.path.getsize(os.path.join(dirpath, name_f))\n"
        "            except OSError:\n"
        "                pass\n"
        "    return total\n"
        "trees = {}\n"
        "root = os.path.join(BASE, 'runs')\n"
        "if os.path.isdir(root):\n"
        "    for name in sorted(os.listdir(root)):\n"
        "        path = os.path.join(root, name)\n"
        "        if os.path.isdir(path):\n"
        "            trees[name] = tree_bytes(path)\n"
        "out_trees = {}\n"
        "for name in sorted(os.listdir(BASE)):\n"
        "    if '-out-' not in name:\n"
        "        continue\n"
        "    path = os.path.join(BASE, name)\n"
        "    if os.path.isdir(path):\n"
        "        out_trees[name] = tree_bytes(path)\n"
        "print(json.dumps({'trees': trees, 'out_trees': out_trees}))\n"
    )
    script = _stage_payload(session, "content-reclaim-census", body)
    landed, error = _exec_payload(session, script, tunables.value("reclaim_census_kernel_timeout_s"), tunables.value("reclaim_census_timeout_s"))
    if error is not None:
        return None, None, error
    trees = landed.get("trees")
    if not isinstance(trees, dict):
        return None, None, f"content reclaim: census on {session} returned an unreadable response"
    out_trees = landed.get("out_trees") or {}
    if not isinstance(out_trees, dict):
        return None, None, f"content reclaim: census on {session} returned an unreadable response"
    return (
        {str(k): int(v) for k, v in trees.items() if isinstance(v, int)},
        {str(k): int(v) for k, v in out_trees.items() if isinstance(v, int)},
        None)


def plan(session: str, trees: dict):
    """Join the census against the record store: the
    reclaimable set (a terminal record naming this
    session) and the skipped trees with their reasons.
    """
    reclaimable = []
    skipped = []
    for run_id in sorted(trees):
        rec = load_run_record(run_id)
        if rec is None:
            skipped.append({"run_id": run_id, "bytes": trees[run_id],
                            "reason": "no record resolves this tree"})
            continue
        if rec.get("session") != session:
            skipped.append({"run_id": run_id, "bytes": trees[run_id],
                            "reason": "the record names another session"})
            continue
        state = rec.get("state")
        if state not in TERMINAL_STATES:
            skipped.append({"run_id": run_id, "bytes": trees[run_id],
                            "reason": f"state {state!r} is not terminal"})
            continue
        reclaimable.append({"run_id": run_id, "state": state, "bytes": trees[run_id]})
    return reclaimable, skipped


def plan_out(session: str, out_trees: dict):
    """Join the output range's census against the record
    store, under the predicate's same words. A tree's
    name carries its run id after the last '-out-'
    """
    reclaimable = []
    skipped = []
    for tree in sorted(out_trees):
        run_id = tree.rpartition("-out-")[2]
        rec = load_run_record(run_id) if run_id else None
        if rec is None:
            skipped.append({"run_id": run_id, "tree": tree,
                            "bytes": out_trees[tree],
                            "reason": "no record resolves this tree"})
            continue
        if rec.get("remote_out") != tree:
            skipped.append({"run_id": run_id, "tree": tree,
                            "bytes": out_trees[tree],
                            "reason": "the record's remote_out names another tree"})
            continue
        if rec.get("session") != session:
            skipped.append({"run_id": run_id, "tree": tree,
                            "bytes": out_trees[tree],
                            "reason": "the record names another session"})
            continue
        state = rec.get("state")
        if state not in TERMINAL_STATES:
            skipped.append({"run_id": run_id, "tree": tree,
                            "bytes": out_trees[tree],
                            "reason": f"state {state!r} is not terminal"})
            continue
        reclaimable.append({"run_id": run_id, "tree": tree, "state": state,
                            "bytes": out_trees[tree]})
    return reclaimable, skipped


def _remove(session: str, run_ids: list):
    """Remove exactly the named runs' trees on the
    session, by one kernel exec. The payload removes
    only the ids it is handed — each revalidated far-side
    """
    body = (
        "import json, os, shutil\n"
        "n = os.getcwd\n"
        "BASE = '/content' if n() == '/content' else n()\n"
        f"ids = {run_ids!r}\n"
        "outcomes = {}\n"
        "for run_id in ids:\n"
        "    if not run_id or '/' in run_id or run_id in ('.', '..'):\n"
        "        outcomes[run_id] = {'removed': False, 'bytes': 0, 'error': 'not a bare run id'}\n"
        "        continue\n"
        "    path = os.path.join(BASE, 'runs', run_id)\n"
        "    if not os.path.isdir(path):\n"
        "        outcomes[run_id] = {'removed': False, 'bytes': 0, 'error': 'tree absent at removal'}\n"
        "        continue\n"
        "    total = 0\n"
        "    for dirpath, _dirs, files in os.walk(path):\n"
        "        for name_f in files:\n"
        "            try:\n"
        "                total += os.path.getsize(os.path.join(dirpath, name_f))\n"
        "            except OSError:\n"
        "                pass\n"
        "    try:\n"
        "        shutil.rmtree(path)\n"
        "        outcomes[run_id] = {'removed': True, 'bytes': total, 'error': None}\n"
        "    except OSError as exc:\n"
        "        outcomes[run_id] = {'removed': False, 'bytes': total, 'error': str(exc)}\n"
        "print(json.dumps({'outcomes': outcomes}))\n"
    )
    script = _stage_payload(session, "content-reclaim-remove", body)
    landed, error = _exec_payload(session, script, tunables.value("reclaim_remove_kernel_timeout_s"), tunables.value("reclaim_remove_timeout_s"))
    if error is not None:
        return None, error
    outcomes = landed.get("outcomes")
    if not isinstance(outcomes, dict):
        return None, f"content reclaim: removal on {session} returned an unreadable response"
    return outcomes, None


def _remove_out(session: str, trees: list):
    """Remove exactly the named output trees at the
    session root, by one kernel exec — _remove's form
    for the second range. The payload removes only the
    """
    body = (
        "import json, os, shutil\n"
        "n = os.getcwd\n"
        "BASE = '/content' if n() == '/content' else n()\n"
        f"trees = {trees!r}\n"
        "outcomes = {}\n"
        "for tree in trees:\n"
        "    if not tree or '/' in tree or tree in ('.', '..') or '-out-' not in tree:\n"
        "        outcomes[tree] = {'removed': False, 'bytes': 0, 'error': 'not a bare output tree name'}\n"
        "        continue\n"
        "    path = os.path.join(BASE, tree)\n"
        "    if not os.path.isdir(path):\n"
        "        outcomes[tree] = {'removed': False, 'bytes': 0, 'error': 'tree absent at removal'}\n"
        "        continue\n"
        "    total = 0\n"
        "    for dirpath, _dirs, files in os.walk(path):\n"
        "        for name_f in files:\n"
        "            try:\n"
        "                total += os.path.getsize(os.path.join(dirpath, name_f))\n"
        "            except OSError:\n"
        "                pass\n"
        "    try:\n"
        "        shutil.rmtree(path)\n"
        "        outcomes[tree] = {'removed': True, 'bytes': total, 'error': None}\n"
        "    except OSError as exc:\n"
        "        outcomes[tree] = {'removed': False, 'bytes': total, 'error': str(exc)}\n"
        "print(json.dumps({'outcomes': outcomes}))\n"
    )
    script = _stage_payload(session, "content-reclaim-remove-out", body)
    landed, error = _exec_payload(session, script, tunables.value("reclaim_remove_kernel_timeout_s"), tunables.value("reclaim_remove_timeout_s"))
    if error is not None:
        return None, error
    outcomes = landed.get("outcomes")
    if not isinstance(outcomes, dict):
        return None, f"content reclaim: removal on {session} returned an unreadable response"
    return outcomes, None


def stamp_reclaim(rec: dict, *, session: str, removed: bool, bytes_count: int,
                  error: "str | None" = None, tree: "str | None" = None) -> None:
    """Journal one removal outcome on the run's own
    record, through the records layer: the content_reclaim
    stamp carries when, on which session, whether the
    """
    stamp = {"at": now(), "session": session, "removed": removed, "bytes": bytes_count}
    if tree is not None:
        stamp["tree"] = tree
    if error is not None:
        stamp["error"] = error
    rec["content_reclaim"] = stamp
    save_record(rec)


def _settle_range(session: str, planned: list, outcomes: dict, face: dict,
                  *, out_range: bool) -> None:
    """Journal and report one range's removal outcomes:
    each outcome stamps its run's own record (an output
    range stamp carries its tree's name) and lands on
    """
    for entry in planned:
        run_id = entry["run_id"]
        key = entry["tree"] if out_range else run_id
        outcome = outcomes.get(key) or {
            "removed": False, "bytes": entry["bytes"],
            "error": "the removal reported no outcome for this run"}
        rec = load_run_record(run_id)
        if rec is not None:
            stamp_reclaim(
                rec, session=session, removed=bool(outcome.get("removed")),
                bytes_count=int(outcome.get("bytes") or 0),
                error=outcome.get("error"),
                tree=entry["tree"] if out_range else None)
        landed = {"run_id": run_id, "bytes": int(outcome.get("bytes") or 0)}
        if out_range:
            landed["tree"] = entry["tree"]
        if outcome.get("removed"):
            face["reclaimed"].append(landed)
            face["bytes_reclaimed"] += int(outcome.get("bytes") or 0)
        else:
            missed = {"run_id": run_id, "error": outcome.get("error")}
            if out_range:
                missed["tree"] = entry["tree"]
            face["failed"].append(missed)


def reclaim(session: str, dry_run: bool = False) -> dict:
    """The leg's one pass over a session: census, plan,
    and — on the live face — remove and journal, in both
    ranges. The report is the verb's whole output: each
    """
    report = {
        "session": session,
        "dry_run": dry_run,
        "reclaimable": [],
        "reclaimed": [],
        "failed": [],
        "skipped": [],
        "bytes_reclaimable": 0,
        "bytes_reclaimed": 0,
        "out_trees": {
            "reclaimable": [],
            "reclaimed": [],
            "failed": [],
            "skipped": [],
            "bytes_reclaimable": 0,
            "bytes_reclaimed": 0,
        },
        "error": None,
    }
    trees, out_trees, error = census(session)
    if error is not None:
        report["error"] = error
        return report
    reclaimable, skipped = plan(session, trees)
    report["reclaimable"] = reclaimable
    report["skipped"] = skipped
    report["bytes_reclaimable"] = sum(e["bytes"] for e in reclaimable)
    out_reclaimable, out_skipped = plan_out(session, out_trees)
    out_face = report["out_trees"]
    out_face["reclaimable"] = out_reclaimable
    out_face["skipped"] = out_skipped
    out_face["bytes_reclaimable"] = sum(e["bytes"] for e in out_reclaimable)
    if dry_run:
        return report
    if reclaimable:
        outcomes, error = _remove(session, [e["run_id"] for e in reclaimable])
        if error is not None:
            # No outcome is known for any id: journal
            # nothing, and the next pass re-censuses.
            report["error"] = error
            return report
        _settle_range(session, reclaimable, outcomes, report, out_range=False)
    if out_reclaimable:
        outcomes, error = _remove_out(session, [e["tree"] for e in out_reclaimable])
        if error is not None:
            # No outcome is known for any tree in this
            # range: journal nothing for it, and the
            # next pass re-censuses. The runs/ range's
            report["error"] = error
            return report
        _settle_range(session, out_reclaimable, outcomes, out_face, out_range=True)
    return report


def reclaim_content(session: str, dry_run: bool = False) -> int:
    """The --reclaim-content verb: print the pass's
    report as JSON; the exit code is 1 exactly when a
    channel face failed (the report's error face names
    """
    report = reclaim(session, dry_run=dry_run)
    print(json.dumps(report, indent=2))
    return 1 if report["error"] is not None else 0

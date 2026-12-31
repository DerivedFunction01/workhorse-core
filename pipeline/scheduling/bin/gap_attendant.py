#!/usr/bin/env python3
"""Attendant face of the gap measures: whether a standing attendant driver manages a run family, read only from run records' collector stamps (collector_at, collector; records.stamp_collector). No second registry exists.
A driver attending its carriers keeps stamps fresh at its cadence; a dead driver stops stamping. The bound is records.COLLECTOR_STALE_S, loaded from its home in the venue tree, never restated; no bound means no faces and the actuation leg's basis split governs alone.
Per family, keyed by (caller, collector): the face is the freshest collector_at across non-terminal records, fresh inside the bound, stale past it. A record naming no collector joins no family and reads absent, never fabricated. Only collector stamps compose the face, never last_evidence_at.
Feeds bin/gap-actuate plan_replacements: a run whose attendant stands fresh is never a candidate; a stale attendant face is a corroborated basis beside the sampler's process-face verdicts.
"""

from pathlib import Path

HERE = Path(__file__).resolve()
SCHED_ROOT = HERE.parents[1]  # pipeline/scheduling
PIPELINE_ROOT = HERE.parents[2]  # pipeline

# The parse intent's home for this cluster is the
# workrecord lib's util — the same seam bin/gap-overview
# binds, loaded the same way; never copied here.
import importlib.util as _importlib_util
import sys as _sys
import types as _types

_LIB_DIR = PIPELINE_ROOT / "workrecord" / "lib"
if "workrecord_lib" not in _sys.modules:
    _pkg = _types.ModuleType("workrecord_lib")
    _pkg.__path__ = [str(_LIB_DIR)]
    _sys.modules["workrecord_lib"] = _pkg
_util_spec = _importlib_util.spec_from_file_location(
    "workrecord_lib.util", str(_LIB_DIR / "util.py")
)
_util = _importlib_util.module_from_spec(_util_spec)
_sys.modules["workrecord_lib.util"] = _util
_util_spec.loader.exec_module(_util)

parse_iso = _util.parse_instant


def _venue_bound():
    """COLLECTOR_STALE_S loaded from its home, records.py in the venue runner, under a synthetic package rooted at the runner dir.
    None when the venue tree does not stand beside this one: no bound, no attendant faces."""
    runner = PIPELINE_ROOT / "venue" / "sync" / "runner"
    if not (runner / "records.py").is_file():
        return None
    if "venue_runner" not in _sys.modules:
        pkg = _types.ModuleType("venue_runner")
        pkg.__path__ = [str(runner)]
        _sys.modules["venue_runner"] = pkg
    full = "venue_runner.records"
    module = _sys.modules.get(full)
    if module is None:
        spec = _importlib_util.spec_from_file_location(
            full, str(runner / "records.py")
        )
        module = _importlib_util.module_from_spec(spec)
        _sys.modules[full] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            _sys.modules.pop(full, None)
            return None
    bound = getattr(module, "COLLECTOR_STALE_S", None)
    return bound if isinstance(bound, (int, float)) else None


STALE_S = _venue_bound()


def family_faces(records, now):
    """(caller, collector) -> family face over non-terminal run records: freshest collector stamp, its age, and freshness inside the records layer bound.
    A record contributes only when it names its collector and carries its stamp; if the bound cannot load, no faces stand."""
    faces = {}
    if STALE_S is None:
        return faces
    for rec in records:
        collector = rec.get("collector")
        stamp_raw = rec.get("collector_at")
        if not collector or not stamp_raw:
            continue
        stamp = parse_iso(stamp_raw)
        if stamp is None:
            continue
        key = (rec.get("caller") or "?", collector)
        face = faces.get(key)
        if face is None:
            faces[key] = {
                "caller": key[0],
                "collector": collector,
                "attended_at": stamp_raw,
                "age_s": int((now - stamp).total_seconds()),
                "fresh": (now - stamp).total_seconds() <= STALE_S,
                "runs": 1,
            }
        else:
            face["runs"] += 1
            if stamp_raw > face["attended_at"]:
                face["attended_at"] = stamp_raw
                face["age_s"] = int((now - stamp).total_seconds())
                face["fresh"] = (
                    (now - stamp).total_seconds() <= STALE_S
                )
    return faces


def reading(rec, faces):
    """One run's attendant reading: the face of the family its record's collector names, in run-entry form (collector, freshest stamp and age, freshness).
    None when the record names no collector or its family stands no face; the basis split then governs the run alone."""
    collector = rec.get("collector")
    if not collector:
        return None
    face = faces.get((rec.get("caller") or "?", collector))
    if face is None:
        return None
    return {
        "collector": face["collector"],
        "attended_at": face["attended_at"],
        "age_s": face["age_s"],
        "fresh": face["fresh"],
    }

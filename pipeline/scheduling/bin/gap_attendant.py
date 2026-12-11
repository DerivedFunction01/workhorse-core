#!/usr/bin/env python3
"""The attendant face of the gap measures: whether a
standing attendant driver manages a run's family, read
from the run records' own collector stamps.

An attendant — a lane's standing driver, a poll loop,
any process that works a population of records toward
their terminal states — registers its standing in the
machinery in exactly one place: the record's collector
stamps (records.stamp_collector in the venue runner):
collector_at, when it last touched the record, and
collector, its caller-claim name. A driver attending
its carriers keeps their stamps fresh at its own
cadence; a driver that dies stops stamping, and the
records it managed go unattended on the records layer's
own bound (records.COLLECTOR_STALE_S — the same bound
records.collector_stale derives a single record's
attendance from). There is no second registry to read:
the stamps are the registration.

The face is per family — the population one attendant
works, keyed by (caller, collector): the caller's runs
that the named collector attends. A family's face is
its freshest collector stamp across its non-terminal
records: fresh inside the bound, stale past it. A run
joins the face of the collector its own record names;
a record carrying no collector name joins none, and
its family face reads absent — an honest absence,
never a fabricated attendant.

Only the attendance stamps compose this face: the
freshest collector_at in the family, never the
evidence clock (last_evidence_at is the record's
evidence face, the frozen-evidence predicate's own
input — folding it in here would smuggle the cured
defect's basis into the cure). The bound is loaded
from its home in the venue tree, never restated here;
a tree without it carries no attendant faces at all,
and the actuation leg's basis split governs alone.

The act this face feeds is the actuation leg's
replacement plan (bin/gap-actuate plan_replacements):
a run whose attendant stands fresh is never a
candidate on any basis — its replacement belongs to
its attendant — and a run whose attendant face stands
stale carries attendant-absence as a corroborated
basis, the registered attendant's silence priced
beside the sampler's process-face verdicts.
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
    """COLLECTOR_STALE_S loaded from its home —
    records.py in the venue runner — under a synthetic
    package rooted at the runner dir, the husk leaf's
    seam form. None when the venue tree does not stand
    beside this one: no bound, no attendant faces."""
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
    """(caller, collector) -> family face, over an
    iterable of non-terminal run records: the freshest
    collector stamp in the family, its age, and
    whether the attendant stands fresh inside the
    records layer's bound. A record contributes only
    when it names its collector and carries its stamp;
    a family whose bound cannot be loaded stands no
    faces at all."""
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
    """One run's attendant reading: the face of the
    family its own record's collector names, in the
    run-entry form (the attendant's name, the family's
    freshest stamp and its age, the freshness reading).
    None when the record names no collector or its
    family stands no face — the face reads absent and
    the basis split governs the run alone."""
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

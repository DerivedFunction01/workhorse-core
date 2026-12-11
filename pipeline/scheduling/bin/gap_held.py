#!/usr/bin/env python3
"""The held face of the gap measures: a held run's hold
block and its admission reading, beside bin/gap-overview's
frozen-evidence and husk faces (held-state plan,
Decision 4, row 8).

A held record stands in none of the overview's standing
populations: it is not live (it holds no tenancy and no
tree), it is not terminal, and its evidence clock is not
the measure — a driven hold is touched by its driver's
child on every re-read, an undriven one reads stale on
the collector's own face, and neither reading is this
measure's to make. The frozen-evidence flag therefore
never sets on it, and the husk join never sees it: the
sampler verdicts the husk face joins are verdicts over
sampled jobs, and a held run is never sampled. Its entry
carries the husk face as an honest absence (no verdict,
no ripening) so the runs section's shape stays uniform.

What the entry carries instead is the hold face — the
record's hold block entire, in the plan's operative
fields — and admission_open: whether the hold's target
reading would admit now, read at overview time from the
sampler's venue-state face at the hold's state key, in
step 1's saturation terms (held.saturation_reading's
own test, priced here through its home,
venue_actuate): a fresh file whose state reads
saturated closes admission; a stale, absent, or
unreadable file admits — a measure's silence is not a
verdict, the predicate's standing failure face. The
reading is advisory: the admission fire re-reads the
predicate at fire time, and the fire-time reading
governs (Decision 3, exit A). The entry also carries
the record's own timeout_s — the terminal bound the
driver prices against the hold's age (Decision 3,
exit C), the record's field as it stands, never a
default composed here.

The freshness bound is loaded from its home in the
venue tree, never restated here; a tree without the
home (the scheduling tree standing alone) computes no
reading — admission_open stands None, an honest
absence, never a fabricated verdict.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve()
SCHED_ROOT = HERE.parents[1]  # pipeline/scheduling
PIPELINE_ROOT = HERE.parents[2]  # pipeline

# The parse intent's home for this cluster is the
# workrecord lib's util — the same seam bin/gap-overview
# and bin/gap_husk bind, loaded the same way; never
# copied here.
import importlib.util as _importlib_util
import sys as _sys
import types as _types

_LIB_DIR = PIPELINE_ROOT / "workrecord" / "lib"
if "workrecord_lib" not in _sys.modules:
    _pkg = _types.ModuleType("workrecord_lib")
    _pkg.__path__ = [str(_LIB_DIR)]
    _sys.modules["workrecord_lib"] = _pkg
if "workrecord_lib.util" not in _sys.modules:
    _util_spec = _importlib_util.spec_from_file_location(
        "workrecord_lib.util", str(_LIB_DIR / "util.py")
    )
    _util = _importlib_util.module_from_spec(_util_spec)
    _sys.modules["workrecord_lib.util"] = _util
    _util_spec.loader.exec_module(_util)
else:
    _util = _sys.modules["workrecord_lib.util"]

parse_iso = _util.parse_instant


def _venue_actuate():
    """venue_actuate loaded from its home under the
    synthetic venue_runner package — the seam
    bin/gap_husk's bound loader stands on, shared with
    it: the package gap_husk minted at its own load is
    reused, never re-minted. None when the venue tree
    does not stand beside this one, or its actuate leaf
    does not load: no home, no reading."""
    runner = PIPELINE_ROOT / "venue" / "sync" / "runner"
    if not (runner / "venue_actuate.py").is_file():
        return None
    if "venue_runner" not in _sys.modules:
        pkg = _types.ModuleType("venue_runner")
        pkg.__path__ = [str(runner)]
        _sys.modules["venue_runner"] = pkg
    full = "venue_runner.venue_actuate"
    module = _sys.modules.get(full)
    if module is not None:
        return module
    spec = _importlib_util.spec_from_file_location(
        full, str(runner / "venue_actuate.py")
    )
    module = _importlib_util.module_from_spec(spec)
    _sys.modules[full] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        _sys.modules.pop(full, None)
        return None
    return module


_ACTUATE = _venue_actuate()

# The hold block's operative fields, the plan's
# Decision 2 set: the target and the face it stands on,
# the state file's key, the reading entire at the
# block's head, its stamps and counters, the latest
# re-read, and the exit slot.
HOLD_KEYS = (
    "target",
    "face",
    "state_key",
    "verdict",
    "pids_current",
    "pids_capacity",
    "sampled_at",
    "held_at",
    "held_count",
    "attempts",
    "last_read_at",
    "last_reading",
    "exit",
)


def admission_open(rec, venue_var, now):
    """Whether the hold's target reading would admit
    now: the venue-state face at the hold's state key,
    read at overview time, priced in step 1's
    saturation terms — fresh and saturated closes,
    every other standing (drained, stale, absent,
    unreadable) admits. None when no reading can be
    composed: no hold block, no state key on it, or no
    venue home to price the face with."""
    hold = rec.get("hold")
    if not isinstance(hold, dict):
        return None
    key = hold.get("state_key")
    if not key or _ACTUATE is None:
        return None
    state = _ACTUATE.load_state(venue_var, key)
    if not isinstance(state, dict):
        return True
    if not _ACTUATE._fresh(state, now.timestamp(), _ACTUATE.STATE_FRESH_S):
        return True
    return state.get("state") != "saturated"


def entry(rec, caller, programme, venue_var, now):
    """One overview runs-section entry for a held run,
    in the standing shape — the record's evidence face
    as the overview carries it, frozen_evidence never
    set, the husk face an honest absence — with the
    hold face, its admission reading, and the record's
    own timeout_s joined."""
    evidence = parse_iso(rec.get("last_evidence_at"))
    evidence_age = (
        int((now - evidence).total_seconds())
        if evidence is not None
        else None
    )
    hold = rec.get("hold")
    hold = hold if isinstance(hold, dict) else {}
    return {
        "run_id": rec.get("run_id"),
        "job": rec.get("job"),
        "caller": caller,
        "programme": programme,
        "state": rec.get("state"),
        "session": rec.get("session"),
        "started_at": rec.get("started_at"),
        "last_evidence_at": rec.get("last_evidence_at"),
        "timeout_s": rec.get("timeout_s"),
        "evidence_age_s": evidence_age,
        "frozen_evidence": False,
        "verdict": None,
        "verdict_session": None,
        "verdict_age_s": None,
        "husk_ripened": False,
        "husk_basis": None,
        "hold": {key: hold.get(key) for key in HOLD_KEYS},
        "admission_open": admission_open(rec, venue_var, now),
    }

#!/usr/bin/env python3
"""Husk face of the gap measures: the sampler's per-job verdicts (var/venue-state-<session>.json, from venue_classify.py) as a second replacement-predicate input beside bin/gap-overview's frozen-evidence face, joined to runs by run id, gone sessions included, the state file as it stands.
Ripening uses the verdict's own ages, never the record's evidence clock. Wedged: age (now minus the incarnation anchor chain resumed_at, first_seen_at, started_at, launch_at, launch_confirmed_at) past venue_classify.GRACE_S or past the record's timeout; inside both bounds it is a classification, not a husk.
Pre-launch: age on the launcher clock (freshest of starting_settle's key set: started_at, resumed_at, claim_adopted_at, launch_at, upload progress stamp, heartbeat) past starting_settle.STALE_STARTING_S. A window still landing files keeps stamps fresh and never ripens. Bounds load from their venue-tree homes, never restated; a tree without them, or an age that cannot be computed, ripens nothing.
Feeds bin/gap-actuate plan_replacements; this leaf licenses no reap (the corroboration-gated reap stays at venue_actuate's decision seam). Each face carries its kind (signal, joined as husk_face): "process" corroborates a re-placement fire; "evidence" stands on the evidence clock and the leg records it evidence-only.
"""

import json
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


def _venue_bounds():
    """(grace_s, prelaunch_hold_s) loaded from their homes, venue_classify.grace_s and starting_settle.stale_starting_s, under a synthetic package rooted at the runner dir.
    (None, None) when the venue tree does not stand beside this one: no bound, no ripening."""
    runner = PIPELINE_ROOT / "venue" / "sync" / "runner"
    if not (runner / "venue_classify.py").is_file():
        return None, None
    if "venue_runner" not in _sys.modules:
        pkg = _types.ModuleType("venue_runner")
        pkg.__path__ = [str(runner)]
        _sys.modules["venue_runner"] = pkg
    bounds = []
    for name, attr in (
        ("venue_classify", "grace_s"),
        ("starting_settle", "stale_starting_s"),
    ):
        full = f"venue_runner.{name}"
        module = _sys.modules.get(full)
        if module is None:
            spec = _importlib_util.spec_from_file_location(
                full, str(runner / f"{name}.py")
            )
            module = _importlib_util.module_from_spec(spec)
            _sys.modules[full] = module
            try:
                spec.loader.exec_module(module)
            except Exception:
                _sys.modules.pop(full, None)
                return None, None
        reader = getattr(module, attr, None)
        bounds.append(reader() if callable(reader) else None)
    if not all(isinstance(bound, (int, float)) for bound in bounds):
        return None, None
    return bounds[0], bounds[1]


GRACE_S, PRELAUNCH_HOLD_S = _venue_bounds()

# Incarnation anchor chain, venue_classify's order: a resumed run is judged on its current incarnation, an unresumed one on the first sample that saw it, falling back through launch stamps.
ANCHOR_KEYS = (
    "resumed_at",
    "first_seen_at",
    "started_at",
    "launch_at",
    "launch_confirmed_at",
)

# Launcher clock stamp keys, starting_settle's set: only stamps the launcher writes, never attendance stamps (last_evidence_at / collector_at).
LAUNCHER_KEYS = (
    "started_at",
    "resumed_at",
    "claim_adopted_at",
    "launch_at",
)


def _read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def verdicts_by_run(venue_var):
    """Run id -> verdict face from every venue-state file in the sampler's var dir: the classifier's verdict for the job, the session whose file carries it, that file's state and sample stamp.
    Gone sessions join on the same terms: the file terminalized in place at death and its verdicts stand in it. The aggregate "colab" file is skipped; its jobs would double-count their sessions' own."""
    faces = {}
    var = Path(venue_var)
    if not var.is_dir():
        return faces
    for path in sorted(var.glob("venue-state-*.json")):
        name = path.name[len("venue-state-"):-len(".json")]
        if not name or name == "colab":
            continue
        try:
            data = _read_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        state = data.get("classification") or data.get("state")
        for job in data.get("jobs") or []:
            if not isinstance(job, dict):
                continue
            run_id = job.get("run_id")
            if not run_id:
                continue
            # A projection-leg job carries liveness and delta under evidence names (session_live / record_standing, evidence_delta_s); read whichever names it carries.
            # Never report a Colab job dead or delta-less on a process name it never had; its verdict is carried verbatim above.
            alive = job.get("tree_alive")
            if alive is None:
                alive = bool(job.get("session_live")) and bool(
                    job.get("record_standing", True)
                )
            delta = job.get("cpu_delta_s")
            if delta is None:
                delta = job.get("evidence_delta_s")
            # Face kind: a job whose liveness and delta rode evidence names stands on the projection leg's evidence clock, not a process read.
            # The actuation leg prices ripening on the kinds apart: a process face corroborates a fire; an evidence face corroborates nothing.
            signal = "process"
            if job.get("tree_alive") is None \
                    and job.get("session_live") is not None:
                signal = "evidence"
            elif job.get("cpu_delta_s") is None \
                    and job.get("evidence_delta_s") is not None:
                signal = "evidence"
            faces[run_id] = {
                "verdict": job.get("verdict"),
                "session": name,
                "session_state": state,
                "sampled_at": data.get("sampled_at"),
                "tree_alive": bool(alive),
                "cpu_delta_s": delta,
                "signal": signal,
            }
    return faces


def _anchor_age_s(rec, now):
    """Now minus the incarnation anchor, in seconds: the first parseable stamp on the anchor chain. None when no stamp parses; an unanchored run is within grace by construction."""
    for key in ANCHOR_KEYS:
        stamp = parse_iso(rec.get(key))
        if stamp is not None:
            return int((now - stamp).total_seconds())
    return None


def _launcher_age_s(rec, now):
    """Now minus the freshest launcher-side stamp, in seconds: launcher keys, upload window's per-file progress stamp, and window heartbeat. None when nothing parses."""
    stamps = []
    for key in LAUNCHER_KEYS:
        stamp = parse_iso(rec.get(key))
        if stamp is not None:
            stamps.append(stamp)
    progress = rec.get("upload_progress")
    if isinstance(progress, dict):
        stamp = parse_iso(progress.get("at"))
        if stamp is not None:
            stamps.append(stamp)
    stamp = parse_iso(rec.get("launch_window_at"))
    if stamp is not None:
        stamps.append(stamp)
    if not stamps:
        return None
    return int((now - max(stamps)).total_seconds())


def husk_reading(rec, face, now):
    """One run's husk face: sampler verdict, session carrying it, verdict age on its own anchors, and ripening: a wedged verdict past its grace anchor or record timeout, or a pre-launch verdict past the legitimate hold.
    Every other verdict, and every age that cannot be computed, reads unripened."""
    reading = {
        "verdict": None,
        "verdict_session": None,
        "verdict_age_s": None,
        "husk_ripened": False,
        "husk_basis": None,
        "husk_face": None,
    }
    if not face:
        return reading
    verdict = face.get("verdict")
    reading["verdict"] = verdict
    reading["verdict_session"] = face.get("session")
    reading["husk_face"] = face.get("signal")
    if verdict == "wedged":
        age = _anchor_age_s(rec, now)
        reading["verdict_age_s"] = age
        if age is None or GRACE_S is None:
            return reading
        timeout = rec.get("timeout_s")
        try:
            timeout = float(timeout) if timeout is not None else None
        except (TypeError, ValueError):
            timeout = None
        if age > GRACE_S or (timeout is not None and age > timeout):
            reading["husk_ripened"] = True
            reading["husk_basis"] = "wedged"
    elif verdict == "pre-launch":
        age = _launcher_age_s(rec, now)
        reading["verdict_age_s"] = age
        if age is None or PRELAUNCH_HOLD_S is None:
            return reading
        if age > PRELAUNCH_HOLD_S:
            reading["husk_ripened"] = True
            reading["husk_basis"] = "pre-launch"
    return reading


def entry(rec, caller, programme, verdicts, now, frozen_bound_s):
    """One overview runs-section entry in the standing shape, the record's evidence face as the overview carries it, with the husk face joined from the sampler's verdicts."""
    evidence = parse_iso(rec.get("last_evidence_at"))
    evidence_age = (
        int((now - evidence).total_seconds())
        if evidence is not None
        else None
    )
    built = {
        "run_id": rec.get("run_id"),
        "job": rec.get("job"),
        "caller": caller,
        "programme": programme,
        "state": rec.get("state"),
        "session": rec.get("session"),
        "started_at": rec.get("started_at"),
        "last_evidence_at": rec.get("last_evidence_at"),
        "evidence_age_s": evidence_age,
        "frozen_evidence": (
            evidence_age is not None
            and evidence_age >= frozen_bound_s
        ),
    }
    built.update(
        husk_reading(rec, verdicts.get(rec.get("run_id")), now)
    )
    return built

#!/usr/bin/env python3
"""The husk face of the gap measures: the sampler's
per-job verdicts as a second replacement-predicate input,
beside bin/gap-overview's frozen-evidence face.

The frozen-evidence predicate keys on the run record's
own evidence clock, and three populations never trip it:
a job the sampler verdicts wedged in every sample whose
record evidence keeps advancing on heartbeat and
collector writes; a pre-launch husk standing in claiming
(outside the measured state trio), or carrying no
evidence stamp at all; and the carried jobs of a session
that read gone, whose sampler file froze at its death
and whose staleness items the mask suppresses. This
leaf reads the verdict face those populations stand in
— the per-job verdicts of var/venue-state-<session>.json,
computed by the venue classifier (venue_classify.py)
from the venue's process table — and joins it to the
overview's runs by run id, gone sessions included: the
join is the state file as it stands, frozen or fresh.

A run is husk-ripened on its verdict's own ages, never
on the record's evidence clock:

- wedged: the verdict's age — now minus the run's
  incarnation anchor, the classifier's own chain
  (resumed_at, first_seen_at, started_at, launch_at,
  launch_confirmed_at) — past the verdict's grace
  anchor (venue_classify.GRACE_S) or past the record's
  own timeout, the classifier's two wedged legs
  restated. A verdict standing for an incarnation
  inside both bounds is a classification, not a husk.
- pre-launch: the run's age on the launcher clock —
  the freshest launcher-side stamp, starting_settle's
  key set (started_at, resumed_at, claim_adopted_at,
  launch_at, the upload window's progress stamp and
  heartbeat) — past the legitimate pre-launch hold,
  starting_settle.STALE_STARTING_S: twice the worst
  legitimate hold, one wedged upload call plus the
  phases around it. A window still landing files keeps
  its stamps fresh and never ripens, however old its
  birth.

The bounds are loaded from their homes in the venue
tree, never restated here; a tree without them (the
scheduling tree standing alone) ripens nothing — an
honest absence, never a fabricated bound. An age that
cannot be computed (no anchor, no launcher stamp)
ripens nothing either, the classifier's unanchored
rule.

The act this face feeds is the actuation leg's
re-placement (bin/gap-actuate plan_replacements): the
leg re-places a ripened husk in the cadence it ripens
and leaves the husk's record to its own clocks. This
leaf licenses no reap: a wedged verdict is a
classification, not a reap licence, and the
corroboration-gated reap stays where it stands —
venue_actuate's decision seam, on a fresh face read
after the samples the verdict rests on.

Each face also carries its kind (signal, joined to the
run entry as husk_face): "process" when the job's
liveness and delta stand on the sampler's per-tree
process read, "evidence" when they stand on the
projection leg's evidence names. The kind is the
candidacy cure's seam: a ripening corroborates a
re-placement fire only on a process face — a ripened
husk whose face is an evidence face stands on the
evidence clock again, and the actuation leg records
it evidence-only, exactly as it records a candidate
whose only basis is the record's frozen evidence.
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
    """(grace_s, prelaunch_hold_s) loaded from their
    homes — venue_classify.GRACE_S and
    starting_settle.STALE_STARTING_S — under a synthetic
    package rooted at the runner dir, the bins' own seam
    form. (None, None) when the venue tree does not
    stand beside this one: no bound, no ripening."""
    runner = PIPELINE_ROOT / "venue" / "sync" / "runner"
    if not (runner / "venue_classify.py").is_file():
        return None, None
    if "venue_runner" not in _sys.modules:
        pkg = _types.ModuleType("venue_runner")
        pkg.__path__ = [str(runner)]
        _sys.modules["venue_runner"] = pkg
    bounds = []
    for name, attr in (
        ("venue_classify", "GRACE_S"),
        ("starting_settle", "STALE_STARTING_S"),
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
        bounds.append(getattr(module, attr, None))
    if not all(isinstance(bound, (int, float)) for bound in bounds):
        return None, None
    return bounds[0], bounds[1]


GRACE_S, PRELAUNCH_HOLD_S = _venue_bounds()

# The incarnation anchor chain, venue_classify's own
# order: a resumed run is judged on its current
# incarnation, an unresumed one on the first sample
# that saw it, falling back through its launch stamps.
ANCHOR_KEYS = (
    "resumed_at",
    "first_seen_at",
    "started_at",
    "launch_at",
    "launch_confirmed_at",
)

# The launcher clock's stamp keys, starting_settle's
# set: only stamps the launcher itself writes — never
# the attendance stamps (last_evidence_at /
# collector_at) the reconciles' own saves advance.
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
    """run id -> verdict face, from every venue-state
    file in the sampler's var dir: the verdict the
    classifier minted for the job, the session whose
    file carries it, that file's state and sample
    stamp. Gone sessions join on the same terms — the
    file terminalized in place at the session's death
    and its verdicts stand in it. The aggregate "colab"
    file is skipped, as the session measure skips it:
    its jobs would double-count their sessions' own."""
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
            # A projection-leg job carries its liveness
            # and its delta under the evidence names
            # (session_live / record_standing,
            # evidence_delta_s); the face reads whichever
            # names the job carries, so a Colab job is
            # never reported dead or delta-less on a
            # process name it never had, and its verdict
            # (the evidence vocabulary on that leg) is
            # carried verbatim above.
            alive = job.get("tree_alive")
            if alive is None:
                alive = bool(job.get("session_live")) and bool(
                    job.get("record_standing", True)
                )
            delta = job.get("cpu_delta_s")
            if delta is None:
                delta = job.get("evidence_delta_s")
            # The face's kind, named beside the verdict:
            # a job whose liveness and delta rode the
            # evidence names stands on the projection
            # leg's evidence clock, not on a process
            # read — the actuation leg's basis split
            # prices a ripening on the two kinds apart
            # (a process face corroborates a fire; an
            # evidence face corroborates nothing).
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
    """Now minus the incarnation anchor, in seconds:
    the first parseable stamp on the anchor chain.
    None when no stamp parses — an unanchored run is
    within grace by construction."""
    for key in ANCHOR_KEYS:
        stamp = parse_iso(rec.get(key))
        if stamp is not None:
            return int((now - stamp).total_seconds())
    return None


def _launcher_age_s(rec, now):
    """Now minus the freshest launcher-side stamp, in
    seconds: the launcher keys, the upload window's
    per-file progress stamp, and the window heartbeat.
    None when nothing parses."""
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
    """One run's husk face: its sampler verdict, the
    session carrying it, the verdict's age on its own
    anchors, and whether it stands ripened — a wedged
    verdict past its grace anchor or its record's
    timeout, a pre-launch verdict past the legitimate
    hold. Every other verdict, and every age that
    cannot be computed, reads unripened."""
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
    """One overview runs-section entry in the standing
    shape — the record's evidence face as the overview
    has always carried it — with the husk face joined
    from the sampler's verdicts."""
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

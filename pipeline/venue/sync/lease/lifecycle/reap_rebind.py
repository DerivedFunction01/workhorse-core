"""Reaper self-healing on venue replacement.
When a session is replaced — a lease roll, a renewal
successor, a fresh acquisition standing up — the reaper
setup re-establishes itself for the new identity with no
"""

import importlib.util as _ilu
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from ..core import foundation, records as lease_records

# The paths spine (paths.py at the package root) owns the
# root derivation; bound by path — the bootstrap form, as
# the lease core binds it.
_paths_spec = _ilu.spec_from_file_location(
    "venue_paths", Path(__file__).resolve().parent.parent.parent.parent / "paths.py"
)
_paths = _ilu.module_from_spec(_paths_spec)
_paths_spec.loader.exec_module(_paths)

naming = lease_records.naming
liveness_entry = lease_records.liveness_entry

# The renewal generation a session name carries: renewal
# mints "<base>-r<epoch>", so the suffix epoch is the
# generation; a base name's generation is its lease's
_GENERATION_SUFFIX = re.compile(r"-r(\d+)$")


def generation_of(session: str, lease_rec: dict | None) -> int:
    match = _GENERATION_SUFFIX.search(session or "")
    if match:
        return int(match.group(1))
    acquired = foundation.parse_dt((lease_rec or {}).get("acquired_at"))
    return int(acquired.timestamp()) if acquired is not None else 0


def rebind_record_path(repo: Path, session: str) -> Path:
    return foundation.var_dir(repo) / f"reap-rebind-{session}.json"


def load_rebind_record(repo: Path, session: str) -> dict | None:
    return foundation.load_json(rebind_record_path(repo, session), None)


def disarmed_sessions(repo: Path) -> set[str]:
    """The sessions whose standing rebind record leaves
    reap disarmed: the actuation pass's read of this
    leg's verdicts. A session re-arms only when a later
    """
    var = foundation.var_dir(repo)
    out = set()
    for path in sorted(var.glob("reap-rebind-*.json")):
        rec = foundation.load_json(path, None)
        if isinstance(rec, dict) and rec.get("coverage") == "disarmed":
            if isinstance(rec.get("session"), str):
                out.add(rec["session"])
    return out


# --- the cured classifier seam, loaded by spec ---------
# venue_actuate's imports are package-relative (foundation,
# venue_classify, reap_payload), so the leaves load under

_RUNNER_LEAVES = None


def _runner_leaves():
    global _RUNNER_LEAVES
    if _RUNNER_LEAVES is not None:
        return _RUNNER_LEAVES
    import importlib.util as ilu
    import sys
    import types

    runner_dir = _paths.REPO_RESOLVED / "sync" / "runner"
    package = types.ModuleType("reap_rebind_runner")
    package.__path__ = [str(runner_dir)]
    sys.modules.setdefault("reap_rebind_runner", package)

    def _leaf(name):
        spec = ilu.spec_from_file_location(
            f"reap_rebind_runner.{name}", runner_dir / f"{name}.py"
        )
        module = ilu.module_from_spec(spec)
        sys.modules[f"reap_rebind_runner.{name}"] = module
        spec.loader.exec_module(module)
        return module

    _RUNNER_LEAVES = {
        "venue_classify": _leaf("venue_classify"),
        "venue_actuate": _leaf("venue_actuate"),
        "records": _leaf("records"),
        "launch": _leaf("launch"),
    }
    return _RUNNER_LEAVES


# --- the probe specimens, in the classifier specimens' --
# form (the wedged-corroboration suite's faces): a wedged
# job over the specimen's recorded evidence, classified

_SPECIMENS_PATH = _paths.REPO_RESOLVED / "config" / "reap-specimens.json"


def _load_specimen_data():
    try:
        data = json.loads(_SPECIMENS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


_SPECIMEN_DATA = _load_specimen_data()
FALSE_REAP_PROBE = _SPECIMEN_DATA.get("false_reap_probe")
DEAD_PROBE = _SPECIMEN_DATA.get("dead_probe")
SPECIMENS_BY_PROGRAMME = _SPECIMEN_DATA.get("specimens_by_programme") or {}

# The standing settle passes the rebind enumerates, with
# the class each one closes. The record-store passes are
# session-agnostic by construction — they iterate the
SETTLE_PASSES = [
    {
        "name": "claims.settle_daemon_orphans",
        "scope": "record store (session-agnostic)",
        "closes": "claimed-but-dead (daemon-orphan)",
    },
    {
        "name": "birth.settle_launch_losts",
        "scope": "record store (session-agnostic)",
        "closes": "claimed-but-dead (launch-lost)",
    },
    {
        "name": "sweep.terminal_stale_never_evidenced",
        "scope": "record store (session-agnostic)",
        "closes": "never-evidenced",
    },
    {
        "name": "sweep starting census (starting_settle)",
        "scope": "record store (session-agnostic)",
        "closes": "stale-starting",
    },
    {
        "name": "sweep.orphan_sweep",
        "scope": "record store (session-agnostic)",
        "closes": "vanished-tree",
    },
    {
        "name": "dead-resume settle",
        "scope": "booked in the machinery book, not built",
        "closes": "claimed-but-dead (dead-resume) — named, not re-bound",
    },
]


def _probe_verdicts(leaves, session_rec, specimen_rec, *, now_epoch):
    """Classify one probe specimen through the cured seam
    against the new session: a wedged job carrying the
    specimen's recorded evidence face, in the new
    """
    actuate = leaves["venue_actuate"]
    run_id = specimen_rec["run_id"]
    pidless = (session_rec or {}).get("venue") == "colab"
    job = {
        "run_id": run_id,
        "caller": (specimen_rec.get("record") or {}).get("caller"),
        "root_pid": (specimen_rec.get("record") or {}).get("root_pid"),
        "tree_alive": True,
        "cpu_s": 120.0,
        "cpu_delta_s": 0.0,
        "verdict": "wedged",
    }
    if pidless:
        job["root_pid"] = None
    state = {
        "venue": (session_rec or {}).get("venue"),
        "state": "wedged",
        "jobs": [job],
    }
    recs = {
        run_id: {
            "state": "running",
            "caller": job["caller"],
            "started_at": (specimen_rec.get("record") or {}).get("started_at"),
            "timeout_s": 43200,
        }
    }
    return actuate.reap_decisions(
        state,
        recs,
        now_epoch=now_epoch,
        pidless=pidless,
        suspended_callers=frozenset(),
        corroboration={run_id: specimen_rec["face"]},
    )


def _run_probe(leaves, session_rec, *, now_epoch):
    """The self-verification probe: both classifier
    directions, in the classifier specimens' form. Returns
    (probe report, failed leg or None)."""
    classify = leaves["venue_classify"]
    probe = {}
    if not FALSE_REAP_PROBE or not DEAD_PROBE:
        # Unprovisioned: no specimen data stands in the
        # untracked config. The absence is recorded, and
        # it is not a classifier failure.
        probe["false_reap"] = {"verdict": "absent — no specimen data stands"}
        probe["dead"] = {"verdict": "not reached"}
        return probe, None
    specimen = dict(FALSE_REAP_PROBE)
    specimen["record"] = leaves["records"].load_run_record(specimen["run_id"])
    decisions, _s, uncorroborated = _probe_verdicts(
        leaves, session_rec, specimen, now_epoch=now_epoch
    )
    alive_ok = (
        not decisions
        and len(uncorroborated) == 1
        and uncorroborated[0].get("face") == "alive"
    )
    probe["false_reap"] = {
        "specimen": specimen["name"],
        "run_id": specimen["run_id"],
        "verdict": "non-reapable" if alive_ok else "FAILED",
        "face": classify.face_reading(specimen["face"]),
    }
    if not alive_ok:
        probe["dead"] = {"verdict": "not reached"}
        return probe, "classifier (false-reap probe)"
    specimen = dict(DEAD_PROBE)
    specimen["record"] = leaves["records"].load_run_record(specimen["run_id"])
    decisions, _s, uncorroborated = _probe_verdicts(
        leaves, session_rec, specimen, now_epoch=now_epoch
    )
    death = (
        decisions[0]["evidence"].get("corroboration")
        if len(decisions) == 1
        else None
    )
    dead_ok = death in classify.DEATH_EVIDENCES and not uncorroborated
    probe["dead"] = {
        "specimen": specimen["name"],
        "run_id": specimen["run_id"],
        "verdict": "convicts" if dead_ok else "FAILED",
        "corroboration": death,
    }
    if not dead_ok:
        return probe, "classifier (dead probe)"
    return probe, None


# --- the suspension re-read's evidence faces ------------
# Fresh faces from the var files, behind one seam so the
# gate's specimens inject fixtures: which sessions stand


def _var_faces(repo: Path):
    var = foundation.var_dir(repo)

    def standing_sessions():
        return {
            rec["session"]: rec
            for rec in lease_records.all_records(repo)
            if isinstance(rec.get("session"), str)
        }

    def liveness_stands(session):
        return (var / f"liveness-{session}.json").is_file()

    def state_jobs(session):
        state = foundation.load_json(var / f"venue-state-{session}.json", None)
        if not isinstance(state, dict):
            return None
        return {job.get("run_id"): job for job in state.get("jobs", [])}

    return {
        "standing_sessions": standing_sessions,
        "liveness_stands": liveness_stands,
        "state_jobs": state_jobs,
    }


def specimen_read(specimen, *, leaves, faces):
    """One standing specimen's evidence read, in the
    canonical hand's semantics. Returns (read, basis) with
    read in {"dead", "gone", "binding", "unread"}:
    """
    rec = leaves["records"].load_run_record(specimen["run_id"])
    if rec is None:
        return "unread", "the specimen's record is absent from the store"
    stood_on = rec.get("session")
    if not stood_on:
        return "unread", "the specimen's record names no session"
    standing = faces["standing_sessions"]()
    jobs = faces["state_jobs"](stood_on)
    job = (jobs or {}).get(specimen["run_id"])
    if job is not None:
        if job.get("tree_alive"):
            if job.get("verdict") == "advancing":
                return "binding", "root pid alive, the tree advancing on the fresh state"
            return "binding", "the specimen's venue state stands present on the fresh state"
        return "dead", "the fresh sample reads the root pid absent and the run directory gone"
    if stood_on not in standing and not faces["liveness_stands"](stood_on):
        successor = next(
            (
                name
                for name in standing
                if name != stood_on and naming.lineage(name) == naming.lineage(stood_on)
            ),
            None,
        )
        if successor is not None:
            return "gone", f"the session resolved to its successor {successor}"
        return "gone", "no lease record and no liveness file stand for its session"
    if jobs is not None:
        return "gone", "its run tree is absent from its standing session's fresh state"
    return "unread", "its session stands but no fresh state face stands to read"


def _suspension_reread(leaves, faces):
    """The evidence-keyed re-read of every standing
    suspension: lapse only when every specimen reads dead
    or gone; carry by the named binding specimen, or by
    """
    actuate = leaves["venue_actuate"]
    declared = sorted(actuate.load_suspended_callers())
    verdicts = []
    for programme in declared:
        specimens = []
        for specimen in SPECIMENS_BY_PROGRAMME.get(programme, []):
            read, basis = specimen_read(leaves=leaves, faces=faces, specimen=specimen)
            specimens.append({**specimen, "read": read, "basis": basis})
        if specimens and all(s["read"] in ("dead", "gone") for s in specimens):
            verdict = "lapses"
            basis = "every standing specimen reads dead or its venue state gone"
        elif any(s["read"] == "binding" for s in specimens):
            verdict = "carries"
            basis = "a standing specimen carries as binding, named in this record"
        elif not specimens:
            verdict = "carries"
            basis = "no specimen set stands for this program in the leg's data"
        else:
            verdict = "carries"
            basis = "an unread specimen blocks the lapse, named in this record"
        verdicts.append(
            {"programme": programme, "verdict": verdict, "basis": basis, "specimens": specimens}
        )
    return {"declaration": declared, "verdicts": verdicts}


# --- the leg --------------------------------------------


def rebind(repo: Path, lease_rec: dict, *, trigger: str, seams: dict | None = None) -> dict:
    """Run the rebind for one lease record's identity and
    write its record. Idempotent: a standing record for
    the same (session, generation) is returned as a no-op
    """
    seams = seams or {}
    session = lease_rec["session"]
    generation = generation_of(session, lease_rec)
    standing = load_rebind_record(repo, session)
    retry_of = None
    if (
        isinstance(standing, dict)
        and standing.get("session") == session
        and standing.get("generation") == generation
    ):
        if standing.get("coverage") != "disarmed":
            return {**standing, "noop": True}
        # A disarmed record is not a completed rebind: the
        # failure's causes may since be cured, so this
        # rebind re-runs for the same identity and the
        retry_of = standing

    now_dt = datetime.now(timezone.utc)
    now_epoch = now_dt.timestamp()
    leaves = _runner_leaves()
    faces = _var_faces(repo)
    legs: dict = {}
    failed_leg = None

    # (1) Liveness sampling bound to the new identity: the
    # generic liveness job maintains the state file; this
    # leg only reads its standing.
    liveness_file = foundation.var_dir(repo) / f"liveness-{session}.json"
    liveness = foundation.load_json(liveness_file, None)
    legs["liveness"] = {
        "bound": True,
        "file": liveness_file.name,
        "standing": "present" if isinstance(liveness, dict) else "absent",
        "open_findings": sorted((liveness or {}).get("open") or {}),
    }

    # (2) Settle coverage bound entire.
    state_file = foundation.var_dir(repo) / f"venue-state-{session}.json"
    passes = [dict(entry) for entry in SETTLE_PASSES]
    passes.append(
        {
            "name": "colab_actuate.pass_session",
            "scope": "session (this session)",
            "closes": "wedged / timed-out trees on the session",
            "standing": (
                "bound — the actuator iterates every venue-state-<session>.json "
                "stem, so no enrollment step can omit this session; the reap "
                "cycle writes the state file for a live lease"
            ),
            "state_file": state_file.name,
            "state_file_standing": "present" if state_file.is_file() else "absent",
        }
    )
    legs["settle_coverage"] = {"bound": True, "passes": passes}

    # (3) The cured classifier wired against the session.
    classify = leaves["venue_classify"]
    actuate = leaves["venue_actuate"]
    import inspect

    seam_ok = "corroboration" in inspect.signature(actuate.reap_decisions).parameters
    legs["classifier"] = {
        "bound": bool(seam_ok),
        "seam": "venue_actuate.reap_decisions (corroboration parameter)",
        "vocabulary": list(classify.DEATH_EVIDENCES),
    }
    if not seam_ok:
        failed_leg = "classifier (the cured seam does not stand in this tree)"

    # (4) The GitHub plant: verify; re-plant where it does
    # not stand; re-verify.
    plant = {"standing": "unverified", "detail": None}
    verify = seams.get("verify_git_plant")
    if verify is None:
        verify = leaves["launch"].verify_git_plant
    probe_id = f"rebind-{session}"
    try:
        error = verify(session, probe_id)
    except Exception as exc:  # noqa: BLE001 — the probe's failure is the leg's face
        error = f"git plant probe on session {session} failed: {exc}"
    if error is None:
        plant = {"standing": "verified", "detail": "the plant stands on the session"}
    else:
        fire = seams.get("fire_plant")
        wait = seams.get("wait_plant")
        if fire is None or wait is None:
            plant = {"standing": "failed", "detail": error}
            if failed_leg is None:
                failed_leg = "git plant (no re-plant seam wired)"
        else:
            try:
                run_id = fire(session)
                terminal = wait(run_id) if run_id else None
                error_after = verify(session, probe_id) if terminal else "the plant fire never terminalized"
            except Exception as exc:  # noqa: BLE001 — the re-plant's failure is the leg's face
                error_after = f"the re-plant on session {session} failed: {exc}"
            if error_after is None:
                plant = {
                    "standing": "replanted-verified",
                    "detail": "the plant did not stand; the plant-github-key job re-planted it and the standing verifies",
                }
            else:
                plant = {"standing": "failed", "detail": error_after}
                if failed_leg is None:
                    failed_leg = "git plant (the plant could not be established)"
    legs["git_plant"] = plant
    if plant["standing"] == "failed" and failed_leg is None:
        failed_leg = "git plant (the plant could not be established)"

    # (5) Suspension state re-read as evidence.
    legs["suspension"] = _suspension_reread(leaves, faces)

    # Self-verification before coverage: both classifier
    # directions against the new session, and the plant's
    # standing as a coverage element of the probe.
    probe, probe_failed = _run_probe(leaves, lease_rec, now_epoch=now_epoch)
    probe["plant"] = plant["standing"]
    if probe_failed is not None and failed_leg is None:
        failed_leg = probe_failed
    if plant["standing"] == "failed" and failed_leg is None:
        failed_leg = "git plant (the probe's plant element)"

    coverage = "disarmed" if failed_leg is not None else "armed"
    record = {
        "session": session,
        "lineage": naming.lineage(session),
        "generation": generation,
        "key": [session, generation],
        "venue": lease_rec.get("venue"),
        "caller": lease_rec.get("caller"),
        "trigger": trigger,
        "rebound_at": now_dt.isoformat(),
        "legs": legs,
        "probe": probe,
        "coverage": coverage,
        "failed_leg": failed_leg,
        "defect_posted": False,
    }
    if retry_of is not None:
        record["retry_of_disarmed"] = {
            "failed_leg": retry_of.get("failed_leg"),
            "rebound_at": retry_of.get("rebound_at"),
        }
    if failed_leg is not None:
        post = seams.get("post_defect")
        title = (
            f"DEFECT venue-reap-rebind: session {session} — "
            f"{failed_leg} failed; reap DISARMED for this session"
        )
        detail = (
            f"the rebind for session {session} (generation {generation}) "
            f"failed its {failed_leg} leg; coverage stands disarmed in "
            f"var/reap-rebind-{session}.json and the actuation pass "
            "skips this session's reap until a rebind arms it"
        )
        if post is not None:
            try:
                post(title, detail)
                record["defect_posted"] = True
            except Exception:  # noqa: BLE001 — the record carries the failure
                record["defect_posted"] = False
    foundation.staged_write(
        rebind_record_path(repo, session),
        (json.dumps(record, indent=2) + "\n").encode(),
    )
    return record


def ensure_rebound(repo: Path, *, trigger: str, seams: dict | None = None) -> list[dict]:
    """The trigger's enumeration: every standing Colab
    lease record whose identity has no current rebind
    record gets its rebind in this call; identities with
    """
    fresh = []
    for rec in lease_records.all_records(repo):
        if not isinstance(rec.get("session"), str):
            continue
        if rec.get("venue") != "colab":
            continue
        record = rebind(repo, rec, trigger=trigger, seams=seams)
        if not record.get("noop"):
            fresh.append(record)
    return fresh

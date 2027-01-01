"""The gap overview's runs measures, split from
bin/gap-overview along the file's own seams; the bin
re-exports every name here.
"""

import json
from .core import (EVIDENCE_STALE_S, FROZEN_EVIDENCE_S, LANE_LOOKBACK_S, TERMINAL_RUN_STATES, TERMINAL_WINDOW_S, _attendant, _held, _husk, _runs, parse_iso, read_json)


def measure_runs(st, now):
    """Non-terminal records aged against evidence/bounds,
    recent terminal records as unconsumed candidates,
    per-program active-worker counts, and the per-caller
    lane roll-up: every caller with a live, held, or
    stalled run, an unconsumed terminal, or any run
    inside the lane lookback is a measured lane in its
    own right. A held run counts held, never live.

    Unconsumed means the terminal outcome never came
    home: the record carries none of the stamps that
    bring it home — no collected_at / delivered_at, no
    collector attendance (collector_at), and no terminal
    settlement (finished_at, the stamp the runner's
    settle writes with the outcome captured in the
    record); whether a lane then builds on a settled
    outcome is that lane's own checkpoint business."""
    flagged = []
    terminal_candidates = []
    run_entries = []
    active_by_programme = {}
    lanes = {}
    attendant_records = []
    attendant_join = {}

    def lane_for(caller, programme):
        return lanes.setdefault(
            caller,
            {
                "caller": caller,
                "programme": programme,
                "live": 0,
                "held": 0,
                "stalled": 0,
                "terminal_unconsumed": 0,
                "newest_run_at": None,
                "newest_terminal_at": None,
            },
        )
    try:
        callers = read_json(st["callers"])
        caller_programme = callers.get("programmes") or {}
    except (OSError, json.JSONDecodeError):
        caller_programme = {}
    verdicts = _husk.verdicts_by_run(st["venue_var"])
    for rec, source in _runs.records(st["runs"]):
        state = rec.get("state")
        caller = rec.get("caller") or "?"
        programme = caller_programme.get(caller, caller)
        if state not in TERMINAL_RUN_STATES:
            attendant_records.append(rec)
        started = parse_iso(rec.get("started_at"))
        evidence = parse_iso(rec.get("last_evidence_at"))
        lane = lane_for(caller, programme)
        if started is not None and (
            lane["newest_run_at"] is None
            or rec.get("started_at") > lane["newest_run_at"]
        ):
            lane["newest_run_at"] = rec.get("started_at")
        if state in ("starting", "running", "polling"):
            lane["live"] += 1
            active_by_programme[programme] = (
                active_by_programme.get(programme, 0) + 1
            )
            evidence_age = (
                int((now - evidence).total_seconds())
                if evidence is not None
                else None
            )
            run_entries.append(_husk.entry(
                rec, caller, programme, verdicts, now,
                FROZEN_EVIDENCE_S))
            attendant_join[rec.get("run_id")] = rec
            timeout_s = float(rec.get("timeout_s") or 18000)
            never_evidenced = (
                not rec.get("collector_at")
                and evidence is not None
                and started is not None
                and evidence == started
            )
            if (
                never_evidenced
                and started
                and (now - started).total_seconds() > timeout_s
            ):
                lane["stalled"] += 1
                flagged.append(
                    {
                        "kind": "run",
                        "class": "orphan-never-evidenced",
                        "id": f"run:{rec.get('run_id')}",
                        "programme": programme,
                        "caller": caller,
                        "age_s": int((now - started).total_seconds()),
                        "bound_s": int(timeout_s),
                        "evidence_age_s": evidence_age,
                        "frozen_evidence": (
                            evidence_age is not None
                            and evidence_age >= FROZEN_EVIDENCE_S
                        ),
                        "last_progress_at": rec.get("started_at"),
                        "source": source,
                    }
                )
            elif (
                evidence is not None
                and (now - evidence).total_seconds() > EVIDENCE_STALE_S
            ):
                lane["stalled"] += 1
                flagged.append(
                    {
                        "kind": "run",
                        "class": "orphan-stale-evidence",
                        "id": f"run:{rec.get('run_id')}",
                        "programme": programme,
                        "caller": caller,
                        "age_s": int((now - evidence).total_seconds()),
                        "bound_s": EVIDENCE_STALE_S,
                        "evidence_age_s": evidence_age,
                        "frozen_evidence": (
                            evidence_age is not None
                            and evidence_age >= FROZEN_EVIDENCE_S
                        ),
                        "last_progress_at": rec.get("last_evidence_at"),
                        "source": source,
                    }
                )
        elif state == "held":
            lane["held"] += 1
            run_entries.append(_held.entry(
                rec, caller, programme, st["venue_var"], now))
        elif state == "claiming" and rec.get("run_id") in verdicts:
            run_entries.append(_husk.entry(
                rec, caller, programme, verdicts, now,
                FROZEN_EVIDENCE_S))
            attendant_join[rec.get("run_id")] = rec
        elif state in TERMINAL_RUN_STATES:
            term_at = parse_iso(rec.get("terminal_event_at"))
            if term_at and (
                lane["newest_terminal_at"] is None
                or rec.get("terminal_event_at")
                > lane["newest_terminal_at"]
            ):
                lane["newest_terminal_at"] = rec.get(
                    "terminal_event_at"
                )
            home = (
                rec.get("collected_at")
                or rec.get("delivered_at")
                or rec.get("collector_at")
                or rec.get("finished_at")
            )
            if (
                term_at
                and 0 <= (now - term_at).total_seconds()
                < TERMINAL_WINDOW_S
                and not home
            ):
                lane["terminal_unconsumed"] += 1
                terminal_candidates.append(
                    {
                        "id": f"run:{rec.get('run_id')}",
                        "run_id": rec.get("run_id"),
                        "job": rec.get("job"),
                        "session": rec.get("session"),
                        "programme": programme,
                        "caller": caller,
                        "terminal_state": state,
                        "terminal_at": rec.get("terminal_event_at"),
                    }
                )
    lane_list = []
    for lane in lanes.values():
        newest = parse_iso(lane["newest_run_at"])
        recent = (
            newest is not None
            and 0 <= (now - newest).total_seconds() < LANE_LOOKBACK_S
        )
        if (
            lane["live"] or lane["held"]
            or lane["stalled"]
            or lane["terminal_unconsumed"]
            or recent
        ):
            lane_list.append(lane)
    attendant_faces = _attendant.family_faces(
        attendant_records, now)
    for entry in run_entries:
        rec = attendant_join.get(entry.get("run_id"))
        if rec is None:
            continue
        face = _attendant.reading(rec, attendant_faces)
        if face is not None:
            entry["attendant"] = face
        # Lane A's stamped evidence face rides the
        # entry beside the attendant face, so the
        # actuation leg's candidacy prices the face's
        # freshness without re-reading the record
        # (bin/gap_replace.py's face_reading).
        for key in ("evidence_sampled_at", "evidence_leg",
                    "sample_time", "source_leg", "venue"):
            if rec.get(key) is not None:
                entry[key] = rec.get(key)
    attendant_list = [
        attendant_faces[key] for key in sorted(attendant_faces)
    ]
    lane_list.sort(key=lambda entry: entry["caller"])
    run_entries.sort(key=lambda entry: entry["run_id"] or "")
    return flagged, terminal_candidates, active_by_programme, \
        lane_list, run_entries, attendant_list



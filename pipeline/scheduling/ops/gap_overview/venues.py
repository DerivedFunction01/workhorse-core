"""The gap overview's venues measures, split from
bin/gap-overview along the file's own seams; the bin
re-exports every name here.
"""

import json
from .core import (CONCENTRATION_TENANTS, SAMPLER_STALE_S, TERMINAL_RUN_STATES, _runs, parse_iso, read_json)


def measure_venues(st):
    venues = {}
    for path in sorted(st["venue_var"].glob("venue-state-*.json")):
        try:
            data = read_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        name = path.name[len("venue-state-"):-len(".json")]
        venues[name] = data.get("classification") or data.get("state")
    return venues


def _standing_tenants(jobs):
    """Live tenants on one sampler jobs face."""
    count = 0
    for face in jobs or []:
        if not isinstance(face, dict):
            count += 1
            continue
        if face.get("verdict") == "pre-launch":
            continue
        if "tree_alive" in face:
            standing = bool(face.get("tree_alive"))
        elif "session_live" in face:
            standing = bool(face.get("session_live"))
        else:
            standing = True
        if standing:
            count += 1
    return count


def _record_tenants(st):
    """Non-terminal run records per named session."""
    counts = {}
    for rec, _source in _runs.records(st["runs"]):
        if not isinstance(rec, dict):
            continue
        session = rec.get("session")
        if not session:
            continue
        counts.setdefault(session, 0)
        if rec.get("state") in TERMINAL_RUN_STATES:
            continue
        counts[session] += 1
    return counts


def _sampler_stale(age_s, now, backoff):
    """The staleness verdict for one session's sample."""
    if age_s is None or age_s < SAMPLER_STALE_S:
        return False
    if not isinstance(backoff, dict):
        return True
    interval = backoff.get("interval_s")
    if isinstance(interval, (int, float)) and not isinstance(
        interval, bool
    ):
        if age_s < interval + SAMPLER_STALE_S:
            return False
    nxt = backoff.get("next_read_at")
    if isinstance(nxt, (int, float)) and not isinstance(nxt, bool):
        if now.timestamp() < nxt + SAMPLER_STALE_S:
            return False
    return True


def _store_sample_stamp(var_dir, name):
    """The sampler's latest sample stamp for one target, or None."""
    path = var_dir / f"venue-samples-{name}.jsonl"
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return None
    stamp = None
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            sample = json.loads(line)
        except ValueError:
            continue
        if isinstance(sample, dict):
            parsed = parse_iso(sample.get("at"))
            if parsed is not None:
                stamp = parsed
    return stamp


def measure_sessions(st, now):
    """Per-session sampler and tenancy readings."""
    sessions = {}
    sampler_faced = set()
    for path in sorted(st["venue_var"].glob("venue-state-*.json")):
        try:
            data = read_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        name = path.name[len("venue-state-"):-len(".json")]
        if not name or name == "colab":
            continue
        sampled = parse_iso(data.get("sampled_at"))
        store_stamp = _store_sample_stamp(st["venue_var"], name)
        if store_stamp is not None:
            sampled = store_stamp
        age_s = (
            int((now - sampled).total_seconds())
            if sampled is not None
            else None
        )
        entry = sessions.setdefault(name, {"session": name})
        entry["state"] = data.get("classification") or data.get("state")
        entry["sampled_at"] = (
            sampled.isoformat() if sampled is not None
            else data.get("sampled_at")
        )
        entry["sample_age_s"] = age_s
        backoff = None
        backoff_path = st["venue_var"] / (
            f"venue-sample-backoff-{name}.json"
        )
        if backoff_path.exists():
            try:
                backoff = read_json(backoff_path)
            except (OSError, json.JSONDecodeError):
                backoff = None
        if isinstance(backoff, dict) and isinstance(
            backoff.get("interval_s"), (int, float)
        ):
            entry["sampler_backoff_interval_s"] = backoff[
                "interval_s"
            ]
        entry["sampler_stale"] = _sampler_stale(
            age_s, now, backoff
        )
        if isinstance(data.get("jobs"), list):
            sampler_faced.add(name)
            entry["tenants"] = _standing_tenants(data["jobs"])
    for path in sorted(st["venue_var"].glob("lease-*.json")):
        if path.name in ("lease-spend.json", "lease-request.json",
                         "lease-handover.json"):
            continue
        try:
            rec = read_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rec, dict):
            continue
        name = rec.get("session") or path.name[
            len("lease-"):-len(".json")
        ]
        if not name:
            continue
        entry = sessions.setdefault(name, {"session": name})
        entry["lease_present"] = True
        entry["_lease_jobs"] = len(rec.get("jobs") or [])
        target = rec.get("target")
        if isinstance(target, str) and target and target != name:
            entry["_lease_target"] = target
    record_tenants = None
    # One machine, one entry: fold a lease face naming a
    # distinct target into the target's entry, carrying the
    # lease's session name as the entry's alias.
    for name in [n for n, e in sessions.items() if "_lease_target" in e]:
        lease_entry = sessions.pop(name)
        target = lease_entry.pop("_lease_target")
        if name not in sampler_faced:
            if record_tenants is None:
                record_tenants = _record_tenants(st)
            lease_entry["tenants"] = (
                record_tenants[name]
                if name in record_tenants
                else lease_entry.get("_lease_jobs", 0)
            )
        entry = sessions.setdefault(target, {"session": target})
        entry["lease_session"] = name
        entry["lease_present"] = True
        entry["tenants"] = max(
            entry.get("tenants", 0), lease_entry.get("tenants", 0)
        )
    entries = []
    for name in sorted(sessions):
        entry = sessions[name]
        entry.setdefault("state", None)
        entry.setdefault("sampled_at", None)
        entry.setdefault("sample_age_s", None)
        entry.setdefault("sampler_stale", False)
        entry.setdefault("lease_present", False)
        if name not in sampler_faced and "tenants" not in entry:
            # No sampler jobs face: the run records naming
            # it are its census where they stand; otherwise
            # the lease record's own list is the face.
            if record_tenants is None:
                record_tenants = _record_tenants(st)
            entry["tenants"] = (
                record_tenants[name]
                if name in record_tenants
                else entry.get("_lease_jobs", 0)
            )
        entry.pop("_lease_jobs", None)
        entry["live"] = bool(
            entry["lease_present"]
            or (entry["state"] is not None and entry["state"] != "gone")
        )
        # Staleness is scoped to live sessions: a gone
        # session's sample never advances by design, so
        # its age is not neglect; the age rides regardless.
        if not entry["live"]:
            entry["sampler_stale"] = False
        # The contradiction face: the sampler reads the
        # session idle while the census stands above zero;
        # the flag surfaces the measure defect.
        entry["idle_state_with_tenants"] = bool(
            entry["state"] == "idle" and entry["tenants"] > 0
        )
        entries.append(entry)
    heavy = [
        e["session"]
        for e in entries
        if e["live"] and e["tenants"] >= CONCENTRATION_TENANTS
    ]
    empty = [
        e["session"] for e in entries if e["live"] and e["tenants"] == 0
    ]
    concentration = {
        "concentrated": bool(heavy and empty),
        "tenant_bound": CONCENTRATION_TENANTS,
        "heavy": heavy,
        "empty": empty,
    }
    return entries, concentration



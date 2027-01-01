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
    """Live tenants on one sampler jobs face: a face
    stands when its tree (the process leg's tree_alive)
    or its session (the evidence leg's session_live)
    stands and its verdict is not pre-launch — the
    classifier's own live derivation (venue_classify),
    mirrored. A face carrying neither liveness field
    stands on its presence in the projection alone."""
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
    """Non-terminal run records per named session: the
    census face for a session the sampler projects no
    jobs face for. A terminal record is settled history
    and never counts — but a session whose records are
    all terminal still stands in the map at zero: its
    presence is the fresher face, so the census reads
    its count from here whenever it stands in the map
    at all."""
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
    """The staleness verdict for one session's sample.
    The flat bound (SAMPLER_STALE_S) governs a target
    the sampler reads on its own cadence. A target
    under a declared backoff is read on the backoff's
    schedule instead: its sample legitimately ages to
    the declared interval between reads, so the flag
    stands only once the age clears the interval plus
    the flat bound AND the declared next read (plus
    the flat bound as grace for the read to land) has
    passed. A backoff record missing a field leaves
    that field's form unapplied; a record with neither
    field falls back to the flat bound entire."""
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
    """The sampler's latest sample stamp for one target
    from its sample store (venue-samples-<name>.jsonl in
    the same var dir): the last parseable sample's at.
    None when the store holds no parseable sample — the
    store is the sampler's current write (the refresh
    plan's ninth step retired the face-file write), so
    where it stands it governs the sample age; targets
    the store never carries fall back to the face file."""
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
    """Per-session sampler and tenancy readings: for
    every session carrying a venue-state file or a lease
    record — the sample age from the sampler's sample
    store (its latest sample's stamp, the face file's
    sampled_at as the fallback where the store holds
    none) with its sampler_stale flag (the flat
    cadence bound, or the target's declared backoff
    where a backoff record stands), the flag scoped
    to live sessions (a gone
    session's file never advances by design, so its age
    never flags; the age rides every entry regardless),
    and the tenant census from live faces only: where
    the sampler projects a jobs face, its standing jobs
    govern; for a session it projects none for, the
    non-terminal run records naming it govern where
    records stand, and the lease record's own list —
    pruned to its live projection at every save — is
    the remaining face. A session is live when its
    classification stands and is not gone, or its
    lease record stands. A lease record naming a
    distinct target folds into the target's entry —
    one entry per machine, the lease's session name
    carried as its alias."""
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
    # One machine, one entry: a lease record naming a
    # distinct target is the same machine the sampler
    # reads under the target's name (the local venues'
    # lease face and sampler face) — fold the lease face
    # into the target's entry, carrying the lease's own
    # session name as the entry's alias, so a still-up
    # check keyed to either name finds the whole face.
    # The folded entry carries its own census, read by
    # the same live-face rule as any session the sampler
    # projects no jobs face for; the machine's tenancy
    # is the stronger of its two faces' counts.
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
            # No sampler jobs face for this session: the
            # run records naming it are its census where
            # records stand (read once, on first need);
            # where none do, the lease record's own list,
            # pruned to its live projection at every save,
            # is the remaining face.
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
        # Staleness is a claim about a session the sampler
        # still carries: a session that is not live here is
        # gone — its lease record left the store and its
        # state file terminalized in place, so its sample
        # never advances again by design and its age is
        # not neglect. The age itself rides the entry
        # regardless; only the flag is scoped. A carried
        # session keeps the face entire, whatever its
        # state file still says (dark, or gone in the
        # return window before its first fresh sample):
        # its un-advanced sample is a true reading.
        if not entry["live"]:
            entry["sampler_stale"] = False
        # The contradiction face: the sampler reads the
        # session idle — no live job trees — while the
        # census stands above zero. The two faces cannot
        # both be true; the flag surfaces the measure
        # defect, never a not-tenant-free rationale.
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



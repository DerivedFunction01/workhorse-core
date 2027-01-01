import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ..core import foundation, catalog, callers, records, spend
from ..access import gate, access, grants
from ..sessions import sessions, keepalive, renewal, health, provisioning, identity, load, cli_lifecycle
from ..state import orphans
from . import lease_stop, local_venue
from .bindprobe import bind_probe, pin_refusal
from .endings import _job_record, finish_job, release, touch_job, ungrant

def acquire(colab, repo: Path, shape_id: str, now_dt: datetime | None = None, hours: float | None = None, max_hours_cap: float | None = None, via: str | None = None, caller: str | None = None, duty: bool = False, standing: bool = False, create: bool = False, prefer_session: str | None = None, min_window_s: float | None = None, work_class: str | None = None, bind_idle: bool = False) -> dict:
    """Adopt a live lease at this shape or create one. The only
    entry point that ever creates a session under the lease model.
    A session is shared capacity, not a caller's possession: any
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    cfg = foundation.load_config(repo)
    if not cfg.get("enabled"):
        return {"action": "lease-disabled"}
    shapes = catalog.catalog_shapes(repo, colab)
    if shape_id not in shapes:
        return {"action": "unknown-shape", "shape": shape_id}
    shape = shapes[shape_id]
    grant = grants.active_grant(repo, now_dt)
    in_scope = grants.shape_in_grant(repo, grant, shape_id)
    at_shape = [r for r in records.all_records(repo) if r.get("shape") == shape_id]
    if create:
        # An explicit create mints a parallel lease: the adoption
        # pool is empty by construction, so the create path below
        # runs with its budget guard and shape gate unchanged.
        pool = []
    elif duty or standing:
        # Capacity duties adopt only their own (or an unstamped)
        # record; every other call may use any available lease.
        pool = [r for r in at_shape if r.get("caller") in (caller, None)]
    else:
        pool = at_shape
    # Preference: the caller's own record, then an unstamped one
    # (adoptable by the first caller to ask — the adoption stamps
    # it, below), then any other caller's; within a tier, warm
    health_map = health.launch_health(repo, now_dt)
    load_map = load.session_load(repo, now_dt) if pool else {}
    pool.sort(key=lambda r: (caller is not None and r.get("caller") == caller, r.get("caller") is None, load.is_warm(r), -load_map.get(r.get("session"), 0), not health_map.get(r.get("session"), {}).get("degraded", False), r.get("deadline") or ""), reverse=True)
    pin_resolved = None
    pin_target = None
    if prefer_session is not None:
        if create:
            return {"action": "pin-unavailable", "session": prefer_session, "reason": "a pin names a lease to adopt; it cannot combine with create"}
        # A pin narrows the pool to the named record or refuses:
        # validated here, adopted by the loop below. A dead or
        # expired pin refuses here precisely so the loop's
        resolved = records.resolve_session_record(repo, prefer_session)
        if resolved is None:
            return {"action": "pin-unavailable", "session": prefer_session, "reason": "no lease record for the named session or its lineage"}
        pinned = resolved["record"]
        pin_target = resolved["session"]
        if pin_target != prefer_session:
            pin_resolved = {"from": prefer_session, "to": pin_target, "via": resolved["via"]}
        if pinned.get("shape") != shape_id:
            return {"action": "pin-unavailable", "session": prefer_session, "reason": f"named session is shape {pinned.get('shape')}, not {shape_id}", "record": pinned}
        pin_state = sessions.session_state(colab, pin_target)
        if pin_state != "unknown" and not (pin_state == "alive" and now_dt < foundation.parse_dt(pinned["deadline"])):
            return {"action": "pin-unavailable", "session": prefer_session, "reason": f"named session is {pin_state} or past its deadline", "record": pinned}
        pool = [pinned]
    probe_failures: list = []
    bound_probe = None
    rec = None
    for cand in pool:
        session = cand["session"]
        state = sessions.session_state(colab, session)
        if state == "unknown":
            # Never stop, delete, or recreate on an unreadable session
            # list: an auth-dead CLI made a live lease
            # read as dead through the old boolean check and its
            return {"action": "acquire-unknown", "record": cand, "session": session}
        if now_dt < foundation.parse_dt(cand["deadline"]) and state == "alive":
            if min_window_s is not None:
                remaining_s = (foundation.parse_dt(cand["deadline"]) - now_dt).total_seconds()
                if remaining_s < min_window_s:
                    if pin_target is not None and session == pin_target:
                        return {"action": "pin-unavailable", "session": prefer_session, "reason": f"named session's remaining window ({int(remaining_s)}s) cannot cover the required window ({int(min_window_s)}s)", "record": cand}
                    # Window-short for this fire only: skip the
                    # candidate WITHOUT clearing it — the lease
                    # stays usable for shorter work, and the
                    continue
            # Bind liveness (adoption-liveness cure): one
            # bounded kernel probe gates the bind — the session
            # list proves the assignment exists, not that its
            probe = bind_probe(colab, repo, session)
            if not probe["live"]:
                if pin_target is not None and session == pin_target:
                    return pin_refusal(prefer_session, session, probe, cand)
                probe_failures.append({"session": session, "probe": probe})
                continue
            if bind_idle and probe["result"] == "busy" and session != pin_target:
                # Launch-bind idle rule: a launch's uploads
                # execute through the session's kernel, so a
                # busy kernel crawls them — a daemon driver
                probe_failures.append({"session": session, "probe": probe})
                continue
            bound_probe = probe
            rec = cand
            break
        # Not usable. The caller's own (or an unstamped) record is
        # cleared here exactly as before, so its window reopens
        # for the create below; another caller's dead or expired
        if cand.get("caller") in (caller, None):
            if state == "absent" and now_dt < foundation.parse_dt(cand["deadline"]):
                # The reap's confirmation discipline, shared
                # stamp: an unconfirmed absence clears nothing —
                # the candidate is skipped with its record
                since = foundation.absent_since(repo, session)
                if since is None or (now_dt - since).total_seconds() < foundation.absent_confirm_s():
                    foundation.stamp_absent(repo, session, since or now_dt, now_dt)
                    if pin_target is not None and session == pin_target:
                        # A pin asked for this record by name: the
                        # honest refusal is the pin's, not the
                        # creation gate the fall-through reaches.
                        return {"action": "pin-unavailable", "session": prefer_session, "reason": "named session is absent (absence unconfirmed)", "record": cand}
                    continue
                foundation.clear_absent_stamp(repo, session)
            sessions.stop_session_safe(colab, session)  # expired or confirmed dead: clear before recreating
            if sessions.session_state(colab, session) == "alive":
                # The stop did not take: keep the record of a session that
                # is still billing (release()'s rule, same reason).
                return {"action": "acquire-stop-failed", "record": cand, "session": session}
            spend.append_spend_segment(repo, cand, now_dt or datetime.now(timezone.utc))
            records.delete_record(repo, session)
    if rec is not None:
        session = rec["session"]
        rec["last_used_at"] = now_dt.isoformat()
        newly_attributed = in_scope and rec.get("envelope_id") != grant["granted_at"]
        if newly_attributed:
            rec["envelope_id"] = grant["granted_at"]
        if caller and not rec.get("caller"):
            rec["caller"] = caller
        records.save_record(repo, rec)
        if newly_attributed:
            grants._note_envelope_lease_started(repo, rec)
        if keepalive._capture_session_host(repo, rec, "adopted", spool_on_first=False):
            records.save_record(repo, rec)
        fresh, _probe = keepalive.exec_fresh(colab, repo, session)
        ka = {"keepalive": "ok"} if fresh else keepalive.ensure_keepalive(colab, repo, session)
        out = {"action": "adopted", "record": rec, **ka}
        for key, val in (("bind_probe", bound_probe), ("bind_probe_failures", probe_failures), ("pin_resolved", pin_resolved)):
            if val:
                out[key] = val
        # The provisioning ensure is per-session-lifetime and
        # reads the stamp itself: a verdict-ok stamp no-ops, an
        # attempt inside its retry window reads pending, and a
        out.update(provisioning.ensure_provisioning(colab, repo, session))
        # The same first-registration moment captures the
        # runtime identity (a no-op once a stamp carries one):
        # the baseline the reap cycle's replacement check
        if not identity.read_stamp(repo, session):
            out.update(identity.ensure_identity(colab, repo, session, "adopted"))
        if health_map.get(session, {}).get("degraded"):
            out["health_degraded"] = True
        if caller and rec.get("caller") not in (None, caller):
            # Riding another caller's lease: the use is journaled
            # as this caller's claim on the session; the record's
            # creator stamp is untouched.
            callers.append_caller_claim(repo, session, caller, "acquire")
            out["riding"] = True
            out["owner_caller"] = rec.get("caller")
        return out
    effective_hours = float(hours) if hours is not None else float(cfg.get("max_hours", 8))
    if max_hours_cap is not None:
        # Only a caller passing its own cap clamps the window. The
        # config max_hours once clamped every acquire, so
        # an ordered 24 h window silently came up as 8 h.
        effective_hours = min(effective_hours, float(max_hours_cap))
    # In-scope acquires price against the envelope's snapshot caps,
    # never the live config (Step 3): the grant tap authorized those
    # numbers. Out-of-scope and no-grant pricing is unchanged.
    caps_override = grants.grant_caps(grant) if in_scope else None
    budget = spend.budget_check(colab, repo, cfg, shape, hours=effective_hours, caps_override=caps_override, now_dt=now_dt, standing_lease=standing)
    if not budget["ok"]:
        return {"action": "refused-budget", "budget": budget}
    # Session shape gate: the creation branch only — adopting
    # or reusing a live session above is never gated. `duty`
    # marks the lease duty creating on a demand (auto_acquire
    refusal = gate.enforce_session_admission(repo, shape_id, via=via, shape=shape, seam="acquire", caller=caller, duty=duty, standing=standing, work_class=work_class)
    if refusal is not None:
        if probe_failures:
            refusal["bind_probe_failures"] = probe_failures
        return refusal
    refusal = lease_stop.mint_refusal(repo)
    if refusal is not None:
        return refusal
    session = sessions.generate_session_name(repo, colab)
    created = cli_lifecycle.acquire_or_adopt(
        colab, session, catalog._session_shape_args(shape), timeout=600, adopt=False)
    if created["action"] == "census-unknown":
        return {"action": "acquire-unknown", "session": session,
                "reason": "the CLI session census is unreadable; no session was created on unknown state"}
    if created["action"] == "create-failed":
        return {"action": "create-failed", "error": created.get("error", "")}
    if gate.session_gate_policy(repo)["enabled"]:
        # Post-start shape assertion: the shape the CLI was
        # handed is not proof of the shape the server assigned
        # (a Standard session bound under a
        mismatch = sessions.created_shape_mismatch(session, shape) if sessions.session_state(colab, session) == "alive" else None
        if mismatch is not None:
            stop = sessions.stop_session_safe(colab, session)
            gate.append_gate_journal(repo, {"kind": "shape-mismatch", "seam": "acquire", "shape": shape_id, "declared_high_mem": mismatch["declared_high_mem"], "actual_class": mismatch["actual_class"], "stop": stop})
            return {**mismatch, "shape": shape_id, "stop": stop}
    deadline = now_dt + timedelta(hours=effective_hours)
    rec = {
        "session": session,
        "shape": shape_id,
        "shape_spec": {"gpu": shape.get("gpu"), "tpu": shape.get("tpu"), "high_mem": bool(shape.get("high_mem"))},
        "rate_cu_per_hour": shape.get("rate_cu_per_hour"),
        "acquired_at": now_dt.isoformat(),
        "deadline": deadline.isoformat(),
        "last_used_at": now_dt.isoformat(),
        "jobs": [],
        "budget_at_acquire": budget,
    }
    if in_scope:
        rec["envelope_id"] = grant["granted_at"]
    if via and (grant is None or in_scope):
        rec["via"] = via
    if caller:
        rec["caller"] = caller
    if work_class:
        rec["work_class"] = work_class
    if effective_hours > renewal.session_cap_hours():
        # A window longer than one session's life is a window lease
        # from birth (lease-extension plan): the reaper renews the
        # session under this same deadline.
        rec["renew"] = True
    records.save_record(repo, rec)
    ka = keepalive.ensure_keepalive(colab, repo, session)
    prov = provisioning.ensure_provisioning(colab, repo, session)
    ident = identity.ensure_identity(colab, repo, session, "acquire")
    pulse_result = keepalive.kernel_pulse(colab, repo, session)
    rec["last_pulse_at"] = now_dt.isoformat()
    rec["last_pulse_result"] = pulse_result
    records.save_record(repo, rec)
    host_changed = keepalive._capture_session_host(repo, rec, "acquire", spool_on_first=True)
    if host_changed:
        records.save_record(repo, rec)
    out = {"action": "created", "record": rec, "pulse": pulse_result, **ka, **prov, **ident}
    if host_changed:
        out["host_changed"] = True
        out["host"] = rec["host"]
    if rec.get("renew"):
        kit = renewal.install_renewal_kit(colab, repo, rec, now_dt)
        out["kit"] = kit
        if kit.get("kit") == "installed":
            rec["kit"] = "installed"
            records.save_record(repo, rec)
    if in_scope:
        grants._note_envelope_lease_started(repo, rec)
    return out


def extend(colab, repo: Path, session: str, hours: float, now_dt: datetime | None = None, caller: str | None = None) -> dict:
    """Move one lease's deadline later by `hours` without touching
    its session (plan: the lease-extension plan). The
    budget guard prices only the delta (the shape's rate x hours)
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    cfg = foundation.load_config(repo)
    if not cfg.get("enabled"):
        return {"action": "lease-disabled"}
    rec = records.load_record(repo, session)
    if rec is None:
        return {"action": "extend-no-lease"}
    refusal = lease_stop.mint_refusal(repo)
    if refusal is not None:
        return {**refusal, "session": session}
    if rec.get("standing") and grants.grant_active(grants.load_grant(repo), now_dt):
        return {"action": "extend-standing-managed"}
    diag: dict = {}
    if rec.get("venue") == local_venue.VENUE:
        # A local session never appears in the Colab session
        # listing, so the listing test reads every local lease
        # as absent: a local record's state is its target
        probed = local_venue.probe_for_record(repo, rec, now_dt)
        if probed is None and not local_venue.entry_available_for_record(repo, rec):
            return {"action": "extend-unverified-entry", "session": session}
        state = {True: "alive", False: "absent", None: "unknown"}[probed]
    else:
        state = sessions.session_state(colab, session, diag)
    if state == "unknown":
        return {"action": "extend-unknown", "session": session, "read_error": diag.get("read_error"), "attempts": diag.get("attempts")}
    if state == "absent" and not rec.get("renew"):
        return {"action": "extend-no-lease", "session": session}
    shape = catalog.catalog_shapes(repo).get(rec.get("shape"))
    if shape is None:
        shape = {"id": rec.get("shape"), "rate_cu_per_hour": rec.get("rate_cu_per_hour"), **renewal._shape_spec_for(repo, rec.get("shape"), rec)}
    budget = spend.budget_check(colab, repo, cfg, shape, hours=float(hours), now_dt=now_dt, standing_lease=bool(rec.get("standing")), exclude_session=session, account=rec.get("account"), venue=rec.get("venue"))
    if not budget["ok"]:
        return {"action": "refused-budget", "budget": budget}
    old_deadline = rec["deadline"]
    new_deadline = (foundation.parse_dt(old_deadline) + timedelta(hours=float(hours))).isoformat()
    rec["deadline"] = new_deadline
    rec["renew"] = True
    if caller and not rec.get("caller"):
        # Caller attribution: an extension by the owning thread
        # fills a pre-attribution record's caller; an attributed
        # record keeps its creator's caller (as on adopt).
        rec["caller"] = caller
    # An operator extension is the latest action on the
    # deadline: it clears any operator shorten stamp, so the
    # extend guard stops skipping the lease (the stamp means
    for key in ("shortened_at", "shortened_by", "shortened_from"):
        rec.pop(key, None)
    records.save_record(repo, rec)
    out = {"action": "extended", "session": session, "shape": rec.get("shape"), "hours": float(hours), "old_deadline": old_deadline, "new_deadline": new_deadline, "record": rec, "budget": budget}
    if caller:
        out["caller"] = caller
    # The renewal kit is Colab machinery: a local extension
    # never installs it.
    if state == "alive" and rec.get("venue") != local_venue.VENUE and rec.get("kit") != "installed":
        kit = renewal.install_renewal_kit(colab, repo, rec, now_dt)
        out["kit"] = kit
        if kit.get("kit") == "installed":
            rec["kit"] = "installed"
            records.save_record(repo, rec)
    return out


def extend_grant(colab, repo: Path, hours: float, now_dt: datetime | None = None) -> dict:
    """Move the two-tier grant's `until` later by `hours`; the
    standing duty follows the new end on its own. Only the standing
    lease's delta is priced (its shape's rate x hours) — against
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    cfg = foundation.load_config(repo)
    grant = grants.load_grant(repo)
    if not grants.grant_active(grant, now_dt):
        return {"action": "grant-inactive"}
    shape_id = catalog.standing_shape(repo)
    shape = catalog.catalog_shapes(repo).get(shape_id)
    standing_rec = grants.standing_record(repo)
    if shape is None:
        shape = {"id": shape_id, "rate_cu_per_hour": standing_rec.get("rate_cu_per_hour") if standing_rec else catalog.shape_rate(repo, shape_id), **renewal._shape_spec_for(repo, shape_id, standing_rec)}
    budget = spend.budget_check(colab, repo, cfg, shape, hours=float(hours), now_dt=now_dt, standing_lease=True, exclude_session=standing_rec.get("session") if standing_rec else None, account=standing_rec.get("account") if standing_rec else None)
    if not budget["ok"]:
        return {"action": "refused-budget", "budget": budget}
    old_until = grant["until"]
    grant["until"] = (foundation.parse_dt(old_until) + timedelta(hours=float(hours))).isoformat()
    p = grants.grant_path(repo)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Through the unified writer (S9/P4 closure, contract 15),
    # as at the grant's creation in grants.py.
    foundation.staged_write(p, json.dumps(grant, indent=2).encode())
    return {"action": "grant-extended", "hours": float(hours), "old_until": old_until, "new_until": grant["until"], "grant": grant, "budget": budget}


def adopt_orphan(colab, repo: Path, session: str, deadline=None, hours: float | None = None, caller: str | None = None, shape: str | None = None, now_dt: datetime | None = None, evidence_session: str | None = None, nameless: dict | None = None) -> dict:
    """Bring one orphaned session back under the lease: plant a
    real record for the live session from its derived evidence,
    or at a deadline (and, when the class evidence is ambiguous,
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    cfg = foundation.load_config(repo)
    if not cfg.get("enabled"):
        return {"action": "lease-disabled"}
    if records.load_record(repo, session) is not None:
        return {"action": "adopt-has-record", "session": session}
    # A torn record file for this session read as no record
    # above (its contents cannot yield one). Quarantine it
    # now (E1) — renamed aside, bytes preserved — so the
    records.quarantine_torn(repo, session=session)
    if session.startswith("bridge-"):
        return {"action": "adopt-bridge-managed", "session": session}
    handover = foundation.load_json(foundation.var_dir(repo) / "lease-handover.json", None)
    if isinstance(handover, dict) and handover.get("child_session") == session:
        return {"action": "adopt-handover-pending", "session": session}
    live = sessions.live_sessions(colab, repo)
    if live is None:
        return {"action": "adopt-unknown", "session": session}
    entry = next((e for e in live if e.get("session") == session), None)
    if entry is None:
        return {"action": "adopt-absent", "session": session}
    census = orphans.derive_orphan(repo, entry, evidence_session=evidence_session)
    if not census.get("shape_evidenced") and not census.get("shape") and shape is None:
        # Server-evidence tier: a tree with none of the session's
        # local evidence derives nothing, so the server's own
        # assignments record prices the shape before ambiguity.
        server = orphans.server_assignment_shape(repo, entry)
        if server and server.get("shape"):
            census = {**census, "shape": server["shape"], "shape_spec": server.get("shape_spec"), "shape_evidenced": True}
        elif server and server.get("shape_class") and not entry.get("shape_class"):
            census = orphans.derive_orphan(repo, {**entry, "shape_class": server["shape_class"]}, evidence_session=evidence_session)
    evidenced_deadline = orphans._dt_or_none(census.get("derived_deadline"))

    # Shape resolution (owner ruling on the plan's open
    # question): an evidenced shape is exact and is never
    # overridden; the operator's --shape is consulted only
    shapes = catalog.catalog_shapes(repo, colab)
    if census.get("shape_evidenced"):
        shape_id = census["shape"]
        if shape is not None and shape != shape_id:
            return {"action": "adopt-shape-conflict", "session": session, "evidenced_shape": shape_id, "shape": shape}
    elif shape is not None:
        if shape not in shapes:
            return {"action": "adopt-shape-unknown", "session": session, "shape": shape}
        shape_id = shape
    elif census.get("shape"):
        shape_id = census["shape"]
    else:
        return {"action": "adopt-shape-ambiguous", "session": session, "shape_class": entry.get("shape_class"), "shape_candidates": census.get("shape_candidates", [])}
    shape_entry = shapes.get(shape_id)
    if shape_entry is None:
        shape_entry = {"id": shape_id, "rate_cu_per_hour": catalog.shape_rate(repo, shape_id), **(census.get("shape_spec") or renewal._shape_spec_for(repo, shape_id))}

    if deadline is not None:
        target = orphans._dt_or_none(deadline) if isinstance(deadline, str) else deadline
        if target is not None and target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        source = "manual"
    elif hours is not None:
        target = now_dt + timedelta(hours=float(hours))
        source = "hours"
    elif evidenced_deadline is not None:
        target = evidenced_deadline
        source = census.get("deadline_source") or "renewal-config"
    else:
        return {"action": "adopt-no-deadline", "session": session, "evidence": census}
    if target is None:
        return {"action": "adopt-no-deadline", "session": session, "evidence": census}
    if evidenced_deadline is not None and target < evidenced_deadline:
        # Restore rule, not an invariant: adoption puts back
        # the lease the evidence describes, it never edits it.
        # An earlier deadline would quietly rewrite the lease
        return {"action": "adopt-deadline-shortens", "session": session, "deadline": target.isoformat(), "evidenced_deadline": evidenced_deadline.isoformat(), "deadline_source": census.get("deadline_source")}
    if target <= now_dt:
        return {"action": "adopt-deadline-past", "session": session, "deadline": target.isoformat(), "deadline_source": source, "derived_deadline": census.get("derived_deadline"), "derived_source": census.get("deadline_source")}
    budget = None
    base = evidenced_deadline if evidenced_deadline is not None else now_dt
    if target > base:
        delta_hours = (target - base).total_seconds() / 3600.0
        budget = spend.budget_check(colab, repo, cfg, shape_entry, hours=delta_hours, now_dt=now_dt, exclude_session=session)
        if not budget["ok"]:
            return {"action": "refused-budget", "budget": budget}

    diag: dict = {}
    state = sessions.session_state(colab, session, diag)
    if state == "unknown":
        return {"action": "adopt-unknown", "session": session, "read_error": diag.get("read_error"), "attempts": diag.get("attempts")}
    if state == "absent":
        return {"action": "adopt-absent", "session": session}

    acquired_at = census.get("acquired_at") or now_dt.isoformat()
    record_caller = census.get("creator_caller") or caller
    rec: dict = {
        "session": session,
        "shape": shape_id,
        "shape_spec": census.get("shape_spec") or renewal._shape_spec_for(repo, shape_id),
        "rate_cu_per_hour": catalog.shape_rate(repo, shape_id),
        "acquired_at": acquired_at,
        "deadline": target.isoformat(),
        "last_used_at": now_dt.isoformat(),
        # Seed from the census's pruned entries only: adoption
        # restores live work, it does not import registrations
        # whose runs already ended.
        "jobs": [entry["id"] for entry in census.get("jobs_in_flight_entries") or []],
        "adopted": True,
        "adopted_at": now_dt.isoformat(),
        "deadline_source": source,
    }
    if nameless is not None:
        rec["adopted_nameless"] = nameless
    if record_caller:
        rec["caller"] = record_caller
    acquired_dt = orphans._dt_or_none(acquired_at) or now_dt
    if (target - acquired_dt).total_seconds() > renewal.session_cap_hours() * 3600 or census.get("kit_installed"):
        # The window outlives any one runtime, or the kit is
        # already installed in the session: either way the
        # renewal driver owns the successor line.
        rec["renew"] = True
    if census.get("kit_installed"):
        rec["kit"] = "installed"
    if budget is not None:
        rec["budget_at_adopt"] = budget
    if records.load_record(repo, session) is not None:
        # Re-checked at the last moment, as acquire does: a
        # record that appeared mid-adoption wins.
        return {"action": "adopt-has-record", "session": session}
    records.save_record(repo, rec)
    if keepalive._capture_session_host(repo, rec, "adopted", spool_on_first=False):
        records.save_record(repo, rec)
    # The restored lease's runtime identity baselines here,
    # as at any first registration (the result is not
    # surfaced: the adoption's own output is census-shaped).
    identity.ensure_identity(colab, repo, session, "adopt")
    if caller and caller != record_caller:
        callers.append_caller_claim(repo, session, caller, "adopt")
    access.clear_unattributed(repo, session)
    out: dict = {"action": "adopted", "record": rec, "deadline_source": source}
    if budget is not None:
        out["budget"] = budget
    if rec.get("renew") and not census.get("kit_installed"):
        kit = renewal.install_renewal_kit(colab, repo, rec, now_dt)
        out["kit"] = kit
        if kit.get("kit") == "installed":
            rec["kit"] = "installed"
            records.save_record(repo, rec)
    # An orphan's adoption is a first registration too: fire
    # the provisioning ensure beside it (the ensure reads the
    # stamp itself and no-ops, pends, or retries as it decides).
    out.update(provisioning.ensure_provisioning(colab, repo, session))
    return out


def shorten(colab, repo: Path, session: str, deadline=None, hours: float | None = None, caller: str | None = None, now_dt: datetime | None = None) -> dict:
    """Move one lease's deadline earlier: the operator's
    explicit edit, extend's mirror. The target is an absolute
    --deadline or the current deadline minus --hours; it must
    """
    now_dt = now_dt or datetime.now(timezone.utc)
    cfg = foundation.load_config(repo)
    if not cfg.get("enabled"):
        return {"action": "lease-disabled"}
    rec = records.load_record(repo, session)
    if rec is None:
        return {"action": "shorten-no-lease", "session": session}
    if rec.get("standing") and grants.grant_active(grants.load_grant(repo), now_dt):
        return {"action": "shorten-standing-managed", "session": session}
    diag: dict = {}
    state = sessions.session_state(colab, session, diag)
    if state == "unknown":
        return {"action": "shorten-unknown", "session": session, "read_error": diag.get("read_error"), "attempts": diag.get("attempts")}
    if state == "absent" and not rec.get("renew"):
        return {"action": "shorten-no-lease", "session": session}
    if (deadline is None) == (hours is None):
        return {"action": "shorten-no-target", "session": session}
    current = foundation.parse_dt(rec["deadline"])
    if deadline is not None:
        target = orphans._dt_or_none(deadline) if isinstance(deadline, str) else deadline
        if target is not None and target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
    else:
        target = current - timedelta(hours=float(hours))
    if target is None or target >= current:
        return {"action": "shorten-not-earlier", "session": session, "deadline": rec["deadline"], "target": target.isoformat() if target else None}
    if target <= now_dt:
        return {"action": "shorten-deadline-past", "session": session, "deadline": rec["deadline"], "target": target.isoformat()}
    old_deadline = rec["deadline"]
    rec["deadline"] = target.isoformat()
    rec["shortened_at"] = now_dt.isoformat()
    rec["shortened_by"] = caller
    rec["shortened_from"] = old_deadline
    records.save_record(repo, rec)
    out: dict = {"action": "shortened", "session": session, "shape": rec.get("shape"), "old_deadline": old_deadline, "new_deadline": rec["deadline"], "record": rec}
    if hours is not None:
        out["hours"] = float(hours)
    if caller:
        out["caller"] = caller
    if state == "alive" and rec.get("kit") == "installed":
        out["kit"] = renewal.install_renewal_kit(colab, repo, rec, now_dt)
    return out


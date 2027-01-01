"""Placement validation: the route-check semantics, tracked.
Placement is decided where work is authored — a plan, a
commission, a sealed job, a cron body — and inherited
verbatim by every re-fire, while fleet state changes
"""

import glob
import json
import os
import random
import re
import time
from datetime import datetime, timezone

import sys
import importlib.util as _tunables_ilu
_tunables_spec = _tunables_ilu.spec_from_file_location(
    "pipeline_venue_tunables", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tunables.py"))
tunables = _tunables_ilu.module_from_spec(_tunables_spec)
sys.modules[_tunables_spec.name] = tunables
_tunables_spec.loader.exec_module(tunables)

try:
    from .episodes_face import _episode_age_s, _open_episodes, _work_in_flight
except ImportError:  # standalone leaf load
    import importlib.util as _ilu
    from pathlib import Path as _P

    _spec = _ilu.spec_from_file_location(
        "episodes_face_sibling", _P(__file__).resolve().parent / "episodes_face.py"
    )
    _ef = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_ef)
    _episode_age_s = _ef._episode_age_s
    _open_episodes = _ef._open_episodes
    _work_in_flight = _ef._work_in_flight
# Soft per-tree spread cap: at most this many live jobs of
# one job tree on one session, while another eligible
# session stands under the cap. Callers may pass their own.
SPREAD_CAP_DEFAULT = 3
LIVE_STATES = {
    "starting", "running", "polling", "uploading", "launched",
    "claimed", "claiming", "executing", "advancing",
}


def _load_json(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        return None


def _liveness(var_dir, name):
    """(findings, mtime) from the sampler file for a target/session."""
    path = os.path.join(var_dir, f"liveness-{name}.json")
    if not os.path.exists(path):
        return None, None
    return _load_json(path), os.path.getmtime(path)


def _record_age_s(rec, now):
    """A record's evidence age in the database form: its
    observed_at stamp (the write-time stamp every save
    lays, the file form's mtime priced from the record
    """
    for key in ("observed_at", "last_evidence_at", "started_at"):
        raw = rec.get(key)
        if not raw:
            continue
        try:
            return now - datetime.fromisoformat(str(raw)).timestamp()
        except ValueError:
            continue
    return None


def _records_store():
    """The store wrapper, when this leaf rides the
    runner package; None when loaded standalone (no
    package store to read)."""
    if not __package__:
        return None
    from . import records_store
    return records_store


def _store_records(runs_dir, now):
    """(record, evidence age) pairs over the run-record
    store: the wrapper's iteration over the database,
    age from the record's own stamps."""
    records_store = _records_store()
    if records_store is None:
        return
    for rec in records_store.iter_records():
        age = _record_age_s(rec, now)
        if age is not None:
            yield rec, age


def _live_runs(runs_dir, now):
    """Non-terminal run records with fresh evidence, by session."""
    by_session = {}
    for rec, age in _store_records(runs_dir, now):
        if age > tunables.value("routecheck_fresh_s"):
            continue
        if str(rec.get("state") or "").lower() not in LIVE_STATES:
            continue
        session = rec.get("session") or rec.get("target") or ""
        by_session.setdefault(session, []).append(f"{rec.get('run_id')}.json")
    return by_session


def _venue_state(var_dir, name):
    """The venue-state face for one name, or None: derived
    at read time from the sample store when the store
    holds samples for the name (a sampled local target);"""
    try:
        from .venue_classify import derive_state

        derived = derive_state(var_dir, name)
    except Exception:  # noqa: BLE001 — derivation never blinds a verdict
        derived = None
    if derived is not None:
        return derived
    return _load_json(os.path.join(var_dir, f"venue-state-{name}.json"))


def _venue_state_age_s(state, now):
    """The age of a venue-state face's sample stamp."""
    if not isinstance(state, dict):
        return None
    return _episode_age_s(state.get("sampled_at"), now)


def _listing_carries(name, listing):
    """Whether a server-side listing carries a name:
    a renewal generation is carried when its lineage
    base is listed — the listing names the runtime by"""
    if listing is None:
        return True
    return name in listing or _lineage(name) in listing


def _run_terminal(runs_dir, run_id):
    """The named run's record stands terminal (complete /
    failed / orphaned), read from the records store; a
    missing or unreadable record is not terminal — no
    """
    records_store = _records_store()
    rec = records_store.load_run_record(run_id) \
        if records_store is not None else None
    return isinstance(rec, dict) and rec.get("state") in (
        "complete", "failed", "orphaned")




_RENEWAL_SUFFIX = re.compile(r"-r\d+$")


def _lineage(name):
    """The lease family a name belongs to: every renewal
    generation suffix (-r<epoch>) stripped — sync/naming.py's
    lineage, mirrored here so the leaf stays self-contained."""
    base = name
    while _RENEWAL_SUFFIX.search(base):
        base = _RENEWAL_SUFFIX.sub("", base)
    return base


def _is_local_face(name, *, var_dir):
    """Whether one name is a local target: its lease
    record (the file _pulse_stamp_age_s reads) carries
    the local venue stamp. The server-side listing is
    """
    rec = _load_json(os.path.join(var_dir, f"lease-{name}.json"))
    return isinstance(rec, dict) and rec.get("venue") == "local"


def _channel_face(liv):
    """The channel block a liveness face carries, or an
    empty dict when it carries none."""
    if not isinstance(liv, dict):
        return {}
    face = liv.get("channel")
    return face if isinstance(face, dict) else {}


_EXEC_CONVICTED = ("stalled", "stall", "timeout", "timed-out", "failed", "convicted", "dead")
_EXEC_OK = ("ok", "answering", "live", "healthy")


def _channel_conviction(liv):
    """The conviction evidence on a liveness face's
    channel, or None: an open channel episode, a
    kernel-exec round-trip face reading stalled (the
    """
    if not isinstance(liv, dict):
        return None
    for kind, since, detail in _open_episodes(liv):
        if kind.startswith("channel-"):
            return f"open episode {kind} since {since} ({detail or 'no detail'})"
    face = _channel_face(liv)
    exec_face = face.get("exec") or face.get("exec_roundtrip")
    if isinstance(exec_face, str) and exec_face.lower() in _EXEC_CONVICTED:
        return f"kernel-exec round-trip face reads {exec_face}"
    cur = face.get("pids_current", liv.get("pids_current"))
    cap = face.get("pids_capacity", liv.get("pids_capacity"))
    if (isinstance(cur, (int, float)) and isinstance(cap, (int, float))
            and cap > 0 and cur >= cap):
        return f"pid face exhausted: pids_current {cur} at pids_capacity {cap}"
    return None


def resolve_name(name, *, var_dir, runs_dir, now=None, listing=None):
    """The live session a named placement resolves to.
    The name stands as written when its own evidence is
    current (a fresh liveness file or live runs); otherwise
    """
    now = time.time() if now is None else now
    runs = _live_runs(runs_dir, now)

    def current(n):
        if not _listing_carries(n, listing) and not _is_local_face(n, var_dir=var_dir):
            return False
        if runs.get(n):
            return True
        _, mtime = _liveness(var_dir, n)
        if mtime is not None and now - mtime <= tunables.value("routecheck_fresh_s"):
            return True
        age = _venue_state_age_s(_venue_state(var_dir, n), now)
        return age is not None and age <= tunables.value("routecheck_fresh_s")

    if current(name):
        return name
    names = {os.path.basename(p)[len("liveness-"):-len(".json")]
             for p in glob.glob(os.path.join(var_dir, "liveness-*.json"))}
    names |= {os.path.basename(p)[len("venue-state-"):-len(".json")]
              for p in glob.glob(os.path.join(var_dir, "venue-state-*.json"))}
    names |= set(runs)
    if listing is not None:
        names |= set(listing)
    family = _lineage(name)
    cands = [n for n in names if n != name and _lineage(n) == family and current(n)]
    if not cands:
        return name
    if len(cands) == 1:
        return cands[0]

    def freshness(n):
        _, mtime = _liveness(var_dir, n)
        return (mtime or 0, n)

    return max(cands, key=freshness)


def session_verdict(name, *, var_dir, runs_dir, fresh=False, now=None, listing=None):
    """The (verdict, why) pair for one named target/session,
    on the name its renewal lineage resolves to. With a
    server-side listing supplied, a resolved Colab name
    """
    now = time.time() if now is None else now
    resolved = resolve_name(name, var_dir=var_dir, runs_dir=runs_dir, now=now,
                            listing=listing)
    if not _listing_carries(resolved, listing) and not _is_local_face(resolved, var_dir=var_dir):
        why = (f"session {resolved} is absent from the server-side sessions "
               f"listing; a listing-absent generation composes no capacity")
        if resolved != name:
            why = f"resolved {name} -> {resolved} (renewal lineage); {why}"
        return "UNKNOWN", why
    if fresh:
        try:
            from . import node_state
        except ImportError:  # standalone leaf load
            import importlib.util as _ilu
            from pathlib import Path as _P

            _spec = _ilu.spec_from_file_location(
                "node_state_sibling", _P(__file__).resolve().parent / "node_state.py"
            )
            node_state = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(node_state)
        node_state.mirror_fresh(var_dir, resolved)
    verdict, why = _session_verdict_on(resolved, var_dir=var_dir,
                                       runs_dir=runs_dir, fresh=fresh, now=now)
    if resolved != name:
        why = f"resolved {name} -> {resolved} (renewal lineage); {why}"
    return verdict, why


def _freshest_run_age_s(runs_dir, name, now):
    """The smallest evidence age among one session's live
    run records (the _live_runs filter, priced as an age);
    None when no live record stands."""
    best = None
    for rec, age in _store_records(runs_dir, now):
        if age > tunables.value("routecheck_fresh_s"):
            continue
        if str(rec.get("state") or "").lower() not in LIVE_STATES:
            continue
        if (rec.get("session") or rec.get("target") or "") != name:
            continue
        best = age if best is None else min(best, age)
    return best


def _pulse_stamp_age_s(var_dir, name, now):
    """The age of the venue's last pulse stamp (its lease
    record's last_pulse_at); None when no stamp stands.
    A pulse episode prices this stamp, not its since."""
    rec = _load_json(os.path.join(var_dir, f"lease-{name}.json"))
    if not isinstance(rec, dict):
        return None
    return _episode_age_s(rec.get("last_pulse_at"), now)


def _session_verdict_on(name, *, var_dir, runs_dir, fresh=False, now=None):
    """The (verdict, why) pair on one exact evidence name."""
    now = time.time() if now is None else now
    liv, mtime = _liveness(var_dir, name)
    episodes = _open_episodes(liv)
    # A wedged-killed episode is a notification about a
    # run the reaper already settled, not a venue-health
    # finding: when its named run stands terminal it does
    settled = 0
    blocking = []
    for kind, since, detail in episodes:
        if kind == "idle-capacity":
            continue
        if kind.startswith("wedged-killed:") and _run_terminal(
                runs_dir, kind.split(":", 1)[1]):
            settled += 1
            continue
        blocking.append((kind, since, detail))
    note = (f" [wedged-killed notifications standing, "
            f"named runs settled: {settled}]") if settled else ""
    pulse_class = ("pulse-failing", "pulse-stale")
    if blocking and all(k in pulse_class + ("contact-unlatched",)
                         for k, _, _ in blocking) and any(
                             k in pulse_class for k, _, _ in blocking):
        # A pulse episode prices the pulse channel's last
        # dial, not the venue's present state: positive
        # evidence fresher than the episode overrides it
        idle = next((e for e in episodes if e[0] == "idle-capacity"), None)
        jobs_pre = _live_runs(runs_dir, now).get(name, [])
        pulse_age = _episode_age_s(blocking[0][1], now)
        idle_age = _episode_age_s(idle[1], now) if idle else None
        fresher_idle = (idle_age is not None and pulse_age is not None
                        and idle_age < pulse_age)
        # The run-evidence leg prices freshness against
        # the episode evidence's own standing age (its
        # file's mtime): fresher run evidence is the
        episode_age = (now - mtime) if mtime is not None else None
        run_age = (_freshest_run_age_s(runs_dir, name, now)
                   if jobs_pre else None)
        fresher_runs = (run_age is not None and episode_age is not None
                        and run_age < episode_age)
        # The re-verified idle leg: the checker re-derives
        # the idle finding every pass, so its evidence age
        # is the liveness file's own age, and the pulse
        stamp_age = _pulse_stamp_age_s(var_dir, name, now)
        fresher_idle_file = (idle is not None
                             and episode_age is not None
                             and episode_age <= tunables.value("routecheck_fresh_s")
                             and stamp_age is not None
                             and episode_age < stamp_age)
        if fresher_idle or fresher_runs or fresher_idle_file:
            note += (" [pulse episode overridden: fresher "
                     "positive evidence stands]")
            blocking = []
    if blocking:
        kind, since, detail = blocking[0]
        return ("STALE", f"open episode {kind} since {since} ({detail or 'no detail'})")
    conviction = _channel_conviction(liv)
    if conviction is not None:
        # A convicted channel is a health verdict, not a
        # capacity one: the session may stand and answer
        # its listing while every fire on it dies at
        return ("STALE", f"channel convicted: {conviction}{note}")
    jobs = _live_runs(runs_dir, now).get(name, [])
    idle = next((e for e in episodes if e[0] == "idle-capacity"), None)
    if idle is not None and not jobs and not _work_in_flight(liv):
        # idle-capacity is the sampler's affirmative
        # capacity finding ("idle": no live job trees,
        # capacity available) — capacity evidence, not a
        kind, since, detail = idle
        age = _episode_age_s(since, now)
        age_txt = f"age {age}s" if age is not None else "age unknown"
        return ("OK", f"idle-capacity episode open since {since} ({age_txt}): "
                      f"no live job trees, capacity available ({detail or 'no detail'}){note}")
    if jobs:
        if fresh:
            return ("BUSY", f"{len(jobs)} live job tree(s) on this session: "
                            f"{', '.join(sorted(jobs)[:3])}{note}")
        return ("OK", f"{len(jobs)} live job tree(s), fresh run evidence{note}")
    vstate = _venue_state(var_dir, name)
    vage = _venue_state_age_s(vstate, now)
    if (isinstance(vstate, dict) and vstate.get("signal") == "evidence"
            and vage is not None and vage <= tunables.value("routecheck_fresh_s")):
        # The sampler's per-venue face is the only
        # evidence composed for a Colab generation (no
        # liveness file ever stands for one): a fresh
        vjobs = vstate.get("jobs") or []
        if vstate.get("state") == "idle" and not vjobs:
            return ("OK", f"venue-state idle on fresh sampler evidence "
                          f"(age {int(vage)}s): no live job trees, "
                          f"capacity available{note}")
        if vstate.get("state") == "advancing" or vjobs:
            if fresh:
                return ("BUSY", f"venue-state advancing on fresh sampler "
                                f"evidence (age {int(vage)}s): "
                                f"{len(vjobs)} live job tree(s){note}")
            return ("OK", f"venue-state advancing, fresh sampler "
                          f"evidence (age {int(vage)}s){note}")
    if mtime is not None and now - mtime <= tunables.value("routecheck_fresh_s"):
        return ("OK", f"sampler file fresh, no open findings{note}")
    if liv is not None:
        return ("STALE", f"no fresh evidence; sampler file age {int(now - (mtime or now))}s")
    return ("UNKNOWN", "no liveness file and no live run evidence")


def _live_run_records(runs_dir, now):
    """Fresh non-terminal run records entire, by session:
    (session, record) pairs — the load face's raw read."""
    out = []
    for rec, age in _store_records(runs_dir, now):
        if age > tunables.value("routecheck_fresh_s"):
            continue
        if str(rec.get("state") or "").lower() not in LIVE_STATES:
            continue
        out.append((rec.get("session") or rec.get("target") or "", rec))
    return out


def tree_counts(runs_dir, tree, *, now=None):
    """Live jobs of one job tree per session: a run belongs
    to the tree when its job name is the tree or hangs
    under it (tree, tree-*, tree/*). The spread cap's
    """
    now = time.time() if now is None else now
    counts = {}
    if not tree:
        return counts
    for session, rec in _live_run_records(runs_dir, now):
        job = str(rec.get("job") or "")
        if job == tree or job.startswith((tree + "-", tree + "/")):
            counts[session] = counts.get(session, 0) + 1
    return counts


def load_face(*, var_dir, runs_dir, now=None, listing=None):
    """The sampler's load face over every eligible session:
    {resolved session: live job count}, eligibility being
    an OK route-check verdict on the name's own evidence
    """
    now = time.time() if now is None else now
    runs = _live_runs(runs_dir, now)
    face = {}
    names = {os.path.basename(p)[len("liveness-"):-len(".json")]
             for p in glob.glob(os.path.join(var_dir, "liveness-*.json"))}
    names |= {os.path.basename(p)[len("venue-state-"):-len(".json")]
              for p in glob.glob(os.path.join(var_dir, "venue-state-*.json"))}
    names.discard("colab")  # the kind's aggregate face: no session
    for name in sorted(names):
        resolved = resolve_name(name, var_dir=var_dir, runs_dir=runs_dir, now=now,
                                listing=listing)
        if resolved in face:
            continue
        if not _listing_carries(resolved, listing) and not _is_local_face(resolved, var_dir=var_dir):
            continue
        verdict, _ = _session_verdict_on(resolved, var_dir=var_dir,
                                         runs_dir=runs_dir, now=now)
        if verdict == "OK":
            face[resolved] = len(runs.get(resolved, []))
    return face


def session_shapes(*, var_dir):
    """The shape each session's liveness face declares:
    {session: shape}. A face declaring no shape
    contributes no entry — the failover's shape
    """
    shapes = {}
    for path in glob.glob(os.path.join(var_dir, "liveness-*.json")):
        name = os.path.basename(path)[len("liveness-"):-len(".json")]
        liv = _load_json(path)
        shape = liv.get("shape") if isinstance(liv, dict) else None
        if isinstance(shape, str) and shape:
            shapes[name] = shape
    return shapes


def channel_verdict(name, *, var_dir, runs_dir, now=None, kind=None, listing=None):
    """The channel face for one named target, served by
    name for dispatch: {target, resolved, channel,
    verdict, evidence, refusal}. The channel is the
    """
    now = time.time() if now is None else now
    resolved = resolve_name(name, var_dir=var_dir, runs_dir=runs_dir, now=now,
                            listing=listing)
    liv, _mtime = _liveness(var_dir, resolved)
    face = _channel_face(liv)
    has_pids = any(k in face or (isinstance(liv, dict) and k in liv)
                   for k in ("pids_current", "pids_capacity"))
    label = kind or ("local-pids" if has_pids else "colab-exec")
    conviction = _channel_conviction(liv)
    if conviction is not None:
        refusal = (f"channel refused: {resolved}'s {label} channel is "
                   f"convicted — {conviction}; the fire refuses at dispatch "
                   f"on the channel's name, once, instead of dying per-fire "
                   f"on the convicted channel")
        return {"target": name, "resolved": resolved, "channel": label,
                "verdict": "CONVICTED", "evidence": conviction,
                "refusal": refusal}
    exec_face = face.get("exec") or face.get("exec_roundtrip")
    if isinstance(exec_face, str) and exec_face.lower() in _EXEC_OK:
        evidence = f"kernel-exec round-trip face reads {exec_face}"
        return {"target": name, "resolved": resolved, "channel": label,
                "verdict": "OK", "evidence": evidence, "refusal": None}
    if has_pids:
        cur = face.get("pids_current", liv.get("pids_current"))
        cap = face.get("pids_capacity", liv.get("pids_capacity"))
        evidence = f"pid face stands at pids_current {cur} of pids_capacity {cap}"
        return {"target": name, "resolved": resolved, "channel": label,
                "verdict": "OK", "evidence": evidence, "refusal": None}
    return {"target": name, "resolved": resolved, "channel": label,
            "verdict": "UNKNOWN", "evidence": "no channel face stands",
            "refusal": None}


def channel_refusal(name, *, var_dir, runs_dir, now=None, kind=None, listing=None):
    """The dispatch channel refusal line for a named
    target, or None: channel_verdict's refusal half."""
    return channel_verdict(name, var_dir=var_dir, runs_dir=runs_dir, now=now,
                           kind=kind, listing=listing)["refusal"]


def _session_shape(name, *, var_dir):
    """A candidate's shape, from its lease record — the
    same face the acquire leg prices when it refuses a
    shape mismatch. No readable lease record: None,
    """
    try:
        with open(os.path.join(var_dir, f"lease-{name}.json")) as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return None
    shape = rec.get("shape")
    return shape if isinstance(shape, str) and shape else None


def choose_session(*, var_dir, runs_dir, now=None, skip=None, tree=None,
                   spread_cap=SPREAD_CAP_DEFAULT, counts=None, rng=None,
                   listing=None, require_shape=None):
    """Power-of-two-choices placement over the load face.
    Sample two eligible sessions, place on the less
    loaded — never a scan for the global minimum, which
    """
    now = time.time() if now is None else now
    face = load_face(var_dir=var_dir, runs_dir=runs_dir, now=now, listing=listing)
    if require_shape is not None:
        face = {n: c for n, c in face.items()
                if _session_shape(n, var_dir=var_dir) == require_shape}
    if skip is not None:
        face.pop(skip, None)
        skip_resolved = resolve_name(skip, var_dir=var_dir, runs_dir=runs_dir, now=now,
                                     listing=listing)
        face.pop(skip_resolved, None)
    if not face:
        return None
    counts = counts if counts is not None else tree_counts(runs_dir, tree, now=now)
    pool = sorted(face)
    relaxed = False
    if tree:
        under = [n for n in pool if counts.get(n, 0) < spread_cap]
        if under:
            pool = under
        else:
            relaxed = True
    rng = rng if rng is not None else random.Random()
    if len(pool) == 1:
        sampled = pool
        basis = "single eligible session"
    else:
        sampled = rng.sample(pool, 2)
        basis = "power-of-two-choices: less loaded of two sampled"
    if relaxed:
        basis += "; spread cap relaxed — every eligible session at cap"
    chosen = min(sampled, key=lambda n: (face[n], n))
    return {"session": chosen, "sampled": sampled,
            "loads": {n: face[n] for n in sampled}, "basis": basis,
            "spread_cap": spread_cap, "tree": tree}


def best_alternative(*, var_dir, runs_dir, skip, now=None, rng=None, listing=None,
                     required_shape=None, shapes=None):
    """The live alternative a refusal names: the session
    power-of-two-choices picks among the other eligible
    sessions, or None when none stands. With a required
    """
    if required_shape is not None and shapes is not None:
        now = time.time() if now is None else now
        face = load_face(var_dir=var_dir, runs_dir=runs_dir, now=now, listing=listing)
        face.pop(skip, None)
        skip_resolved = resolve_name(skip, var_dir=var_dir, runs_dir=runs_dir,
                                     now=now, listing=listing)
        face.pop(skip_resolved, None)
        for name in sorted(face, key=lambda n: (face[n], n)):
            if shapes.get(name) == required_shape:
                return name
        return None
    choice = choose_session(var_dir=var_dir, runs_dir=runs_dir, now=now, skip=skip, rng=rng, listing=listing, require_shape=required_shape)
    return choice["session"] if choice else None


def _refusal_line(name, verdict, why, *, var_dir, runs_dir, now, listing=None):
    """The refusal line for a refusal-grade verdict pair:
    it names the verdict, the last evidence, and the live
    alternative when one stands, so the caller re-places
    """
    line = (f"placement refused: {name} verdicts {verdict} — {why}; "
            f"re-place the fire on live evidence or probe the named venue first")
    alt = best_alternative(var_dir=var_dir, runs_dir=runs_dir, skip=name, now=now,
                           listing=listing)
    if alt:
        line += f"; live alternative: {alt}"
    return line


def refusal_for(name, *, var_dir, runs_dir, now=None, listing=None):
    """The dispatch refusal line for a named target, or None.

    Refuses STALE and UNKNOWN only.
    """
    now = time.time() if now is None else now
    verdict, why = session_verdict(name, var_dir=var_dir, runs_dir=runs_dir, now=now,
                                   listing=listing)
    if verdict not in ("STALE", "UNKNOWN"):
        return None
    return _refusal_line(name, verdict, why, var_dir=var_dir, runs_dir=runs_dir,
                         now=now, listing=listing)


def verdict_face(name, *, var_dir, runs_dir, now=None, listing=None):
    """The full placement face for one named target, from
    one pass over the evidence: the target as named, the
    session its renewal lineage resolves to, the verdict,
    """
    now = time.time() if now is None else now
    resolved = resolve_name(name, var_dir=var_dir, runs_dir=runs_dir, now=now,
                            listing=listing)
    verdict, why = session_verdict(name, var_dir=var_dir, runs_dir=runs_dir, now=now,
                                   listing=listing)
    refusal = None
    if verdict in ("STALE", "UNKNOWN"):
        refusal = _refusal_line(name, verdict, why, var_dir=var_dir, runs_dir=runs_dir,
                                now=now, listing=listing)
    return {"target": name, "resolved": resolved, "verdict": verdict, "evidence": why, "refusal": refusal}


def failover_for(name, *, var_dir, runs_dir, now=None, required_shape=None,
                 shapes=None, listing=None, rng=None):
    """The one failover a pin refusal earns (consolidation
    C6): a refusal-grade verdict on the named target fails
    over once to the next live venue that validates at
    """
    now = time.time() if now is None else now
    face = verdict_face(name, var_dir=var_dir, runs_dir=runs_dir, now=now,
                        listing=listing)
    if face["refusal"] is None:
        return None
    alt = best_alternative(var_dir=var_dir, runs_dir=runs_dir, skip=name, now=now,
                           rng=rng, listing=listing,
                           required_shape=required_shape, shapes=shapes)
    if alt is not None:
        return {"from": name, "resolved": face["resolved"], "to": alt,
                "verdict": face["verdict"], "evidence": face["evidence"],
                "refusal": None}
    line = face["refusal"]
    line += "; failover exhausted: no other live venue validates"
    if required_shape is not None and shapes is not None:
        line += f" shape {required_shape}"
    line += " — fleet-wide refusal"
    return {"from": name, "resolved": face["resolved"], "to": None,
            "verdict": face["verdict"], "evidence": face["evidence"],
            "refusal": line}

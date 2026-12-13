"""Placement validation: the route-check semantics, tracked.

Placement is decided where work is authored — a plan, a
commission, a sealed job, a cron body — and inherited
verbatim by every re-fire, while fleet state changes
hourly. This leaf re-reads the fleet's own ground truth
at dispatch (the sampler's per-target liveness files and
the run records) and answers the verdict the untracked
proving path (var/route-check.py) established:

  OK        fresh still-up evidence; an open idle-capacity
            episode standing alone is the sampler's
            affirmative capacity finding and resolves OK
            at any sampler-file age, its age named
  STALE     an open liveness episode (idle-capacity
            aside; a wedged-killed episode whose named
            run stands terminal in the records store is
            a standing notification, not a block — the
            venue's own faces price its health; a
            pulse-class episode is overridden when
            positive evidence fresher than it stands —
            the sampler's later idle-capacity answer or
            live run evidence), or last evidence aged
  BUSY      up, but carrying live job trees (fresh reads)
  UNKNOWN   no evidence either way: probe before placing

The dispatch path refuses a fresh fire whose NAMED target
verdicts STALE or UNKNOWN — before any upload or claim —
naming the verdict, the last evidence, and the live
alternative. BUSY is never a refusal here: session
adoption for fresh fires keeps the bind_idle rule, under
which a busy candidate is skipped by the lease, not by
this gate. Unnamed placements are the machinery's own
dispatch-time choice and keep their standing governance.

A named placement resolves through its renewal lineage
first (the untracked route-check's cured form): a renewal
re-creation renames the session and the evidence follows
the record to the new name, so a name whose own evidence
is frozen verdicts on its family's live generation
instead of refusing against the rename's leftovers.

Unnamed placements — the machinery's own choice, and the
alternative a refusal names — are chosen, not defaulted:
choose_session samples two eligible sessions from the
load face and places on the less loaded (power-of-two-
choices), under a soft per-tree spread cap. No placement
path defaults to a pinned or first-listed session.
"""

import glob
import json
import os
import random
import re
import time
from datetime import datetime, timezone

FRESH_S = 15 * 60  # one supervision cadence
# Soft per-tree spread cap: at most this many live jobs of
# one job tree on one session, while another eligible
# session stands under the cap. A config value in code
# form (the payloadcheck CAP pattern); callers may pass
# their own as spread_cap.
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


def _live_runs(runs_dir, now):
    """Non-terminal run records with fresh evidence, by session."""
    by_session = {}
    for path in glob.glob(os.path.join(runs_dir, "*.json")):
        try:
            if now - os.path.getmtime(path) > FRESH_S:
                continue
        except OSError:
            continue
        rec = _load_json(path)
        if not isinstance(rec, dict):
            continue
        if str(rec.get("state") or "").lower() not in LIVE_STATES:
            continue
        session = rec.get("session") or rec.get("target") or ""
        by_session.setdefault(session, []).append(os.path.basename(path))
    return by_session


def _run_terminal(runs_dir, run_id):
    """The named run's record stands terminal (complete /
    failed / orphaned), read from the records store; a
    missing or unreadable record is not terminal — no
    positive evidence, no pass."""
    rec = _load_json(os.path.join(runs_dir, f"{run_id}.json"))
    return isinstance(rec, dict) and rec.get("state") in (
        "complete", "failed", "orphaned")


def _open_episodes(liv):
    """Every open finding on the sampler face, as (kind,
    since, detail) in the face's own order."""
    if not isinstance(liv, dict):
        return []
    out = []
    for kind, body in (liv.get("open") or {}).items():
        since = body.get("since") if isinstance(body, dict) else None
        detail = body.get("detail") if isinstance(body, dict) else None
        out.append((kind, since, detail))
    return out


def _episode_age_s(since, now):
    """The standing age of an episode from its ISO
    first-seen stamp; None when the stamp does not parse."""
    if not since:
        return None
    try:
        when = datetime.fromisoformat(str(since).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0, int(now - when.timestamp()))


def _work_in_flight(liv):
    """The runs the sampler face itself names in flight on
    the session (its work block, written by the same
    checker pass that wrote the findings)."""
    if not isinstance(liv, dict):
        return []
    work = liv.get("work") or {}
    runs = work.get("runs_in_flight") if isinstance(work, dict) else None
    return runs if isinstance(runs, list) else []


_RENEWAL_SUFFIX = re.compile(r"-r\d+$")


def _lineage(name):
    """The lease family a name belongs to: every renewal
    generation suffix (-r<epoch>) stripped — sync/naming.py's
    lineage, mirrored here so the leaf stays self-contained."""
    base = name
    while _RENEWAL_SUFFIX.search(base):
        base = _RENEWAL_SUFFIX.sub("", base)
    return base


def resolve_name(name, *, var_dir, runs_dir, now=None):
    """The live session a named placement resolves to.

    The name stands as written when its own evidence is
    current (a fresh liveness file or live runs). Otherwise
    the family's live generation stands in: candidates are
    the evidence names sharing the lineage that carry fresh
    evidence or live runs, freshest first. No live record
    in the family: the name stands as written.
    """
    now = time.time() if now is None else now
    runs = _live_runs(runs_dir, now)

    def current(n):
        if runs.get(n):
            return True
        _, mtime = _liveness(var_dir, n)
        return mtime is not None and now - mtime <= FRESH_S

    if current(name):
        return name
    names = {os.path.basename(p)[len("liveness-"):-len(".json")]
             for p in glob.glob(os.path.join(var_dir, "liveness-*.json"))}
    names |= set(runs)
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


def session_verdict(name, *, var_dir, runs_dir, fresh=False, now=None):
    """The (verdict, why) pair for one named target/session,
    on the name its renewal lineage resolves to."""
    now = time.time() if now is None else now
    resolved = resolve_name(name, var_dir=var_dir, runs_dir=runs_dir, now=now)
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
    for path in glob.glob(os.path.join(runs_dir, "*.json")):
        try:
            age = now - os.path.getmtime(path)
        except OSError:
            continue
        if age > FRESH_S:
            continue
        rec = _load_json(path)
        if not isinstance(rec, dict):
            continue
        if str(rec.get("state") or "").lower() not in LIVE_STATES:
            continue
        if (rec.get("session") or rec.get("target") or "") != name:
            continue
        best = age if best is None else min(best, age)
    return best


def _session_verdict_on(name, *, var_dir, runs_dir, fresh=False, now=None):
    """The (verdict, why) pair on one exact evidence name."""
    now = time.time() if now is None else now
    liv, mtime = _liveness(var_dir, name)
    episodes = _open_episodes(liv)
    # A wedged-killed episode is a notification about a
    # run the reaper already settled, not a venue-health
    # finding: when its named run stands terminal in the
    # records store it does not block — the venue's own
    # faces price its health, and the standing count is
    # named on the verdict line. An unsettled named run
    # still blocks: no positive evidence, no pass.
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
    if blocking and all(k in ("pulse-failing", "pulse-stale")
                         for k, _, _ in blocking):
        # A pulse episode prices the pulse channel's last
        # dial, not the venue's present state: when
        # positive evidence fresher than the episode
        # stands — the sampler's idle-capacity answer
        # opened after the episode did, or live run
        # evidence on the venue — the episode is
        # overridden and the venue's own faces below
        # price its health (the still-up rule: positive
        # evidence overrides a stale/down statement;
        # without it the episode stands and blocks).
        idle = next((e for e in episodes if e[0] == "idle-capacity"), None)
        jobs_pre = _live_runs(runs_dir, now).get(name, [])
        pulse_age = _episode_age_s(blocking[0][1], now)
        idle_age = _episode_age_s(idle[1], now) if idle else None
        fresher_idle = (idle_age is not None and pulse_age is not None
                        and idle_age < pulse_age)
        # The run-evidence leg prices freshness against
        # the episode evidence's own standing age (its
        # file's mtime): run evidence fresher than the
        # episode's last standing is the still-up face;
        # run evidence merely standing beside an episode
        # whose own evidence is as fresh does not clear
        # it — the episode trumps a live job it stands
        # beside (the episode test's pin).
        episode_age = (now - mtime) if mtime is not None else None
        run_age = (_freshest_run_age_s(runs_dir, name, now)
                   if jobs_pre else None)
        fresher_runs = (run_age is not None and episode_age is not None
                        and run_age < episode_age)
        if fresher_idle or fresher_runs:
            note += (" [pulse episode overridden: fresher "
                     "positive evidence stands]")
            blocking = []
    if blocking:
        kind, since, detail = blocking[0]
        return ("STALE", f"open episode {kind} since {since} ({detail or 'no detail'})")
    jobs = _live_runs(runs_dir, now).get(name, [])
    idle = next((e for e in episodes if e[0] == "idle-capacity"), None)
    if idle is not None and not jobs and not _work_in_flight(liv):
        # idle-capacity is the sampler's affirmative
        # capacity finding (the venue-state surface reading
        # "idle": no live job trees, capacity available) —
        # capacity evidence, not a down read. It resolves
        # OK at any sampler-file age: an idle venue
        # generates no new evidence, so the standing
        # episode IS its current state; the episode and
        # its age are named on the line instead of
        # convicting the venue. Any other open finding, a
        # live job tree, or runs the face itself names in
        # flight bar this resolution (handled above and by
        # the fall-through to the standing faces).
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
    if mtime is not None and now - mtime <= FRESH_S:
        return ("OK", f"sampler file fresh, no open findings{note}")
    if liv is not None:
        return ("STALE", f"no fresh evidence; sampler file age {int(now - (mtime or now))}s")
    return ("UNKNOWN", "no liveness file and no live run evidence")


def _live_run_records(runs_dir, now):
    """Fresh non-terminal run records entire, by session:
    (session, record) pairs — the load face's raw read,
    where _live_runs keeps only the run ids."""
    out = []
    for path in glob.glob(os.path.join(runs_dir, "*.json")):
        try:
            if now - os.path.getmtime(path) > FRESH_S:
                continue
        except OSError:
            continue
        rec = _load_json(path)
        if not isinstance(rec, dict):
            continue
        if str(rec.get("state") or "").lower() not in LIVE_STATES:
            continue
        out.append((rec.get("session") or rec.get("target") or "", rec))
    return out


def tree_counts(runs_dir, tree, *, now=None):
    """Live jobs of one job tree per session: a run belongs
    to the tree when its job name is the tree or hangs
    under it (tree, tree-*, tree/*). The spread cap's
    input, read from the same records the load face reads."""
    now = time.time() if now is None else now
    counts = {}
    if not tree:
        return counts
    for session, rec in _live_run_records(runs_dir, now):
        job = str(rec.get("job") or "")
        if job == tree or job.startswith((tree + "-", tree + "/")):
            counts[session] = counts.get(session, 0) + 1
    return counts


def load_face(*, var_dir, runs_dir, now=None):
    """The sampler's load face over every eligible session:
    {resolved session: live job count}, eligibility being
    an OK route-check verdict on the name's own evidence
    (STALE / UNKNOWN sessions are not placement
    candidates, and a BUSY read is an OK verdict here —
    load is the count, not a refusal). Renewal generations
    resolve to their live name and dedupe onto it."""
    now = time.time() if now is None else now
    runs = _live_runs(runs_dir, now)
    face = {}
    names = {os.path.basename(p)[len("liveness-"):-len(".json")]
             for p in glob.glob(os.path.join(var_dir, "liveness-*.json"))}
    for name in sorted(names):
        resolved = resolve_name(name, var_dir=var_dir, runs_dir=runs_dir, now=now)
        if resolved in face:
            continue
        verdict, _ = _session_verdict_on(resolved, var_dir=var_dir,
                                         runs_dir=runs_dir, now=now)
        if verdict == "OK":
            face[resolved] = len(runs.get(resolved, []))
    return face


def _session_shape(name, *, var_dir):
    """A candidate's shape, from its lease record — the
    same face the acquire leg prices when it refuses a
    shape mismatch. No readable lease record: None,
    which matches no required shape."""
    try:
        with open(os.path.join(var_dir, f"lease-{name}.json")) as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return None
    shape = rec.get("shape")
    return shape if isinstance(shape, str) and shape else None


def choose_session(*, var_dir, runs_dir, now=None, skip=None, tree=None,
                   spread_cap=SPREAD_CAP_DEFAULT, counts=None, rng=None,
                   require_shape=None):
    """Power-of-two-choices placement over the load face.

    Sample two eligible sessions, place on the less
    loaded — never a scan for the global minimum, which
    herds every placer onto the same emptiest session.
    The spread cap is soft: sessions already carrying
    spread_cap live jobs of the tree leave the sample
    pool while any eligible session stands under the
    cap; when every eligible session is at cap, the
    choice proceeds over all of them and the basis says
    so. Returns the choice face, or None when no session
    is eligible: {session, sampled, loads, basis,
    spread_cap, tree}.

    The candidate set is constrained by the job's shape
    before the choice, when the caller names one
    (require_shape): the load face prices local targets
    and Colab sessions on one surface, and an
    unconstrained sample could resolve to a venue the
    acquire leg then refuses for the shape mismatch —
    the mismatch priced at acquire time, after the
    choice was made and the record born (the T211927Z
    specimen: a cpu-highram fire sampled {local-hp,
    teal} at equal load, chose local-hp, and died at
    acquire, pin-unavailable). A candidate whose lease
    shape is not the required shape never enters the
    pool, so the refusal prices here, at choice time."""
    now = time.time() if now is None else now
    face = load_face(var_dir=var_dir, runs_dir=runs_dir, now=now)
    if require_shape is not None:
        face = {n: c for n, c in face.items()
                if _session_shape(n, var_dir=var_dir) == require_shape}
    if skip is not None:
        face.pop(skip, None)
        skip_resolved = resolve_name(skip, var_dir=var_dir, runs_dir=runs_dir, now=now)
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


def best_alternative(*, var_dir, runs_dir, skip, now=None, rng=None):
    """The live alternative a refusal names: the session
    power-of-two-choices picks among the other eligible
    sessions, or None when none stands."""
    choice = choose_session(var_dir=var_dir, runs_dir=runs_dir,
                            now=now, skip=skip, rng=rng)
    return choice["session"] if choice else None


def _refusal_line(name, verdict, why, *, var_dir, runs_dir, now):
    """The refusal line for a refusal-grade verdict pair:
    it names the verdict, the last evidence, and the live
    alternative when one stands, so the caller re-places
    the fire on live evidence instead of inheriting a
    stale placement. The one construction site — the line
    a refusal prints and the copy the refusal store keeps
    are the same line."""
    line = (f"placement refused: {name} verdicts {verdict} — {why}; "
            f"re-place the fire on live evidence or probe the named venue first")
    alt = best_alternative(var_dir=var_dir, runs_dir=runs_dir, skip=name, now=now)
    if alt:
        line += f"; live alternative: {alt}"
    return line


def refusal_for(name, *, var_dir, runs_dir, now=None):
    """The dispatch refusal line for a named target, or None.

    Refuses STALE and UNKNOWN only.
    """
    now = time.time() if now is None else now
    verdict, why = session_verdict(name, var_dir=var_dir, runs_dir=runs_dir, now=now)
    if verdict not in ("STALE", "UNKNOWN"):
        return None
    return _refusal_line(name, verdict, why, var_dir=var_dir, runs_dir=runs_dir, now=now)


def verdict_face(name, *, var_dir, runs_dir, now=None):
    """The full placement face for one named target, from
    one pass over the evidence: the target as named, the
    session its renewal lineage resolves to, the verdict,
    the evidence the verdict keyed on (its why, in the
    verdict's own terms), and the refusal line when the
    verdict is refusal-grade. The face a fire stamps on
    its record and the line a refusal prints are this one
    verdict, never two reads of a moving fleet."""
    now = time.time() if now is None else now
    resolved = resolve_name(name, var_dir=var_dir, runs_dir=runs_dir, now=now)
    verdict, why = session_verdict(name, var_dir=var_dir, runs_dir=runs_dir, now=now)
    refusal = None
    if verdict in ("STALE", "UNKNOWN"):
        refusal = _refusal_line(name, verdict, why, var_dir=var_dir, runs_dir=runs_dir, now=now)
    return {"target": name, "resolved": resolved, "verdict": verdict, "evidence": why, "refusal": refusal}

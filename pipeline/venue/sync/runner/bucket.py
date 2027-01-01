#!/usr/bin/env python3
"""The bucket route's adapter interface (venue-refresh
Step 3): the backend seam, the verb surface, and the
run-record format every bucket backend speaks. This is
core code — it names no provider. A provider backend
(bucket_hf.py) registers behind this seam exactly as a
venue adapter registers behind the venue contract; the
runner runs whole with no backend registered, and a
bucket-declared leg then refuses as a route refusal,
never as a runner failure.
"""

import hashlib
import json
import math

from . import foundation

ROUTE_KIND = "bucket"

# The record format's object names, one per run prefix:
# catalog.json, marker.json, heartbeat.json.
CATALOG_NAME = "catalog.json"
MARKER_NAME = "marker.json"
HEARTBEAT_NAME = "heartbeat.json"

# What a catalog entry's home may name: bytes in the
# bucket, bytes on an origin branch, or bytes in the
# owning programme's own store (referenced, never copied).
HOMES = ("bucket", "origin", "programme-store")

# The lifecycle bound (Step 4): prefixes expire at this
# age, and the expire rule holds the bucket under the
# size bound between wipes.
RETENTION_DAYS = 7
SIZE_BOUND_BYTES = 25 * 1024 * 1024 * 1024

# The rotation (owner-adopted design): two buckets
# alternate as the active bucket on a weekly period; at a
# rotation the retired bucket stays readable for the
# overlap window, then stands wiped, so no in-flight run
# loses its rendezvous at a rotation boundary. The
# generations are "a" and "b"; the period index counts
# from the Unix epoch, so every process derives the same
# active generation from the clock alone, no state file.
ROTATION_PERIOD_S = 7 * 86400
ROTATION_OVERLAP_S = 24 * 3600
ROTATION_GENERATIONS = ("a", "b")


def rotation_period_index(now_epoch) -> int:
    """The rotation period a stamp falls in."""
    return int(now_epoch // ROTATION_PERIOD_S)


def active_generation(now_epoch) -> str:
    """The generation writes go to at a stamp."""
    return ROTATION_GENERATIONS[rotation_period_index(now_epoch) % 2]


def readable_generations(now_epoch) -> tuple:
    """The generations reads may resolve at a stamp: the
    active one, plus the retired one while the overlap
    window after the latest rotation still stands."""
    active = active_generation(now_epoch)
    into_period = now_epoch - rotation_period_index(now_epoch) * ROTATION_PERIOD_S
    if into_period < ROTATION_OVERLAP_S:
        retired = ROTATION_GENERATIONS[(rotation_period_index(now_epoch) - 1) % 2]
        return (active, retired)
    return (active,)


def wipe_due_generation(now_epoch):
    """The generation standing wiped at a stamp, or None
    while its overlap window still stands: the retired
    generation once the window has passed."""
    readable = readable_generations(now_epoch)
    for generation in ROTATION_GENERATIONS:
        if generation not in readable:
            return generation
    return None


def rotated_bucket_id(base, generation) -> str:
    """One generation's bucket id from the base id."""
    return f"{base}-{generation}"


# The rate bound, read from the provider documentation
# at build time and recorded here as adapter config (the
# figures' home is docs/bucket-adapter.md): no
# bucket-specific limit is published; the bounding class
# is the Hub API class — 1,000 requests per 5-minute
# window on a free token — if bucket calls meter there.
RATE_BOUND = {"window_requests": 1000, "window_s": 300, "metering": "unconfirmed"}


class BucketUnavailable(Exception):
    """A bucket verb's refusal, classified for the
    degradation rule: reason is "adapter-absent",
    "rate-limited", or "refused"; reset_s carries the
    refusal's stated reset when the backend names one."""

    def __init__(self, reason, detail="", reset_s=None):
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail
        self.reset_s = reset_s


class BucketBackend:
    """The verb surface every bucket backend implements.
    Rendezvous verbs: put_outputs, stamp_marker,
    read_marker, read_output, list_runs. Lifecycle verbs:
    expire, wipe, invalidate, grant_session. A verb
    raises BucketUnavailable on refusal; it never
    returns a silent failure."""

    name = "abstract"

    def put_outputs(self, prefix, files):
        """Write a run's staged outputs under prefix in
        one batch call: files is [(name, bytes)]. Returns
        the names written."""
        raise NotImplementedError

    def stamp_marker(self, prefix, marker):
        """Write the completion marker create-only, last:
        a standing marker is never overwritten. marker is
        the marker record as a dict."""
        raise NotImplementedError

    def read_marker(self, prefix):
        """The marker record at prefix as a dict, read by
        a direct get of the marker object (never a
        listing), or None when no marker stands."""
        raise NotImplementedError

    def read_output(self, prefix, name):
        """One object's bytes, or None when absent. The
        verify read behind every write's landed check."""
        raise NotImplementedError

    def list_runs(self):
        """Every run prefix standing in the bucket, as
        prefix strings."""
        raise NotImplementedError

    def expire(self, prefixes):
        """Remove the named prefixes (the cleanup driver
        chooses them from records alone)."""
        raise NotImplementedError

    def wipe(self):
        """Empty the bucket of every run prefix."""
        raise NotImplementedError

    def invalidate(self, prefix):
        """Drop one run's prefix."""
        raise NotImplementedError

    def grant_session(self, session, prefix, expires_at):
        """Give a session its scoped access to one run
        prefix; returns the grant record the backend
        wrote."""
        raise NotImplementedError


_BACKEND_FACTORIES = {}


def register_backend(name, factory) -> None:
    """Register a backend factory under a name. A factory
    returns a BucketBackend, or None when the backend's
    own requirements (CLI, credentials) do not stand."""
    _BACKEND_FACTORIES[name] = factory


def load_backend(name="hf"):
    """The named backend, or None when it is absent: the
    factory is not registered, or the backend's own
    requirements do not stand on this machine. Absence
    refuses bucket-declared legs only."""
    factory = _BACKEND_FACTORIES.get(name)
    if factory is None:
        # The in-tree backend registers on import; an
        # import failure is absence, never a runner error.
        try:
            __import__(f"{__package__}.bucket_hf", fromlist=["register"])
        except Exception:  # noqa: BLE001 — absence is a route state
            return None
        factory = _BACKEND_FACTORIES.get(name)
        if factory is None:
            return None
    try:
        return factory()
    except Exception:  # noqa: BLE001 — a backend that cannot form is absent
        return None


def run_prefix(venue, run_id, attempt) -> str:
    """One run attempt's prefix: the only address the
    record format knows."""
    return f"runs/{venue}/{run_id}/attempt-{attempt}"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def catalog_entry(name, data, home, ref=None) -> dict:
    """One output's catalog entry. For home "bucket",
    data is the payload bytes; for a referenced home,
    data is None and size/sha256 ride the ref's own
    record — the caller passes them through ref."""
    entry = {"name": name, "home": home, "ref": ref}
    if data is not None:
        entry["size"] = len(data)
        entry["sha256"] = sha256_hex(data)
    return entry


def build_catalog(run_id, attempt, caller, venue, state, outputs, stamps) -> dict:
    """The catalog record: identity, state, stamps, and
    one entry per output. The catalog always
    materializes; payload bytes materialize only when
    no addressable home already carries them."""
    return {
        "run_id": run_id,
        "attempt": attempt,
        "caller": caller,
        "venue": venue,
        "state": state,
        "stamps": stamps,
        "outputs": outputs,
    }


def build_marker(state, exit_code, finished_at) -> dict:
    """The completion marker: terminal state, exit code,
    finished stamp. Written last, create-only, never
    modified."""
    return {"state": state, "exit_code": exit_code, "finished_at": finished_at}


def build_heartbeat(at, progress) -> dict:
    """The heartbeat record: a live stamp and a
    monotonic progress counter, overwritten in place."""
    return {"at": at, "progress": progress}


def heartbeat_interval_s(detection_bound_s, live_runs) -> float:
    """The heartbeat interval as one number carrying both
    prices: the larger of the run's declared detection
    bound and the budget bound the rate limit imposes at
    the fleet's live-run count (one heartbeat write per
    live run per interval against RATE_BOUND)."""
    runs = max(1, int(live_runs))
    budget_bound = RATE_BOUND["window_s"] * runs / RATE_BOUND["window_requests"]
    return max(float(detection_bound_s), math.ceil(budget_bound))


def _verify_landed(backend, prefix, name, data) -> None:
    landed = backend.read_output(prefix, name)
    if landed is None or len(landed) != len(data) or sha256_hex(landed) != sha256_hex(data):
        raise BucketUnavailable("refused", f"output {name} did not verify landed at {prefix}")


def put_run_outputs(backend, prefix, staged, catalog) -> dict:
    """The Form A/B write discipline over any backend:
    staged payload bytes (home "bucket" entries only)
    and the catalog go in one batch; every write is
    verified landed by a direct read-back of size and
    hash before this returns. staged maps name -> bytes
    for the outputs materializing in the bucket."""
    files = [(name, data) for name, data in sorted(staged.items())]
    files.append((CATALOG_NAME, json.dumps(catalog, sort_keys=True).encode()))
    backend.put_outputs(prefix, files)
    for name, data in files:
        _verify_landed(backend, prefix, name, data)
    return catalog


def stamp_completion(backend, prefix, marker) -> dict:
    """The marker leg of the write discipline: committed
    last, create-only, verified by a direct read-back
    before the job may exit."""
    backend.stamp_marker(prefix, marker)
    landed = backend.read_marker(prefix)
    if landed is None or landed.get("state") != marker.get("state"):
        raise BucketUnavailable("refused", f"marker did not verify landed at {prefix}")
    return landed


def _epoch_of(stamp):
    """An ISO stamp's epoch, or None when unparseable."""
    return foundation.epoch(stamp)


def _read_catalog(backend, prefix):
    raw = backend.read_output(prefix, CATALOG_NAME)
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _prefix_bytes(catalog) -> int:
    total = 0
    for entry in (catalog or {}).get("outputs") or []:
        if isinstance(entry, dict) and entry.get("home") == "bucket":
            size = entry.get("size")
            if isinstance(size, int):
                total += size
    return total


def cleanup_expired(backend, now_epoch, retention_days=RETENTION_DAYS,
                    size_bound_bytes=SIZE_BOUND_BYTES, terminal_check=None) -> dict:
    """The expire driver (Step 4): decides purely from
    the record format — age and state read from catalog
    and marker records, never from payload contents. A
    prefix expires when its marker stands (terminal) and
    its finished stamp is past the retention bound; a
    prefix with no marker is in flight and never
    expires. terminal_check, when given, is the records
    store's word: a prefix it does not confirm terminal
    is kept. Past the size bound, the oldest terminal
    prefixes expire until the bound holds."""
    retention_s = retention_days * 86400
    decided = []
    total = 0
    for prefix in backend.list_runs():
        catalog = _read_catalog(backend, prefix)
        marker = backend.read_marker(prefix)
        size = _prefix_bytes(catalog)
        total += size
        finished = _epoch_of((marker or {}).get("finished_at"))
        terminal = marker is not None and finished is not None
        if terminal_check is not None and terminal:
            terminal = bool(terminal_check(prefix))
        decided.append({
            "prefix": prefix, "size": size, "terminal": terminal,
            "finished": finished,
            "expired": bool(terminal and now_epoch - finished > retention_s),
        })
    expired = [d["prefix"] for d in decided if d["expired"]]
    if total > size_bound_bytes:
        standing = sorted(
            (d for d in decided if d["terminal"] and not d["expired"]),
            key=lambda d: d["finished"] or 0)
        for entry in standing:
            if total <= size_bound_bytes:
                break
            expired.append(entry["prefix"])
            entry["expired"] = True
            total -= entry["size"]
    if expired:
        backend.expire(expired)
    return {
        "expired": expired,
        "kept": [d["prefix"] for d in decided if not d["expired"]],
        "bytes_after": total,
    }


def cleanup_wipe(backend, live_prefixes) -> dict:
    """The hard wipe's guard: refuses while any
    non-terminal bucket-declared run stands (the caller
    reads them from the records store, inside declared
    wall-time plus grace); otherwise empties the bucket
    through the wipe verb."""
    if live_prefixes:
        raise BucketUnavailable(
            "refused",
            f"wipe refused: non-terminal bucket runs stand: {', '.join(live_prefixes)}")
    removed = backend.wipe()
    return {"wiped": removed}


def stamp_route_degradation(rec, *, route, reason, fallback_route, reset_s=None) -> None:
    """The degradation stamp on a run record: a bucket
    leg refused or rate-limited degrades to a declared
    exception route, and the record says so — the
    rendezvous never fails a run silently."""
    rec["route_degradation"] = {
        "route": route,
        "reason": reason,
        "fallback_route": fallback_route,
        "reset_s": reset_s,
    }

"""The grouped launch envelope's budget arithmetic: pure
functions over declared venue capacity, homed in a leaf so
the dispatch entry and the tests reach it without the
runner's foundation (the manifest_shape placement rule).
"""

import re

_NAME_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# The local shapes' pid ceiling is the local template's
# live ceiling: the template compose stamps
# ${COMPUTE_PIDS:-4096} (adapters/local/template), so a
TEMPLATE_LOCAL_PIDS = 4096
FALLBACK_LOCAL_PIDS = 1024
LOCAL_SHAPES = ("local", "local-compact")

DECLARED_CAPACITY = {
    "local": {"cores": 16, "pids": TEMPLATE_LOCAL_PIDS},
    "local-compact": {"cores": 8, "pids": TEMPLATE_LOCAL_PIDS},
}

DEFAULT_FRACTION = 0.75
SYSTEM_RESERVE_THREADS = 128
DEFAULT_BURST_PER_WORKER = 860
WORKER_OVERHEAD_THREADS = 150

POOL_CAP_STAMPS = (
    "OMP_THREAD_LIMIT",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


def declared_capacity(shape_id, *, live_pids=None):
    """The declared capacity for a shape id, or None when
    the shape declares none — an envelope over an
    undeclared shape refuses rather than inventing one.
    """
    capacity = DECLARED_CAPACITY.get(shape_id)
    if capacity is None:
        if shape_id in LOCAL_SHAPES:
            return {
                "cores": 0,
                "pids": FALLBACK_LOCAL_PIDS,
                "pids_basis": "fallback",
            }
        return None
    resolved = dict(capacity)
    if isinstance(live_pids, int) and not isinstance(live_pids, bool) and live_pids > 0:
        resolved["pids"] = live_pids
        resolved["pids_basis"] = "live"
    else:
        resolved["pids_basis"] = "declared"
    return resolved


def envelope_budget(pids_capacity: int, fraction: float = DEFAULT_FRACTION) -> int:
    """The envelope's total thread budget: the named
    fraction of the venue's pid ceiling net of the system
    reserve, floored — the reserve is never budgeted to
    """
    return int(max(0, pids_capacity - SYSTEM_RESERVE_THREADS) * fraction)


def connection_worst_case(connections: int, threads_per_connection: int) -> int:
    """A connection-pool job's per-worker worst case:
    connections × threads_per_connection, plus the standing
    controller/subprocess overhead."""
    return connections * threads_per_connection + WORKER_OVERHEAD_THREADS


def declared_worst_case(entry) -> "int | None":
    """The per-worker worst case a job entry declares, or
    None when it declares no connection pool (the envelope's
    burst_per_worker governs it then). A job entry is a
    """
    if not isinstance(entry, dict):
        return None
    connections = entry.get("connections")
    per = entry.get("threads_per_connection")
    if connections is None and per is None:
        return None
    return connection_worst_case(connections, per)


def divide(
    budget: int,
    cores: int,
    n_jobs: int,
    burst_per_worker: int = DEFAULT_BURST_PER_WORKER,
    worst_cases=None,
) -> list:
    """Divide one envelope budget among n_jobs grouped jobs,
    in order. Returns one dict per job:
    {workers, thread_share, pool_cap} — the stamps the
    """
    base = budget // n_jobs
    remainder = budget % n_jobs
    core_share = cores // n_jobs
    divisions = []
    for index in range(n_jobs):
        thread_share = base + (1 if index < remainder else 0)
        worst = burst_per_worker
        if worst_cases is not None and worst_cases[index] is not None:
            worst = worst_cases[index]
        workers = max(1, min(core_share, thread_share // worst))
        pool_cap = max(1, thread_share // workers)
        divisions.append(
            {
                "workers": workers,
                "thread_share": thread_share,
                "pool_cap": pool_cap,
            }
        )
    return divisions


def entry_name(entry) -> "str | None":
    """A job entry's name: the entry itself when it is a
    plain name, its "name" field when it is a mapping."""
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        name = entry.get("name")
        return name if isinstance(name, str) else None
    return None


def envelope_error(spec, *, shape_capacity_known: bool = False) -> "str | None":
    """A loud-refusal verdict for an envelope declaration
    (adapters/<venue>/jobs/<name>/envelope.json): {shape,
    jobs: [job entries in order], fraction?,
    """
    if not isinstance(spec, dict):
        return f"envelope declaration must be a mapping, got {type(spec).__name__}"
    shape = spec.get("shape")
    if not isinstance(shape, str) or not shape:
        return "envelope shape must name a shape id"
    if shape not in DECLARED_CAPACITY and not shape_capacity_known:
        return f"envelope shape {shape!r} declares no capacity — the envelope prices from declared capacity only"
    venue = spec.get("venue")
    if venue is not None and venue not in ("local", "colab"):
        return f"envelope venue must be 'local' or 'colab', got {venue!r}"
    capacity = spec.get("capacity")
    if capacity is not None:
        if not isinstance(capacity, dict):
            return f"envelope capacity must be a mapping with cores and pids, got {type(capacity).__name__}"
        for field in ("cores", "pids"):
            value = capacity.get(field)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                return f"envelope capacity {field} must be a positive integer, got {value!r}"
    jobs = spec.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        return "envelope jobs must be a non-empty list of job entries"
    seen = set()
    for entry in jobs:
        name = entry_name(entry)
        if name is None or not name:
            return f"envelope job entry does not name a job: {entry!r}"
        if not _NAME_SAFE.match(name):
            return f"envelope job {name!r} is not a path-safe job name"
        if name in seen:
            return f"envelope job {name!r} is named twice — a job runs once inside its envelope"
        seen.add(name)
        if isinstance(entry, dict):
            connections = entry.get("connections")
            per = entry.get("threads_per_connection")
            if (connections is None) != (per is None):
                return f"envelope job {name!r}: connections and threads_per_connection are declared as a pair"
            if connections is not None:
                for field, value in (
                    ("connections", connections),
                    ("threads_per_connection", per),
                ):
                    if (
                        not isinstance(value, int)
                        or isinstance(value, bool)
                        or value < 1
                    ):
                        return f"envelope job {name!r}: {field} must be a positive integer, got {value!r}"
    fraction = spec.get("fraction", DEFAULT_FRACTION)
    if (
        not isinstance(fraction, (int, float))
        or isinstance(fraction, bool)
        or not 0 < fraction <= 1
    ):
        return f"envelope fraction must be a number in (0, 1], got {fraction!r}"
    burst = spec.get("burst_per_worker", DEFAULT_BURST_PER_WORKER)
    if not isinstance(burst, int) or isinstance(burst, bool) or burst < 1:
        return f"envelope burst_per_worker must be a positive integer, got {burst!r}"
    caller = spec.get("caller")
    if caller is not None and not isinstance(caller, str):
        return f"envelope caller must be a string, got {caller!r}"
    timeout = spec.get("timeout_s")
    if timeout is not None and (
        not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 1
    ):
        return f"envelope timeout_s must be a positive integer, got {timeout!r}"
    return None

"""Direct backend reads for the publish proof
(publish_proof.py): the BACKENDS map, the JSON read, and
the bracketed before/after read the proof's cross-checks
consume. Extracted from publish_proof.py along its own
seam when the scheduler entry's resolution landed here
(the proof file stands at the file cap, so the resolved
form could not grow it).

The scheduler surface's port has one source of truth —
the scheduling live config — with SCHEDULER_PORT as an
explicit override: the health probe's resolution
(healthcheck.py, this package's owner of it), reused
here by a by-path load, never a second copy. An
unresolvable port leaves the entry None and the read
refuses named, never probes a guessed port. The other
surfaces' ports are those surfaces' own loopback homes,
not the scheduler's to resolve.
"""

import importlib.util as _importlib_util
import json
import urllib.request
from pathlib import Path

_hs = _importlib_util.spec_from_file_location(
    "platform_healthcheck", Path(__file__).parent / "healthcheck.py")
_healthcheck = _importlib_util.module_from_spec(_hs)
_hs.loader.exec_module(_healthcheck)

_SCHEDULER_PORT = _healthcheck._scheduler_port()

BACKENDS = {
    "workbench": "http://127.0.0.1:8902",
    "runner": "http://127.0.0.1:8903",
    "scheduler": (f"http://127.0.0.1:{_SCHEDULER_PORT}"
                  if _SCHEDULER_PORT is not None else None),
    "attention": "http://127.0.0.1:8797",
}


def http_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode("utf-8"))


def direct(app, path, timeout=30):
    base = BACKENDS[app]
    if base is None:
        raise ValueError(
            "scheduler port unresolved: SCHEDULER_PORT is unset "
            "and the scheduling config carries no port")
    return http_json(base + path, timeout=timeout)


def bracketed(app, path, timeout=120):
    """Direct reads before/after the artifact call; either
    may discharge a cross-check."""
    reads = []
    for _ in range(2):
        try:
            reads.append(direct(app, path, timeout=timeout))
        except Exception as exc:  # noqa: BLE001
            reads.append({"__error__": str(exc)})
    return reads

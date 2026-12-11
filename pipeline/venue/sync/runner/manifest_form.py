"""The job-form contract (manifest v1, the stall-cure
plan's step 2): the footprint / progress / timeout
declarations a job must carry to be schedulable, the
defaults injected at admission where a default exists,
and the ratchet that exempts the frozen legacy forms
while their entries stand.

The leaf imports nothing from the package, like
manifest_shape, so the standalone module loaders in
the test suite reach it without the runner's
foundation. manifest_shape's composed preflight pass
takes this leaf's verdict as a settled string
(form_error), exactly as it takes the other entries'
verdicts; the dispatch entries compute it here.
"""

import fnmatch as _fnmatch
import json as _json
from pathlib import Path

_RATCHET_PATH = Path(__file__).with_name("form_ratchet.json")


def ratchet_entries() -> list:
    """The job-form ratchet: the legacy forms frozen at
    the stall-cure audit, as data beside this check
    (form_ratchet.json). Closed — an entry leaves only
    when its form is cured, and no new entry joins."""
    try:
        data = _json.loads(_RATCHET_PATH.read_text())
    except (OSError, ValueError):
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    return (
        [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    )


def ratchet_match(job, job_name=None) -> "dict | None":
    """The ratchet entry a job stands under, or None:
    an entry matches on its glob against the job's name
    or its script's basename. A form-only entry (match
    null) names a defect class, never a job, and matches
    nothing here — it stands in the list as the audit's
    record, cured at its own home."""
    names = [str(job_name or job.get("name") or "")]
    script = job.get("script")
    if isinstance(script, str) and script:
        names.append(Path(script).name)
    for entry in ratchet_entries():
        pattern = entry.get("match")
        if not isinstance(pattern, str) or not pattern:
            continue
        if any(_fnmatch.fnmatchcase(name, pattern) for name in names if name):
            return entry
    return None


def inject_form_defaults(job) -> list:
    """Inject the form contract's defaults at admission,
    in place; returns the notes naming each injection.
    A default exists for: a footprint's pool fields
    (one connection, one thread per connection, where
    the footprint declares its workers and names
    neither), and the progress contract where the job
    already carries its evidence (a declared heartbeat,
    or declared outputs with a checkpoint pull cadence
    — the standing forms the runner already reads).
    No default exists for the footprint itself, for a
    progress contract with no evidence on the face, or
    for the timeout: those absences are form_error's
    refusals, not values this pass invents."""
    notes = []
    footprint = job.get("footprint")
    if isinstance(footprint, dict) and footprint.get("workers") is not None:
        for key in ("connections", "threads_per_connection"):
            if footprint.get(key) is None:
                footprint[key] = 1
                notes.append(f"footprint {key} defaulted to 1 at admission")
    if job.get("progress") is None:
        heartbeat = job.get("heartbeat")
        if isinstance(heartbeat, str) and heartbeat:
            job["progress"] = {"mode": "heartbeat", "file": heartbeat}
            notes.append("progress contract derived from the declared heartbeat")
        elif job.get("outputs"):
            job["progress"] = {
                "mode": "outputs",
                "pull_seconds": job.get("checkpoint_pull_seconds") or 300,
            }
            notes.append("progress contract derived from the declared outputs")
    return notes


def form_error(job, job_name=None) -> "str | None":
    """The job-form contract's refusal (manifest v1,
    the stall-cure plan's step 2): a job is schedulable
    only with a footprint declaration (its workers, and
    its pool fields where a pool exists), a progress
    contract (heartbeat plus a progress signal, a
    terminal record, declared outputs pulled at cadence
    — in any of the forms inject_form_defaults derives),
    and a declared timeout. A missing declaration
    refuses here, naming the defect; a ratchet-listed
    legacy form stands exempt while its entry stands.
    Callers run inject_form_defaults first — this
    verdict reads the admitted form."""
    if ratchet_match(job, job_name) is not None:
        return None
    footprint = job.get("footprint")
    if not isinstance(footprint, dict):
        return (
            "manifest footprint is missing its declaration: the job-form "
            "contract requires a footprint object (workers, and connections "
            "x threads_per_connection where a pool exists) — declare it on "
            "the manifest; no default exists for the footprint itself"
        )
    workers = footprint.get("workers")
    if isinstance(workers, bool) or not isinstance(workers, int) or workers <= 0:
        return f"manifest footprint workers must be a positive int, got {workers!r}"
    if job.get("progress") is None:
        return (
            "manifest progress contract is missing: the job-form contract "
            "requires a progress signal the supervision can read (a declared "
            "heartbeat, or declared outputs pulled at cadence) — declare "
            "progress, heartbeat, or outputs on the manifest"
        )
    if job.get("timeout_s") is None and job.get("timeout") is None:
        return (
            "manifest declares no timeout: the job-form contract requires "
            "an explicit timeout_s — the runtime backstop is a consumer "
            "default, not a declaration"
        )
    return None

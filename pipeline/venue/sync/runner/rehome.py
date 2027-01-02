#!/usr/bin/env python3
"""Cross-kind re-home of a portable job at fire time: a
placement refusal on the job's own kind re-fires it on
the other kind in the same movement, ported mechanically,
unless the job declares a single-venue binding."""

import json
import os
import subprocess
import sys
from pathlib import Path

import importlib.util as _env_importlib
_env_spec = _env_importlib.spec_from_file_location(
    "pipeline_venue_env", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "env.py"))
env = _env_importlib.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

_KIND_FIELDS = ("union", "shards", "envelope", "payload")

_PULL_REASON = (
    "a re-homed job lands no results branch: its declared outputs are "
    "pulled at collection, and its work product stands on the receiving venue"
)


def binding_reason(job: dict) -> "str | None":
    """The job's declared single-venue binding reason, or
    None: a binding exists only as a venue_binding object
    carrying its reason, stated on the job's face."""
    binding = job.get("venue_binding")
    if isinstance(binding, dict) and binding.get("reason"):
        return str(binding["reason"])
    return None


def portable(job: dict) -> bool:
    """The portable class: one shell script, declared
    uploads and outputs, and no kind-bound form fields —
    the gate form both kinds share."""
    if not isinstance(job.get("script"), str):
        return False
    return not any(field in job for field in _KIND_FIELDS)


def scratch_name(job_name: str, to_kind: str) -> str:
    """The re-homed job's name on the receiving kind."""
    return f"{job_name}-rehomed-{to_kind}"


def _carried_uploads(job: dict, script_entry: str, ported_entry: str) -> list:
    """The job's uploads with its script entry replaced by
    the ported path: a run.sh-named entry is the payload
    script itself and re-homes as the ported file."""
    out = [ported_entry]
    for entry in job.get("uploads") or []:
        if isinstance(entry, str) and entry != script_entry and Path(entry).name != "run.sh":
            out.append(entry)
    return out


def _ported_footprint(job: dict) -> dict:
    """The ported manifest's footprint: the source's
    declaration carried whole, else the serial form
    (one worker) — a new form, born contract-complete."""
    footprint = job.get("footprint")
    if isinstance(footprint, dict) and footprint.get("workers") is not None:
        return dict(footprint)
    return {"workers": 1}


def port_to_colab(repo: Path, job: dict, script_bytes: bytes, scratch: str) -> Path:
    """Write the Colab form of a local job: the script
    plaintext under the scratch home (read-locked) and a
    shell-channel manifest carrying the job's own fields."""
    home = repo / "adapters" / "colab" / "jobs" / scratch
    home.mkdir(parents=True, exist_ok=True)
    script_path = home / "run.sh"
    script_path.write_bytes(script_bytes)
    os.chmod(script_path, 0o222)
    manifest = {
        "args": ["--script", "/content/run.sh"],
        "caller": job.get("caller"),
        "checkpoint_pull_seconds": 60,
        "footprint": _ported_footprint(job),
        "heartbeat": "gate-heartbeat.txt",
        "heartbeat_max_age_s": 300,
        "name": scratch,
        "outputs": list(job.get("outputs") or ["gate.log"]),
        "progress": {"mode": "outputs"},
        "results": {"route": "pull", "reason": _PULL_REASON},
        "script": "adapters/colab/snippets/channels/shell_job.py",
        "shape": "cpu-highram",
        "timeout_s": job.get("timeout_s") or 3600,
        "uploads": _carried_uploads(job, job["script"], f"adapters/colab/jobs/{scratch}/run.sh"),
    }
    (home / "job.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    return home


def _local_shape(repo: Path) -> str:
    """The receiving kind's shape for a local port: the
    catalog's single local shape when it resolves, else
    the standing id (inert where no catalog binds)."""
    try:
        spec = _env_importlib.spec_from_file_location(
            "pipeline_venue_manifest_shape", os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifest_shape.py"))
        mod = _env_importlib.module_from_spec(spec)
        spec.loader.exec_module(mod)
        shapes = (mod.catalog_for_repo(repo).get("venue_shapes") or {}).get("local") or []
        ids = [s.get("id") for s in shapes if isinstance(s, dict) and s.get("id")]
        if len(ids) == 1:
            return str(ids[0])
    except Exception:  # noqa: BLE001 — an unreadable catalog leaves the shape leg unbound
        pass
    return "local-compact"


def port_to_local(repo: Path, job: dict, script_bytes: bytes, scratch: str) -> Path:
    """Write the local form of a Colab job: the script and
    a local manifest under the scratch home; the caller
    seals it through the entry's own seal before firing."""
    home = repo / "adapters" / "local" / "jobs" / scratch
    home.mkdir(parents=True, exist_ok=True)
    (home / "run.sh").write_bytes(script_bytes)
    manifest = {
        "caller": job.get("caller"),
        "outputs": list(job.get("outputs") or ["gate.log"]),
        "script": "run.sh",
        "shape": _local_shape(repo),
        "timeout_s": job.get("timeout_s") or 3600,
        "uploads": _carried_uploads(job, job["script"], "run.sh"),
        "venue": "local",
    }
    (home / "job.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    return home


def refire(repo: Path, scratch: str, caller: "str | None", daemonize: bool) -> int:
    """Fire the ported job through this entry, marked so
    the re-homed fire cannot itself re-home: a second
    refusal stands as the fire's outcome."""
    argv = [sys.executable, str(repo / "bin" / "venue-run"), scratch]
    if caller:
        argv += ["--caller", caller]
    if daemonize:
        argv.append("--daemonize")
    child_env = dict(env.mapping(), VENUE_REHOMED="1")
    return subprocess.run(argv, env=child_env).returncode


def attempt(repo: Path, from_kind: str, argv: list, *, script_bytes, seal_job) -> int:
    """The placement refusal's second movement: port the
    job to the other kind and fire it there; a binding, a
    non-portable form, or an unreadable script stands (3)."""
    job_name = next((a for a in argv if not a.startswith("-")), None)
    if job_name is None:
        return 3
    caller = None
    daemonize = False
    pinned = False
    for i, token in enumerate(argv):
        if token == "--caller" and i + 1 < len(argv):
            caller = argv[i + 1]
        elif token == "--daemonize" or token == "--detach":
            daemonize = True
        elif token == "--session" or token == "--target":
            pinned = True
    if pinned:
        # A pinned invocation is an instruction to bind
        # the named venue: its refusal stands, never a
        # re-home the caller did not commission.
        print(f"venue-run: job {job_name}: the invocation pins a venue; the refusal stands", file=sys.stderr)
        return 3
    home = repo / "adapters" / from_kind / "jobs" / job_name
    try:
        job = json.loads((home / "job.json").read_text())
    except (OSError, ValueError):
        return 3
    reason = binding_reason(job)
    if reason is not None:
        print(f"venue-run: job {job_name}: single-venue binding declared ({reason}); the refusal stands", file=sys.stderr)
        return 3
    if not portable(job):
        print(f"venue-run: job {job_name}: its form is kind-bound; the refusal stands", file=sys.stderr)
        return 3
    payload = script_bytes(job, home, from_kind)
    if payload is None:
        print(f"venue-run: job {job_name}: its script does not read for the port; the refusal stands", file=sys.stderr)
        return 3
    to_kind = "colab" if from_kind == "local" else "local"
    scratch = scratch_name(job_name, to_kind)
    if to_kind == "colab":
        port_to_colab(repo, job, payload, scratch)
    else:
        port_to_local(repo, job, payload, scratch)
        if seal_job(scratch) != 0:
            return 3
    print(f"venue-run: job {job_name}: {from_kind} placement refused; re-homed to {to_kind} as {scratch}", file=sys.stderr)
    return refire(repo, scratch, caller or job.get("caller"), daemonize)
